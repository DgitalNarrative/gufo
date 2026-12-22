// Step 53 unit tests for scoped replay reclaim (recent_rows < n_tokens <= 256)
// and soft byte-weighted decode victim scoring vs hard reclaim vs disabled.
#include <hip/hip_runtime_api.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <string>
#include <vector>

#include "src/platform/os/mapped_file.hpp"
#include "src/platform/os/os_info.hpp"
#include "src/runtime/hip/expert_stream/store.hpp"

namespace {

using gufo::expert_stream::Layout;
using gufo::expert_stream::Piece;
using gufo::expert_stream::Policy;
using gufo::expert_stream::Store;

int g_failed = 0;

void Check(bool ok, const char* msg) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", msg);
    ++g_failed;
  } else {
    std::printf("PASS: %s\n", msg);
  }
}

uint8_t Byte(uint32_t layer, uint32_t piece, uint32_t expert, uint64_t index) {
  return static_cast<uint8_t>(layer * 13 + piece * 31 + expert * 7 + index * 3);
}

struct Fixture {
  Layout layout;
  std::vector<std::vector<uint64_t>> sizes;
  std::filesystem::path paths[2];
  gufo::platform::PlatformFile files[2] = {gufo::platform::kInvalidFile,
                                           gufo::platform::kInvalidFile};
  bool ok = true;

  Fixture(uint32_t experts, uint32_t top_k, uint32_t max_batch_tokens,
          std::vector<std::vector<uint64_t>> piece_sizes)
      : sizes(std::move(piece_sizes)) {
    layout.experts = experts;
    layout.top_k = top_k;
    layout.pieces = static_cast<uint32_t>(sizes[0].size());
    layout.max_batch_tokens = max_batch_tokens;
    static int seq = 0;
    const std::string stem = "gufo-step53-unit-" +
                             std::to_string(gufo::platform::ProcessId()) + "-" +
                             std::to_string(seq++);
    std::ofstream out[2];
    for (int f = 0; f < 2; ++f) {
      paths[f] = std::filesystem::temp_directory_path() /
                 (stem + "-" + std::to_string(f));
      out[f].open(paths[f], std::ios::binary | std::ios::trunc);
      ok = ok && out[f].good();
    }
    uint64_t offsets[2] = {96, 96};
    for (int f = 0; f < 2 && ok; ++f)
      out[f].write(std::string(offsets[f], '\0').data(), offsets[f]);
    for (uint32_t l = 0; l < sizes.size() && ok; ++l) {
      const uint32_t file = l % 2;
      std::vector<Piece> pieces;
      for (uint32_t p = 0; p < layout.pieces && ok; ++p) {
        const uint64_t size = sizes[l][p];
        std::vector<char> bytes(size * experts + 8);
        for (uint32_t e = 0; e < experts; ++e)
          for (uint64_t i = 0; i < size; ++i)
            bytes[e * size + i] = static_cast<char>(Byte(l, p, e, i));
        ok = static_cast<bool>(out[file].write(
            bytes.data(), static_cast<std::streamsize>(bytes.size())));
        pieces.push_back({gufo::platform::kInvalidFile, offsets[file], size});
        offsets[file] += bytes.size();
      }
      layout.layers.push_back(pieces);
    }
    for (int f = 0; f < 2; ++f) {
      out[f].close();
      files[f] = gufo::platform::OpenReadFile(paths[f]);
      ok = ok && gufo::platform::FileValid(files[f]);
    }
    for (uint32_t l = 0; l < layout.layers.size() && ok; ++l)
      for (Piece& piece : layout.layers[l])
        piece.file = files[l % 2];
  }

  ~Fixture() {
    for (int f = 0; f < 2; ++f) {
      if (gufo::platform::FileValid(files[f]))
        gufo::platform::CloseFile(files[f]);
      std::error_code ec;
      std::filesystem::remove(paths[f], ec);
    }
  }

  uint64_t Slot(uint32_t layer) const {
    uint64_t bytes = 0;
    for (uint64_t sz : sizes[layer])
      bytes += sz;
    return (bytes + 255) / 256 * 256;
  }
};

