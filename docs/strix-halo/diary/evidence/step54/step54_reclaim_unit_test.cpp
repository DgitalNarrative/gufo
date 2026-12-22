// Step 54 unit tests for scoped replay reclaim (recent_rows < n_tokens <= 256)
// and soft vs soft_own (!larger) vs hard vs disabled victim scoring.
#include <hip/hip_runtime_api.h>

#include <algorithm>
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
    const std::string stem = "gufo-step54-unit-" +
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
};

struct ProbeResult {
  bool ok = false;
  bool native_kept = false;
  bool foreign_kept = false;
};

// 2-class own-slot reclaim probe (larger == false):
//   L0 -> class 1 (3072 B), 2 slots; L1 -> class 0 (2048 B), 2 slots (ratio = 1.5x).
ProbeResult RunOwnReclaimProbe(const char* mode_env, uint32_t test_tokens,
                               int native_age_steps, int foreign_age_steps,
                               int32_t* dev_routes) {
  ProbeResult out;
  unsetenv("DS41_STEAL_CAP_GIB");
  unsetenv("DS41_STEAL_CLASS_MAX_PCT");
  if (mode_env && mode_env[0])
    setenv("DS41_REPLAY_RECLAIM", mode_env, 1);
  else
    unsetenv("DS41_REPLAY_RECLAIM");

  Fixture fx(16, 2, 8192, {{3072}, {2048}});
  if (!fx.ok)
    return out;
  Policy policy;
  policy.cache_limit_bytes = 2 * fx.Slot(0) + 2 * fx.Slot(1);
  policy.recent_rows = 16;
  policy.clock_rows = 16;
  policy.log_tag = "step54_unit";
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

  for (int i = 0; i < 4; ++i)
    if (!run.Run(0, {1, 1}))
      return out;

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

  for (int i = 0; i < 4; ++i)
    if (!run.Run(1, {3, 3}))
      return out;
  if (!run.Run(0, {1, 1}) || !run.Run(1, {3, 3}))
    return out;

  for (int i = 0; i < native_age_steps; ++i)
    if (!run.Run(0, {-1, -1}))
      return out;
  const int cycle_shift = static_cast<int>(std::min<uint32_t>(test_tokens, 16));
  for (int i = 0; i < foreign_age_steps + cycle_shift; ++i)
    if (!run.Run(1, {-1, -1}))
      return out;

  std::vector<int32_t> probe(static_cast<size_t>(test_tokens) * 2, 0);
  if (!run.Run(0, probe))
    return out;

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
    out.foreign_kept = true;
  }
  out.ok = true;
  return out;
}