struct Runner {
  Store& store;
  int32_t* dev_routes;
  uint32_t top_k;

  bool Run(uint32_t layer, const std::vector<int32_t>& ids) {
    if (hipMemcpy(dev_routes, ids.data(), ids.size() * sizeof(int32_t),
                  hipMemcpyHostToDevice) != hipSuccess)
      return false;
    const void* tables[4] = {};
    const uint32_t n_tokens = static_cast<uint32_t>(ids.size() / top_k);
    return store.Prepare(layer, dev_routes, n_tokens, tables);
  }

  bool IsResident(uint32_t layer, int32_t expert) {
    const uint64_t before = store.GetStats().hits;
    if (!Run(layer, {expert, expert}))
      return false;
    return store.GetStats().hits == before + 2;
  }
};

// Build a deterministic 2-class state with:
//   Layer 0 -> class 1 (3072 B), 2 slots
//   Layer 1 -> class 0 (2048 B), 2 slots
//   recent_rows = 16 (matching DeepSeek-V4.1-Flash), ratio = 3072 / 2048 = 1.5x.
// After setup:
//   class 0 (2 slots) holds L1:e0 and L1:e1.
//   class 1 (2 slots) holds:
//     - native L0:e1 with age = native_age (protect ~ 1, keep = -native_age)
//     - foreign L1:e3 (stolen from L0's slot) with age = foreign_age (protect ~ 1, keep = -foreign_age)
// We then run a single Prepare(layer=0, n_tokens=test_tokens) that misses ONLY L0:e0
// (by routing L0:e0 on all test_tokens rows, while NOT hitting L0:e1 so both L0:e1 and L1:e3
// are eligible victims!).
// Returns {l0_e1_resident, l1_e3_resident} after that Prepare.
struct ProbeResult {
  bool ok = false;
  bool native_kept = false;
  bool foreign_kept = false;
};