// 3-class cross-class (larger == true) foreign-slot recycling probe:
//   L0 -> class 2 (4096 B), 2 slots
//   L1 -> class 1 (3072 B), 2 slots
//   L2 -> class 0 (2048 B), 2 slots
// Setup:
//   class 2 holds native L0:e1 (fresh, age ~0) + stolen foreign L2:e3 (held=0 in size_class=2, ratio 4096/2048 = 2.0x)
//   class 1 holds native L1:e0 (fresh, age ~0) + native L1:e1 (age = 24)
//   class 0 holds native L2:e0, L2:e1 (fresh)
//   L2:e3 is aged to effective age = 16 at Prepare(L1, test_tokens=131).
//   Now L1 runs Prepare(layer=1, n_tokens=131) missing L1:e5 (hitting L1:e0 so L1:e0 is protected):
//     Eligible victims for L1 (own=1):
//       - native L1:e1 (s.size_class=1 == own, larger=false): score = -24 / p
//       - foreign L2:e3 in class 2 (s.size_class=2 > own, larger=true, held=0 < 2):
//           * soft     : byte_weight = true  -> score = -16 * 2.0 / p = -32 / p  (< -24 -> RECYCLES L2:e3, KEEPS L1:e1!)
//           * soft_own : byte_weight = false -> score = -16 * 1.0 / p = -16 / p  (> -24 -> EVICTS L1:e1, KEEPS L2:e3!)
//           * unset    : byte_weight = false -> score = -16 * 1.0 / p = -16 / p  (> -24 -> EVICTS L1:e1, KEEPS L2:e3!)
ProbeResult RunCrossClassRecycleProbe(const char* mode_env, uint32_t test_tokens,
                                      int32_t* dev_routes) {
  ProbeResult out;
  unsetenv("DS41_STEAL_CAP_GIB");
  unsetenv("DS41_STEAL_CLASS_MAX_PCT");
  if (mode_env && mode_env[0])
    setenv("DS41_REPLAY_RECLAIM", mode_env, 1);
  else
    unsetenv("DS41_REPLAY_RECLAIM");

  Fixture fx(16, 2, 8192, {{4096}, {3072}, {2048}});
  if (!fx.ok)
    return out;
  Policy policy;
  policy.cache_limit_bytes = 2 * fx.Slot(2) + 2 * fx.Slot(1) + 2 * fx.Slot(0);
  policy.recent_rows = 16;
  policy.clock_rows = 16;
  policy.log_tag = "step54_unit_cross";
  policy.ranking_source = "unit";
  policy.ranking = {{2, 0, 1}, {2, 1, 1}, {1, 0, 1}, {1, 1, 1}, {0, 0, 1}, {0, 1, 1}};
  auto store = Store::Create(fx.layout, policy);
  if (!store)
    return out;
  Runner run{*store, dev_routes, 2};
  const uint64_t stage = uint64_t{4096} * policy.prefetch_stage_rows;
  if (!store->Fit(stage + 2 * fx.Slot(2)) ||
      !store->Fit(stage + 2 * fx.Slot(2) + 2 * fx.Slot(1)) ||
      !store->Fit(stage + policy.cache_limit_bytes))
    return out;

  // Age L0:e0 heavily so L2's prompt steals L0:e0's class-2 (4096B) slot (not class-1!).
  // Only touch L0:e1 and L1:e0 (NOT L1:e1) so L1:e1 and L2:e3 start with equal protect.
  for (int i = 0; i < 6; ++i) {
    if (!run.Run(0, {1, 1}))
      return out;
  }
  {
    std::vector<int32_t> prompt;
    prompt.reserve(20 * 2);
    prompt.push_back(0);
    prompt.push_back(1);
    for (int t = 1; t < 20; ++t) {
      prompt.push_back(3);
      prompt.push_back(3);
    }
    if (!run.Run(2, prompt))
      return out;
  }
  // Equalize protect between L1:e1 and L2:e3 (both touched 4 times + 1 refresh).
  for (int i = 0; i < 4; ++i) {
    if (!run.Run(1, {1, 1}) || !run.Run(2, {3, 3}))
      return out;
  }
  if (!run.Run(1, {1, 1}) || !run.Run(2, {3, 3}))
    return out;

  // Age L1:e1 by 24 ticks (matching RunOwnReclaimProbe convention).
  for (int i = 0; i < 24; ++i)
    if (!run.Run(1, {-1, -1}))
      return out;
  // Keep L0:e1 super fresh (age 0) so class-2 native L0:e1 never wins over L1:e1 or L2:e3.
  if (!run.Run(0, {1, 1}))
    return out;
  // Age L2:e3 by 16 + cycle_shift ticks (L2 > prepare_layer(1) -> effective age = 16).
  const int cycle_shift = static_cast<int>(std::min<uint32_t>(test_tokens, 16));
  for (int i = 0; i < 16 + cycle_shift; ++i)
    if (!run.Run(2, {-1, -1}))
      return out;

  // Probe Prepare(layer=1, n_tokens=test_tokens): row 0 hits L1:e0 (protected),
  // remaining rows route L1:e5 (missing -> admitted, must evict either L1:e1 or L2:e3).
  std::vector<int32_t> probe;
  probe.reserve(static_cast<size_t>(test_tokens) * 2);
  probe.push_back(0);
  probe.push_back(0);
  for (uint32_t t = 1; t < test_tokens; ++t) {
    probe.push_back(5);
    probe.push_back(5);
  }
  if (!run.Run(1, probe))
    return out;
  store->Log();

  // Check L1:e1 first; if resident, no eviction occurs and we can also check L2:e3 cleanly.
  const uint64_t h1 = store->GetStats().hits;
  if (!run.Run(1, {1, 1}))
    return out;
  out.native_kept = (store->GetStats().hits == h1 + 2);
  if (out.native_kept) {
    const uint64_t h2 = store->GetStats().hits;
    if (!run.Run(2, {3, 3}))
      return out;
    out.foreign_kept = (store->GetStats().hits == h2 + 2);
  } else {
    out.foreign_kept = true;
  }
  std::printf("  [cross mode=%s] native_kept=%d foreign_kept=%d\n", mode_env ? mode_env : "unset", out.native_kept, out.foreign_kept);
  out.ok = true;
  return out;
}

}  // namespace

int main() {
  int32_t* dev_routes = nullptr;
  if (hipMalloc(&dev_routes, 8192 * 2 * sizeof(int32_t)) != hipSuccess) {
    std::fprintf(stderr, "hipMalloc failed\n");
    return 1;
  }

  // 1. Disabled (unset) at n_tokens=131 -> evicts native
  {
    auto r = RunOwnReclaimProbe(nullptr, 131, 20, 16, dev_routes);
    Check(r.ok && !r.native_kept && r.foreign_kept,
          "disabled (unset) at n_tokens=131 evicts native (-20 < -16)");
  }
  // 2. Wide prefill (n_tokens=8192) NEVER activates replay reclaim (soft, soft_own, hard)
  for (const char* m : {"soft", "soft_own", "hard"}) {
    auto r = RunOwnReclaimProbe(m, 8192, 20, 16, dev_routes);
    std::string lbl = std::string(m) + " at n_tokens=8192 (wide) does NOT activate reclaim";
    Check(r.ok && !r.native_kept && r.foreign_kept, lbl.c_str());
  }
  // 3. Upper boundary n_tokens=257 NEVER activates replay reclaim (soft, soft_own, hard)
  for (const char* m : {"soft", "soft_own", "hard"}) {
    auto r = RunOwnReclaimProbe(m, 257, 20, 16, dev_routes);
    std::string lbl = std::string(m) + " at n_tokens=257 (>256) does NOT activate reclaim";
    Check(r.ok && !r.native_kept && r.foreign_kept, lbl.c_str());
  }
  // 4. Replay range (17, 131, 256) DOES activate own-slot byte-weighted reclaim for BOTH soft and soft_own
  for (const char* m : {"soft", "soft_own"}) {
    for (uint32_t nt : {17u, 131u, 256u}) {
      auto r = RunOwnReclaimProbe(m, nt, 20, 16, dev_routes);
      std::string lbl = std::string(m) + " at n_tokens=" + std::to_string(nt) +
                        " activates own-slot byte-weighted reclaim (-24 < -20)";
      Check(r.ok && r.native_kept && !r.foreign_kept, lbl.c_str());
    }
  }
  // 5. Hot foreign protection: soft and soft_own PROTECT hot foreign (-24 > -64); hard EVICTS it
  for (const char* m : {"soft", "soft_own"}) {
    auto r = RunOwnReclaimProbe(m, 131, 64, 16, dev_routes);
    std::string lbl = std::string(m) + " at n_tokens=131 PROTECTS hot foreign (-24 > -64)";
    Check(r.ok && !r.native_kept && r.foreign_kept, lbl.c_str());
  }
  {
    auto r = RunOwnReclaimProbe("hard", 131, 64, 16, dev_routes);
    Check(r.ok && r.native_kept && !r.foreign_kept,
          "hard at n_tokens=131 unconditionally evicts hot foreign ahead of cold native -64");
  }
  // 6. Decode (n_tokens=16 <= recent_rows) preserves existing decode byte-weighted scoring
  {
    auto r1 = RunOwnReclaimProbe(nullptr, 16, 20, 16, dev_routes);
    Check(r1.ok && r1.native_kept && !r1.foreign_kept,
          "decode n_tokens=16 (unset) preserves existing byte-weighted reclaim (-24 < -20)");
    auto r2 = RunOwnReclaimProbe(nullptr, 16, 64, 16, dev_routes);
    Check(r2.ok && !r2.native_kept && r2.foreign_kept,
          "decode n_tokens=16 (unset) preserves hot foreign protection (-24 > -64)");
  }
  // 7. KEY STEP 54 ABLATION TEST (larger == true):
  //    - soft     recycles foreign L2:e3 in class 2 (-16*2.0=-32 < -24) and KEEPS native L1:e1
  //    - soft_own leaves larger==true unweighted (-16 > -24), so EVICTS native L1:e1 and KEEPS L2:e3
  //    - unset    leaves larger==true unweighted (-16 > -24), so EVICTS native L1:e1 and KEEPS L2:e3
  {
    auto rs = RunCrossClassRecycleProbe("soft", 131, dev_routes);
    Check(rs.ok && rs.native_kept && !rs.foreign_kept,
          "cross-class (larger=true) at n_tokens=131: soft RECYCLES foreign in larger class (-32 < -24)");
    auto ro = RunCrossClassRecycleProbe("soft_own", 131, dev_routes);
    Check(ro.ok && !ro.native_kept && ro.foreign_kept,
          "cross-class (larger=true) at n_tokens=131: soft_own DOES NOT weight larger class (-16 > -24)");
    auto ru = RunCrossClassRecycleProbe(nullptr, 131, dev_routes);
    Check(ru.ok && !ru.native_kept && ru.foreign_kept,
          "cross-class (larger=true) at n_tokens=131: unset DOES NOT weight larger class (-16 > -24)");
  }
  // 8. VictimList scope invalidation on 8192 -> 131 under soft_own
  {
    unsetenv("DS41_STEAL_CAP_GIB");
    unsetenv("DS41_STEAL_CLASS_MAX_PCT");
    setenv("DS41_REPLAY_RECLAIM", "soft_own", 1);
    Fixture fx(16, 2, 8192, {{3072}, {2048}});
    Policy policy;
    policy.cache_limit_bytes = 3 * fx.Slot(0) + 2 * fx.Slot(1);
    policy.recent_rows = 16;
    policy.clock_rows = 16;
    policy.log_tag = "step54_unit";
    policy.ranking_source = "unit";
    policy.ranking = {{1, 0, 1}, {1, 1, 1}, {0, 0, 1}, {0, 1, 1}, {0, 2, 1}};
    auto store = Store::Create(fx.layout, policy);
    Runner run{*store, dev_routes, 2};
    const uint64_t stage = uint64_t{3072} * policy.prefetch_stage_rows;
    bool ok = fx.ok && store && store->Fit(stage + 2 * fx.Slot(1)) &&
              store->Fit(stage + policy.cache_limit_bytes);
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
    Check(ok && (store->GetStats().hits == h2 + 2),
          "VictimList invalidates on 8192->131 under soft_own (reclaims L1:e3, keeps L0:e2)");
  }

  (void)hipFree(dev_routes);
  if (g_failed) {
    std::fprintf(stderr, "TOTAL FAILURES: %d\n", g_failed);
    return 1;
  }
  std::printf("ALL STEP 54 UNIT TESTS PASSED\n");
  return 0;
}