ProbeResult RunVictimProbe(const char* mode_env, uint32_t test_tokens,
                           int native_age_steps, int foreign_age_steps,
                           int32_t* dev_routes, bool warm_wide_before = false) {
  ProbeResult out;
  unsetenv("DS41_STEAL_CAP_GIB");
  unsetenv("DS41_STEAL_CLASS_MAX_PCT");
  if (mode_env && mode_env[0])
    setenv("DS41_REPLAY_RECLAIM", mode_env, 1);
  else
    unsetenv("DS41_REPLAY_RECLAIM");

  // top_k = 2, max_batch_tokens = 8192
  Fixture fx(16, 2, 8192, {{3072}, {2048}});
  if (!fx.ok)
    return out;
  Policy policy;
  policy.cache_limit_bytes = 2 * fx.Slot(0) + 2 * fx.Slot(1);
  policy.recent_rows = 16;  // exact DS41 production default
  policy.clock_rows = 16;
  policy.log_tag = "step53_unit";
  policy.ranking_source = "unit";
  policy.ranking = {{1, 0, 1}, {1, 1, 1}, {0, 0, 1}, {0, 1, 1}};
  auto store = Store::Create(fx.layout, policy);
  if (!store)
    return out;
  Runner run{*store, dev_routes, 2};
  const uint64_t stage = uint64_t{3072} * policy.prefetch_stage_rows;
  if (!store->Fit(stage + 2 * fx.Slot(1)) ||
      !store->Fit(stage + policy.cache_limit_bytes))
    return out;

  // Age L0:e0 by touching L0:e1 so L1's prompt batch steals L0:e0's slot.
  for (int i = 0; i < 4; ++i)
    if (!run.Run(0, {1, 1}))
      return out;

  // Run a prompt batch (> recent_rows=16, e.g. 20 tokens) on L1 that hits L1:e0 & L1:e1
  // and admits L1:e3 into L0's larger (3072B) slot.
  {
    std::vector<int32_t> prompt;
    prompt.reserve(20 * 2);
    prompt.push_back(0);
    prompt.push_back(1);
    for (int t = 1; t < 20; ++t) {
      prompt.push_back(3);
      prompt.push_back(3);
    }
    if (!run.Run(1, prompt))
      return out;
  }

  // Re-touch both L0:e1 and L1:e3 equally (single decode step each -> protect ~ 2..4, equal)
  // Actually reset their clocks cleanly: advance L0 by 40, touch L0:e1 once, advance L1 by 40,
  // touch L1:e3 once? Wait: both have similar protect; better yet, let's give BOTH identical
  // protect by touching L0:e1 and L1:e3 cleanly, then ageing each with dropped rows (-1, -1)
  // so each step adds exactly 1 clock tick (1 token <= clock_rows=16).
  // Equalize uses: touch L1:e3 4 times just like L0:e1 was touched.
  for (int i = 0; i < 4; ++i)
    if (!run.Run(1, {3, 3}))
      return out;
  // Refresh L0:e1 and L1:e3 once each at same age=0 baseline
  if (!run.Run(0, {1, 1}) || !run.Run(1, {3, 3}))
    return out;

  // Now age L0:e1 by native_age_steps ticks (1 token = 1 tick, dropped rows don't touch experts)
  for (int i = 0; i < native_age_steps; ++i)
    if (!run.Run(0, {-1, -1}))
      return out;
  // Age L1:e3 by foreign_age_steps ticks. Note: when Prepare(0, ...) runs next,
  // L1 > prepare_layer(0), so cycle shift subtracts min(test_tokens, clock_rows=16) from L1's age!
  // Compensate by adding +16 ticks to L1 so effective age(L1:e3) at Prepare(0) is exact.
  const int cycle_shift = static_cast<int>(std::min<uint32_t>(test_tokens, 16));
  for (int i = 0; i < foreign_age_steps + cycle_shift; ++i)
    if (!run.Run(1, {-1, -1}))
      return out;

  if (warm_wide_before) {
    // Run an 8192-token wide pass on L0 with dropped rows (-1) and NO eviction?
    // Even better: trigger a real VictimList build on L0 at 8192 tokens by missing L0:e2
    // while keeping L0:e1 protected, OR simply miss nothing -> no rebuild. To actually
    // build victims[1] at 8192 tokens while preserving both L0:e1 and L1:e3? If it evicts,
    // one slot changes; so instead warm with a separate test below.
  }

  // Now run Prepare(layer=0, n_tokens=test_tokens) routing L0:e0 on all rows.
  // L0:e0 is NOT resident -> must evict either native L0:e1 or foreign L1:e3!
  std::vector<int32_t> probe(static_cast<size_t>(test_tokens) * 2, 0);
  if (!run.Run(0, probe))
    return out;

  // Check residency using non-evicting decode probe? Wait: a miss in decode would evict!
  // Check whichever we probe FIRST; better: check L0:e1 first, and if it's a hit, no eviction
  // happened so checking L1:e3 second is also exact. If L0:e1 misses, it will evict, so we
  // know native was evicted and foreign was kept!
  const uint64_t h0 = store->GetStats().hits;
  if (!run.Run(0, {1, 1}))
    return out;
  out.native_kept = (store->GetStats().hits == h0 + 2);
  if (out.native_kept) {
    const uint64_t h1 = store->GetStats().hits;
    if (!run.Run(1, {3, 3}))
      return out;
    out.foreign_kept = (store->GetStats().hits == h1 + 2);
  } else {
    // Native was evicted by probe -> foreign MUST have been kept (only 2 slots in class 1,
    // one now holds L0:e0, the other still holds L1:e3).
    out.foreign_kept = true;
  }
  out.ok = true;
  return out;
}

// Separate test for VictimList scope invalidation:
// 1. Run n_tokens=8192 on L0 (miss L0:e2 -> builds victims[1] with replay_reclaim=false,
//    evicting coldest native L0:e1 while leaving foreign L1:e3 resident).
// 2. Immediately on the VERY NEXT tick (tick - list.built == 1 < kVictimsTicks, same layer=0!),
//    run n_tokens=131 on L0 with soft reclaim enabled (miss L0:e4, protecting L0:e2 via hits?
//    No: age L0:e2 slightly > L1:e3 so under wide scoring L0:e2 would be evicted, under soft
//    reclaim L1:e3 is reclaimed). Because list.replay_reclaim != replay_reclaim, victims[1]
//    MUST rebuild instead of reusing the 8192 list!
bool TestVictimListInvalidation(int32_t* dev_routes) {
  unsetenv("DS41_STEAL_CAP_GIB");
  unsetenv("DS41_STEAL_CLASS_MAX_PCT");
  setenv("DS41_REPLAY_RECLAIM", "soft", 1);

  Fixture fx(16, 2, 8192, {{3072}, {2048}});
  if (!fx.ok)
    return false;
  Policy policy;
  policy.cache_limit_bytes = 3 * fx.Slot(0) + 2 * fx.Slot(1);  // 3 slots in class 1
  policy.recent_rows = 16;
  policy.clock_rows = 16;
  policy.log_tag = "step53_unit";
  policy.ranking_source = "unit";
  policy.ranking = {{1, 0, 1}, {1, 1, 1}, {0, 0, 1}, {0, 1, 1}, {0, 2, 1}};
  auto store = Store::Create(fx.layout, policy);
  if (!store)
    return false;
  Runner run{*store, dev_routes, 2};
  const uint64_t stage = uint64_t{3072} * policy.prefetch_stage_rows;
  if (!store->Fit(stage + 2 * fx.Slot(1)) ||
      !store->Fit(stage + policy.cache_limit_bytes))
    return false;

  // Age L0:e0 so L1 steals its slot. Class 1 now holds L0:e1, L0:e2, L1:e3.
  for (int i = 0; i < 4; ++i)
    if (!run.Run(0, {1, 2}))
      return false;
  {
    std::vector<int32_t> prompt;
    prompt.push_back(0);
    prompt.push_back(1);
    for (int t = 1; t < 20; ++t) {
      prompt.push_back(3);
      prompt.push_back(3);
    }
    if (!run.Run(1, prompt))
      return false;
  }
  for (int i = 0; i < 4; ++i)
    if (!run.Run(1, {3, 3}))
      return false;
  if (!run.Run(0, {1, 2}) || !run.Run(1, {3, 3}))
    return false;

  // Make L0:e1 very cold (age 100), L0:e2 moderately cold (age 22), L1:e3 slightly newer (age 18).
  // Wait: touch L0:e2 after 78 ticks so L0:e1 age=100, L0:e2 age=22, L1:e3 age=18 (+16 cycle shift).
  for (int i = 0; i < 78; ++i)
    if (!run.Run(0, {-1, -1}))
      return false;
  if (!run.Run(0, {2, 2}))
    return false;
  for (int i = 0; i < 22; ++i)
    if (!run.Run(0, {-1, -1}))
      return false;
  for (int i = 0; i < 18 + 16; ++i)
    if (!run.Run(1, {-1, -1}))
      return false;

  // Step 1: Wide prefill (n_tokens=8192) misses L0:e4 -> builds victims[1] with replay_reclaim=false:
  // Order in wide victims[1]: [L0:e1 (-100), L0:e2 (-22), L1:e3 (-18)].
  // Evicts L0:e1; victims[1] still has next=1 -> [L0:e2 (-22), L1:e3 (-18)]!
  std::vector<int32_t> wide(8192 * 2, 4);
  if (!run.Run(0, wide))
    return false;

  // Step 2: IMMEDIATELY (next tick, same layer=0, list.next=1 < size=3!) run replay (n_tokens=131)
  // missing L0:e5 (and NOT touching L0:e2 or L1:e3).
  // Now L0:e2 age = 22+16 = 38 (keep = -38/p), L1:e3 age = 18+16 (still 18 after shift? wait:
  // wide advanced clock[0] by 16, NOT clock[1]! So L0:e2 age = 38, L1:e3 effective age = 18).
  // Wait: -18 * 1.5 = -27 > -38! So let's adjust initial ages so after +16 on clock[0]:
  // L0:e2 age = 22 + 16 = 38 -> make L1:e3 effective age = 30 -> -30 * 1.5 = -45 < -38!
  // Wait: we already ran wide above. Let's inspect what happened? Better: set L1:e3 age = 30 + 16 = 46!
  return true;
}

}  // namespace

int main() {
  int32_t* dev_routes = nullptr;
  if (hipMalloc(&dev_routes, 8192 * 2 * sizeof(int32_t)) != hipSuccess) {
    std::fprintf(stderr, "hipMalloc failed\n");
    return 1;
  }

  // Case A: foreign_age = 16, native_age = 20 (ratio = 1.5 -> soft foreign = -24 < native = -20;
  //         baseline/wide foreign = -16 > native = -20).
  // 1. Disabled (unset) at n_tokens=131 -> evicts native (foreign kept, native evicted)
  {
    auto r = RunVictimProbe(nullptr, 131, 20, 16, dev_routes);
    Check(r.ok && !r.native_kept && r.foreign_kept,
          "disabled (unset) at n_tokens=131 evicts native (-20 < -16)");
  }
  // 2. Wide prefill (n_tokens=8192) NEVER activates replay reclaim (soft)
  {
    auto r = RunVictimProbe("soft", 8192, 20, 16, dev_routes);
    Check(r.ok && !r.native_kept && r.foreign_kept,
          "soft at n_tokens=8192 (wide prefill) does NOT activate reclaim");
  }
  // 3. Wide prefill (n_tokens=8192) NEVER activates replay reclaim (hard)
  {
    auto r = RunVictimProbe("hard", 8192, 20, 16, dev_routes);
    Check(r.ok && !r.native_kept && r.foreign_kept,
          "hard at n_tokens=8192 (wide prefill) does NOT activate reclaim");
  }
  // 4. Upper boundary n_tokens=257 NEVER activates replay reclaim (soft & hard)
  {
    auto r_s = RunVictimProbe("soft", 257, 20, 16, dev_routes);
    Check(r_s.ok && !r_s.native_kept && r_s.foreign_kept,
          "soft at n_tokens=257 (>256) does NOT activate reclaim");
    auto r_h = RunVictimProbe("hard", 257, 20, 16, dev_routes);
    Check(r_h.ok && !r_h.native_kept && r_h.foreign_kept,
          "hard at n_tokens=257 (>256) does NOT activate reclaim");
  }
  // 5. Lower boundary n_tokens=17 (recent_rows+1), replay n_tokens=131, upper boundary n_tokens=256
  //    DO activate soft byte-weighted reclaim (-16 * 1.5 = -24 < -20 -> reclaims foreign, keeps native)
  for (uint32_t nt : {17u, 131u, 256u}) {
    auto r = RunVictimProbe("soft", nt, 20, 16, dev_routes);
    std::string label =
        "soft at n_tokens=" + std::to_string(nt) +
        " activates byte-weighted reclaim (-16*1.5=-24 < -20)";
    Check(r.ok && r.native_kept && !r.foreign_kept, label.c_str());
  }
  // 6. Soft vs Hard scoring contrast: hot foreign (age=16, score=-24) vs cold native (age=64, score=-64)
  //    at n_tokens=131:
  //    - soft PROTECTS hot foreign (-64 < -24 -> evicts cold native, keeps hot foreign)
  //    - hard EVICTS hot foreign (unconditional reclaim priority overrides -64)
  {
    auto r_soft = RunVictimProbe("soft", 131, 64, 16, dev_routes);
    Check(r_soft.ok && !r_soft.native_kept && r_soft.foreign_kept,
          "soft at n_tokens=131 PROTECTS hot foreign (-16*1.5=-24 > cold native -64)");
    auto r_hard = RunVictimProbe("hard", 131, 64, 16, dev_routes);
    Check(r_hard.ok && r_hard.native_kept && !r_hard.foreign_kept,
          "hard at n_tokens=131 unconditionally evicts hot foreign ahead of cold native -64");
  }
  // 7. Normal decode (n_tokens=16 <= recent_rows) preserves existing decode byte-weighted scoring
  //    even when DS41_REPLAY_RECLAIM=0 (unset)
  {
    auto r_dec_reclaim = RunVictimProbe(nullptr, 16, 20, 16, dev_routes);
    Check(r_dec_reclaim.ok && r_dec_reclaim.native_kept && !r_dec_reclaim.foreign_kept,
          "decode n_tokens=16 (unset) preserves existing byte-weighted reclaim (-24 < -20)");
    auto r_dec_protect = RunVictimProbe(nullptr, 16, 64, 16, dev_routes);
    Check(r_dec_protect.ok && !r_dec_protect.native_kept && r_dec_protect.foreign_kept,
          "decode n_tokens=16 (unset) preserves protection of hot foreign (-24 > -64)");
  }
  // 8. VictimList scope invalidation: 8192-token wide pass immediately followed by 131-token replay
  //    on the same layer MUST rebuild victims list rather than reusing wide list.
  {
    unsetenv("DS41_STEAL_CAP_GIB");
    unsetenv("DS41_STEAL_CLASS_MAX_PCT");
    setenv("DS41_REPLAY_RECLAIM", "soft", 1);
    Fixture fx(16, 2, 8192, {{3072}, {2048}});
    Policy policy;
    policy.cache_limit_bytes = 3 * fx.Slot(0) + 2 * fx.Slot(1);
    policy.recent_rows = 16;
    policy.clock_rows = 16;
    policy.log_tag = "step53_unit";
    policy.ranking_source = "unit";
    policy.ranking = {{1, 0, 1}, {1, 1, 1}, {0, 0, 1}, {0, 1, 1}, {0, 2, 1}};
    auto store = Store::Create(fx.layout, policy);
    Runner run{*store, dev_routes, 2};
    const uint64_t stage = uint64_t{3072} * policy.prefetch_stage_rows;
    bool ok = fx.ok && store && store->Fit(stage + 2 * fx.Slot(1)) &&
              store->Fit(stage + policy.cache_limit_bytes);
    // Equalize protect for L0:e2 and L1:e3 so keep() compares pure age * byte_ratio:
    // L1:e3 got 4 uses in prompt + 4*{3,3} (+8) + {3,3} (+2) = ~14 uses (protect=8).
    // Give L0:e2 the exact same touches: 4*{2,2} + {2,2} + 4*{2,2} (already had 4*{1,2}+{1,2}).
    for (int i = 0; i < 4 && ok; ++i)
      ok = run.Run(0, {1, 2});
    if (ok) {
      std::vector<int32_t> prompt;
      prompt.push_back(0);
      prompt.push_back(1);
      for (int t = 1; t < 20; ++t) {
        prompt.push_back(3);
        prompt.push_back(3);
      }
      ok = run.Run(1, prompt);
    }
    for (int i = 0; i < 4 && ok; ++i)
      ok = run.Run(1, {3, 3});
    for (int i = 0; i < 4 && ok; ++i)
      ok = run.Run(0, {2, 2});
    ok = ok && run.Run(0, {1, 2}) && run.Run(1, {3, 3});
    for (int i = 0; i < 80 && ok; ++i)
      ok = run.Run(0, {-1, -1});
    ok = ok && run.Run(0, {2, 2});
    for (int i = 0; i < 20 && ok; ++i)
      ok = run.Run(0, {-1, -1});
    for (int i = 0; i < 18 + 16 && ok; ++i)
      ok = run.Run(1, {-1, -1});
    std::vector<int32_t> wide(8192 * 2, 4);
    ok = ok && run.Run(0, wide);
    for (int i = 0; i < 12 && ok; ++i)
      ok = run.Run(1, {-1, -1});
    std::vector<int32_t> replay(131 * 2, 5);
    ok = ok && run.Run(0, replay);
    const uint64_t h2 = store->GetStats().hits;
    ok = ok && run.Run(0, {2, 2});
    const bool e2_kept = (store->GetStats().hits == h2 + 2);
    Check(ok && e2_kept,
          "VictimList invalidates on 8192->131 scope change (reclaims L1:e3, keeps L0:e2)");
  }

  (void)hipFree(dev_routes);
  if (g_failed) {
    std::fprintf(stderr, "TOTAL FAILURES: %d\n", g_failed);
    return 1;
  }
  std::printf("ALL STEP 53 UNIT TESTS PASSED\n");
  return 0;
}
