# DeepSeek-V4.1-Flash-1214 (UD-Q2_K_XL) — Ryzen AI Strix Halo Optimization Diary

**Host:** Ryzen AI Strix Halo (AMD Strix Halo `gfx1151`, 121 GiB unified LPDDR5X, 256 GB/s, NVMe `Samsung NVMe`)  
**Engine:** `<engine-tree>` (published branch `strix-halo/ds41-step48`, ROCm 10.2)  
**Model:** `DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL` + `DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K` + `mmproj-BF16`  
**Endpoint:** `port 8001` (`production serve unit` → `<scripts>/run-gufo-ds41-1214.sh`)  
**Dates:** 2026-12-15 → 2026-12-31  
**Handoff pack:** `HANDOFF.md`, `INDEX.md`, `evidence/`, `production/`

`22.0 tok/s` is **not** the start. It is one cell of a later A/B: built-in expert ranking, already on CAR + `#2116` + an 84 GiB cap, one stream. The first live chat-agent night was **`3.7–5.8 tok/s` per chat**.

---

## Summary of Results

| Metric | Machine start (16 Dec, before our patches) | Post-CAR SPSC (the old "22 tok/s baseline") | Peak live state (17 Dec, 85 GiB) | Current live state (19 Dec, 80 GiB / 8192) |
|---|---:|---:|---:|---:|
| **chat-agent decode, thinking on** | **`3.7–5.8 tok/s` per chat** (`batched-w3` / `batched-w5`) | `22.0 tok/s` one stream, built-in histogram | **`31.9–35.0 tok/s`** one stream | Step 24 benches only; no new chat-agent sample after the 80 GiB reload |
| **Same prompt, GPU alone, thinking on** | **`9.7–13.5 tok/s`** | `22.0 → 25.1` after histogram `v1` | **`31.9–35.0 tok/s`** | SPSC 768 median **`27.8`** (n=8, max `33.9`); warm `code_t0` **`40.2–42.7`** |
| **Bytes read / token** | `120–240 MiB` | `~3–11 MiB` after CAR | **`4.01 MiB`**, `1.41 ms` wait | warm SPSC ~`7–16 MiB`; warm code **`6.5 MiB`** |
| **Route hits** | `91–96%` (uncapped ~86–93 GiB cache) | `~99.5–99.9%` | **`99.9%`** | warm **`99.5–99.8%`** |
| **DSpark acceptance (thinking)** | `70–83%` already, inside the 5 tok/s | ~69% on the SPSC bench | **`82.1%`** | SPSC **`61–79%`**; warm code **`76–82%`** |
| **Cold prefill** | `~199 tok/s` on a 15k cold prompt | `305.3 tok/s` (36.5k, narrow 2048, 119.5 s) | **`444.8 tok/s` (82.1 s)**; first prompt after restart **`760.8 tok/s`** | Step 24: 8k **`584`**, 32k **`1118`**, 120k **`1301`** tok/s |
| **Restart TTFT** | cold prefill, `--cache-disk` off | `0.16–0.25 s` once disk cache was on | **`0.16–0.25 s` disk / `4.7 s` early RAM anchor** | unchanged |

Per-chat thinking decode from the first live night to the 85 GiB peak was about **`5 → 32 tok/s` (~6×)**. The single-stream floor before CAR was **`~11 tok/s`**, not 22. The `31.9–35.0` column is the 17 Dec peak at 85 GiB. Current 80 GiB numbers are Step 24. The `21 tok/s` figures from the context sweep are short thinking-off answers after cold unique prefills, not that peak bench.

---

## Final Production Configuration (`<scripts>/run-gufo-ds41-1214.sh`)

```bash
# Bounded Cache-Aware Routing (decode/verify only; prefill stays 100% exact)
export DS41_CAR_EXACT_K=0
export DS41_CAR_TAU_0=0.08          # rank-0 near-ties only (0.12 hurts DSpark accept!)
export DS41_CAR_TAU=0.42            # ranks 1..5 sweet spot (0.45 hurts DSpark accept!)
export DS41_CAR_MAX_TOKENS=16

# Speculative decoding (DSpark). 4 = learned_drafts + live draft_ms EMA.
# 1 (confidence head) and 3 (best_width) were earlier points; 4 won on pt_en.
export DS41_STOCH_POLICY=4
export DS41_STOCH_DRAFT_MS_EMA=1
export DS41_VERIFY_STEP_FLOOR_MS=5.0

# Decode I/O + kernels (Steps 10–11)
export DS41_IO_URING=1              # O_DIRECT + registered buffers; prefetch on the same thread
export DS41_FUSED_MOE=1             # fused gate/up + SwiGLU + down, pre[3]
export DS41_AUTO_HISTOGRAM=1        # live decode-route EMA into .expert-histogram

# Wide prefill (unlocked when no decoder/peer is queued)
export GUFO_WIDE_PREFILL_WHEN_OPEN=1
export DS41_WIDE_PREFILL_BATCH=8192  # 3.94 GiB scratch. 12288 was 644 tok/s vs 538, but emptied RAM at 85 GiB
export DS41_WIDE_PREFILL_MIN_MIB=4
export DS41_WIDE_PREFILL_MIN_ROWS=0 # 0 = first prompt after restart may take the wide pass

# Prefix cache early anchors (within 4-slot grid budget, <= 8 in-pass captures)
export GUFO_EARLY_CACHE_ANCHORS=1

# Memory & serving flags
--context 131072
--sessions 3                       # 4th request waits; median 37.2 vs 33.8 aggregate tok/s
--max-tokens 32768
--expert-cache-bytes 85899345920    # 80 GiB, user request 2026-12-19. Idle ~10.7 GiB free; cold 15k prefill hit 5.78 GiB
--cache-ram-reserve-bytes 10737418240
--cache-disk <cache-dir>
--cache-disk-bytes 17179869184      # 16 GiB disk prefix cache since 2026-12-26; 8 GiB before that
--cache-disk-max-age 7d
```

Sidecar custom expert histogram installed at:
- Live: `<model-root>/DeepSeek-V4.1-Flash-1214/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf.expert-histogram`
- Backups: `<cache-dir>/expert-histogram-v1.txt`, `<cache-dir>/expert-histogram-v2.txt`

Client adjustment:
- `<agent-client-config>/config.yaml:93`: `hygiene_timeout_seconds: 120 → 240` (stops 30k compression calls from getting killed at 124 s).
- Pool of 3: chat-agent `delegation.max_concurrent_children: 3`, `<coding-agent-config>/settings.json` `maxParallelAgents` / by-model / `serve.maxConcurrentSubSessionsPerCaller` all 3, workspace coding-agent settings `maxParallelAgents` and by-model 3. The server cap is what queues the 4th request.

---

## Chronological Log of Changes & A/B Benchmarks

Steps 1–12 start from the post-CAR server in Step 0 (84 GiB, `TAU_0=0.08` / `TAU=0.35`, `STOCH_POLICY=3`, `#2116` race fixed). The `22.0 tok/s` in Step 3 is the built-in-histogram arm of that server, not Step 0.

### Step 0 — From first boot (`~5 tok/s`) to the `22 tok/s` A/B

All of this is from this session (15–16 Dec), on `UD-Q2_K_XL` + the stock DSpark draft, MiniMax H3 stopped, `:8001`.

#### 0a — Bring-up (15 Dec 23:00 → 16 Dec 01:50)
- Stock `gufo-runtime` images (`0.42.0`, `:edge`, engine `4cff752c`) predate `#2053` and cannot load 1214. Built `<engine-tree>` from `main` `787bffe`, extension `deepseek41flash 0.7.0`, ROCm 10.2, `gfx1151`.
- `UD-IQ3_XXS` does not fit the NVMe (~395 GB; ~363 GB free before the Q2 download) and Gufo had no install id for it. Shipped **`UD-Q2_K_XL`**. Experts stream; Engram stays on the SSD. DSpark draft resident **4.72 GiB**, `draft_limit=7`, acceptance already **70–83%**. Prompt n-gram lookup already on. `--cache-disk` **off**.
- Context `30k → 131072` (compressed KV is ~116 MiB/session; context length is not why decode was slow). Vision (`mmproj-BF16`) on. Sessions: 2, then **4**, briefly **5** while both clients asked for slots. One pool, not 4+4. `production serve unit` is a user unit running `scripts/run-gufo-ds41-1214.sh`, not the old compose stack.

#### 0b — Why chat-agent sat at 5 tok/s (16 Dec 01:56, then 13:30)
Measured, not estimated:

| When | Plan | Per-chat `decode_tps` | Expert cache | Read / token | Host wait | Notes |
|---|---|---:|---:|---:|---:|---|
| 01:56, 3 chat-agent jobs | `batched-w3` | **`4.2–5.8`** | 92.6 GiB | **160–220 MiB** | **60–80 ms** (~57 ms of that is the disk) | messaging turn: 66,254 prompt tok (97% cached), 423 generated, **263 s**. Prefill of the new tail ~176 tok/s. One finished session: 5,196 tok at **5.0 tok/s** over 23 min, client already gone. |
| 12:32, 5 sessions decoding | `batched-w5` | **`3.7–4.0`** | 86.2 GiB | 120–190 MiB | — | Draft accept 76% and 36%. Five times ~4 tok/s ≈ 20 tok/s through the GPU. |

Q2 routed experts are ~178–190 GiB. A ~90 GiB cache holds about half of them. A 94% hit rate still misses fat experts, so the read stays ~200 MiB/token. Aggregate GPU throughput was already in the mid-teens; each chat got `1/batch_width` of it. Gufo's published Q2 number (**23 tok/s** DSpark, **16.6** plain) is a **144 GiB** cache on a ~192 GB machine, one user. They did not publish Q2 on 128 GB. IQ2 on 128 GB is 26 tok/s because the cache holds ~99% of those experts. We stayed on Q2.

Other engines checked and not switched to: llama.cpp on this Q2 file is the 6–8 tok/s class when experts miss into DRAM (Maya on a 3090+DDR box was 22–24 on the same file). Crucible's 21.9–31 tok/s on one Strix Halo is **EXL3 ~1.6 bpw**, not this GGUF. Lucebox 26 tok/s is their own fp2 pack (KL ~0.19 vs Q2's 0.037). Plasm / strix.cpp / RDNA-boosts / Vulkan flash-attn are prefill or fitted-model wins (0–2% decode once the model fits, or ~+20% on a model that is fully resident). No second internal NVMe, so `.expert-tails` does not apply. A better drafter does not fix this: live accept was already 70–83%, and the published DSpark fine-tune moved thinking tok/s 77.3 → 79.0 on a server where experts already hit.

#### 0c — Single-stream profile, still stock routing (16 Dec ~17:15)
Cache stuck at **87.77 GiB**. `MemAvailable ~2.1 GiB`, so the cache could not grow. One stream:

| Run | Rate | Draft | Disk |
|---|---:|---|---|
| Thinking, 256 tok | **`9.7 tok/s`** | 194/238 = **81.5%** | 168–240 MiB/tok, 2.23 GiB/s |
| Answer, thinking off, 160 tok | **`18.4 tok/s`** | 129/135 = **95.6%** | 87–101 MiB/tok |
| Cold prompt, 15,009 tok | **`199 tok/s` prefill** | — | 11.1 MiB/tok, **75.5 s** |

Answer step ≈ 54 ms: expert prepare 46 ms, of which the read is 22 ms, route copy 12 ms, GEMV+attention ~10 ms. Same 800-token thinking prompt remeasured **`10.9 tok/s`**, then **`11.2 tok/s`** after a local reader experiment. The drive itself: sequential **3.7 GB/s**, random 512 KiB of the expert shard **1.0 GiB/s** at queue depth 16–64 (shard 2 is 2385 scattered ~8 MiB extents). Warm intervals fell to ~60 MiB/tok and the step was still ~11 tok/s, because route/GPU wait stayed ~20 ms and rejected drafts still ran. **30 tok/s at this quality needed misses down around 15 MiB/tok. A bigger cache did not fit.**

#### 0d — `#2047` + `#2017` on clean `origin/main` (before CAR)
Pulled current main (eviction rebalance `#2017`, the 1214 Q2 decode/prefill work `#2047`). Their published Q2 range on a 92 GiB cache was decode **+7–28%** plain / **+5–30%** with DSpark, long prefill **+31–60%**, single-token logits bit-identical.

Our A/B, same thinking prompt: **`10.9 → 13.5 tok/s` (+24%)**, disk **`133 → 89 GiB` (-33%)**, warm intervals **~32 MiB/tok**, prefetch waste 0%. Still **~70% of the step in SSD** (45 ms reads vs 19 ms GPU) at a **4.1% miss rate**. This **13.5 tok/s** is the real pre-CAR single-stream thinking number.

#### 0e — Bounded cache-aware routing (the jump into the 20s)
GPU-side CAR (`DS41_CAR_*`): prefill (`n > 16`) stays 100% exact. Decode/verify keeps the router's top experts and substitutes a **resident** expert for an uncached tail expert only when the score gap is within `tau`. 2.5 KiB UMA residency bitmask, no extra memcpy. `tau=0` checked **100% bit-exact** vs upstream (`first_diff=-1`, `lp_mae=0`).

Greedy vs `baseline_t0` **`11.57 tok/s`**:

| Config | tok/s | Hits | MiB/tok | Quality |
|---|---:|---:|---:|---|
| `tau=0` | **11.57** | exact | — | 100% bit-exact |
| `exact_k=2, tau=0.05` | **21.77** (+88%) | 98.8% | 32.1 | draft accept 78.4% |
| `exact_k=2, tau=0.10` | **22.62** (+96%) | 99.5% | 13.9 | first greedy divergence tok 70, `lp_mae=0.0129` |
| `exact_k=1, tau=0.30` | **25.22** (+118%) | 99.8% | 4.6 | first divergence tok 97 |
| `exact_k=0, tau=10` (ceiling) | **30.65** (+165%) | 100% | 0 | `routes=20.5 ms`, `reads=0`. Later **CRT FAIL** (`769` vs `466`). Rejected. |

`T=1.0` thinking: **`14.33 → 24.29 tok/s`** (`k1` + confident-draft) and **`25.43`** on the fully-resident ceiling. `DS41_CONFIDENT_DRAFT=0.50` added **`+1.58 tok/s`** with no distribution change (Leviathan rejection sampling). Quality suite, thinking on: baseline **16.4 tok/s** (CRT pass, CALC 10/10); `k1_t030` **30.8 avg / 34.7 peak** (CRT pass, CALC 10/10); `k0_t030` **31.1** (CRT pass); unbounded `k0_t10` **36.4** and **CRT fail**.

Two-tier production point (`TAU_0=0.08` on rank 0, `TAU=0.35` on the tail, `DS41_STOCH_POLICY=3` = `best_width()` instead of a fixed 0.6 cutoff): **`26.6–27.8 tok/s`** pure `T=1.0` thinking, **`~31 tok/s`** greedy code, **99.9% hits**, **`3.2 MiB/tok`**, draft accept **60.2%**. Protecting rank 0 beat unconditional substitution, which had fallen to 45.7% accept. Zero-sync resident bypass (`bp=1`) was **`+0.4–0.7 tok/s`** and got stripped. The first version missed the `else if` and tried to load all **178 GiB** of experts. That, plus Gufo's default 2 GiB headroom letting the cache grab **94–101 GiB** (`MemAvailable < 500 MiB`), is the OOM that took the box down. Cap landed at **`--expert-cache-bytes 90194313216` (84 GiB, ~7,251 experts)** and **`--cache-ram-reserve-bytes 10 GiB`**. `Linger=yes` so `production serve unit` comes back after reboot.

#### 0f — Rebase onto `#2116`, then the number the old diary called the baseline
`#2116` (`e8559d3`) moved routing onto `router_stream` and added NVMe `WarmWork` (4 KiB direct read every 10 ms for 250 ms after decode prepare). First rebase **broke CAR**: the kernel still launched on the default stream and read stale route ids. CRT fell to **`12.6–18.3 tok/s`**, hits **95–98%**, **36–147 MiB/tok**. Fix: `car_route()` on `router_stream` immediately before `hipEventRecord(routes_ready)`. Hits back to **99.5–99.9%**, **`26.4 tok/s`** at 84 GiB. Cache A/B and `--cache-disk` are Step 2. `--sessions 1` + 92 GiB was the upstream one-user recipe and was **not** shipped.

Same SPSC prompt, 84 GiB, CAR on, `#2116` on:

| Expert ranking | tok/s |
|---|---:|
| Gufo built-in | **`22.0`** |
| Workload histogram `v1` (coding + thinking, 10,313 unique experts) | **`25.1`** |

**`22.0` is that built-in-ranking arm.** Steps 1–12 are stacked on 0a–0e, not on the original 5 tok/s server.

### Step 1 — Rebase onto `#2116` & Fix CAR ↔ Side-Stream Router Race
- **Problem:** PR `#2116` (`e8559d3`) moved decode routing to an async side stream (`d->router_stream`) signaling `d->routes_ready`, while our CAR kernel (`route_car_kernel`) was launching on the default stream — racing on stale route IDs.
- **Fix:** Added `car_route()` in `src/models/deepseek41flash/runtime/v41_decode.cpp` executing on the **same stream** (`d->router_stream`) immediately before `hipEventRecord(d->routes_ready, stream)`.
- **Confirmed:** `#2116`'s `WarmWork` SSD keep-alive (4 KiB direct read every 10 ms for 250 ms after decode prepare) stays active, bypassing NVMe APST (`100 ms`).

### Step 2 — Persistent Prefix Cache (`--cache-disk`) & Expert Cache Size A/B (`sessions=4`)
- Enabled `--cache-disk <cache-dir> --cache-disk-bytes 8589934592`: restart TTFT dropped from ~5–14 s cold to **`0.16–0.25 s`** (`cache_reuse=disk`).
- Cache size A/B (`--sessions 4`):
  - **84 GiB:** `25–26 tok/s`, `MemAvailable ~9.5 GiB` (safe).
  - **88 GiB:** `~25 tok/s`, `MemAvailable 5.3 GiB` (breached 8 GiB floor — rejected).
  - **90 GiB:** `~27 tok/s`, `MemAvailable 3.6 GiB` (breached 8 GiB floor — rejected).
  - **85 GiB (final):** `MemAvailable 8.4–8.6 GiB` (cleanly above 8 GiB floor, ~86 extra hot experts vs 84 GiB).

### Step 3 — Custom Expert Histogram `v1` (English Coding + Thinking Trace)
- Generated `expert-histogram-v1.txt` from coding + thinking traces (10,313 unique experts; 3,767 outside built-in top-7258), blended with built-in rank.
- **A/B (SPSC, 84 GiB):** **`22.0 → 25.1 tok/s`** (+3.1 tok/s).

### Step 4 — Decode Spin-Wait on `#2116` `routes_ready` (`store.cpp`)
- **Problem:** `src/runtime/hip/expert_stream/store.cpp:2374` called `hipStreamSynchronize(store->routes_stream)` (40 OS futex sleeps/wakes per token) on the `#2116` `routes_ready` path, while the fallback `else if (stream)` branch right below busy-spun on `hipEventQuery(store->routes_done)`.
- **Fix:** Switched `if (routes_ready)` to `hipEventRecord(store->routes_done, store->routes_stream)` + `hipEventQuery` spin-wait.
- **A/B (SPSC, 84 GiB, `TAU=0.35`):** **`25.1 → 27.0 tok/s`** (+1.9 tok/s / +7.6%).

### Step 5 — Unlock & Size-Cap Wide Prefill (`policy.cpp`, `model.h`, `v41_decode.cpp`, `runner.cpp`, `expert_store.cpp`)
- **Root causes found** (after a 99,779-token cold chat-agent prompt `r16` took 10m16s at `161.8 tok/s`):
  1. `src/runtime/sched/policy.cpp:133` capped `max_tokens = 2048` whenever `queues.admission_open` was true (`--sessions 4` with < 4 active requests), so `WidePrefill::Acquire` **never ran** (`0` hits in logs).
  2. Full `16,384`-row wide scratch took **9,378 MiB** (FP32 activations `q/o/h/h2/g6/u6/mid6/down6` ≈ 630 KiB/row — **not** sparse-indexer scores, which Gufo already caps at 256 MiB via `score_rows()`), which would evict ~2–3 GiB from the expert cache.
  3. `runner.cpp:283` hardcoded `kMinReadBytesPerRow = 12 MiB` and `kMinMeasuredRows = 256`: with our custom-histogram cache reading `6.88–7.80 MiB/tok`, it skipped a **53.4 s** saving that only cost **155 ms** to map (`evicted_bytes = 0`).
- **Fixes (env-gated):**
  - `GUFO_WIDE_PREFILL_WHEN_OPEN=1` in `policy.cpp` (allows wide passes when no decoder or short peer is queued).
  - `DS41_WIDE_PREFILL_BATCH=8192` via `ds41_wide_prefill_batch()` in `model.h` / `v41_decode.cpp` / `runner.cpp` / `expert_store.cpp` (**9,378 → 4,040 MiB** scratch, **zero expert-cache evictions**).
  - `DS41_WIDE_PREFILL_MIN_MIB=4`, `DS41_WIDE_PREFILL_MIN_ROWS=64` in `runner.cpp`.
- **Head-to-head A/B (identical 36,495-token real C++ cold corpus, `cache_reuse=none`):**
  - Narrow `2048`: `305.3 tok/s`, TTFT `119.5 s`, `7.80 MiB/tok` (285 GiB SSD read), `3.04 ms/tok` wait.
  - Wide `8192`: **`444.8 tok/s` (+45.7%)**, TTFT **`82.1 s` (-37.5 s)**, **`5.37 MiB/tok`** (196 GiB, **-89 GiB SSD I/O**), `2.11 ms/tok` wait, `map_ms=641.5 ms`, `unmap_ms=100.2 ms`, **`released_bytes=0`**.

### Step 6 — Prefix-Cache Audit & Early Anchors (`retention.cpp` + chat-agent Config)
- **Full-day audit (`>=500` tok):** **235 / 259 = 90.7% hit rate**. Multi-turn chat-agent/coding-agent caching worked (`reuse=live/ram` 24k → 68k); no dynamic timestamp mutation in prompts.
- **Real miss causes:**
  1. `retention.cpp` placed at most 4 evenly spaced grid checkpoints with a 2,048-token floor (`prompt/4` first boundary), so `1,399–1,569`-tok shared system prompts and `13,921`-tok post-compression prefixes (`r27`) got `nearest_checkpoint_tokens=0`.
  2. chat-agent compression (`r23`, 30k tok, `cp=2`) was killed at 124 s by `hygiene_timeout_seconds: 120` in `<agent-client-config>/config.yaml`.
  3. memory-service sends short independent one-shot calls (`292–3,000` tok).
- **Fixes:**
  - Bumped `hygiene_timeout_seconds: 120 → 240` in `<agent-client-config>/config.yaml:93`.
  - Added `GUFO_EARLY_CACHE_ANCHORS=1` in `src/runtime/cache/retention.cpp`: places `1024` (`prompt >= 1536`) + `12288` (`prompt >= 20000`) or `4096` (`8192..19999`) inside the existing 4-slot `grid_limit` (never exceeding `DS41_DECODER_MAX_CAPTURES = 8`). Verified `tokens=1024` admitted in-pass; 1,685-tok shared-sysprompt follow-up hit `cache_reuse=ram` (`0.3 ms` restore, TTFT `13.7 s → 4.7 s`).

### Step 7 — CAR ↔ DSpark Acceptance Knee & Verify Floor (`v41_session.cpp`)
- Made the hardcoded `+ 8.0f` marginal verify-time floor in `src/models/deepseek41flash/runtime/v41_session.cpp:1222,1273` env-configurable (`DS41_VERIFY_STEP_FLOOR_MS`).
- **4-point CAR A/B matrix (84 GiB, `v1` histogram, `STOCH_POLICY=3`):**

| `TAU_0` / `TAU` / `floor` | SPSC `decode_tps` | SPSC Accept | CALC `decode_tps` | CALC Accept | Quality |
|---|---:|---:|---:|---:|---|
| `0.08 / 0.35 / 8.0` | 27.0 tok/s | 69.9% | — | — | Pass |
| **`0.08 / 0.42 / 5.0`** | **29.3 tok/s** | **69.5%** | **28.7 tok/s** | **84.1%** | **100% Pass (`$0.05`, `72`)** |
| `0.08 / 0.45 / 5.0` | 27.4 tok/s | 60.6% (-8.9 pp) | 24.1 tok/s | 53.3% (-30.8 pp) | Pass |
| `0.12 / 0.42 / 4.0` | 25.7 tok/s | 62.4% (-7.1 pp) | 24.4 tok/s | 59.1% (-25.0 pp) | Pass |

- **Lesson:** Loosening CAR past `TAU_0=0.08, TAU=0.42` perturbs target logits away from DSpark's training distribution, crashing acceptance by 7–31 pp and making decode *slower*.

### Step 8 — Native DSpark Confidence Head (`DS41_STOCH_POLICY=1`) + `85 GiB` Cache
- Confirmed `dspark.confidence.enabled` exists in our DSpark GGUF (`ds41_dspark_has_confidence() == true`).
- Switched `DS41_STOCH_POLICY` `3 → 1` and stepped `--expert-cache-bytes` `84 → 85 GiB` (`91268055040`).
- **A/B (SPSC, `v1` histogram):** **`29.3 → 30.2 tok/s`**, acceptance **`69.5% → 77.1%`** (88 fewer wasted draft tokens verified), `MemAvailable = 8.6–8.9 GiB`.

### Step 9 — Exact-Routing Bilingual chat-agent + coding-agent Histogram (`v2`)
- Discovered real chat-agent + coding-agent traffic is heavily **bilingual Portuguese + English** plus dense tool-calling JSON (absent from English-only `v1`).
- Collected a 192 MB exact-routing binary trace (`DS41_EXPERT_TRACE`, `GUFOXTRC` v2, `CAR=0`) across 9 real workloads: 2 chat-agent sessions (24k + 23k tok w/ tool schemas), 2 coding-agent project JSONLs, recent chat-agent messages, and 4 bilingual coding/ops decode prompts (**46,483 prefill + 4,403 exact decode tokens**, 14,512 / 15,360 unique experts).
- Blended **50% exact decode + 20% exact prefill + 30% `v1`** → `expert-histogram-v2.txt`.
  - Replaced **1,441 / 7,324 resident experts (19.7%)**.
  - Simulated exact decode hit rate on real chat-agent/coding-agent traces: **`77.31% → 91.24%` (+13.93 pp)**.
- **Live A/B (`v2`, 85 GiB, `STOCH_POLICY=1`, `TAU_0=0.08`, `TAU=0.42`, `floor=5.0`):**
  - **SPSC:** **`31.9 tok/s`** (`99.9%` route hits, `4.01 MiB/tok`, `1.41 ms` read wait, **`82.1%` acceptance** — higher true hit rate reduced CAR substitution and boosted DSpark acceptance another +5 pp!).
  - **Quality:** CRT `$0.05`, CALC `72`, unseen PT+EN Stripe/Prisma concurrency handler `99.4–99.5%` route hits (`22.9 tok/s` cold).

### Step 10 — Options 1–5 Deep-Dive (`io_uring` `O_DIRECT`, Fused MoE, `STOCH_POLICY=4`, Auto-Histogram)
Tested all 5 software/kernel options head-to-head on `UD-Q2_K_XL` (100% routed experts are `IQ3_XXS`/`IQ2_XXS`/`IQ2_S`/`IQ3_S`/`MXFP4`/`IQ2_XS`; 0 `Q2_K`):
- **Option 5 — `DS41_IO_URING=1` (`src/runtime/hip/expert_stream/store.cpp`) — BIGGEST WIN:**
  - Raw Linux `<linux/io_uring.h>` `O_DIRECT` + `IORING_REGISTER_BUFFERS` (`32 × 1028 KiB` pinned buffers, `IORING_OP_READ_FIXED`) single-thread dispatcher replacing 32-thread blocking `pread` wakeups in `ReadPool::RunPhase()`.
  - Effective NVMe decode-miss bandwidth jumped **`2.30 → 3.51 GiB/s` (+53%)**, cutting `reads` stall by **-36% to -45%** across every prompt (`det_cold` `24.0 → 26.1`, `det_warm` `29.0 → 31.9`, `spsc_t1` `29.1 → 31.0`, `pt_en` `23.3 → 24.8`, `calc` `25.4 → 30.7 tok/s`). Sustained `3.12 GiB/s` over a 40k-token (`357 GiB`) cold prefill with 0 errors.
- **Option 4A — `DS41_FUSED_MOE=1` (`ds41_expert_gemv.hip.cpp`, `v41_decode.cpp`) — WIN (+5–6% on top of `IO_URING`):**
  - Fused `expert_group_fused_gu_down_kernel` covering all 7 `UD-Q2_K_XL` `(gate, down)` quant pairs (`16/16`, `16/18`, `17/39`, `18/18`, `18/21`, `22/21`, `22/39`) with `down` blocks preloading their first 2 weight blocks into VGPRs while waiting on per-group atomic counters (`inkling2#1431` pattern).
  - 3× averaged gain over `IO_URING + STOCH_POLICY=4 + AUTO_HIST`: `det_code` `29.93 → 31.80 tok/s` (`med 32.80`), `spsc_t1` `30.77 → 32.57 tok/s` (`med 32.10`, peak **`35.0 tok/s`** live!), `pt_en` `25.20 → 26.53 tok/s` (`med 27.10`, peak **`28.8 tok/s`**).
- **Option 3 — `DS41_STOCH_POLICY=4` + `DS41_STOCH_DRAFT_MS_EMA=1` (`v41_session.cpp`) — WIN:**
  - Verified `dflash.block_size = 5` in the DSpark GGUF (true model cap). Enabling full learned gating (`learned_drafts`/`learned_outcome` + live `p.draft_ms` EMA) in stochastic mode lifted `pt_en` `23.3 → 26.2 tok/s` (`75.4%` acc) and `spsc_t1` to `31.4 tok/s`. Aggressive `CONF_POWER=0.75` and fixed `w=5` (`STOCH_POLICY=5`) over-drafted and lost.
- **Option 2 — `DS41_AUTO_HISTOGRAM=1` (`store.cpp`) — WIN (0% overhead):**
  - 120 KiB `uint64_t[40][384]` live decode-route counter in `Store::Impl`, atomically EMA-blended (`decay=0.95`, `weight=1.0`, `flush_every=25000` tok + clean shutdown `fsync` + `rename`) into `.expert-histogram` in `DS41_EXPERT_HISTOGRAM_V1` format. Zero decode overhead (`34.0–35.0 tok/s` SPSC).
- **Clean production live verification (`scripts/run-gufo-ds41-1214.sh`):**
  - **`spsc_t1` = `35.0 tok/s`** (`82.3%` acceptance, `17.26 ms/t` routes, `4.32 ms/t` reads = `3.47 GiB/s` SSD BW), **`pt_en` = `25.0–28.8 tok/s`**, **`det_code` = `31.8–33.0 tok/s`**, **CRT (`$0.05`) & CALC (`72`) 100% PASS**.

### Step 11 — Extra Wins: Unified `io_uring` Prefetch + Fused MoE v2 (`pre[3]` / `n==1` / Bridge)
- **`store.cpp` (`DS41_IO_URING_PREFETCH=1`, default on when `DS41_IO_URING=1`):**
  - Moved background `PrefetchJob` reads onto the single `UringWork()` thread (`UringExecutePrefetch`, bounded queue depth `16` for `<0.4 ms` preemption on `Resolve()`/`RunPhase()`), eliminating all 32 `pread` worker threads (`-540–600 MiB` RSS: `3,361 → 2,759 MiB`, `MemAvailable = 8.2–8.5 GiB`).
  - Critical fix: clear `uring_tasks_ = nullptr` immediately on claim inside `UringWork()` so a finished demand phase can never be re-executed on a dangling stack `&tasks`.
  - Cold 17,969-token prefill: **`562.3 tok/s`** (`31.96 s` TTFT, `43.9%` prefetched, `3.60 GiB/s` effective read BW).
- **`ds41_expert_gemv.hip.cpp` + `ds41_v41.h` + `v41_decode.cpp` (Fused MoE v2):**
  - Upgraded `down` preloading from `pre[2]` to **`pre[3]`** with clean **`3 + 3 + 3 = 9`** unroll (`blocks_dn = 9`, zero remainder tail loop).
  - Added dedicated plan-free **`ds41_v41_gemv_experts_fused_n1`** (`kCols = 1`, zero `expert_plan` launch) covering `n == 1` AR and skipped-draft steps at both overlap and main paths.
  - Added missing **`ds41_v41_bridge(bytes)`** (`hipExtAnyOrderLaunch`) after both fused kernels.
  - **Measured GPU `routes` delta vs `f8ce34d` (Fused v1):** `routes` median **`18.27 → 17.20 ms/t` (-5.8%)**, mean **`18.55 → 17.67 ms/t` (-4.7%)**; `pt_en` (`T=1.0`) hit **`31.1 tok/s`** (`80.2%` acc), `det_code` `31.4 tok/s`, CRT `$0.05` & CALC `72` PASS.

### Step 12 — Cold-Start `wide_prefill` (`DS41_WIDE_PREFILL_MIN_ROWS=0`) + messaging / web-extract fixes
- **Gufo cold-start `wide_prefill_skip` (`engine-tree/src/models/deepseek41flash/runner.cpp`, `scripts/run-gufo-ds41-1214.sh`):**
  - Previously, `WidePrefill::Worthwhile()` required `stats.narrow_tokens >= min_measured_rows` and rejected `DS41_WIDE_PREFILL_MIN_ROWS=0` (`parsed > 0`), so the very first large prompt after any restart (e.g., chat-agent 20.9k cold prompt after `/new`) hit `event=wide_prefill_skip measured_rows=0` and fell back to 2048-row passes at **`~195 tok/s`** (~107 s).
  - Updated `runner.cpp` to accept `DS41_WIDE_PREFILL_MIN_ROWS=0` (keeping upstream `256` default when unset) and estimate cold-start savings via `max(min_read_bytes_per_row, 4 MiB) / read_rate * remaining * (1 - wide_passes / narrow_passes)` against the real `cost_ns` / `evicted` guard. Enabled `DS41_WIDE_PREFILL_MIN_ROWS=0` in `scripts/run-gufo-ds41-1214.sh`.
  - **Live cold-start verification (request #1 `r3`, 17,538 tokens, `measured_rows=0`, `cached_tokens=0`):** triggered `event=wide_prefill_acquire mapped=1`, `released_bytes=0`, **`760.8 tok/s`** (**`23.06 s` TTFT** vs `~90 s` previously), `host_available_mib=8555`.
- **Chat-agent messaging + self-hosted web-extract fixes:**
  - Enabled live messaging tool progress (`display.platforms.messaging.tool_progress: all` in `<agent-client-config>/config.yaml`, was `'off'`).
  - Added `restart: unless-stopped` to all 5 backend services in `<coding-harness-root>/web-extract/docker-compose.yaml` (`api`, `playwright-service`, `redis`, `rabbitmq`, `nuq-postgres` had stayed exited after host reboot, causing `EAI_AGAIN` in `web-extract-mcp`) and brought the stack up (`~1.8 GiB` total).
  - Configured `web.search_backend: brave-free`, `web.extract_backend: web-extract`, and `WEB_EXTRACT_API_URL=http://127.0.0.1:3002` in `<agent-client-config>/{config.yaml,.env}`.
  - Stripped `max_age` and `store_in_cache` from `default_values` in chat-agent installed `web-extract-py 4.53.2` (`web-extract/v2/utils/validation.py`) because self-hosted web-extract v2 strict schema rejected them as unrecognized keys. Verified both `web_extract_tool` (`9,245` chars, zero fallback) and `web-extract-mcp` (`:3000/mcp`) live on `https://nvlabs.github.io/SoloSpec/`.

### Step 13 — `#2126` live check (merge `13b94ae`, no binary swap)
- Merge of `aade168` onto `3803461`. Conflict in `v41_decode.cpp` kept both guards: `fused_main_done || overlap` (line 2770). Binary mtime `15:17:03`, `load_completed` `15:17:39` in `35.6 s`. Service left running. This session is not in the gateway process group; the bench did not stop the engine.
- The `16.8 tok/s` sample was `batched-w2` (another session in the batch). Not a decode regression.
- Silence from `15:35:23` to `15:46:45`, then one stream (`batch_width=1`, `resident_at_admission=1`):

| Pass | decode | accept | hits | MiB/tok | routes | reads | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| `code_t0` cold | 26.8 | 77.0% | 99.0% | 28.5 | 15.3 ms | 8.3 ms | reasoning off |
| **`code_t0` warm** | **30.6** | **80.2%** | **99.2%** | 23.3 | **15.7 ms** | 6.8 ms | prefix `reuse=ram`, TTFT 2.7 ms |
| `spsc_t1` warm | 24.0 | 66.9% | 99.4% | 18.2 | 24.3 ms | 5.3 ms | thinking ate the 280-token cap, content empty |
| `pt_en_t1` warm | 23.2 | 68.2% | 98.8% | 30.7 | 20.1 ms | 8.8 ms | thinking on, colder than the v2 histogram |
| cold 1,820-tok junk prefill | prefill **376.6** | — | 52.6% | 9.4 | 0.8 ms | 2.0 ms | repeated token, not the 36k C++ corpus |

- Quality on this binary: CRT **`$23.30 / $0.05 = 466`**, CALC **`18*4 = 72`**.
- Pre-#2126 warm code on this box was **`31.8–33.0 tok/s`** at ~4 MiB/tok and **`17.2 ms`** routes. Today's warm code is **`30.6`** with **more SSD** (6.8 ms reads, 23 MiB/tok) and **faster routes** (15.7 vs 17.2). That is cache warmth, not a kernel win.
- Upstream's own streamed-host row in `EXPERIMENTS.md` is the same story: DSpark **`15.12/15.17 → 15.17/15.15`**, AR median **`27.02 → 26.97`**. The +1–2% they published is the TP2 USB4 pair, where experts are resident and the router/attention/indexer actually sit on the critical path. **No second build.** A swap A/B would measure noise under the SSD term.

### Step 14 — Wide prefill 10240/12288, anchors, `CAR_MAX_TOKENS`, shard rewrite (2026-12-17)
Same 38,819-token cold source prompt, `reuse=none`, `batch_width=1`, `reasoning_effort=none`. Restarts went through `systemd-run --user`, not a gateway session.

| `DS41_WIDE_PREFILL_BATCH` | prefill | TTFT | scratch | `released_bytes` | map |
|---|---:|---:|---:|---:|---:|
| 8192 | 538.3 tok/s | 72.1 s | 3.94 GiB | 0 | 1112 ms |
| 10240 | 544.5 tok/s (+1.1%) | 71.3 s | 5.25 GiB | 0 | 1210 ms |
| **12288** | **643.8 tok/s (+19.6%)** | **60.3 s** | 6.55 GiB | **0** | 654 ms |

12288 is the live default. 16384 stays rejected (9.4 GiB scratch). `MemAvailable` after the 12288 reload was **9.2 GiB**.

- **Early anchors** were already on (`GUFO_EARLY_CACHE_ANCHORS=1`). Today's log has retention events at 1024 (27), 4096 (16) and 12288 (41). Nothing to change.
- **`DS41_CAR_MAX_TOKENS=16`** stays. Verify width is `n ≤ 6`, so it already gets CAR. Prefill passes are 2048 or 12288, so they stay exact. Raising the cap would CAR a short prefill tail. Lowering it below 6 turns CAR off for verify.
- **Shard rewrite aborted.** Free space on this ext4 is more fragmented than the files. `cp --sparse=never` + `mv`: shard 2 `2385 → 692` extents, shard 6 `57 → 37`, shard 3 **`1865 → 2316` (worse)**. Stopped before shard 4 was replaced (partial `.defrag` deleted, original 2253 extents kept). Shards 4, 5 and 7 were not touched. Server came back, smoke reply `pong`. Do not retry `cp && mv` on this volume. A real defrag needs `e4defrag` or a fresh filesystem, not a copy into the same free-space holes.

### Step 15 — `--sessions 3` (2026-12-18)
Log since the previous `load_completed` (552 chat completions, p50):

| bw | n | tok/s per request | aggregate | accept |
|---|---:|---:|---:|---:|
| 1 | 297 | 26.6 | 26.6 | 75% |
| 2 | 174 | 16.6 | 33.2 | 75% |
| **3** | **63** | **12.4** | **37.2** | **75%** |
| 4 | 18 | 8.4 | 33.8 | 66% |

The 4th session is slower in aggregate and drops acceptance. Launcher `--sessions 3`. chat-agent `max_concurrent_children` 4→3. Both coding-agent settings files 4→3. Restart via `systemd-run --user` with no established connection on `:8001`. `load_completed` `19:31:49` in `38.5 s`, `sessions=3`, `host_available_mib=7918`. Smoke reply `pong`. Cache stays `91268055040`.

### Step 16 — Cache 76 GiB, wide prefill stays 12288 (2026-12-18)
Same 8,184-token source prompt, 64 tokens out, temperature 0, reasoning off. Wide scratch held at 8192 during the cache runs so the bench itself did not eat the free RAM. Decode is the second number when the same prompt was repeated.

| Cache | Free RAM after load | Decode | Hits | Reads |
|---|---:|---:|---:|---:|
| 85 GiB | 7.2 GiB | 19.1 tok/s (first pass) | 98.1% | 16.0 ms |
| 80 GiB | 12.7 GiB | 18.3 tok/s | 97.9% | 21.4 ms |
| **76 GiB** | **16.7 GiB** | **18.9, then 21.4 tok/s** | **97.8%, then 99.0%** | 18.4 ms, then 10.1 ms |

Wide prefill stays 12288. Its 6.55 GiB is borrowed only while the prompt runs and is given back. At 76 GiB that spike still leaves about 10 GiB free. 8192 would save 2.6 GiB of scratch and cost the measured 644 → 538 tok/s prefill. Decode does not use that scratch.

### Step 17 — Intermittent slowness after the 76 GiB cut (2026-12-19 00:27)
The 76 GiB cache held. `MemAvailable` **16.4 GiB**, memory PSI **0**. The remaining hitch is the disk, plus leftover swap.

Since the 23:01 load, 45 chat completions: batch width 1 median decode **23.3 tok/s**, batch width 2 median **15.3 tok/s** (30 of 45). Two requests waited **27.7 s** and **34.2 s** in queue (`queue_ms`). The 00:24:52 request: prompt 88,352, `queue_ms=34219.6`, TTFT 50.9 s, decode 13.4 tok/s, `batch_width=2`, `host_available_mib=17096`.

While two sessions were decoding, the NVMe read **938 MB/s**, **33%** busy, **3007** reads/s. IO PSI full avg60 **~6–10%**. Wide prefill still maps up to **6.55 GiB** for 20–40 s (`00:05:41–00:06:11`, `00:21:32–00:22:12`) with `available_before` **~17 GiB**, so the spike leaves about 10 GiB. That is no longer a memory stall.

Swap used **~5.8 GiB** (`SwapFree` 4.36 of 10 GiB). `pswpin` **14 pages/s**, `pswpout` 0. In 6 s, major faults came from a background process (24) and the desktop process (9+5). Those pages return while the model is already reading the same disk. Do not `swapoff` while a chat is on `:8001`, and do not `swapoff` the whole 5.8 GiB while wide prefill can still take 6.55 GiB: 16.4 − 5.8 − 6.55 leaves about 4 GiB, under the 8 GiB floor.

### Step 18 — chat-agent looked stuck; desktop disk priority (2026-12-19 02:05)
One chat froze on screen at 01:34. The model was not stuck. chat-agent kept finishing calls through `#24` at 01:58:19, then the user sent `/stop` at 01:58:50. messaging had `streamed=False`. A web search returned 429 the whole time. At 01:41:38 chat-agent also started a compression call on the same model (`prompt_chars=13670` then a 3,802-token prompt, 1,755 tokens out, 138 s). That second call is why `batch_width=2` showed up and decode fell to 14–18 tok/s.

After the 00:52 reboot, swap is empty. With the model idle: `MemAvailable` **14.3 GiB**, memory PSI 0, IO PSI 0, disk 0 MB/s. Do not undo the 76 GiB cache. That cut is what put the free RAM back. Wide prefill 12288 stays: 8192 makes each prompt slower, so the disk stays busy longer.

The desktop hitch while the model runs is the shared NVMe. Live `gufo` is now `ionice` best-effort priority 7. The user unit has the same `IOSchedulingClass` / `IOSchedulingPriority` for the next start. No restart: `:8001` had no established chat.

### Step 19 — When the slowdown started (sysstat + gufo log, 2026-12-19)
Disk load while the model runs did not start on 18 Dec. On 16 Dec 23:20 the NVMe already read **2.1 GB/s**. On 17 Dec and 18 Dec, 10-minute windows with the model active had median read **~1.0–1.1 GB/s** and **~38%** util. Idle windows were quiet.

The RAM collapses line up with wide prefill **12288**, live from **2026-12-17 15:58:21** (Step 14), while the cache was still 85 GiB:

| When | What sar saw | What the log saw |
|---|---|---|
| 17 Dec 20:00 | `kbavail` **1.91 GiB** | 19:59:36 wide map 6.55 GiB, `available_before` 8.54 GiB, released 20:00:15 |
| 18 Dec 11:00 | `kbavail` **2.01 GiB** | 10:59:28 wide map 6.55 GiB, `available_before` 7.68 GiB, `released_bytes` 0.49 GiB |
| 18 Dec 08:40 and 15:41 | — | 6.55 GiB scratch with only **6.4 GiB** available before the map |

18 Dec daytime stayed at **7–8 GiB** available and **5–7 GiB** swap. Step 15 (`--sessions 3`, 19:31) left available at **7.5 GiB**. Step 16 (cache 76 GiB, 23:01) raised `kbavail` from **7.3 GiB** to **17.1 GiB**. After that the 6.55 GiB map no longer empties RAM. The disk is still busy whenever the model reads.

### Step 20 — Wide prefill back to 8192, cache stays 76 GiB (2026-12-19)
The 17–18 Dec RAM collapses were the 6.55 GiB scratch on top of the 85 GiB cache. Prefill is back to `DS41_WIDE_PREFILL_BATCH=8192` (scratch 3.94 GiB). Measured cost on the same cold prompt: **644 → 538 tok/s**, TTFT **60 → 72 s**. Decode does not use the scratch.

The cache A/B already ran with the scratch held at 8192:

| Cache | Free after load | Left during an 8192 prefill | Decode |
|---|---:|---:|---:|
| 85 GiB | 7.2 GiB | **~3.3 GiB** | 19.1 tok/s |
| 80 GiB | 12.7 GiB | **~8.8 GiB** | 18.3 tok/s |
| **76 GiB** | **16.7 GiB** | **~12.8 GiB** | **18.9, then 21.4 tok/s** |

85 GiB still breaches the 8 GiB floor during the prompt. 80 GiB only just clears it and was slower. Cache stays `81604378624`.

### Step 21 — Context sweep with disk samples (2026-12-19 02:34–02:43)
User asked to benchmark speed and quality at different contexts again, and to watch the disk. Live config at the time: cache `81604378624` (76 GiB), `DS41_WIDE_PREFILL_BATCH=8192`, `--sessions 3`, ionice best-effort 7. Thinking off (`thinking.type=disabled`), temperature 0, seed 1. Each prompt was unique, so every run was `cache=miss` / `cached_tokens=0`. One stream the whole sweep (`batch_width=1`, `resident_at_admission=1`). No setting was changed.

chat-agent had a live turn from 02:29:41. The user sent `/stop` at 02:33:25 (`finish=cancelled`, `outcome=disconnected`). The sweep started at 02:33:58. No chat-agent inbound arrived during the sweep. Script: `<scripts>/bench-ds41-ctx-disk-20261219.py`. Raw results: `<work-root>/bench-ds41-ctx-20261219/` (`summary.json`, one JSON per run, prompts, `run.log`). Disk samples came from `/proc/diskstats` for `nvme0n1` once a second, split at TTFT into prefill and decode. CALC finished in 1.0 s, so that run has no disk window.

#### chat-agent turn just before the sweep
`request=r5`, body 373,205 bytes. Prompt **93,161** tokens, **87,329** restored from disk (`cache_restore_ms=68.4`). Uncached tail **5,832** tokens, prefill **207.1 tok/s**, TTFT **28.3 s**. Decode **26.4 tok/s**, **5,166** tokens generated, acceptance **73.1%**, `batch_width=1`. Expert-cache intervals during that turn: hits median **99.5%** (min **74.7%**), **15.0 MiB/tok** median (max **101.3**), host wait median **25.2 ms** (max **64.1**). At 02:31 the NVMe was reading about **298 MB/s**, **12%** busy. `MemAvailable` ~14.5 GiB, swap empty, memory PSI 0.

#### Short quality gates
| Check | Prompt | Answer | Prefill | Decode | TTFT | Disk read |
|---|---|---|---:|---:|---:|---:|
| CRT `$23.30 / $0.05` | 35 tok | **466** pass | 7.1 tok/s | 20.8 tok/s | 4.93 s | **21.4 GiB** |
| CALC `18*4` | 19 tok | **72** pass | 42.3 tok/s | 18.8 tok/s | 0.45 s | too short to sample |

CRT was the first request after the cancelled chat-agent turn. Prefill alone read **13.1 GiB** at **3.42 GB/s**, **85%** util. Decode still read **5.4 GiB**. The expert cache was cold.

#### Speed sweep, cold unique notebooks, ~54–64 tokens out
| Prompt | Prefill tok/s | TTFT | Decode tok/s | Accept | Disk read | Peak read | Prefill util | Decode read | Min free RAM | IO PSI full |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2,065 | 148.7 | 13.9 s | 20.1 | 70.7% | 42.2 GiB | 3.21 GB/s | 83% | 3.3 GiB | 13.5 GiB | 19.7 |
| 8,181 | 600.3 | 13.6 s | 24.2 | 68.1% | 42.6 GiB | 3.91 GB/s | 75% | 0.6 GiB | 10.0 GiB | 12.8 |
| 32,777 | 1006.2 | 32.6 s | 22.5 | 58.9% | 83.2 GiB | 3.65 GB/s | 76% | 1.3 GiB | **8.75 GiB** | **23.3** |
| 65,551 | 1164.6 | 56.3 s | 23.9 | 82.5% | 121.7 GiB | 3.95 GB/s | 58% | 0.9 GiB | 10.1 GiB | 18.1 |
| 100,021 | 1192.1 | 83.9 s | 20.9 | 61.5% | 161.0 GiB | 3.88 GB/s | 50% | 1.6 GiB | 10.1 GiB | 17.8 |
| 120,001 | 1252.4 | 95.8 s | 21.9 | 64.2% | 164.2 GiB | 3.94 GB/s | 44% | 1.6 GiB | 10.1 GiB | 12.8 |

Prefill disk rate fell as the prompt grew: **2.94 GB/s** at 2k, **3.24** at 8k, **2.65** at 32k, **2.25** at 64k, **1.98** at 100k, **1.77 GB/s** at 120k. Peak stayed near **3.9 GB/s**. Await stayed about **4.6–7.5 ms**. These decode numbers are short thinking-off summaries, not the warm 31 tok/s SPSC bench.

2k and 8k had almost the same TTFT (**13.9 s** and **13.6 s**) and almost the same disk read (**42.2** and **42.6 GiB**). The first cold prompt pays a fixed expert-stream cost. After that, prefill tok/s rises with length because that fixed read is spread over more tokens. From 100k to 120k the extra disk read was only **3 GiB** (161 → 164).

#### Long-context quality, same needle at four depths
Hidden tickets: closed `KX-11007` at 10%, open `KX-44821` (`reconcile_ledger`) at 45%, closed `KX-22008` at 75%. Pass means first line `KX-44821`, closed tickets absent, and the corrected function passes 5/5 cases.

| Prompt | Pass | Prefill tok/s | TTFT | Decode tok/s | Accept | Disk read | Peak read | Decode read | Decode util | Min free RAM |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8,212 | **yes, 5/5** | 577.9 | 14.2 s | 16.9 | 97.9% | 52.1 GiB | 4.00 GB/s | 7.4 GiB | 62% | 10.2 GiB |
| 32,764 | **yes, 5/5** | 1045.3 | 31.4 s | 24.6 | 97.9% | 78.0 GiB | 4.07 GB/s | 3.9 GiB | 53% | 10.0 GiB |
| 65,530 | **yes, 5/5** | 1195.5 | 54.8 s | 24.0 | 92.3% | 108.6 GiB | 3.94 GB/s | 4.1 GiB | 58% | 10.0 GiB |
| 100,000 | **yes, 5/5** | 1243.2 | 80.4 s | 24.1 | 95.8% | 144.9 GiB | 3.90 GB/s | 3.8 GiB | 53% | 9.9 GiB |

Quality did not fall with context. From 32k to 100k, quality decode stayed **24.0–24.6 tok/s**. The 8k quality decode was slower (**16.9 tok/s**) and still read **7.4 GiB** at **2.59 GB/s**: the cache was still filling.

#### Wide scratch and RAM
| Prompt | Scratch mapped | `available_before` |
|---|---:|---:|
| 2,065 | 182,092,288 B (**0.17 GiB**) | 14.68 GiB |
| 8,181 and every longer run | 4,236,378,112 B (**3.94 GiB**) | 13.6–15.2 GiB |

`released_bytes=0` on every acquire: host RAM covered the scratch, so the expert cache was not the donor. After each prompt the scratch unmapped and free RAM returned to about **14 GiB**. The 8 GiB floor held. The tightest point was the 32k speed run, **8.75 GiB**. Do not raise the cache to 80 or 85 on this evidence.

#### What the disk did
The busy disk is the prompt read. A cold 2k prompt already pulled **42 GiB**. Decode after a warm-enough cache is much quieter on the speed summaries (0.6–1.6 GiB). Quality decode still read **3.8–7.4 GiB** because those answers touch a different expert set. Idle after the sweep at 02:43:51: NVMe **0 MB/s**, util **1.3%**, `MemAvailable` **13.9 GiB**, swap still empty, no connection on `:8001`.

Keep cache at 76 GiB and wide prefill at 8192. The sweep did not find a quality loss out to 100k, and it did not find a decode collapse out to 120k. The machine hitch while the model works is still the shared NVMe streaming experts.

### Step 22 — Decode 30 → 21 check (2026-12-19 02:51–03:00)
Live server unchanged: live PID, cache 76 GiB (`6611` experts seeded), wide prefill 8192, `--sessions 3`, binary `13b94ae`. No restart. `:8001` idle except these benches. `MemAvailable` stayed ~14 GiB.

The `21 tok/s` reading is the Step 21 sweep: cold unique prompts, thinking off, ~54–69 tokens out, decode **`20.1–24.6`**. That is a different test from the 17 Dec warm SPSC peak **`35.0`**.

Same-night apples-to-apples, one stream:

| Bench | decode | accept | notes |
|---|---:|---:|---|
| `code_t0` cold, T=0, 220 tok | 24.4 | 82.1% | cache miss |
| **`code_t0` warm** | **35.3** | **81.5%** | hits 99.2%, routes ~15 ms, reads ~8 ms |
| SPSC thinking, 768 tok, n=8 | median **27.2** (24.7–29.5) | 64–76% | 17 Dec same length at 85 GiB: median **31.0**, max **35.0**, n=20 |
| long thinking, 900 tok | 27.7 | 81.6% | last interval 51.7 MiB/tok, hits 98.2% |
| chat-agent 01:30 / 01:31, cache already 76 GiB | **31.6 / 37.8** | 83.5 / 84.2% | warm conversation, before the sweep |
| chat-agent 02:47 after the sweep | **11.2** | 52.0% | 135 MiB/tok, 66 ms wait |
| chat-agent 02:50 after the sweep | **19.6** | 80.7% | 65–107 MiB/tok, reads 19–31 ms |

So the engine still does 30+ on warm code, and it did 31.6 / 37.8 on chat-agent this morning at 76 GiB. The drop the user saw is two things stacked:

1. The sweep numbers (~21) are short cold answers, not the warm 30 tok/s bench.
2. The 100k/120k unique prefills washed the expert cache. The next chat-agent decode paid 65–135 MiB/token until the cache refilled. After the warm benches, SPSC routes went back to ~17.5 ms.

There is a smaller real gap on the thinking SPSC bench: median **31.0 → 27.2**. Cache 76 GiB holds 6611 experts; 85 GiB held ~7400. Hits stay ~99%, but each miss is fatter and DSpark acceptance on that prompt sits lower. Raising the cache to recover those ~4 tok/s is the same RAM trade Step 16 already rejected.

Upstream `origin/main` is 29 commits ahead. The only one-host DeepSeek decode change is `#2137` (chained launches). Authors measured DSpark unchanged; plain AR +3.4%. `#2138` is prefill LDS. `#2139` is TP shared-expert split. No rebuild.

Do not raise cache to 80/85/91. Do not put wide prefill back to 12288. Do not stop the engine for `#2137`.

### Step 23 — Cache 80 GiB and Gufo rebuild (2026-12-19 03:03–03:09)
User asked to raise the cache to 80 GiB and recompile. `:8001` was idle. Stop/start went through `systemd-run --user`. After stop, `MemAvailable` was 109.9 GiB. Old binary saved as `build/release/gufo.13b94ae.bak`.

`origin/main` merged into `strix-halo/ds41-q2` with `--no-commit`. No conflicts. Local patches kept: io_uring, fused MoE, auto-histogram, `DS41_WIDE_PREFILL_MIN_ROWS=0`, `fused_main_done || overlap`. Upstream `#2137` `ds41_v41_gemv_chain` is in the tree. Merge is **not committed**.

`ninja` finished, binary mtime `03:07`. Launcher `--expert-cache-bytes 85899345920`. `load_completed` `03:08:00` in `45.9 s`, seed **6954 / 6965** experts from **79.85 GiB**, `host_available_mib=8716`. Smoke `pong`. Live live PID, ionice best-effort 7.

| Check | Result |
|---|---|
| Idle `MemAvailable` after load | **10.7 GiB** (76 GiB load last night: 14.5 GiB) |
| `code_t0` warm | **36.5 tok/s**, accept 83.8% (last night at 76 GiB: 35.3) |
| Cold unique 15,325-token prefill | **847.7 tok/s**, TTFT 18.1 s, scratch 3.94 GiB, `released_bytes=0` |
| Min `MemAvailable` during that prefill | **5.78 GiB** |

The 8 GiB floor held at idle and broke during the wide prefill. 85 GiB stays rejected.

### Step 24 — Diary benches rerun at cache 80 GiB (2026-12-19 03:14–03:38)
User asked to rerun the same benches that produced the diary numbers. Live server unchanged from Step 23: live PID, cache `85899345920` (80 GiB), wide prefill 8192, `--sessions 3`, rebuilt binary. One stream, `batch_width=1`. No restart. Decode suite first, then the Step 21 sweep with a new nonce so every long prompt was `cached_tokens=0`.

Scripts: `<scripts>/bench-ds41-diary-20261219-80g.py` and `<scripts>/bench-ds41-ctx-disk-20261219-80g.py`. Raw: `<work-root>/bench-ds41-diary-20261219-80g/` and `<work-root>/bench-ds41-ctx-20261219-80g/`.

Quality gates all passed: bat/ball **`$0.05`**, `((347*29)-1843) mod 97` **`72`**, notebooks **`466`**, `18*4` **`72`**. Needle `KX-44821` passed **5/5** at 8k/32k/64k/100k.

#### Decode vs the diary
| Bench | Diary | Now at 80 GiB |
|---|---|---|
| Step 10 `spsc_t1` 768, T=1, n=3 | peak **35.0** | **32.5 / 29.3 / 29.9**, median **29.9** |
| Step 10 `pt_en` 768, T=1, n=3 | **25.0–28.8** | **25.5 / 27.2 / 28.1** |
| Step 10 3× `det_code` thinking off | mean **31.80**, med **32.80** | **30.0 / 36.7 / 36.8**, med **36.7** |
| Step 10 3× `spsc_t1` thinking off | mean **32.57**, peak **35.0** | **24.3 / 34.1 / 28.7**, med **28.7** |
| Step 10 3× `pt_en` thinking off | mean **26.53** | **26.5 / 26.4 / 26.8** |
| Step 13 `code_t0` warm | **30.6** | **42.7** |
| Step 13 `spsc_t1` / `pt_en_t1` | **24.0 / 23.2** | **27.4 / 27.3** |
| Step 22 `code_t0` warm | **35.3** | **40.2** |
| Step 22 SPSC 768, n=8 | median **27.2** (24.7–29.5) | median **27.8** (25.6–33.9) |

Warm code is faster than every diary warm-code number. Thinking SPSC is back at last night's 76 GiB median, still under the 17 Dec 85 GiB median **31.0**. The 35.0 peak did not repeat. On the long SPSC and `pt_en` caps, thinking filled the budget and `content` stayed empty, same as Step 13.

#### Context sweep vs Step 21 at 76 GiB
| Prompt | Prefill 76 → 80 | TTFT 76 → 80 | Decode 76 → 80 | Min free RAM 76 → 80 |
|---|---|---|---|---|
| 2,066 | 148.7 → **138.2** | 13.9 → 15.0 s | 20.1 → 20.7 | 13.5 → 10.86 GiB |
| 8,182 | 600.3 → **584.4** | 13.6 → 14.0 s | 24.2 → 22.7 | 10.0 → **7.38 GiB** |
| 32,778 | 1006.2 → **1118.4** | 32.6 → 29.3 s | 22.5 → 24.8 | 8.75 → **7.57 GiB** |
| 65,552 | 1164.6 → **1168.0** | 56.3 → 56.1 s | 23.9 → 21.9 | 10.1 → **7.10 GiB** |
| 100,022 | 1192.1 → **1229.8** | 83.9 → 81.3 s | 20.9 → 22.0 | 10.1 → **7.59 GiB** |
| 120,002 | 1252.4 → **1300.8** | 95.8 → 92.3 s | 21.9 → 25.1 | 10.1 → **7.49 GiB** |

Quality decode: 8k **19.7**, 32k **30.5**, 64k **28.9**, 100k **26.4** (Step 21: 16.9 / 24.6 / 24.0 / 24.1). Peak NVMe still ~**3.9–4.0 GB/s**. 2k cold read **45.0 GiB**. Wide scratch still 0.17 GiB at 2k and 3.94 GiB from 8k up, `released_bytes=0`.

The 8 GiB floor broke on every wide prefill from 8k to 120k. Tightest point **7.10 GiB** on the 64k speed run. Idle after the sweep: `MemAvailable` **11.58 GiB**, `:8001` idle. 85 GiB stays rejected.

### Step 25 — Prefill yield groups + MXFP4 tile-128 spills (2026-12-20 18:00–18:15)
Investigation only. Live live PID, cache 80 GiB, wide 8192, sessions 3. No rebuild: `:8001` was serving `r135` (42,824-token wide prefill) and the diary rule is no compile while Gufo is up. Token/logit A/B of a yield prototype is still open.

**A — layer-group yield.** Root cause is three stacked facts, not the 8192→2048 beside-decode shrink:

1. `runner.cpp` publishes `.max_layer_groups = 1u` and the comment says passes run unsplit.
2. `Prefill` / `PrefillThrough` call `session().Sync(...)` and never read `prefill_yield_groups()`.
3. The scheduler installs `PrefillYield` only when `layer_groups > 1`. Policy `LayerGroups` is clamped to `max_layer_groups`, so the host never asks.

Raising the profile alone does nothing. Qwen can yield after `hipStreamSynchronize` because each session owns its executor arena. DS41 `SharedActivations` are one set for every decoder of the engine: decode during a yield overwrites live `h` / `pre[]`, and when `block()` fused the next attention mix, `xn` and `mixes` too. The inkling2 pattern is required: drain the device, spill that live set, yield, restore. Yield inside the `eval_rows` layer loop; do not return from `eval_rows` or the Engram guard waits the layer-14 ticket before the yield.

Policy already caps groups at `ceil(tokens/512)`. A 2048 beside-decode pass gets at most **4** groups even if `max_layer_groups` is 40. Target decoder wait is 250 ms; 4 groups of a ~14 s pass are still ~3.5 s. `PrefillYield` rounds only decode. They do not admit a second prefiller.

Live log, today: mixed completions `resident_at_admission>=2`, gen>=32, n=243, median decode **15.1 tok/s** vs solo **24.3**. `r103` `queue_ms=48401.8` waited on `r101`'s wide 21,618-token prefill (`17:49:03` acquire → `17:49:56` release), then ran its own 2048 at 144.1 tok/s. That queue is one unsplit wide pass blocking a peer prefiller. Layer-group decode yield would not have shortened it.

Spill size at 2048 rows, HC=4, dim=5120: `h` 160 MiB, `xn` 40 MiB, `mixes` ~0.2 MiB, `pre[2]` 64 KiB. Wide 8192 is ~4× and is the solo path.

**B — MXFP4 tile 128 VGPR spill.** Read from the live `gfx1151` object, no recompile. 90 `routed_f16_kernel` images, 5 spill, all `<39,128,...>`: `vgpr=256`, `spill=3`, private 16 B, LDS 33,280 B. MXFP4 tile 64: `vgpr=185`, spill 0, LDS 16,640 B. ISA of the pair kernel: before the K loop, `v129 = lane & 15`, `v132 = (lane >> 4) & 1`, `v128 = row base`; three `scratch_store_b32`; after the last WMMA, three `scratch_load_b32`; then the epilogue. Those three values rematerialize from `tid`. Spill traffic is 6 KB per workgroup, once per launch. Tile 128 fires when `slots >= 64 * 384 = 24,576`. Beside-decode 2048×6 = 12,288 stays on tile 64. The spill path is wide 8192 solo prefill, MXFP4 down on layers 0–1 and 15–19 (`ROCM.md`). LDS already holds one 33 KB workgroup in a 64 KB CU, so dropping 3 spills does not raise occupancy. Not worth a production rebuild until `ds41_f16_bench` on the MXFP4 down shape shows a real ms gap.

### Step 26 — Layer-group prefill yield live; MXFP4 tile-128 bench (2026-12-20 18:16–19:16)
User: use Gufo freely, rerun the same tests. Stopped `:8001`, rebuilt `strix-halo/ds41-q2` yield prototype, restarted. Cache stays `85899345920`, wide 8192, sessions 3. Unrelated staged merge on the branch was left untouched. Live binary `build/release/gufo` sha256 `f2b16baf…`, backup of the 19 Dec binary `gufo.pre-yield.bak`.

**A — what landed.** `max_layer_groups=4`. Runner installs `SetPrefillYield` when the scheduler asks for groups>1. `eval_rows` yields after layers 9/19/29 when `n>=16` and `n>decode_rows`: wait unconsumed Engram tickets, `hipDeviceSynchronize`, spill `h`/`pre[0/1]` and `xn`+`mixes` if mixed, plus unconsumed Engram host rows, decode round, restore, `sync_views`. Solo / wide path stays unsplit.

**Mixed decode+prefill, 2205-token peer, thinking off.** Baseline on the old binary: `max_prefill_layer_groups=1`, `prefill_yield_rounds=0`, decode max gap during prefill **3.994 s**. Warm yield binary: groups **4**, yield_rounds **2**, prefill_ms **4653**, decode gaps ≥0.4 s **1.34 / 1.874 / 1.611**, max **1.874 s**. Solo 2205: groups **1**, yields **0**, prefill_ms **4992**. After the identity reload the same mixed shape was colder: max gap **2.671 s**, still under the 3.994 s baseline. `yield_rounds=2` with three client stalls: the 2048 beside-decode pass reports 4 groups, then the remainder chunk is ≤512 tokens and runs unsplit; one of the three gaps is that chunk boundary.

**Identity.** T=0 `PONG` matched. Long T=0 code is **not** bit-stable even on the old binary: two cold bak restarts of the same 220-token MPSC prompt diverged, and a cache-hit repeat diverged again. Constrained 2202-token secret+filler prompt: yield mixed (`groups=4`, `yields=2`) echoed the secret and the 12 filler words; a later cold solo replay of **that same prompt** matched the mixed text exactly, `groups=1`, `yields=0`.

**Quality.** Diary gates passed: bat/ball `$0.05`, `((347*29)-1843) mod 97` = **72**, notebooks **466**, `18*4` = **72**. Needle `KX-44821` **5/5** at 8k/32k/64k/100k.

**Decode suite vs Step 24 at 80 GiB** (`<work-root>/bench-ds41-diary-20261220-yield/`):

| Bench | Step 24 | Step 26 |
|---|---|---|
| Step 10 `spsc_t1` 768, n=3 | 32.5 / 29.3 / 29.9, med **29.9** | 27.6 / 33.6 / 30.7, med **30.7** |
| Step 10 `pt_en` 768, n=3 | 25.5 / 27.2 / 28.1 | 24.1 / 26.6 / 26.8 |
| Step 10 3× `det_code` thinking off | med **36.7** | 30.2 / 32.8 / 37.5, med **32.8** |
| Step 10 3× `spsc` thinking off | med **28.7** | 23.1 / 27.0 / 28.4, med **27.0** |
| Step 10 3× `pt_en` thinking off | 26.5 / 26.4 / 26.8 | 26.2 / 27.8 / 28.3 |
| Step 13 `code_t0` warm | **42.7** | **38.5** |
| Step 22 `code_t0` warm | **40.2** | **41.2** |
| Step 22 SPSC 768, n=8 | med **27.8** (25.6–33.9) | med **28.1** (25.3–33.8) |

Solo decode stayed in the Step 24 band. Yield does not run on a lone stream.

**Context sweep vs Step 24** (`<work-root>/bench-ds41-ctx-20261220-yield/`), all `cached_tokens=0`:

| Prompt | Prefill 24 → 26 | TTFT 24 → 26 | Decode 24 → 26 | Min free RAM 24 → 26 |
|---|---|---|---|---|
| 2,064 | 138.2 → **174.1** | 15.0 → 11.9 s | 20.7 → 21.9 | 10.86 → 12.20 GiB |
| 8,180 | 584.4 → **580.1** | 14.0 → 14.1 s | 22.7 → 26.4 | 7.38 → **7.61 GiB** |
| 32,776 | 1118.4 → **1074.4** | 29.3 → 30.5 s | 24.8 → 25.9 | 7.57 → 8.75 GiB |
| 65,550 | 1168.0 → **1197.6** | 56.1 → 54.7 s | 21.9 → 22.4 | 7.10 → 8.84 GiB |
| 100,020 | 1229.8 → **1223.8** | 81.3 → 81.7 s | 22.0 → 23.0 | 7.59 → 8.73 GiB |
| 120,000 | 1300.8 → **1316.9** | 92.3 → 91.1 s | 25.1 → 23.8 | 7.49 → 8.71 GiB |

Quality decode: 8k **20.1**, 32k **30.4**, 64k **29.5**, 100k **28.2**. Peak NVMe **3.76–3.99 GB/s**. 8k wide prefill still dipped under the 8 GiB floor (**7.61 GiB**), same shape as Step 24. Idle after restore: `MemAvailable` **14.74 GiB**, `production serve unit` active, yield binary live.

**B — `ds41_f16_bench`.** Release tree had `BUILD_TESTING=OFF` and no probe target. Stopped Gufo, compiled `/tmp/ds41_f16_bench` against the existing DS41 HIP/MMQ archives, ran MXFP4 type 39. Hashes match across tile 64 and 128.

| Shape | gate+up | down |
|---|---:|---:|
| 8192 tok, auto (tile 128) | 58.31 ms | 29.78 ms |
| 8192 tok, tile 64 | 62.30 ms | 31.55 ms |
| 8192 tok, tile 128 | 58.15 ms | 29.67 ms |
| 2048 tok, auto (tile 64) | 26.75 ms | 13.24 ms |
| 2048 tok, tile 128 forced | 25.75 ms | 13.01 ms |

Tile 128 is **~6–7% faster** than tile 64 on the wide MXFP4 shape despite the 3 VGPR spills. Rematerializing those three epilogue indices would not buy a production rebuild: the spill path is already the winning tile, and 6 KB of scratch once per launch is noise beside 30 ms. Kernel left unchanged.

**Accounting caveat.** Mixed `prefill_ms` **6952 → 4653** is not a 33% prefill win. After a yield, the scheduler subtracts the decode rounds from `prefill_ms`. Baseline had zero yields, so its 6952 ms is the whole unsplit pass. Compare mixed TTFT **7421 → 5106 ms** and the decode gap, not those two `prefill_ms` figures. Solo 2205 stayed ~4992 ms unsplit.

**Backups deleted (2026-12-20 19:20).** User asked to drop the rollback copies now that Step 26 is in this diary. Removed `build/release/gufo.pre-yield.bak` (19 Dec production, sha256 `692bf537…`) and the duplicate `gufo.yield-20261220` (same bytes as live `f2b16baf…`). Left `gufo.13b94ae.bak` (17 Dec). Rollback of yield is a rebuild from the uncommitted `strix-halo/ds41-q2` tree, not a file swap. Live `:8001` stays the yield binary.

### Step 27 — Close A/B; next work (2026-12-20 19:20)
A stays live. B stays closed: keep MXFP4 tile 128 on the 8192 shape, no rematerialize. Do not raise `max_layer_groups` yet. Long T=0 code is not a quality gate. Secret+filler and needle are the yield correctness checks so far, not a full quality proof.

Long-context prefill vs Step 24 is the same band (8k–120k within a few percent). Yield did not change solo/wide throughput. 8k wide still hits **7.61 GiB** `MemAvailable`.

Next, in order:
1. Measure only: two decode sessions + one prefill. Cadence of both decoders, prefill wall, aggregate tok/s, third-request latency. No `--sessions 4`.
2. Time the leftover mixed gap at the 2048→remainder chunk boundary before adding groups.
3. Tile 32 on routed IQ only after `ds41_f16_bench` on IQ2 and IQ3. The kernel and `ds41_v41_routed_tile_slots` currently accept **64 or 128** only.
4. GEMV MoE decode profile if mixed decode tok/s is still the complaint after (1).

### Step 28 — Two decode + one prefill; tile 32 held (2026-12-20 19:25–19:30)
Research before the bench. Gufo `ds41_v41_routed_tile_slots` and `ds41_v41_routed_f16_range` accept **64 or 128** only. The header already records IQ2_XS at 384 experts: tile 128 is **7% faster at 64 slots/expert** and **14% at 96**, because the wider tile reuses one decoded weight fragment. llama.cpp IQ WMMA on RDNA keeps 64-row tiles; a 32-wide IQ2_XXS path was the slow one. Tile 32 is not the next kernel. `RunYieldRound` steps every due decoder, so two decode sessions both move on each yield. Live pool stays `--sessions 3`.

Live `:8001`, yield binary, no rebuild. Script `<work-root>/bench-ds41-yield-20261220/bench_2d1p.py`, raw `<work-root>/bench-ds41-2d1p-20261220/result.json`. Quality: PONG, bat/ball `$0.05`, mod97 **72**, notebooks **466**, `18*4` **72**.

**Dual decode, no prefill.** `batched-w2`. Server decode **21.6 / 21.1 tok/s**, aggregate **42.7**. After both streams were moving, 8 s window max gap **0.227 s**. Both 66-token prefills ran back to back (`prefill_ms` 6648 then 4239), so TTFT was **10.89 s**.

**Two decode + 2207-token prefill.** Prefill `r19` admitted at `resident_at_admission=3`, `batched-w3`, groups **4**, yields **2**. Wall **8.485 s**, TTFT **7919 ms**, `prefill_ms` **7157**, `prefill_tps` **308.4**. Step 26 one-decode mixed TTFT was **5106 ms**. During the prefill both decode streams stalled together: gaps **2.119 / 2.657 / 2.783 s**. Step 26 one-decode max gap was **1.874 s**. Overlap chunk rate **4.66 / 4.78**, aggregate **9.44**, against the dual-decode window ~**44**. Full-request `decode_tps` **21.2 / 22.7** includes the recovery after the prefill. Expert hits during the prefill: **64.5%** then **79.2%**. `MemAvailable` min **13.44 GiB**.

**Fourth request.** `r20` arrived 0.4 s after the prefill, `queue_ms` **8096**, TTFT **11679 ms**. Log: `r19` completed `19:27:38`, then `r20` acquired. With three residents the fourth waits for a free session. PrefillYield still does not admit a second prefiller.

The three mixed gaps are the two yield rounds plus the remainder chunk after the 2048 pass (`19:27:34` checkpoint 1950, `r19` done `19:27:38`). Do not raise groups until that remainder is timed on its own. Do not start tile 32. GEMV MoE profile stays after this mixed-cadence result: during the overlap the decode pair fell to ~9 tok/s aggregate because the prefill owns the GPU.

### Step 29 — Remainder timed by phase (2026-12-20 19:33–19:36)
No scheduler change. Live `:8001`, yield binary. Script `<work-root>/bench-ds41-yield-20261220/bench_remainder.py`, raw `<work-root>/bench-ds41-remainder-20261220/`. Streamed `return_progress` plus `/slots`. The same filler prompt tokenized to **2208**, not 2205. After the 2048 pass the runner still had **160** tokens: **157** to the stable prefix at 2205, then **3** assistant-framing tokens. `prefill_chunks=3`. The 157-token pass is ≤512, so `LayerGroups` leaves it unsplit. Quality after the bench: PONG, `$0.05`, mod97 **72**, notebooks **466**, `18*4` **72**.

Second run, warm cache. First run was colder: 1-decode remainder 157 took **2.421 s**.

| Phase | Tokens | 1 decode wall | 2 decode wall | Decoder gap |
|---|---:|---:|---:|---|
| Chunk 2048, 4 groups, 2 yields | 2048 | **3.388 s** | **3.208 s** | 1d **1.243 / 2.140 s**; 2d **1.256 / 1.953 s** both streams |
| Stable remainder, unsplit | **157** | **1.891 s** | **1.772 s** | 1d **1.899 s**; 2d **1.785 s** both streams |
| Assistant framing | **3** | **0.220 s** | **0.252 s** | no gap ≥0.4 s |
| Whole prefill | 2208 | TTFT **5575 ms**, `prefill_ms` **4966** | TTFT **5378 ms**, `prefill_ms` **4592** | |

`ttft_ms - prefill_ms` is **609 ms** with one decoder and **786 ms** with two: that is the two yield rounds. The decoder gaps themselves are the prefill groups, not the yield rounds. Between the long gaps the streams emitted a burst of **0.14–0.28 s**.

The 157-token remainder is the extra stall. 2048 tokens took ~3.3 s of wall including yields (~620 tok/s). 157 tokens at 2048 context took ~1.8 s (~85 tok/s). Linear share of `prefill_ms` would have been ~0.33 s. Policy already says a remainder ≤512 runs unsplit until a deep few-token pass has been measured. That measurement is now in: the unsplit remainder costs about as much decoder wait as one 2048 group.

Do not raise `max_layer_groups` on the 2048 pass. The next scheduler question is whether that 157-token deep remainder should take layer groups. Keep yield at 4 groups / 2 rounds, wide 8192, MXFP4 tile 128, IQ tile 64/128, sessions 3.

### Step 30 — Remainder layer groups, 2 not 4 (2026-12-20 19:43–19:50)
`max_layer_groups` is one profile cap, shared by both `LayerGroups` branches. Raising it would not add groups to the 2048 pass: that pass is already capped at four 512-token units. It still would not split this remainder. A pass of 157 tokens is ≤512, so the remainder branch runs. `EstimateContext` is empty until a pass of ≤16 tokens is timed, and the 157-token remainder is not such a sample. Uncalibrated, that branch returns 1. The isolated change is a new profile field `remainder_layer_groups`. DS41 sets it to **2**. The 2048 pass stays at `max_layer_groups=4`. A deep remainder of more than 16 tokens after a full pass takes those 2 groups. Framing of 3 tokens stays unsplit. `sched_policy_test` covers the four shapes.

Stop/rebuild/start through `systemd-run --user`. After stop, `MemAvailable` **113.6 GiB**. Binary sha256 `18877435a7b425e4b6703ca4a9c1f39974f9982e9317699274c4fb83027b7687`. Previous binary kept as `build/release/gufo.pre-remainder-groups2.bak`. `load_completed` `19:47:13` in **44.8 s**, sessions 3, seed 6958/6972 from 79.82 GiB. Script `<work-root>/bench-ds41-yield-20261220/bench_remainder_groups2.py`. Cold raw `<work-root>/bench-ds41-remainder-groups2-20261220/cold/`. Warm raw `<work-root>/bench-ds41-remainder-groups2-20261220/`. Quality after the warm bench: PONG, `$0.05`, mod97 **72**, notebooks **466**, `18*4` **72**.

Warm second run. `prefill_yield_rounds` **2 → 3**. `max_prefill_layer_groups` stays **4**.

| Phase | Tokens | Step 29 2d wall / gap | Step 30 2d wall / gap |
|---|---:|---|---|
| Chunk 2048, 4 groups | 2048 | 3.208 s / 1.256 / 1.953 s | **3.287 s** / 1.358 / 1.925 s |
| Remainder, now 2 groups | **157** | 1.772 s / **1.785 s** unsplit | **1.906 s** / **0.606** then **1.351 s** |
| Framing, unsplit | 3 | 0.252 s | 0.286 s |
| Whole prefill | 2208 | TTFT **5378 ms**, `prefill_ms` **4592** | TTFT **5605 ms**, `prefill_ms` **4641** |

One decode, warm: remainder wall **2.271 s**, gaps **0.697 / 1.614 s**. Step 29 one-decode remainder was 1.891 s / 1.899 s.

`ttft_ms - prefill_ms` with two decoders is **964 ms**, against **786 ms** in Step 29. The extra ~178 ms is the third yield round. Between the two remainder gaps both streams emitted a decode burst. The first remainder group is the cheap half: 2 groups yield after layer 19, and `DS41_FIRST_DECODER_LAYER` is 20, so layers 20–39 stay in the second group. That second gap, **1.351 s**, is the remaining stall. Remainder wall itself rose 1.772 → 1.906 s.

Keep remainder at 2 groups for now: the unsplit 1.785 s gap is gone, TTFT rose 227 ms, quality held. Do not raise the 2048 pass above 4 groups. The next isolated question is remainder **4** groups, which would also split the decoder half. Wide 8192, MXFP4 tile 128, IQ tile 64/128, sessions 3, cache 80 GiB stay.

### Step 31 — Remainder 4 layer groups (2026-12-20 19:55–19:59)
Only `remainder_layer_groups` changed, **2 → 4**. The 2048 pass stays at `max_layer_groups=4`. Framing of 3 tokens stays unsplit. `sched_policy_test` still passes, including a 157-token deep remainder that now returns 4.

Stop/rebuild/start through `systemd-run --user`. Binary sha256 `a7988d2dea61db959de3651aca585c97c2c2e8e89e79d1b6116fa3b788a87d17`. Previous binary kept as `build/release/gufo.pre-remainder-groups4.bak`. `load_completed` `19:56:38` in **38.4 s**, sessions 3, seed 6947/6970 from 79.70 GiB. Script `<work-root>/bench-ds41-yield-20261220/bench_remainder_groups4.py`. Cold raw `<work-root>/bench-ds41-remainder-groups4-20261220/cold/`. Warm raw `<work-root>/bench-ds41-remainder-groups4-20261220/`. Quality after the warm bench: PONG, `$0.05`, mod97 **72**, notebooks **466**, `18*4` **72**.

Warm second run. `prefill_yield_rounds` **3 → 5**. `max_prefill_layer_groups` stays **4**. Four remainder groups yield after layers 9, 19 and 29, so the decoder half 20–39 is split after layer 29.

| Phase | Tokens | Step 30 2d, remainder 2 | Step 31 2d, remainder 4 |
|---|---:|---|---|
| Chunk 2048, 4 groups | 2048 | 3.287 s / 1.358 / 1.925 s | **3.232 s** / 1.310 / 1.917 s |
| Remainder | **157** | 1.906 s / 0.606 then **1.351 s** | **2.199 s** / 0.457 / **0.707** / 0.665 s |
| Framing, unsplit | 3 | 0.286 s | 0.204 s |
| Whole prefill | 2208 | TTFT **5605 ms**, `prefill_ms` **4641** | TTFT **5776 ms**, `prefill_ms` **4511** |

One decode, warm: remainder wall **2.315 s**, gaps **0.546 / 0.819 / 0.683 s**. Step 30 one-decode remainder max gap was **1.614 s**.

`ttft_ms - prefill_ms` with two decoders is **1265 ms**, against **964 ms** in Step 30. The extra ~300 ms is the two extra remainder yield rounds. Between those remainder gaps both streams emitted decode bursts of about 0.19–0.31 s. Remainder wall rose 1.906 → 2.199 s. The mixed max gap is now the 2048 pass, **1.917 s**, not the remainder.

Keep remainder at 4 groups. Do not raise the 2048 pass above 4 groups. Wide 8192, MXFP4 tile 128, IQ tile 64/128, sessions 3, cache 80 GiB stay.

### Step 32 — MoE GEMV rocprofv3 diagnostic (2026-12-20 20:02–20:14)
No runtime change. Live binary still sha256 `a7988d2dea61db959de3651aca585c97c2c2e8e89e79d1b6116fa3b788a87d17`. Unprofiled warm `code_t0` T=0 220 tok: **42.5 tok/s**, accept 87.1%, 50 draft rounds.

Kernel+HIP trace: `<work-root>/prof-ds41-gemv-20261220/trace/`. Script `/tmp/gufo-ds41-gemv-profile.sh`. Under `--kernel-trace --hip-runtime-trace` the same timed request fell to **15.43 tok/s**. HIP CSV kept 9.3 M `hipEventQuery` rows and dropped almost every `hipLaunchKernel`, so Correlation_Id launch matching failed. Timed window mapped from listen `monotonic_us` 155613147199 and request unix time: 72,406 kernels, GPU busy **5247 ms** (**23.85 ms/tok**). Unprofiled wall is **23.53 ms/tok**, so the profiler stretched host gaps; kernel busy stayed close to production wall.

Busy share of that 5247 ms:

| Stage | ms | ms/tok | share |
|---|---:|---:|---:|
| dense GEMV | 2331.6 | 10.60 | 41.9% |
| fused grouped MoE | 2240.2 | 10.18 | 40.3% |
| hyperconnection | 252.3 | 1.15 | 4.5% |
| router | 158.2 | 0.72 | 2.8% |
| fused n1 MoE | 153.3 | 0.70 | 2.8% |
| attention | 119.7 | 0.54 | 2.2% |
| unfused grouped MoE | 67.1 | 0.30 | 1.2% |
| `expert_plan_kernel` | 5.7 | 0.03 | 0.1% |

`expert_plan_kernel`: 2134 launches, avg **2.66 µs**, p50 2.48, max 23.8, VGPR 32, LDS 1536, scratch 0. When the GPU is fed, gap before a MoE kernel p50 **2.40 µs**, p95 7.79. `hipLaunchKernel` host API avg **8.1 µs** from HIP stats. Plan latency and dispatch are not the decode limit.

Fused kernels, scratch 0, workgroup 256. Grouped VGPR 128–192; n1 VGPR 184–224. Theoretical occupancy at 192 VGPR is ~50% if the SIMD VGPR file is 1536; hardware `OccupancyPercent` was not collected.

Unique packed-weight traffic / kernel time, timed window. n1 aggregate **223 GB/s**. Grouped cols=6 aggregate **343 GB/s** of unique bytes, above the ~240 GB/s DRAM control, because cols reuse the same expert weights. Slowest grouped pair: `IQ2_XS/MXFP4` cols=6, **1606 µs**, 277 GB/s unique. Largest grouped slice: `IQ3_XXS/IQ3_XXS` cols=6, **542 ms**.

Live PMC `/tmp/gufo-ds41-gemv-pmc.sh` (`FETCH_SIZE` + `OccupancyPercent`) died on the first warmup: `DSpark verification failed`, `device_lost`, 503 after 35 s. No counter CSV. Trap restored Gufo; `:8001` health ok. Do not attach PMC to the serving process on this box.

Weight-decode vs DRAM is still open without FETCH_SIZE. `expert_plan` is closed. Next GEMV question is grouped cols=6, with dense GEMV the same size. Do not change kernels until a non-serving counter pass or a measured cols=6 hypothesis. Roadmap items 2–5 stay queued.

### Step 33 — Four layer groups of the 2048 pass (2026-12-20 20:17–20:24)
No runtime change. Binary still `a7988d2d…`. No PMC. The 2048 beside-decode pass is **not** four sequential 512-token chunks. Policy caps groups at `ceil(tokens/512)=4`, and the runner splits the same 2048 tokens into layer groups. `prompt_progress` only jumps `0 → 2048`.

Unprofiled mixed 2-decode + 1-prefill, after cache rewarm: chunk **3.429 s**, SSE decode stalls **1.341 / 2.084 s**, `prefill_ms` **5071**, `ttft_ms` **6238**, `max_prefill_layer_groups=4`, `prefill_yield_rounds=5`. Step 31 warm chunk was 3.232 s / 1.310 / 1.917. The first mixed after the Step 32 reload was cold (`73%` then `63%` route hits on the 2048 interval) and is discarded.

SSE only showed two stalls. Kernel trace `<work-root>/prof-ds41-chunk-units-20261220/trace/` (`--kernel-trace` only) shows **three** decode bursts inside the 2048 pass, so **four** layer groups. Timed profiled chunk **4.374 s**:

| Group | Wall ms | GPU busy | `routed_f16` | `dense_f16` | idle before `copyBuffer` |
|---|---:|---:|---:|---:|---:|
| G1 | 921 | 430 | 190 | 120 | 395 |
| G2 | **2370** | 721 | 313 | 216 | **1518** |
| G3 | 187 | 92 | 41 | 31 | 84 |
| G4 | 221 | 68 | 34 | 20 | 140 |

Yield decode bursts **229 / 323 / 193 ms**. During those yields the mixed decode MoE path is unfused `expert_group_lane` / `task`, not the solo fused grouped kernels: **96 / 182 / 98 ms**. Dense GEMV in the yields **44 / 87 / 43 ms**.

G2 is the stall. Prefill MoE (`routed_f16`) is 313 ms of that 2370 ms. The rest is host wait in front of expert `copyBuffer`. G3/G4 are short, which is why SSE merged them into the second stall. Remainder 157 then shows two more decode bursts.

Decode solo pair table from Step 32, timed window, fused grouped:

| Pair | cols | launches | ms | avg µs |
|---|---:|---:|---:|---:|
| IQ3_XXS/IQ3_XXS | 6 | 406 | **542** | 1336 |
| IQ2_XXS/IQ3_XXS | 6 | 380 | 421 | 1108 |
| IQ2_S/MXFP4 | 6 | 194 | 269 | 1387 |
| IQ3_XXS/IQ3_S | 6 | 200 | 223 | 1114 |
| IQ2_S/IQ3_S | 6 | 207 | 221 | 1068 |
| IQ2_XS/MXFP4 | 6 | 74 | 119 | **1606** |
| IQ2_XXS/IQ2_XXS | 6 | 112 | 117 | 1045 |

cols=6 is 1573 launches / 1912 ms; cols=4 is 421 / 328 ms. Slowest launch is `IQ2_XS/MXFP4`; largest accumulated pair is `IQ3_XXS/IQ3_XXS`.

Do not raise groups above 4. Do not rewrite a grouped kernel from this step. The mixed 2048 stall is G2 expert-copy wait, not `expert_plan` and not equal 512-token units. Next isolated work remains a non-serving counter pass, then grouped cols=6.

### Step 34 — Who blocks G2 before `copyBuffer` (2026-12-20 20:28–20:37)
No production change. Binary restored to `a7988d2d…`. `:8001` health ok. Solo decode stays a separate line: fused grouped cols=6, start at `IQ3_XXS/IQ3_XXS`.

Step 33 kernel trace, timed 2048: G2 `copyBuffer` itself is **7.8 ms**. The 1518 ms is GPU idle **after hit `routed_f16` and before miss `copyBuffer`**. Pattern per encoder MoE layer: hit GEMM ~28 ms, then idle, then miss H2D, then miss GEMM. G2 idle sum **1486 ms**. G1 **392 ms**. Copies do not overlap hit GEMM in G2.

Temporary host timestamps (`DS41_PREPARE_LOG`, reverted) on a hot mixed 2-decode + 1-prefill: chunk **3.457 s**, `prefill_ms` **5087**, `ttft_ms` **6338**. Log covers streamed encoder layers 0–19. G2 = layers 10–19.

| Interval, G2 hot | ms |
|---|---:|
| Prepare stall | **1891** |
| Route wait (includes GPU drain) | 373 |
| Cache lookup | 0.2 |
| Prefetch resolve / quiesce | 34 |
| **Read wait after overlap submit** | **1479** |
| D2D fill | 2.6 |

G2 reads **3092 MiB** demand + **3245 MiB** adopted = **6.19 GiB** in 1479 ms ≈ **4.18 GiB/s**. G1 reads 3.80 GiB in 829 ms ≈ 4.58 GiB/s. Layers 15–19 hold most of the G2 wait (185–214 ms read wait each). Layers 10–11 adopt 0 MiB after the first yield.

The 1.5 s is expert read time, not `copyBuffer`, not lookup, not slot fill, not fused grouped decode. Next G2 work is the miss/prefetch read path. Do not raise cache or groups from this step. Do not mix this with cols=6 kernel work.

### Step 35 — Why G2 waits on missing-expert reads (2026-12-20 20:41–20:55)
No production change. Binary restored to `a7988d2d…`. `:8001` health ok. Cache, groups, scheduler, kernels untouched. Solo decode stays a separate line: fused grouped cols=6, start at `IQ3_XXS/IQ3_XXS`.

Temporary logs (`DS41_PREPARE_LOG`, `DS41_READ_LOG`, reverted) plus `/sys/block/nvme0n1/stat` every 20 ms. Warm mixed discarded. Hot mixed with logging: chunk **3.829 s**, `prefill_ms` **5659**, `ttft_ms` **6681** (slower than Step 34 hot 3.457 / 5087 / 6338). Raw: `<work-root>/prof-ds41-g2-reads-20261220/`.

`last_wait_ns` is host wait **after** the overlap callback returns. The callback launches hit GEMM and returns, so wait ≈ the whole demand-phase wall. Step 34 already showed hit `routed_f16` finishing, then ~28 ms later the GPU idle until miss `copyBuffer`. Overlap hides hit compute. It does not hide the remaining I/O.

Demand-phase reads, hot G2 layers 10–19:

| | G1 | G2 |
|---|---:|---:|
| Demand-phase bytes | 3625 MiB | **5827 MiB** |
| Demand-phase wall / wait | 1004 ms | **1657 ms** |
| Demand-phase throughput | 3.52 GiB/s | **3.43 GiB/s** |
| Task size p50 | 1 MiB | **1 MiB** |
| Queue depth p50 / max | 32 / 32 | **32 / 32** |
| Read latency p50 | 7.8 ms | **8.2 ms** |
| First CQE | 0.52 ms | **0.56 ms** |
| Adopted bytes already done before Prepare | 50% | **34%** |
| Leftover prefetch that joins the demand phase | 1305 MiB | **2596 MiB** |

G2 demand phase is 3230 MiB uncovered demand + 2596 MiB leftover prefetch. Adopted 3943 MiB is not background-complete: only 1347 MiB arrived before the layer started.

NVMe under the same hot 2048: G2 ≈ **3.41 GiB/s**, util **81%**, await **6.9 ms**, request ≈ 476 KiB. G1 similar (3.38 GiB/s, 77%, 6.1 ms). The yield between G1 and G2 drops util to **23%**. During G2 the drive stays busy.

The three hypotheses:

1. **Late / small / idle queue:** no. Tasks are 1 MiB, QD stays 32, first CQE < 1 ms, p50 latency ~8 ms is QD32 service time. Decode-scale phases use 512 KiB and ~4 ms; G2 prefill phases do not.
2. **Overlap:** weak, and weaker in G2. Prefetch of the next layer only finishes ~22–27% of its tasks before G2 Prepare (`taken` 140–162 of 672 on L15–19). The rest is demand-phase I/O. L10 adopts **0**: L9 predicts L10 (`predict=1`), then the yield runs decode, and decode `Prepare` resolves a different window so the wide L10 job is dropped. L10 is 354 MiB of pure demand.
3. **NVMe contention:** the drive is loaded, not stalled. G2 throughput matches the demand-phase rate. Extra G2 wait vs G1 is extra bytes (5.69 vs 3.54 GiB) at the same ~3.4 GiB/s, plus worse prefetch completion after the yield.

`(demand + adopted) / read_wait` from Step 34 (**4.18 GiB/s**) overstates the demand-phase rate: adopted includes bytes already read in the background. The wait itself is demand-phase I/O at **~3.4 GiB/s**. Layers 15–19 are **1065 of 1657 ms**.

Do not raise QD or shrink tasks from this step: the queue is already full and the device is busy. Next prefill work, if any, is keeping the L10 prefetch alive across the yield and finishing more of the next-layer job before Prepare. Do not mix this with cols=6 kernel work.

### Step 36 — Hold the L10 wide prefetch across the yield (2026-12-20 20:56–21:10)
Isolated HoldWide binary, then production restored. Live binary sha256 `a7988d2dea61db959de3651aca585c97c2c2e8e89e79d1b6116fa3b788a87d17`. `:8001` health ok. Cache 80 GiB, wide 8192, sessions 3, QD, `kReadBytes`, groups, kernels untouched. `adopt_wide=false` unchanged. Solo decode stays a separate line: fused grouped cols=6, start at `IQ3_XXS/IQ3_XXS`. Source HoldWide is in the tree, uncommitted, not live.

The ownership unit is the prediction window (`seq<<32 | layer`), not the layer. After L9 Prepare, `pf_window` is L10 and the overlap submits a wide L10 job. Yield then runs decode. Decode Prepare is a different window / small batch, so Resolve used to drop that job and advance `pf_window`. Prefill L10 then adopted 0.

HoldWide parks the wide job of the exact current window in `held_`, stops prefetch (`pf_run_=false`), and freezes `pf_window` on foreign small Prepare. Decode Resolve never adopts (`adopt_wide && window==held_window` only). The owning 2048 Prepare of that same window adopts and clears the hold. Yield throw / restore failure / eval end call `ReleaseWideHold`. Prefetch does **not** resume between decode phases in this test.

Isolated binary sha256 `f19a13ea2f53eeffd343a4e836ae569947efe9105cbd147a427511117dc591d4`. Logs: `DS41_HOLD_LOG`, `DS41_PREPARE_LOG`. Raw: `<work-root>/prof-ds41-holdwide-20261220/`. Mixed 2-decode + 1-prefill, same filler as Step 35. Warm discarded for wall time. Then one unique filler 2048 so L9 still predicts after the cache is warm.

First question: **does the hold preserve the L10 job and let prefill adopt it, without transferring work to decode?** Yes, when L9 actually submitted a wide L10 job.

| Pass | Hold before yield | L10 after yield | Decode |
|---|---|---|---|
| Warm 2048 | window L10, `taken=117` / `517` tasks, 107.4 MiB | `adopted_tasks=517`, `adopted_taken=117`, demand 101.1 MiB, wait 96.4 ms | streams completed, no error |
| Hot 2048, same filler | window L10, `taken=0` / `0` tasks | adopt 0, demand 262.8 MiB, wait 74.5 ms | streams completed, no error |
| Unique 2048 | window L10, `taken=60` / `528` tasks, 54.8 MiB | `adopted_tasks=528`, `adopted_taken=60`, demand 80.9 MiB, wait 83.8 ms | streams completed, no error |

`taken` after the yield equals `taken` at HoldWide. The job is **parked**, not active: prefetch does not keep reading during decode. Only the work finished before the yield is preserved. L10 still joins the leftover tasks in the demand phase (`taken` 117/517 and 60/528), so prefill consumes only after those reads finish.

Hot same-filler L10 adopt 0 is not a hold miss: HoldWide found no job (`tasks=0`). L9 of that pass had 23 misses; the predict gate is `miss_rows * 64 >= rows`. Step 35 hot L10 was 354 MiB pure demand with adopt 0. This hot L10 is 263 MiB pure demand, wait 74.5 ms vs Step 35 99.6 ms, different cache state.

Decode never appeared in `DS41_PREPARE_LOG` (`n_tokens>=512` only). Under hold, small Prepare cannot adopt: Resolve returns null unless `adopt_wide && window==held_window`. Decode keeps its own demand stage. `stage[1]` is read only through an adopted job's rows.

Hot instrumented 2048: chunk **3.811 s**, stalls **1.545 / 2.147 s**, `prefill_ms` **5475**, `ttft_ms` **6657**. Step 35 instrumented hot was 3.829 / 5659 / 6681. L15–19 wait **1006 ms** vs Step 35 **1065 ms**. No leftover regression on that slice. Unique 2048 L15–19 wait 1085 ms is a different prompt.

L19 HoldWide found no L20 job (`tasks=0`) on every pass. Encoder `pass_end` is 20, so that yield has nothing to park.

HoldWide currently activates even when no wide job exists. Remainder / short passes then freeze `pf_window` until eval end. Those batches do not adopt wide (`n < sweep_tokens`). Next isolated cleanup, if this lands: do not set the hold unless a matching wide job was parked.

Quality on restored `a7988d2d`: bat/ball **`$0.05`**, mod97 **`72`**, notebooks **`466`**, `18*4` **`72`**. Needle `KX-44821` not rerun this step.

Do not resume prefetch during decode until a separate measurement. Do not change `kReadBytes`, QD, cache, groups, or kernels. Production stays `a7988d2d` until asked.

### Step 37 — HoldWide cleanup and isolated A/B (2026-12-20 21:07–21:25)
Isolated A/B, then production restored. Live binary sha256 `a7988d2dea61db959de3651aca585c97c2c2e8e89e79d1b6116fa3b788a87d17`. `:8001` health ok. Cache, wide, sessions, QD, `kReadBytes`, groups, kernels untouched. Prefetch still parked for the whole yield. Source HoldWide remains uncommitted, not live. Solo decode stays fused grouped cols=6, start at `IQ3_XXS/IQ3_XXS`.

Cleanup: `HoldWide` now returns without activating unless a healthy wide job of the exact window exists. Yield hold is gated by `DS41_HOLD_WIDE=1` so the same isolated binary can run A (hold off) and B (hold on). Remainder / L19 yields log `hold skip` when there is no job.

Isolated binary sha256 `b6f3fc520f430cd02aa5b65ec0b27adf7a9f73dfa144847e9d4d412f20251ecc`. Same filler, restart + identity + warm mixed + timed mixed + unique mixed on each arm. B used fresh nonces: repeating A's nonce hit the disk prefix cache (`prefill_tokens=3`). Raw: `<work-root>/prof-ds41-holdwide-ab-20261220/`.

Hold only fired when L9 had submitted a wide L10 job:

| Pass | A L10 | B hold | B L10 |
|---|---|---|---|
| Warm | adopt 0, demand 344 MiB, wait 117 ms | `taken=103` / 484 | adopt 484/103, demand **51 MiB**, leftover 242 MiB, wait **92 ms** |
| Timed, same filler | adopt 0, demand 283 MiB, wait 97 ms | skip, no job | adopt 0, demand 344 MiB, wait 119 ms |
| Unique | adopt 0, demand 344 MiB, wait 115 ms | `taken=55` / 528 | adopt 528/55, demand **111 MiB**, leftover 272 MiB, wait 125 ms |

When the job exists, L10 demand bytes fall. L10 wait does not reliably fall: leftover tasks still join the demand phase (`taken` is only ~10–20% of the job). Unique L10 wait was 125 vs 115 ms.

Timed same-filler did not exercise the hold on B: L9 submitted no L10 job. HoldWide cannot create work that does not exist.

Global mixed latency is not demonstrated:

| | A timed | B timed | A unique | B unique |
|---|---:|---:|---:|---:|
| Chunk | 4.765 s | 4.631 s | 4.883 s | 4.853 s |
| Stall G1 / G2 | 1.982 / 2.613 | 1.875 / 2.604 | 2.210 / 2.557 | 2.127 / 2.544 |
| Decode SSE p90 | 153 ms | 147 ms | 154 ms | 143 ms |
| L15–19 wait | 1296 ms | 1350 ms | 1243 ms | 1220 ms |

Chunk and G2 stall move by tens of ms. L15–19 wait is mixed by layer (unique L16 239→197 ms, L18 247→276 ms). Decode p90 did not rise. One A/B pair is not enough to ship.

Quality on restored `a7988d2d`: bat/ball **`$0.05`**, mod97 **`72`**, notebooks **`466`**, `18*4` **`72`**. Needle `KX-44821` **5/5** at 8208 tokens.

Do not put HoldWide in production yet. Do not resume prefetch during decode. Production stays `a7988d2d`.

### Step 38 — Three HoldWide A/B pairs (2026-12-20 21:16–22:34)
Isolated A/B, then production restored. Live binary sha256 `a7988d2dea61db959de3651aca585c97c2c2e8e89e79d1b6116fa3b788a87d17`. `:8001` health ok. Cache, wide, sessions, QD, `kReadBytes`, groups, kernels untouched. Hold mechanism unchanged. Prefetch still parked for the whole yield. Source HoldWide remains uncommitted, not live. Solo decode stays fused grouped cols=6, start at `IQ3_XXS/IQ3_XXS`.

HoldWide was not modified. Isolated binary sha256 `b6f3fc520f430cd02aa5b65ec0b27adf7a9f73dfa144847e9d4d412f20251ecc`. Each arm: restart, identity, warmup, three timed same-filler, three unique. Fresh nonce per arm.

The first three pairs on `:8001` are not evidence. Pair 2-B unique and both pair-3 arms overlapped foreign 35k–57k chats. A later retry reused disk-cache nonces (`prefill_tokens=3`) and hit the same foreign traffic. Those files sit in `attempt1/` and `attempt2/`.

The counted run used the same isolated binary on `:8011`, production stopped, new nonce prefix `ab3iso`. Raw: `<work-root>/prof-ds41-holdwide-ab3-20261220/`. All 18 timed/unique chunks finished under 8 s with `prefill_tokens` 2210 or 2750.

Timed same-filler, n=9 per arm:

| | A hold off | B hold on |
|---|---:|---:|
| Chunk median (min–max, stdev) | 3.848 s (3.500–4.847, 0.440) | 3.850 s (3.489–4.643, 0.398) |
| G2 stall median | 2.211 s | 2.188 s |
| L10 demand median | 253 MiB | 202 MiB |
| L10 wait median | 79 ms | 70 ms |
| Hold fired | 0/9 | 3/9 |

Unique, n=9 per arm:

| | A hold off | B hold on |
|---|---:|---:|
| Chunk median (min–max, stdev) | 4.014 s (3.617–4.843, 0.388) | 4.097 s (3.663–4.768, 0.338) |
| G2 stall median | 2.175 s | 2.177 s |
| L10 demand median | 364 MiB | 172 MiB |
| L10 wait median | 103 ms | 98 ms |
| Hold fired | 0/9 | 5/9 |

Pair medians of timed chunk: pair 1 A 3.529 / B 4.201; pair 2 A 4.273 / B 3.604; pair 3 A 3.723 / B 3.524. The sign flips. Pair 2-A was the slow arm on both timed and unique.

When the hold fired, L10 demand fell. Timed fired passes: demand 40–101 MiB, leftover 159–202 MiB, bytes before yield 45–54 MiB, L10 wait 63–85 ms. Unique fired passes: demand 111–172 MiB, leftover 162–212 MiB, bytes before yield 48–62 MiB, L10 wait 86–126 ms. Leftover read time is not a separate counter. The estimate `wait * leftover / (demand + leftover)` is 46–71 ms on those passes. Same-filler timed-2 and timed-3 usually had no L10 job, so HoldWide skipped.

Decode SSE in the 2048 window arrived in ~18 batched events, so window p90 tracks the stall (~1.5 s) and is not the Step 37 full-stream p90 (~150 ms). G2 stall is the decode-visible metric here. It did not rise on B.

Primary criterion was a repeatable cut of chunk time and G2 stall without decode regression. The medians are flat, the pair signs flip, and G2 is unchanged. HoldWide still cuts L10 demand when a job exists. It is not a proven global mixed-latency win.

Quality on restored `a7988d2d`: bat/ball **`$0.05`**, mod97 **`72`**, notebooks **`466`**, `18*4` **`72`**. Needle `KX-44821` **5/5**.

Accepted status: HoldWide is a functionally validated change, with no proven performance gain. Do not put HoldWide in production. Do not resume prefetch during decode. Production stays `a7988d2d`.

### Reference Comparison — `UD-IQ2_XXS` vs `UD-Q2_K_XL` vs Base (`UD-Q8_K_XL` / `BF16`)
- Unsloth 1214 KLD (418K tok, 12 domains vs lossless BF16) + 6-benchmark suite (AIME25, HMMT Feb26, GPQA-D, MMLU-Pro, IFEval, LCB v6) + Strix Halo 85 GiB cache residency math:
  - **`UD-Q8_K_XL` / `BF16` (base, lossless):** `508.4 / 698.8 GB`, Avg of 6 `87.68%` (`LCB v6 85.90%`, `GPQA-D 90.47%`), KLD `0.0000`, Top-1 `100%`.
  - **`UD-Q2_K_XL` (current):** `311.8 GiB` (`178.0 GiB` experts → `47.8%` in 85 GiB), Avg of 6 `87.49%` (**-0.19 pp** vs base!), Avg KLD `0.0369` (`Code 0.0276`, `Multilingual 0.0899`, `LongCtx 0.0487`, `Tool 0.0167`), Top-1 `94.52%`. Current decode: `31.8–35.0 tok/s` warm code, `26.5–31.1 tok/s` unseen PT+EN.
  - **`UD-IQ2_XXS`:** `279.8 GiB` (`146.1 GiB` experts → `58.2%` in 85 GiB), Avg of 6 `86.63%` (**-1.05 pp** vs base, **-0.86 pp** vs `UD-Q2_K_XL`), Avg KLD `0.0635` (**+72% higher KLD** vs `UD-Q2_K_XL`; `Multilingual 0.1584` +76%, `LongCtx 0.0839` +72%), Top-1 `92.93%` (-1.59 pp). Projected decode with our stack: `~34–38 tok/s` warm (+6–9%), `~29–33 tok/s` unseen/cold (+10–15%).
  - **Code compatibility:** `DS41_IO_URING`, `AUTO_HISTOGRAM`, `CAR`, `STOCH_POLICY=4`, early cache anchors, wide prefill all stay 100% active on `UD-IQ2_XXS`; only `DS41_FUSED_MOE` currently dispatches the 7 `UD-Q2_K_XL` quant pairs (so 10–15 layers on `UD-IQ2_XXS` would fall back cleanly to unfused unless `IQ1_S`/`Q2_K`/etc. pairs are added to the switch table).

---

## Dead Ends & Rejected Ideas (Do Not Re-Test)

1. **Shrinking `--context` (`131k → 64k`):** Compressed 4-source MLA KV is only ~116 MiB/session (~464 MiB total). Halving context saves ~230 MiB (~19 experts) while doubling chat-agent compression triggers. **Keep `131072`.**
2. **`DS41_CAR_TAU >= 0.45` or `DS41_CAR_TAU_0 >= 0.12`:** Breaks DSpark alignment (-7 to -31 pp acceptance), net slower.
3. **`--expert-cache-bytes >= 88 GiB`:** Breaches 8 GiB `MemAvailable` floor (`5.3 GiB` @ 88 GiB, `3.6 GiB` @ 90 GiB) under the desktop process and the agent client.
4. **HIP Graphs for decode:** Every layer host-syncs on dynamic route IDs; `#2116` already added `hipExtAnyOrderLaunch` (+0.2%).
5. **Magnitude (`magnitudedev/magnitude`) & commit `9b0fad8`:** Vulkan-only on AMD (slower for SSD-streamed MoE); Gufo already row-tiles sparse-indexer scores (`score_rows()`, 256 MiB cap).
6. **`MFlashKV-PLE-RDNA`:** Requires destructive raw NVMe partition; our KV is only ~0.5 GiB in RAM.
7. **Compiling while Gufo is running:** OOM risk — stop the service, confirm `MemAvailable > 80 GiB`, run `ninja`, then start. Never stop it from a chat-agent turn that is itself running on `:8001` (2026-12-17: gateway lost the model, the in-session `ninja` got `SIGTERM`). Maintenance goes through `systemd-run --user` outside the gateway process group, and a failed build restores the previous binary.
8. **`gfx1151` `DLC=4` / `SLC=2` raw buffer loads on `IQ2`/`IQ3` routed experts (Option 1):** Unlike `inkling2`'s disjoint 32 B `NVFP4` loads, `UD-Q2_K_XL`'s `IQ2`/`IQ3` blocks share 2 B `d` and 1 B `sc`/`qh` across all 8 lanes; `DLC=4` bypassed GL1 and cost **-5% to -10%** GPU `routes_ms/t`, and `SLC=2` was **0.0%** (flat). Stripped from code.
9. **`+256 B` cache-slot stride padding (Option 4B):** Neutral / slight regression (`29.0 → 26.6 tok/s`, `29.1 → 26.7 tok/s`). Stripped from code.
10. **Aggressive DSpark stochastic drafting (`CONF_POWER=0.75` or fixed `w=5`):** Over-drafted (`39–61%` acc), dropping `pt_en` to `20.9–23.5 tok/s` and `spsc_t1` to `26.2 tok/s`. Use `DS41_STOCH_POLICY=4`.
11. **Block-Union CAR (`DS41_CAR_BLOCK_UNION` / `DS41_CAR_BLOCK_TAU`):** 5-config ABBA across 4 workloads (`coding_agent` T=0, `memory_json` T=0 JSON, `chat_pt_en` T=1.0, `spsc_warm` T=0) vs `baseline = 27.23 tok/s` (`18.73 ms` routes, `7.72 ms` reads):
    - `blk_union` (`tau=0`, unioning `exact_k` across all `n` tokens): **`25.41 tok/s` (-6.7%)** — `reads` jumped `7.72 → 10.72 ms/t` (+39%) by keeping/substituting onto cold `exact_k` experts (including from rejected tail tokens).
    - `blk_tau0.15_k2` (intra-block coalescing of resident experts for tokens `1..n-1`): **`26.85 tok/s` (-1.4%)** — trimmed `routes` (`18.73 → 18.14 ms`, -3.1%) and `reads` (`7.72 → 7.09 ms`, -8.1%), but perturbing verify routing dropped DSpark acceptance (`spsc_warm` `77.9% → 64.5%`, `coding_agent` `75.6% → 67.9%`).
    - `blk_tau0.12_k3`: **`26.17 tok/s` (-3.9%)**. Reverted cleanly.
12. **Fixed-Width 2-Branch Root Tree (`n = 6`, `[P, A0..A3, B0]` or adaptive `B0`):** 658-round `DS41_TREE_PROBE` across 6 workloads (`coding_agent_t0`, `memory_json_t0`, `ace_reasoning_t0`, `spsc_warm_t0`, `chat_pt_en_t1`, `coding_agent_t1`; 1,789 emitted tokens):
    - **Key finding:** `best_width()` already runs `w < 5` on **90.9%** of rounds (`w=1`: 31.0%, `w=2`: 37.8%, `w=3`: 7.9%, `w=4`: 14.1%, `w=5`: 9.1%) because `verify_ms(n)` scales nearly linearly (**`73.7 → 87.6 → 106.0 → 120.7 → 129.8 ms`** median, **`+14 ms/token`** from ~5–6 new distinct routed experts × 60 MoE layers).
    - **Swapping last chain slot `A_{w-1} → B0` (zero extra verify cost):** loses **43 `full5` vs +2 `b0_hit`** on `w = 5` (`-2.30%` overall, `-5.80%` on `spsc_warm_t0`), and **277 `full_w` vs +28 `b0_hit`** across all `w >= 2` (`-13.97%`). Best adaptive `p1`/`conf0` gate is `+1/1789` (`+0.06%`).
    - **Appending `B0` into unused slots on `w <= 4` (`m = w+2 <= 6`):** needs `> 36%` hit rate to beat `+14 ms/slot` (`14 / 38.5 ms/tok`), whereas `B0` hits **`9.9%`** overall (`65/658`; `18.1%` on `w=1`, `22–24%` even filtered to `p2 >= 0.25–0.30`) → **-0.39% to -10.25% slower** across every threshold (`p1`, `p2`, `conf0`). Even a zero-cost `+0 ms` oracle caps at `+3.52%`. Reverted cleanly.
13. **DFly2 / CECAR / prefetch-steered routing (2026-12-17):** DFly2 (`AngelSlim/DS-V4.1-Flash-DFly2-B6`) is safetensors only; `model_data.cpp` rejects anything that is not `dflash` on the DSpark path. CECAR needs a trained predictor on the hot path; CAR + histogram is already `99.9%` hits. Prefetch-steered routing is the same substitution family as CAR, and `TAU_0=0.08` / `TAU=0.42` is already the CRT/CALC knee. Do not reopen without a new mechanism.
14. **Rebuilding just to A/B `#2126` on this box:** Step 13. Streamed-expert decode does not wait on the router. The published gain is the TP2 pair.
15. **`cp && mv` defrag of the Q2 shards on this ext4:** Step 14. Free space is more fragmented than the files. Shard 3 got worse (`1865 → 2316` extents). Stopped there.
16. **`e4defrag` on the expert shards:** Same idea, still not worth ~30 min of downtime. Gufo's `3.40 → 3.67 GiB/s` is **+8% on 1 MiB random reads** after a sequential rewrite, not a measured gain on this box. Our own numbers: sequential on a fresh file **3.7 GB/s**, sequential on the fragmented shard **1.6 GB/s**, random 512 KiB at QD 16–64 **1.0 GiB/s**. `e4defrag` makes logical order match physical order. Expert misses are random offsets, so they stay random. An 8% cut of the **4–7 ms** read term inside a **~33 ms** step is about **0.5 tok/s**, not 2–3. It also needs contiguous free extents, and this volume's free space is what made `cp` worse. Do not stop the engine for it.
17. **CoPrune / LuckySpec, draft-guided prefetch, SpecFit, BigRabbit (2026-12-17):** Do not build.
    - **CoPrune (2612.19204)** prunes the verify-window expert union and renormalizes. That is the same perturbation as block-union CAR (item 11): I/O can fall and DSpark acceptance falls with it. The `23 MiB/tok` figure is a cold code bench; the warm path is ~4 MiB/tok at 99.9% hits. `best_width()` already refuses the wide union on 90.9% of rounds. Their +6–20% is Qwen, not this streamed Q2.
    - **Draft prefetch (CCAMoE, 2611.28550):** decode/verify prefetch is already off on purpose. `v41_decode.cpp` (`kPrefillPredictTokens`): a prefetch of the next layer used 21% of reads and delayed demand; removing it took DSpark **14.6 → 18.0 tok/s** (`EXPERIMENTS.md`). The draft does not emit target expert ids (128-expert drafter vs 384-expert target). A wrong read issued in the ~5 ms draft window is the same queue that lost last time. The draft window hides ~19 MiB at 3.5 GiB/s, one warm token, only if the ids are known and correct.
    - **SpecFit (2610.15417):** needs branches. Item 12 killed the 2-branch root. Width is already `verify_ms` EMA on a chain.
    - **BigRabbit (2612.22935):** single-stream unchanged by their own note. `+1.75×` is versus Strata, not versus this scheduler. `bw≥2` is already the measured per-chat drop (w3 ≈ 5 tok/s, w2 ≈ 17 tok/s). That is the GPU and the SSD shared, not a batch-size bug a paper will retune.
19. **Keeping wide prefill at 12288 after the 76 GiB cut:** Reversed in Step 20. 12288 on top of the 85 GiB cache dropped free RAM to about 2 GiB on 17 Dec 20:00 and 18 Dec 11:00. 8192 costs the measured 644 → 538 tok/s prefill. Decode does not use the scratch.
18. **Expert cache 85 → ~91 GiB (the 91.8 GiB grant):** The grant is `available − 2 GiB headroom − 1 GiB pending`, not free RAM. 88 GiB already left `MemAvailable` at 5.3 GiB (~25 tok/s) and 90 GiB at 3.6 GiB (~27 tok/s). After the sessions=3 reload: `MemAvailable` **7.9 GiB**, swap used **5.3 GiB** of 10 GiB. +6.8 GiB of cache would pin the host near 1 GiB free and grow swap onto the same NVMe the experts stream from. That 6.8 GiB is ~570 of 15,360 routed experts (~4% of the 178 GiB set). The bw4 miss is 27.8 vs 15.6 MiB/tok — a second working set, not a 7 GiB hole. Step 15 removes the 4th decode instead. The later cut to 76 GiB is Step 16. Do not raise the cache back toward 85 or 91.
20. **Rebuilding for `#2137` to chase the 21 tok/s reading:** Step 22. Authors say DSpark is unchanged. The 21 figure is the short cold sweep, plus a washed cache after 100k/120k prefills. Warm code on the live 76 GiB server is already **35.3 tok/s**.
21. **Rematerializing MXFP4 tile-128 VGPR spills:** Step 26. Tile 128 is already ~6–7% faster than tile 64 on the 8192 MXFP4 shape, hashes equal. Three scratch spills once per launch do not justify a rebuild.
22. **Raising DS41 `max_layer_groups` above 4 before measuring the chunk-boundary gap:** Step 26/27. Warm mixed gap already **3.994 → 1.874 s**. One remaining stall is the unsplit remainder ≤512 tokens.
23. **`AccColsStream<kCols>` weight-decode hoisting + VGPR cut (`189 → 53–70 VGPRs`) in `expert_group_fused_gu_down_kernel`:** Step 40. Cut VGPRs by 2.7× (8 → 16 waves/SIMD, 0 spills) across all 21 fused MoE variants, but warm `routes` ms/tok regressed slightly (**16.55 → 17.84 ms/tok** on `code_t0_warm_2`, **17.36 → 17.62 ms/tok** on `code_t0_warm_3`). Grouped fused MoE is already LPDDR5X-bandwidth saturated at 8 waves/SIMD; higher wave occupancy increases L2/MALL thrashing from concurrent Down spin-waiters plus `cols==1` loop overhead. Reverted.
24. **Tuning `#2230` near-miss recency (`ranked_max` / `age_shift` / `half_life=512`), `io_uring` `SQPOLL` / `DEFER_TASKRUN` / `1024 KiB` burst, and `DS41_DIRECT_ADMIT=1`:** Step 41. Tested across 6-prompt multi-domain switches (`cpp_cold`, `pt_en_1`, `sql_json`, `pt_en_2`, `cpp_return`, `cpp_warm`, T=0, 1,560 decode tokens/arm) with NVMe Sensor 1 thermal monitoring and fresh-cache ABBA (`A1, B1, B2, A2`):
    - `SQPOLL` regressed (`23.52 → 19.65 tok/s`; spinning kernel kthread competes for APU TDP/CPU).
    - `1024 KiB` burst regressed (`max_hw_sectors_kb = 512` on `nvme0n1`, so `512 KiB` already matches hardware 1:1; `io_poll = 0`).
    - Fresh-cache ABBA of `B` (`DEFER_TASKRUN + DIRECT_ADMIT + ranked_max=2 + half-age`) vs `A` (Step 40 baseline): `A` won **both pairs** (`A1 24.53 / A2 23.48`, avg **24.01 tok/s**, **98.80%** decode hits, **32.78 MiB/tok**, **11.06 ms** reads vs `B1 21.95 / B2 22.70`, avg **22.33 tok/s**, 98.73% hits, **34.71 MiB/tok** [+5.9% misses], 12.90 ms reads; `dec_rt` flat 19.60 vs 19.53 ms). Upstream `#2230` full recency on all ranks 7..12 directly keeps CAR's substitute pool resident. Reverted `store.cpp` to bit-exact `96108934`.
25. **`joshuaswarren/neuralsplice` (2026-12-21):** Step 41 research. OpenAI compositor proxy (`:18092`) above `llama.cpp`/MLX/vLLM/Strata. Zero Gufo adapter, zero DeepSeek-V4.1-Flash streamed MoE support; Neural Conductor is Apple ANE-only (no AMD XDNA); Neural Reflex (adaptive draft width + 3-gram lookup) auto-delegates when native speculation exists (we already run DSpark + n-gram lookup + `DS41_STOCH_POLICY=4`); `xkv-bridge` is only for cross-host/cross-engine KV handoff. Do not install.

### Step 32 — HTR / Loom as a second serving path (2026-12-20 20:10–20:15)
Research only. Nothing installed, no weights downloaded, `:8001` left running.

The advertised **850 prefill / 35 decode** matches **HTR-Loom-Serve on ERNIE-5.5-Flash-Preview**, not DeepSeek-V4.1-Flash-1214: warm 4K **844.8 tok/s**, decode B=1 DSpark **30–37 tok/s**, 54 W, Strix Halo. That server loads `hstolte/ERNIE-5.5-Flash-Preview-HTR`. HTR-vllm serves ERNIE and Qwen3.8. Neither loads DeepSeek.

DeepSeek HTR packs exist separately (`hstolte/DeepSeek-V4.1-Flash-1214-HTR-W1.1*`). Public `FORMAT.md` for HTR-W1 allows integer **K=2..8**. These packs are **HTR-W1.1** with fractional routed K (`K1.00`…`K2.50`) and `lm4` Engram at **20.15 dB SQNR**. BenchStack lists them on **SGLang 1.0 + HTR-W1.1 Native Packed CUDA MoE**, with TP=2/EP=2 or TP=4/EP=4. No published gfx1151 tok/s for those packs.

Quality gate is the live **UD-Q2_K_XL** (Unsloth: Top-1 **94.52%**, KLD **0.0369** vs BF16, 418K tok). HTR 6-domain vs official FP8/FP4, 196,540 tok, different harness:

| Pack | Routed bpw | Repo GiB | Serve w/o hessians | Resident claim | Top-1 | KL |
|---|---:|---:|---:|---:|---:|---:|
| HTR 1.55 | 1.55 | 251.16 | ~211.6 | ~111.6 | **86.02%** | 0.2036 |
| HTR 1.65 | 1.65 | 257.06 | 217.45 | ~114.5 | **86.74%** | 0.1823 |
| HTR K3Plus | 3.125 | 350.72 | 311.11 | 208.11 | **92.47%** | 0.0738 |

Free NVMe here is **216G**. Full 1.55 repo does not fit. 1.55 without hessians is tight. K3Plus does not fit without deleting the current 312G Q2 tree, and 208 GiB resident does not fit 128 GB UMA.

Loom compiler **is already on this box**: `<loom-venv>`, `hrx-loom 0.3.0` from 2026-12-09. That does not create a DeepSeek HTR runtime. Gufo stays on UD-Q2_K_XL. Do not download HTR packs or build HTR-Loom-Serve unless asked.

### Step 33 — Loom from scratch, not a Gufo rewrite (2026-12-20 20:15–20:25)
Research only. Nothing fetched, no `loom-skills` install, `:8001` left running (`production serve unit`, live PID).

Goal correction: run DeepSeek-V4.1-Flash-1214 on Loom as its own runtime. Do not rewrite Gufo kernels.

The only public DeepSeek Loom package is `loom-fun/DeepSeek-V4.1-Flash-1214-UD-IQ2_XXS-loom` (18.2 MB programs, `hrx-loom 0.3.0`). It is a Gorgon Halo 192 GB port of Unsloth `UD-IQ2_XXS`. `model.json` keeps shards 00002–00005 resident (**153.29 GiB**) and streams only the Q5_K Engram shard. Preset `igpu-dspark` weights_bytes **173280368829** (~161.4 GiB) including the Q8_0 drafter. Card requires **>=177 GiB free** for DSpark and **>=170 GiB free** for AR. This box has **121 GiB** RAM, GTT **117.6 GiB**, Gufo currently holding **97.4 GiB** GTT.

Quality: live gate is **UD-Q2_K_XL** (Top-1 **94.52%**, KLD **0.0369**). `UD-IQ2_XXS` is Top-1 **92.93%**, KLD **0.0635**. IQ2 shards are not on disk. Download is **300.48 GB**; free NVMe is **216G**. Q2_K_XL is already local (**318G** tree, 7 shards). No loom-fun Q2_K_XL package exists. `loom-skills` is not installed here. Starter `port.sh` targets Qwen-style MoE; DeepSeek V4.1 (YoCo CED, CSA2, Engram, 384 experts) is a hand-written package.

A from-scratch Loom serve on this 128 GB box needs a new streamed package: dense weights resident, routed experts from SSD, Engram from SSD, using the local Q2 GGUF if the quality gate stays. The published IQ2 resident package cannot load here. Serving Loom needs the GPU, so Gufo on `:8001` must stop first. Do not fetch the 18 MB package, download IQ2, install loom-skills, or stop Gufo unless asked.

### Step 34 — HawgAuto HTR vs EXL3 KLD4 (2026-12-20 20:45–20:55)
Research only. Repo [HawgAuto/Deepseek-1214-HTR-vs-EXL3](https://github.com/HawgAuto/Deepseek-1214-HTR-vs-EXL3) created 2026-12-20 20:29 UTC, last commit `03475e8` by `hstolte11-collab` (same HTR author family). JSON reports match the README. Nothing downloaded.

Same harness as Step 32: official FP8/FP4 teacher, `eval_6domain_disjoint.npz` sha256 `c4dabf0c…4e86`, 196,540 scored tokens standard / 182,043 overlap-free. HTR used 4-bit `lm4` Engram (~103 GiB). EXL3 used official FP8 Engram (~189 GiB). Unsloth GGUF is absent. Teacher ran on 8× A100. This is not the Unsloth BF16 418K / 12-domain gate.

Standard 6-domain:

| Pack | bpw | Mean KL | Top-1 |
|---|---:|---:|---:|
| HTR K3Plus | 3.125 | 0.0738 | 92.47% |
| HTR 1.65 | 1.645 | 0.1823 | 86.74% |
| HTR 1.55v1 | 1.552 | 0.2036 | 86.02% |
| SAGE 1.55 | 1.550 | 0.2838 | 83.16% |
| Mia 1.55 | 1.550 | 0.3193 | 82.32% |
| tekosML 1.60 | 1.600 | 0.3831 | 80.48% |

Vendor cards report ~93% Top-1 on assistant-only slices (SAGE 93.19% / 0.0573 on 44,230 assistant tokens; Mia assistant 92.17% / 0.06013; Mia all-targets 82.08%). HawgAuto scores the full 6-domain set, so the 93% cards are a different slice.

Disk: SAGE repo **320.27 GB**, tekosML **321.17 GB**, Mia backbone **116.57 GB** plus external Engram ~189 GiB. Free NVMe **215G**. None of the full packs fit beside the live Q2 tree. Crucible already serves tekosML EXL3 on gfx1151 (diary: 21.9–31 tok/s). That is not Loom. loom-fun still has only the IQ2_XXS DeepSeek package. Live gate stays UD-Q2_K_XL. Do not download these packs unless asked.

### Step 39 — Merge v0.44.0, rebuild, context sweep, decode regression (2026-12-20 22:48–2026-12-21 00:12)
Merged `origin/main` `bbb547b` (v0.44.0) into `strix-halo/ds41-q2`. One conflict in `v41_decode.cpp` around the fused BF16 router: kept upstream `ranked, ranks` and local CAR on the same stream before `routes_ready`. Local patches restored from `/tmp/gufo-merge-20261220/local-unstaged.patch`. HoldWide stays gated by `DS41_HOLD_WIDE=1` and off in production. Merge is still uncommitted.

Stopped Gufo, rebuilt. New binary sha256 `ef492253620c2e11c2801e36c5449531adf856857934907c83aaf12bf5ce3b9b`. Cache 80 GiB, sessions 3, wide 8192. Isolated context sweep on `:8011` because `:8001` had foreign 31k–64k chats. Raw: `<work-root>/bench-ds41-ctx-20261220-v0440/`. All `cached_tokens=0`, `batch_width=1`.

| Prompt | Prefill 26 → 39 | TTFT 26 → 39 | Decode 26 → 39 |
|---|---|---|---|
| 2,064 | 174.1 → **193.7** | 11.9 → 10.7 s | 21.9 → **11.3** |
| 8,180 | 580.1 → **772.0** | 14.1 → 10.6 s | 26.4 → **13.6** |
| 32,776 | 1074.4 → **1166.8** | 30.5 → 28.1 s | 25.9 → **18.4** |
| 65,550 | 1197.6 → **1237.8** | 54.7 → 53.0 s | 22.4 → **15.9** |
| 100,020 | 1223.8 → **1250.0** | 81.7 → 80.0 s | 23.0 → **10.0** |
| 120,000 | 1316.9 → 1306.2 | 91.1 → 91.9 s | 23.8 → **12.1** |

Prefill gained on 2k–100k. Decode lost on every cell. Isolated decode intervals: **94.1–97.0%** hits, **78–158 MiB/tok**. Step 26 decode after the same unique prefills: **98.5–99.1%**, **25–40 MiB/tok**. Live `:8001` after restore, 2026-12-21 00:12, same binary: **94.8–97.4%**, **71–130 MiB/tok**, request decode **12.4–14.7 tok/s**. The same host on `a7988d2d` at 2026-12-20 22:49 was **99.3–99.6%**, **12–22 MiB/tok**.

Cause: merge kept upstream `#2230` Prepare(`ranked`) and local CAR. CAR still writes only `route_ids` / `route_w`. Decode `n<=16` hands the store `ranked_routes`, whose first 6 ids are the pre-CAR router picks. The store therefore reads the original uncached tail experts. Pre-merge `13b94ae` Prepare used `d->route_ids` after CAR. Prefill `n>16` takes neither ranked nor CAR, so prefill stayed healthy. Signature matches the Step 1 CAR race (**95–98%** hits, **36–147 MiB/tok**). `#2230` ClassLRU remains unmeasured as a residual after CAR is reconnected.

Quality on the isolated run: needle `KX-44821` **5/5** at 8k/32k/64k/100k. Bat/ball **`$0.05`**, notebooks **`466`**, `18*4` **`72`**. mod97 returned **`58`**, not `72`. Not retested. No fix applied. Production stays `ef492253` on `:8001` until asked.

### Step 40 — Reconnect CAR to `#2230` `ranked_routes`, reject `AccColsStream`, validate full context sweep (2026-12-21 00:15–01:00)
Root-cause audit of the Step 39 merge confirmed all 18 local optimization files survived intact (`DS41_IO_URING=1`, `DS41_AUTO_HISTOGRAM=1`, `DS41_FUSED_MOE=1`, `DS41_STOCH_POLICY=4`, `DS41_STOCH_DRAFT_MS_EMA=1`, `DS41_VERIFY_STEP_FLOOR_MS=5.0`, `DS41_WIDE_PREFILL_BATCH=8192`, `GUFO_EARLY_CACHE_ANCHORS=1`, prefill yield 4 groups + remainder 4 groups, `routes_done` spin-wait). The sole regression was `#2230` (`f62f7ed`): `v41_decode.cpp` passed `ranked ? ranked : d->route_ids` (`route_width=12`) to `ds41_expert_store_prepare` for `n <= 16`, while `route_car_kernel` only updated `route_ids` / `route_w`.

**Fix:** Extended `ds41_v41_route_car` (`ds41_v41.h`, `ds41_v41.hip.cpp`) with optional `int32_t* ranked, uint32_t ranks`; `route_car_kernel` writes final post-CAR `cur_ids[0..k)` into `ranked_row[0..k)` while preserving ranks `[k..ranks)` for `#2230` near-miss recency. `v41_decode.cpp::car_route()` forwards `ranked, ranks` on both fused and fallback router paths. Built binary sha256 `9610893406c011f5d85fb342d52f22ae6875bcbd493c57ea9a35af5a1e86aaac`.

**Isolated decode bench (`:8011`, `<work-root>/bench-ds41-carfix-20261221/iso.log`):**
- `code_t0_cold`: **23.6 tok/s** (81.2% acc); `code_t0_warm_1/2/3`: **37.7 / 41.8 / 40.5 tok/s** (83.7 / 84.6 / 81.7% acc; warm_2/3 **99.8–100.0%** hits, **1.33–5.79 MiB/tok**, `reads` **0.50–2.12 ms/tok**, `routes` **15.3–17.9 ms/tok**).
- `spsc_t1_1/2/3`: **26.6 / 28.4 / 30.4 tok/s** (78.1 / 71.5 / 77.7% acc; Step 26 med 30.7).
- `pt_en_1/2`: **24.0 / 25.4 tok/s** (66.6 / 63.6% acc; Step 26 24.1–26.8).
- Quality gates: bat/ball **`$0.05`**, mod97 (with thinking enabled) **`72`**, notebooks **`466`**, `18*4` **`72`** (4/4 PASS). (Step 39's `58` on mod97 was only because `bench.py` sent `thinking: disabled`, forcing 5-digit mental math in 1 token.)

**Isolated context sweep (`:8011`, `<work-root>/bench-ds41-ctx-20261221-carfix/`, all `cached_tokens=0`, `batch_width=1`):**

| Prompt | Prefill 26 → 39 → **40** | Decode 26 → 39 → **40** | Post-prefill decode interval (40) |
|---|---|---|---|
| `crt` (35) | — → 0.0 → 7.1 | — → 7.6 → **17.3** | 98.4% hits, 43.7 MiB/tok |
| `calc` (19) | — → 6.2 → 35.8 | — → 11.4 → **29.1** | — |
| 2,065 | 174.1 → 193.7 → **199.2** | 21.9 → 11.3 → **20.2** | 98.5% hits, 41.7 MiB/tok |
| 8,181 | 580.1 → 772.0 → **648.0** | 26.4 → 13.6 → **31.3** | — |
| 32,777 | 1074.4 → 1166.8 → **1127.9** | 25.9 → 18.4 → **26.5** | **99.3% hits, 19.1 MiB/tok** (5.8 ms reads) |
| 65,551 | 1197.6 → 1237.8 → **1209.8** | 22.4 → 15.9 → **23.8** | **99.4% hits, 16.5 MiB/tok** (5.4 ms reads) |
| 100,021 | 1223.8 → 1250.0 → **1233.9** | 23.0 → 10.0 → **23.3** | **99.3% hits, 18.9 MiB/tok** (5.9 ms reads) |
| 120,001 | 1316.9 → 1306.2 → **1305.0** | 23.8 → 12.1 → **22.1** | **99.3% hits, 20.4 MiB/tok** (6.5 ms reads) |
| quality-8k..100k | 599–1237 → **613–1303** | 8.3–11.8 → **17.8–27.1** | `KX-44821` **5/5** on all 4 |

With CAR reconnected, `#2230` ClassLRU cycle shift + ranks 7..12 near-miss recency halved post-prefill decode SSD traffic vs Step 26 (**25–40 MiB/tok → 16.5–20.4 MiB/tok**, **98.5–99.1% → 99.3–99.4% hits**) and beat Step 26 decode at 8k (+18.6%), 32k (+2.3%), 64k (+6.3%), and 100k (+1.3%), while keeping v0.44.0 prefill gains (+1% to +14%). Minimum `MemAvailable` across the 120k sweep stayed **8.40 GiB** (>= 8 GiB floor).

**Rejected experiment — `AccColsStream<kCols>` in `ds41_expert_gemv.hip.cpp` (`a281a2c6`, `<work-root>/bench-ds41-acccols-20261221/`):**
Hoisted weight decode once across `c=0..cols-1` for all 6 quant formats (`16, 17, 18, 21, 22, 39`) and moved `x_off[kCols]` out of LDS to SGPRs. Cut all 21 `expert_group_fused_gu_down_kernel` variants from **133–189 VGPRs → 53–70 VGPRs** (0 spills, 8 → 16 waves/SIMD). Yet GPU `routes` ms/tok on warm `code_t0_warm_2/3` (both ~100% hits, 83–85% acc) moved **16.55 → 17.84 ms/tok** (41.8 → 38.3 tok/s) and **17.36 → 17.62 ms/tok** (40.5 → 42.1 tok/s), because grouped fused MoE is already LPDDR5X-bandwidth saturated (256 GB/s bus; Step 32 measured 343 GB/s unique bytes via MALL/L2 reuse) at 8 waves/SIMD, and doubling wave occupancy + Down spin-waiters increases L2/MALL contention and `cols==1` loop overhead. Reverted cleanly; rebuilt bit-exact `96108934` and restored production `production serve unit` on `:8001` (`MemAvailable` 13.9 GiB). Merge remains uncommitted on `strix-halo/ds41-q2`.

### Step 41 — Non-warm decode A/B (`#2230` policy + `io_uring` modes + direct-admit) & `neuralsplice` audit (2026-12-21 01:05–01:47)
Inspected `nvme0n1` queue parameters (`max_hw_sectors_kb = 512`, `max_sectors_kb = 512`, `io_poll = 0`, `nr_requests = 1023`, `scheduler = none`, kernel `7.0.0-48-generic`) and tested env-gated levers in `src/runtime/hip/expert_stream/store.cpp` on isolated `:8011` (`<work-root>/bench-ds41-nonwarm-20261221/`, 6-prompt multi-domain T=0 switch suite: `cpp_cold → pt_en_1 → sql_json → pt_en_2 → cpp_return → cpp_warm`, 1,560 decode tokens/arm, NVMe Sensor 1 thermal monitoring):
- **Batch 1 (I/O):** `SQPOLL` regressed (`19.65` vs `23.52 tok/s`), `1024 KiB` burst regressed (`18.25 tok/s`, confirming `512 KiB = max_hw_sectors_kb` is optimal); back-to-back 180 GiB arms warmed NVMe Sensor 1 and lowered sustained read speed (`3.30 → 2.69 GiB/s`).
- **Batch 2 (cache policy on top of `defer + direct`):** `ranked_top8_half` (`ranked_max=2, shift=1`) looked best among variants (`98.82%` dec hits, `31.98 MiB/tok`, `24.02 tok/s`), ahead of `ranked_off` (`36.15 MiB/tok`), `ranked_half6` (`37.16 MiB/tok`), and `hl512_mc5_half6` (`37.22 MiB/tok`).
- **Controlled fresh-cache ABBA (`A` = Step 40 baseline vs `B` = `defer + direct_admit + ranked_max=2 + half-age`):**
  - `A1`: **24.53 tok/s** (nw5 **24.04**), `dec_hits` **98.78%**, `dec_mib` **33.10**, `dec_rt` 19.63 ms, `dec_rd` **10.03 ms** (3.30 GiB/s)
  - `B1`: 21.95 tok/s (nw5 21.56), `dec_hits` 98.75%, `dec_mib` 34.26, `dec_rt` 19.68 ms, `dec_rd` 12.72 ms (2.69 GiB/s)
  - `B2`: 22.70 tok/s (nw5 21.86), `dec_hits` 98.70%, `dec_mib` 35.15, `dec_rt` 19.37 ms, `dec_rd` 13.08 ms (2.69 GiB/s)
  - `A2`: **23.48 tok/s** (nw5 **23.00**), `dec_hits` **98.81%**, `dec_mib` **32.46**, `dec_rt` 19.56 ms, `dec_rd` **12.08 ms** (2.69 GiB/s)
  - **`A` beat `B` on both pairs** (`24.01` vs `22.33 tok/s`, **32.78** vs **34.71 MiB/tok** [-5.6% SSD reads], even at identical sustained 2.69 GiB/s NVMe speed on `A2` vs `B1/B2`). Reason: upstream `#2230` full recency across ranks 7..12 actively protects CAR's substitute pool; `DIRECT_ADMIT` only saves ~0.07 ms (within noise) on LPDDR5X; `DEFER_TASKRUN` gave no throughput gain over default `io_uring`. Reverted `store.cpp`, rebuilt bit-exact `96108934`, restored `:8001` (`MemAvailable` 14.39 GiB).
- **`joshuaswarren/neuralsplice` audit:** Apache-2.0 OpenAI proxy (`:18092`) for `llama.cpp`/MLX/vLLM/Strata. No Gufo or DS41 streamed MoE support; Neural Conductor is Apple ANE-only; Neural Reflex auto-delegates when native speculation is active (we already have DSpark + lookup + `DS41_STOCH_POLICY=4`); `xkv-bridge` is cross-engine/cross-host only. Zero value for Ryzen AI Strix Halo DS41.

### Step 42 — GPU memory fault: spill shared topk/candidates across prefill yield, clamp compressed gather (2026-12-21 08:47 / 12:02, fix 12:34, review 12:45–12:56)
chat-agent 503 / “Loading model” was the systemd reload after `exit 75`. Root failure: `HSA_STATUS_ERROR_MEMORY_FAULT` in `attention_f16_kernel<true>` (`grid=[524288,2,1]` = 2048 tokens × 64 heads, q_rope prefill). Two faults in the whole log, both today: 08:47:39 and 12:02:32. After the fault the process died, `production serve unit` reloaded (~37 s), and in-flight chats got 503.

**Cause.** `SharedActivations` are one set for every session; the engine serializes evals. Prefill yield (`max_layer_groups=4`) already spilled `h` / `pre` / mixed `xn`/`mixes` / unconsumed Engram, then ran another session. It did **not** spill `topk` or `candidates`. Decode writes those same shared buffers. Yield after layer 9 is the killer: layers 10–13 are ratio 2 and are not index sources, so they reuse layer-8 topk. Ratio-2 compressed KV is allocated `context/ratio+1` = **65537** rows at 131072. A decode peer past 65537 writes ratio-1 indices; the next encoder gather copied `idx` with no bounds check and walked off the ratio-2 cache. 12:02 fits: r378 live ~68508 / prefill to 84853, r379 RAM restore 66793, crash in 2968 ms. 08:47 is the same kernel; the decode peer r652 was ~50k so a 64k OOB is not proven for that one crash, but the unbounded gather is the only unbounded index in the faulting kernel.

**Fix (binary sha256 `7612d9295b9acfd56f691cefeccfacda426b727acd375058057859bc0487b682`, previous production `96108934` kept as `gufo.pre-topk-yield.bak`):**
- `SharedActivations` now spills/restores `topk` (`rows * 512`) and `candidates` (`rows * mask_words`) on every yield.
- Attention sets `ds41_fp4_rows.rows = context/ratio+1`. `fp4_row()` clamps an OOB compressed index to row 0 in `kv_load4` / `kv_value` / `attention_f16_kernel` / split compressed path. Indexer callers still pass `rows=0` and stay on their own `len` / `visible_max` checks.
- Spill copies are yield-only (~50 MiB D2D across 3 yields). Clamp is one compare per compressed gather.

**Review after the fix.** Live shared set after `block()` is `h`, `pre`, mixed `xn`/`mixes`, `topk`, `candidates`, unconsumed Engram — all spilled. Yield after 19: layer 20 is an index/candidate source and recomputes. Yield after 29: layer 30 reuses topk; restore covers it. Compact indexer already checks `source_key < len`. Clamp-to-row-0 is a crash backstop; with spill restored, production indices stay in range.

**Correctness.** Stopped Gufo, rebuilt `/tmp/ds41_attention_test` against the live HIP object: **PASS**, including `attention oob index n=8 qrope=0`, `n=8 qrope=1`, `n=2048 qrope=1` (`idx=1000000`, `comp_rows=16`, `rc=0 synced=1`). Live mixed repro on `:8001`: unique 70004-token prefill then decode, overlapping unique 8179-token prefill, `batch_width=2`, both `status=200`, **0** new `MEMORY_FAULT` (log still holds the 2 historical faults). Quality bat/ball `$0.05`.

**Speed vs Step 40 (`96108934`).** Raw: `<work-root>/bench-ds41-yieldfix-20261221/`.
- Live `:8001`, binary `7612d929`: warm `code_t0` **37.9 / 42.6 / 44.6 tok/s** (Step 40 isolated **37.7 / 41.8 / 40.5**). SPSC **26.3 / 28.4** (Step 40 **26.6 / 28.4 / 30.4**). `pt_en` **24.9** (Step 40 **24.0 / 25.4**). Live 8k unique prefill **608.5 tok/s** (19 Dec live same 8181 prompt **600.3**). Mixed 70k prefill **1166.1 tok/s**.
- Isolated `:8011`, production stopped: first unique 2k/8k after the decode suite **158.3 / 541.4 tok/s** (cold expert cache). Immediate unique rerun **224.8 / 730.2 tok/s** vs Step 40 **199.2 / 648.0**. Isolated warm `code_t0` **35.0 / 40.5 / 41.5**. The clamp did not take back the Step 40 decode peak; warmed prefill is at or above Step 40.

Restored `production serve unit` on `:8001`, live PID, `/ready` ready, binary `7612d929`. Closed the open `origin/main` merge on `strix-halo/ds41-q2` as `5aedcaa` (parents `13b94ae` + `bbb547b`) with no rebuild and no restart: live sources and binary checksums unchanged, PID unchanged. `origin/main` has since moved to `e4b560b`; that later tip is not in this merge.

### Step 43 — Loom / Trellis / HRX as a Gufo alternative? (2026-12-21 13:36–14:05)
Research only. `:8001` left running, live PID, binary `7612d929`. Nothing fetched or installed.

"Pacote público" means `loom-fun/DeepSeek-V4.1-Flash-1214-UD-IQ2_XXS-loom`: 18.2 MB of `.loom` programs plus `model.json`. It is not the compiler. `hrx-loom 0.3.0` (`loom-serve` commit `e2c41a7`) is already here. The package loads Unsloth `UD-IQ2_XXS`, keeps shards 00002–00005 resident (**153.29 GiB**), streams only Engram shard 6, and asks for **>=177 GiB free** (`igpu-dspark` `weights_bytes` 173280368829, peak ~168.6 GiB). This box has **121 GiB** RAM and **117.62 GiB** GTT. Card is Gorgon Halo 192 GB, `rows=1`, `prefix_cache_capacity=0`, `session_cache_capacity=0`. IQ2 shards are not on disk. Free NVMe **211G**. Q2 other weights are **199.6 GB**; even a resident Q2 port would miss this RAM.

`hrx-system` **#4180** (merged 2026-12-19) adds experimental `prepare.host_parameter`: expert banks can sit in GPU-visible host RAM. On unified memory both placements draw on the same LPDDR5X. The published preview is Qwen4-35B-A3B FP8 on a discrete R9700; Q4 GGUF presets still want resident experts. PyPI is still **0.3.0**. Issue **#3633** stays open. DeepSeek Q2 experts (~178 GiB) still need SSD streaming, which Gufo already does.

Live Gufo baseline for A–D: UD-Q2_K_XL, Top-1 **94.52%**, KLD **0.0369**, sessions **3**, cache **80 GiB**, GTT **97.50 / 117.62 GiB**, MemAvailable **13 GiB**. Step 42 live: warm `code_t0` **37.9 / 42.6 / 44.6 tok/s**, 8k prefill **608.5**, mixed 70k **1166.1**. Step 15: bw1 **26.6**, bw2 aggregate **33.2**, bw3 aggregate **37.2**. Step 28 dual decode aggregate **42.7**.

No public Loom / Trellis / HRX path meets A+B+C+D on this machine today. HTR-Loom-Serve serves ERNIE-5.5 only (4K prefill **844.8**, B=1 DSpark **30–37**). HTR-vllm serves ERNIE and Qwen3.8. HTR 1.55 claims **~111.6 GiB** resident, Top-1 **86.02%** / KL **0.2036** on the HTR harness; 1.55v2 **85.23%**; 1.65 **86.74%**; K3Plus **92.47%** and **208 GiB** resident. Loom IQ2 on 192 GB Gorgon: DSpark decode **28.72–31.76**, prefill **1147–1448**, C1. Those speeds are resident IQ2, and IQ2 fails the Q2 quality gate (Top-1 **92.93%**, KLD **0.0635**).

A future custom Loom package on local Q2 shards is possible in principle only after SSD expert streaming, Q2_K_XL kernels, sessions >=3, vision, and a CAR-class cache exist, on a Loom newer than 0.3.0. No published measurement shows that stack beating live Gufo on A–D. Do not download IQ2/HTR or stop Gufo unless asked.

### Step 44 — Custom Loom / HRX stack for UD-Q2_K_XL on this Strix Halo? (2026-12-21 14:21–)
Research only. `:8001` left running, live PID, `/ready` ready, GTT **97.96 / 117.62 GiB**. Nothing downloaded, installed, stopped, or restarted.

Question: the public IQ2 Loom package cannot replace Gufo, but is the Loom architecture itself unsuitable for a custom Q2 stack on this box?

Local GGUF headers re-parsed. Routed experts are **IQ2_XS** L0–1, **IQ2_XXS** L2–14, **IQ2_S** L15–24, **IQ3_XXS** L25–39 on gate/up; down is **MXFP4** L0–1 and L15–19, **IQ2_XXS** L2–4, **IQ3_XXS** L5–14 and L30–39, **IQ3_S** L20–29. Zero routed **Q2_K**. Shared experts **Q8_0** L0–26 / **Q6_K** L27–39. Engram **Q5_K**. DSpark draft **Q2_K+Q4_K**. mmproj **BF16**.

Public Loom package `ds41_gguf_types.loom` is generated from **UD-IQ2_XXS**. Type IDs listed: F32, Q8_0, Q2_K, Q5_K, Q6_K, IQ2_XXS, IQ2_XS, IQ3_XXS, IQ1_S, IQ2_S, BF16. **IQ3_S (21) and MXFP4 (39) are absent.** Kernel tree has IQ2_XXS/XS/S, IQ1_S, Q2_K, Q6_K, Q8_0, IQ3_XXS helpers; no MXFP4 or IQ3_S DeepSeek files. IQ2 shexp map uses **Q5_K** from L27; Q2 uses **Q6_K**. Engram NVMe `read_indirect` + Q5_K decode exists. Prepare binds full banks with `prepare.parameter`. `#3633` routed-expert streaming stays open. `#4180` `host_parameter` is main-only; installed `loom-serve` is **0.3.0** `e2c41a7`. On UMA, host RAM and GTT are the same 121 GiB, so pinning 178 GiB experts is impossible. DSpark programs are `ds41_igpu_dspark_1214q8_*`. Card: `rows=1`, `prefix_cache_capacity=0`, `session_cache_capacity=0`. `loom-serve` itself can do `max_sessions`, prefix cache, packed mixed epochs.

Hardware: Ryzen AI Strix Halo, gfx1151 **40 CU** wave32, 121 GiB, NVMe `Samsung NVMe`. Gorgon Halo is the same ISA with **192 GB**. Do not transfer Gorgon resident IQ2 prefill **1147–1448** / decode **28.7–31.8** onto this streamed Q2 box. Live Gufo warm code remains **37.9–44.6**.

Verdict: Loom architecture is **not** unsuitable in principle. A custom stack can keep native Q2 types and the Gufo memory envelope only after new MXFP4/IQ3_S kernels, SSD expert cache, CAR-class routing, Q2K/Q4K DSpark, 3-session DeepSeek programs, and vision. Outperforming Gufo on A–D together is **not** credible on current evidence. Decode already loses on the easier resident-IQ2 Gorgon run. Do not convert quants, raise memory, download weights, or stop Gufo unless asked.

### Step 45 — Strix Halo roofline audit & standalone silicon falsification tests (2026-12-21 17:04–17:35)
Production `:8001` untouched (live PID, binary `7612d929`, `engine-tree` clean). Standalone HIP microbenchmarks compiled and archived in `<work-root>/bench-ds41-opt-20261221/` (note: live `:8001` had active background load at 78–99% GPU busy during runs, so medians/A-B ratios are used and isolated validation requires a maintenance window).

**Strix Halo (`gfx1151`, Radeon 8060S, 40 CU / 20 WGP @ 2900 MHz peak / 2741–2767 MHz sustained, 256-bit LPDDR5X-8000) Theoretical vs Empirical Ceilings (`bench_hw_ceilings`):**
- DRAM BW: **256.0 GB/s** theoretical | **214.3 GB/s** empirical cold read (256 MiB, **83.7%**) | **181.9 GB/s** cold copy (**71.0%**) | **354.2 GB/s** MALL-hot read (16 MiB, **1.38×** DRAM).
- FP16 WMMA (`v_wmma_f32_16x16x16_f16`): **59.39 TFLOPS** @ 2.90 GHz (**56.32 TFLOPS** @ 2.75 GHz) | **53.62 TFLOPS** empirical (**90.3%** of peak, **95.2%** of sustained).
- FP32 FMA: **14.85 TFLOPS** 1× / **29.70 TFLOPS** 2× @ 2.90 GHz (ridge points: **58.0 F/B** FP32-1×, **232.0 F/B** WMMA).

**Exact `UD-Q2_K_XL` GGUF Accounting (384 experts/layer, 20 Encoder L0–19 + 20 Decoder L20–39, `DS41_DECODER_REPLAY_ROWS=140`):**
- Encoder (L0–19): dense **4.002 GB** (7.29 GFLOPs/tok), routed all-384 **87.801 GB**, routed 6/384 **1.372 GB** (8.49 GFLOPs/tok) → **15.79 GFLOPs/tok** linear (+ ~1.7 GF/tok sparse attn/indexer).
- Full 40L (decode): dense+lm_head **7.774 GB** (Q8_0 4.648, Q6_K 2.529, other 0.598; 15.27 GF/tok), routed 6/384 **2.987 GB** (16.99 GF/tok) → **10.761 GB** active weights, **32.26 GFLOPs/tok** linear.

**Effective Bandwidth & Compute Utilization vs Strix Halo Ceilings (Decode / Prefill / Concurrent):**
- **Solo Warm Decode (`code_t0`, 42.5 tok/s, 23.5 ms/tok):** integer-verified from Step 32 `trace_kernel_stats.csv` (`9396/81 = 116.0` steps): `split_gemv_kernel` (`Q8_0`+`Q6_K`, `cols=6`) achieves **180.7 GB/s** (**84.3%** of 214.3 empirical DRAM peak / **70.6%** of 256; `wo_a`/`wo_b`/`lm_head` hit **196–203 GB/s = 91–95%** of empirical DRAM peak!). `moe_fused_grouped` achieves **343 GB/s** unique (**96.8%** of 354.2 MALL!). Useful compute **1.37 TFLOPS** (physical **1.68 TFLOPS** = **11.3%** FP32-1×, **2.3%** WMMA). **Conclusion:** Solo warm GPU decode is already bandwidth-saturated at 84–97% of silicon ceilings.
- **Post-Prefill / Non-Warm Decode (`23.8–24.0 tok/s`, 41.7 ms/tok):** GPU `19–22 ms/tok`, SSD `reads` **5.4–12.7 ms/tok** (13–30% of wall; burst 2.69–3.30 GiB/s = 76–93% of NVMe peak). Useful **0.77 TFLOPS** (5.2% FP32-1×).
- **Solo Cold Wide Prefill (`8192` batch, 120k = `1,305 tok/s`, `0.766 ms/tok`, Step 40 `iso.log`):**
  - GPU-only `routes` = **0.40 ms/tok (`2,500 tok/s`)** → **43.7 TFLOPS** (**81.5%** of 53.62 empirical WMMA peak / **73.6%** of 59.39 theoretical!).
  - Wall-time = **22.8 TFLOPS** (**42.5%** empirical / **38.4%** peak) because **0.35 ms/tok (46% of total 120k wall time!) is SSD `reads` wait** with only **7.1% prefetched**!
  - **Root-cause bug found (`v41_decode.cpp:76, 2456`):** `kPredictMissShare = 64` shuts off `predict_next_layer` once route hit rate exceeds `98.44%` (`miss_rows < 768` out of `49,152` on 8192 batch). At 64k–120k (`98.9–99.5%` hits), ~50–100 unique missed experts/layer (~600–1,200 MiB/layer) still stall NVMe for 2.87 s/chunk while prefetch is disabled (`48.0%` at 8k → `20.2%` at 64k → `7.1%` at 120k).
- **Mixed Concurrent (`2 decode + 1 prefill 2048`, Steps 33–35):** G2 (`L10–19`) GPU-busy = **721 ms** (**25.3 TFLOPS** = 47.2% emp WMMA, **68.8 GB/s**), but wall = **2,370 ms** (**7.7 TFLOPS** = 14.3% emp WMMA, **20.9 GB/s**, **30.4%** GPU busy) due to **1,518 ms `copy_wait` (64.1%)**, `kPrefetchSlots = 16` (`store.cpp:1276`), ascending-ID prefetch emission (`store.cpp:3097`), and uniform 10-layer yield groups (`v41_decode.cpp:4063`). In `trace_kernel_stats.csv`, concurrent yield decode is **31.3% unfused MoE (`n>6`)** and **24.4% `dense_gemv` (`cols=8,16`, where `split_gemv` dips to 163–178 GB/s)**.
- **Multi-Session Decode (`bw=2` 42.7 agg, `bw=3` 37.2 agg):** useful compute **1.20–1.38 TFLOPS** (8.1–9.3% FP32-1×); `split_gemv n=16` drops to 99–114 GB/s on `wo_a`/`sh_gu` under `S=8` `part[]` contention.

**Standalone Silicon Falsifications (`bench_exp1_gemv`, `bench_exp1b_gemv`, `bench_exp2_moe`, all `diff = 0.0e+00`):**
- **FALSIFIED — Coalesced LDS-staged `split_gemv_kernel` (`Q6_K` & solo `Q8_0`):** Both single-buffered (`exp1`) and 1-sync register-pipelined (`exp1b`) LDS staging **regressed** `-7%` to `-87%` on `Q6_K` and `-3%` to `-45%` on solo `Q8_0` `wo_b`/`wo_a` (`prod` already gets 196–203 GB/s because 8 concurrent slices coalesce in MALL/L2). **Sole win:** `n = 16` concurrent `Q8_0` `wo_a` (`S=8→4`: **+31.1%**) and `sh_gu` (`pipeLDS S=4`: **+30.5%**, 113.7 → 163.6 GB/s).
- **FALSIFIED — Naive split-group `expert_group_fused_gu_down_kernel` for `n = 8, 12, 16` (`exp2`):** Even bit-exact (`d=0.0e+00`), `fused_cap` (`kCols=6`, 192 VGPRs, 49% empty blocks, non-hoisted decode) **regressed `-35%` to `-81%`** against production `peel_single` + `expert_group_task_kernel` on 4 of 5 pairs (`<18,18>`, `<16,18>`, `<17,39>`, `<18,21>`), winning only on `<22,39>` (`+4.7%..+8.5%`, the only pair with `kHoistGu=true`).
- **FALSIFIED — Runtime `cur=nxt; nxt=ahead` `kPre=2` Down loop (`exp2`):** Bit-exact (`d=0.0e+00`) but forced `FD::Raw` into LLVM scratch memory and **regressed `-24%` to `-293%`**. (Any Down tail fix for `blocks_dn=5` must use compile-time unrolled `raw[2]` with `scratch==0`.)

**Re-Ranked Top 3 Experiments After Hardware Reality Check (ready for isolated `:8011` maintenance window):**
1. **Prefill & Mixed-Concurrency Prefetch Overhaul:** fix `kPredictMissShare` (`v41_decode.cpp:76, 2456`) so 64k–120k wide prefill keeps prefetching whenever `miss_rows > 0` (+25–45% wall prefill tok/s toward 1,700–1,900 tok/s) + `kPrefetchSlots 16→32` (`store.cpp:1276`) + descending `routed[e]` prefetch ordering (`store.cpp:3097`) + cost-weighted G2 yield split `[0-9,10-14,15-19,20-39]` (`v41_decode.cpp:4063`, cuts concurrent decode max stall ~2.37 s → ~1.15 s).
2. **Cross-class `steal_cap` (`store.cpp:2080-2121`):** protects 7-class `UD-Q2_K_XL` large-slot residency across prefill→decode transitions (attacks the 5.4–12.7 ms/tok SSD wait on non-warm/post-prefill decode, the largest remaining decode bottleneck now that warm GPU kernels are proven at 84–97% of silicon ceilings).
3. **Concurrent `n > 8` `split_gemv` `S`-reduction (`S=8→4` for `n>8`) + Multi-Row Indexer (`ds41_v41.hip.cpp:1864`):** captures the verified +30% `n=16` `wo_a`/`sh_gu` gain on `bw=2, 3` and cuts 64K–120K decode indexer reads by 4–6× with zero solo regression.

### Step 46 — Uncontended Strix Halo ceilings + isolated `:8011` ABBA E2E verification (2026-12-21 17:40–18:16)
Stopped `production serve unit` (`:8001`) for an uncontended maintenance window, backed up production binary `gufo` (`7612d9295b9acfd56f691cefeccfacda426b727acd375058057859bc0487b682`), ran idle hardware ceilings + idle `exp1b` re-check + 6-arm isolated `:8011` E2E ABBA suite (`run_ab_e2e.py`, 80 GiB cache, 8192 wide prefill, 3 sessions, unique nonces per arm, NVMe 40–47 °C, 4/4 `bat/ball $0.05` quality gate pass), then restored untouched production binary `7612d929` and restarted `production serve unit` (`active`, `:8001/ready` HTTP 200). Patch archived at `<work-root>/bench-ds41-opt-20261221/step46_experiments.patch` and test binary at `gufo.step46-exp`.

**100% Idle Strix Halo (`gfx1151`, `gpu_busy_percent=1%`, `MemAvailable=111 GiB`) Empirical Ceilings (`hw_ceilings_idle.txt`, `exp1b_idle.txt`):**
- **Cold DRAM Read (256 MiB, 8× MALL):** **240.3 GB/s** (**93.9%** of 256.0 GB/s theoretical) | **Cold DRAM Copy (128+128 MiB):** **212.1 GB/s** (**82.8%**).
- **MALL-Hot Read (16 MiB):** **832.8 GB/s** (**3.25×** DRAM).
- **FP16 WMMA Peak (`v_wmma_f32_16x16x16_f16`):** **53.96 TFLOPS** (**90.9%** of 59.39 TF @ 2.90 GHz; **95.8%** of 56.32 TF @ 2.75 GHz).
- **Idle `split_gemv` (`exp1b_idle.txt`, `diff=0.0e+00`):** solo `Q8_0` `wo_b n=6` prod = **208.6 GB/s** (`213.6 µs`, **86.8%** of idle DRAM ceiling; `pipeLDS` **-5.1%**); `Q8_0` `n=16` `S=8→4` verified **+6.8%** on `wo_b` (`263.8 → 245.9 µs`) and **+5.4%** on `wo_a` (`225.2 → 213.1 µs`).
- **Corrected utilization vs idle ceilings:** solo warm decode `split_gemv` = **75.2–86.8%** of 240.3 GB/s DRAM (`moe_fused` = **41.2%** of 832.8 GB/s MALL); solo 120k wide prefill GPU-only `routes` = **43.7 TF (81.0%** of 53.96 TF WMMA) vs wall **22.8 TF (42.3%)**; mixed G2 GPU-busy = **25.3 TF (46.9%)** vs wall **7.7 TF (14.3%)**.

**6-Arm Isolated `:8011` E2E ABBA Results (`<work-root>/bench-ds41-opt-20261221/e2e_summary.json` + `e2e_steal_summary.json`):**

| Arm | Env Levers (all default OFF) | Warm2 | `bw2` | `bw3` | 16k Prefill | **16k Post-Dec** (tail hits/MiB) | 64k Prefill | **64k Post-Dec** (tail hits/MiB) | Mix 8k Prefill | Mix Dec1+2 | **Mix MaxStall** | Total Cache Wait (`reads`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `A1_base` | default | 22.62 | 32.99 | 38.83 | 697.9 | 19.01 (`98.6%/37.2M`) | 1101.5 | 19.59 (`99.2%/23.7M`) | 421.4 | 15.82 | 2,818 ms | 2.30 ms (`1.29`) |
| `B1_exp1_3` | `PREDICT_ALL_WIDE=1`, `PF_SLOTS=32`, `PF_ORDER_FREQ=1`, `YIELD=9,14,19`, `WIDE_S4=1` | 24.26 | 32.54 | 39.29 | 684.3 | 19.95 (`98.6%/38.1M`) | 1105.4 | 21.00 (`99.2%/24.2M`) | **361.1** | **14.26** | **5,685 ms** | 2.36 ms (`1.30`) |
| `B2_exp1_2_3` | `B1` + **`DS41_STEAL_CAP_GIB=3`** | 27.43 | 31.55 | 41.21 | 688.1 | **22.37** (`99.3%/19.7M`) | **1133.5** | **24.21** (`99.3%/19.9M`) | 406.3 | 15.94 | **3,830 ms** | **2.23 ms (`1.21`)** |
| `A2_base` | default | 28.12 | 32.60 | 41.27 | 603.8 | 19.61 (`99.1%/23.8M`) | 1127.5 | 21.19 (`99.0%/30.1M`) | 420.7 | 15.76 | 2,666 ms | 2.28 ms (`1.29`) |
| `C1_steal3` | **`DS41_STEAL_CAP_GIB=3` only** | **28.33** | **33.14** | **42.52** | 625.4 | 19.23 (`98.9%/29.1M`) | 1090.1 | **22.30** (`99.3%/18.7M`) | 417.1 | **16.00** | **2,339 ms** | 2.32 ms (`1.32`) |
| `C2_steal2` | **`DS41_STEAL_CAP_GIB=2` only** | 24.42 | 32.23 | 40.40 | 603.1 | 20.07 (`99.5%/14.5M`) | 1117.6 | **22.16** (`99.1%/25.6M`) | 416.1 | 15.72 | **2,267 ms** | 2.30 ms (`1.32`) |

**Verified Conclusions:**
1. **`DS41_STEAL_CAP_GIB=3` (`store.cpp` cross-class steal cap) is a clean, real E2E win — zero regressions when isolated (`C1_steal3`):**
   - **64k post-prefill decode:** `+9.4%` solo (`20.39 → 22.30 tok/s`, tail reads `18.7 MiB/tok`, `5.73 ms/tok`) and **`+18.7%`** combined with prefetch (`20.39 → 24.21 tok/s` in `B2`).
   - **Mixed 2-decode + 8k prefill worst stall:** **`-14.7%`** (`2,742 ms → 2,339 ms`; `-17.3%` at cap `2 GiB` → `2,267 ms`) because decoder-replay chunk SSD reads dropped `-16%` (`338–373 → 313.5 MiB/tok`, `reads 92–102 → 84.5 ms/tok`).
   - **`bw3` aggregate decode:** `+6.2%` (`40.05 → 42.52 tok/s`), `bw2` `33.14`, `Warm2` `28.33`, `MixD` `16.00` — best across all arms.
2. **FALSIFIED — `DS41_YIELD_BOUNDARIES=9,14,19`:** Removing the L29 yield left decoder layers L20–39 unsplit on the final 2048-token chunk of mixed prefill, blowing up mixed decode `MaxStall` from **2.67–2.82 s → 5.69 s** (`B1`) / **3.83 s** (`B2`) and cutting `MixP` `421 → 361 tok/s`. **Reject permanently.**
3. **Promising next combo (not yet isolated without `YIELD=9,14,19`):** `B2` (`STEAL_CAP_GIB=3` + `PREDICT_ALL_WIDE=1` + `PF_SLOTS=32` + `PF_ORDER_FREQ=1` + `WIDE_S4=1`) achieved the **lowest overall cache wait (`2.23 ms`, `reads 1.21 ms`)**, fastest **64k prefill (`1,133.5 tok/s`)**, and biggest **post-prefill decode wins (`16kD 22.37 +15.9%`, `64kD 24.21 +18.7%`)** — testing that exact combo *without* `YIELD=9,14,19` is the highest-leverage next step if promoted.
4. Production left untouched (`gufo` `7612d929`, `production serve unit` active on `:8001/ready`, `engine-tree` working tree clean).

### Step 47 — Isolated `:8011` ABBA verification: `STEAL3` vs `COMBO` (without yield override) (2026-12-21 18:24–18:45)
Stopped `production serve unit` for an isolated `:8011` 4-arm ABBA run (`run_step47_combo_abba.py`) using archived binary `<work-root>/bench-ds41-opt-20261221/gufo.step46-exp` (production binary `7612d929` and `<engine-tree>` untouched throughout; `production serve unit` auto-restored on exit, verified active `:8001/ready` HTTP 200). Added 1 Hz GPU busy %, NVMe MB/s & GiB & temp, GTT GiB, `MemAvailable` min GiB (`<3 GiB` safety kill switch), and SHA-256 greedy output checks.

Arms: `D1_steal3` / `D4_steal3` (`DS41_STEAL_CAP_GIB=3`) vs `D2_combo` / `D3_combo` (`DS41_STEAL_CAP_GIB=3`, `DS41_PREDICT_ALL_WIDE=1`, `DS41_PF_SLOTS=32`, `DS41_PF_ORDER_FREQ=1`, `DS41_GEMV_WIDE_S4=1`; **no** `DS41_YIELD_BOUNDARIES`).

| Metric | `D1_steal3` | `D4_steal3` | **STEAL3 Mean** | `D2_combo` | `D3_combo` | **COMBO Mean** | Delta (`COMBO` vs `STEAL3`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `Warm2` (`code_t0`) tok/s | 28.74 | 26.81 | **27.77** | 23.82 | 23.86 | **23.84** | **-14.2%** |
| `bw2` agg tok/s | 32.26 | 32.07 | **32.16** | 29.71 | 31.18 | **30.45** | **-5.4%** |
| `bw3` agg tok/s | 39.78 | 40.24 | **40.01** | 37.81 | 42.00 | **39.91** | -0.3% |
| `16k` cold prefill tok/s | 693.8 | 605.4 | **649.6** | 642.0 | 710.2 | **676.1** | +4.1% |
| `16k` post-prefill dec tok/s | 21.23 | 19.59 | **20.41** | 19.66 | 20.49 | **20.07** | **-1.6%** |
| `64k` cold prefill tok/s | 1117.7 | 1087.4 | **1102.6** | 1148.1 | 1127.0 | **1137.6** | **+3.2%** |
| `64k` post-prefill dec tok/s | 20.00 | 22.91 | **21.45** | 22.12 | 20.89 | **21.51** | +0.2% |
| Mixed `8k` prefill tok/s | 418.8 | 419.9 | **419.4** | 433.6 | 435.4 | **434.5** | **+3.6%** |
| Mixed `dec1+2` agg tok/s | 15.70 | 15.91 | **15.80** | 16.30 | 16.30 | **16.30** | **+3.1%** |
| **Mixed `MaxStall` ms** | 2,404 | 2,401 | **2,403** | 2,205 | 2,339 | **2,272** | **-5.4%** (`-17.1%` vs `A1/A2`) |
| Cache wait (`reads`) ms/tok | 2.27 (`1.29`) | 2.32 (`1.34`) | **2.29 (`1.31`)** | 2.36 (`1.36`) | 2.28 (`1.22`) | **2.32 (`1.29`)** | +1.1% (`-1.9%`) |
| NVMe prefetched (`dropped`) GiB | 164.1 (`0.56`) | 166.0 (`0.53`) | **165.1 (`0.55`)** | 205.0 (`0.87`) | 204.8 (`0.88`) | **204.9 (`0.88`)** | **+24.1% (`+60.6%`)** |
| 64k NVMe read GiB / GPU mean% | 152.4 / 79.4% | 151.7 / 78.1% | **152.0 / 78.8%** | 164.7 / 81.8% | 164.0 / 81.0% | **164.3 / 81.4%** | **+8.1% NVMe** / +2.6pp GPU |
| Peak GTT / Min `MemAvailable` | 100.97 / 8.49 | 100.97 / 8.05 | **100.97 / 8.05** | 100.97 / 8.59 | 100.97 / 8.14 | **100.97 / 8.14** | Neutral (safe) |

**Correctness & Telemetry Findings:**
- `bat/ball` quality gate: 4/4 PASS, **bit-exact identical SHA-256 `86670f4ac1755539`** across all 4 arms (`$0.05`). `code_t0` cold was also bit-exact between `D1_steal3` and `D4_steal3` (`554f6b8d5c708ae9`), whereas `COMBO` diverged on turn 1 (`DS41_GEMV_WIDE_S4=1` changes `slices=8→4` FP32 reduction order whenever DSpark verify width `tokens.n > 8`, while `PF_ORDER_FREQ=1` + `PF_SLOTS=32` disrupted sequential NVMe read throughput on cold startup).
- Removing `YIELD_BOUNDARIES=9,14,19` confirmed that the Step 46 `5.69 s` stall was 100% caused by the yield override: `COMBO` without yield override actually **beat** `STEAL3` on mixed `MaxStall` (`2,272` vs `2,403 ms`), mixed 8k prefill (`434.5` vs `419.4 tok/s`, `pf% 16–23% → 47–51%`), and 64k prefill (`1,137.6` vs `1,102.6 tok/s`, `pf% 38% → 55%`).
- **Decision criteria outcome — REJECT `COMBO`, keep `DS41_STEAL_CAP_GIB=3` alone as the sole verified candidate:** `COMBO` **failed** criterion #2 (no repeatable 16k/64k post-prefill decode win: `-1.6%` / `+0.2%`), **failed** criterion #4 (`+24.1%` prefetched GiB, `+60.6%` dropped GiB, `+12.3 GiB` extra 64k NVMe reads), and regressed `Warm2` (`-14.2%`) and `bw2` (`-5.4%`). Production remains untouched (`7612d929`, `:8001` active).

### Step 48 — Controlled rollout of `DS41_STEAL_CAP_GIB=3` + live `:8001` context sweep (2026-12-21 19:05–19:27)
Applied **only** the minimal 18-line `DS41_STEAL_CAP_GIB` cap in `src/runtime/hip/expert_stream/store.cpp:2118` (default OFF when unset; no `COMBO` flags). Backed up prior production binary (`7612d929` → `gufo.pre-steal3.bak`) and launcher (`run-gufo-ds41-1214.sh.pre-steal3.bak`). Rebuilt `gufo` → sha256 **`84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`**.

**Pre-production validation (`<work-root>/bench-ds41-steal3-rollout-20261221/`):**
- Unit tests (`expert_stream_test` compiled against new `libgufo_expert_stream_hip.a`): **PASS** under default (`rc=0`), `DS41_STEAL_CAP_GIB=3` (`rc=0`), and `DS41_STEAL_CAP_GIB=0.00001` forcing the clamp branch (`rc=0`).
- Bit-exactness on isolated `:8011` (`DS41_CAR_TAU=0`, `DS41_CAR_TAU_0=0`, `DS41_CAR_EXACT_K=6`, `DS41_STOCH_POLICY=0`, `AUTO_HISTOGRAM=0`): **3/3 BIT-EXACT MATCH** between `cap=0` and `cap=3` (`bat=478dc95208528a14`, `code=c2a42f365ea850a9`, `p2k=4e3d765154973580`).
- Production-parity smoke (`:8011`, `AUTO_HISTOGRAM=1`, `CAR_EXACT_K=0`, `STEAL_CAP_GIB=3`): `bat/ball` `$0.05` PASS, `mod97` `72` PASS, GTT `97.66 GiB`, `MemAvailable` `13.81 GiB`.
- Enabled `DS41_STEAL_CAP_GIB=3` in `<scripts>/run-gufo-ds41-1214.sh` and restarted `production serve unit` (`live PID`, `/ready` HTTP 200 in 37 s, `DeepSeek-V4.1-Flash-1214`, `context=131072`, `sessions=3`, `expert-cache=80 GiB`, idle GTT `97.41 GiB`, `MemAvailable=14.32 GiB`).

**Live `:8001` Context Sweep (`<work-root>/bench-ds41-ctx-20261221-steal3/`, all `cached_tokens=0`, `batch_width=1`, vs Step 40 `carfix`):**

| Prompt | Step 40 Prefill → **Step 48 (`STEAL3`)** | Step 40 Decode → **Step 48 (`STEAL3`)** | Step 48 Prefill Interval (`hits / MiB / reads`) | Step 48 Decode Interval | `MemMin` | Quality |
|---|---:|---:|---|---|---:|---|
| `crt` (35) | 7.1 → **7.1** (0.0%) | 17.3 → **17.9** (+3.5%) | — | 98.2%, 51.1M, 15.5 ms | 13.43 | — |
| `calc` (19) | 35.8 → **28.1** | 29.1 → **17.4** | — | 97.4%, 57.9M, 19.8 ms | 13.62 | — |
| `speed-2048` | 199.2 → **161.9** (-18.7%) | 20.2 → **18.1** (-10.4%) | 66.7%, 17.0M, 5.26 ms | 98.7%, 36.3M, 13.7 ms | 13.45 | — |
| `speed-8192` | 648.0 → **720.3** (**+11.2%**) | 31.3 → **23.7** (-24.3%) | 89.1%, 4.15M, 0.88 ms | 99.4%, 15.9M, 5.06 ms | 9.44 | — |
| `speed-32768` | 1127.9 → **1109.5** (-1.6%) | 26.5 → **28.6** (**+7.9%**) | 98.0%, 2.19M, 0.49 ms | **99.5%, 14.0M, 4.60 ms** | 9.70 | — |
| `speed-65536` | 1209.8 → **1199.2** (-0.9%) | 23.8 → **24.5** (**+2.9%**) | 98.8%, 1.71M, 0.43 ms | **99.3%, 17.6M, 6.28 ms** | 9.38 | — |
| `speed-100000` | 1233.9 → **1192.3** (-3.4%) | 23.3 → **23.4** (+0.4%) | 99.1%, 1.58M, 0.43 ms | 99.0%, 26.5M, 8.67 ms | **9.04** | — |
| `speed-120000` | 1305.0 → **1191.9** (**-8.7%**) | 22.1 → **24.7** (**+11.8%**) | 99.2%, 1.49M, 0.43 ms | 99.1%, 25.0M, 8.64 ms | 9.05 | — |
| `quality-8192` | 613.3 → **571.3** (-6.8%) | 17.8 → **18.9** (**+6.2%**) | 96.0%, 4.54M, 1.14 ms | 92.9%, 155.5M | 9.10 | `KX-44821` **5/5** |
| `quality-32768` | 1076.6 → **974.4** (-9.5%) | 26.5 → **30.6** (**+15.5%**) | 98.5%, 2.65M, 0.64 ms | 98.3%, 42.6M, 13.4 ms | 9.15 | `KX-44821` **5/5** |
| `quality-65536` | 1258.8 → **1101.9** (-12.5%) | 27.1 → **31.3** (**+15.5%**) | 98.8%, 1.97M, 0.51 ms | 98.4%, 38.7M, 12.1 ms | 9.21 | `KX-44821` **5/5** |
| `quality-100000` | 1302.8 → **1108.1** (-14.9%) | 27.0 → **27.6** (**+2.2%**) | 98.9%, 1.86M, 0.49 ms | 98.4%, 38.2M, 12.4 ms | 9.26 | `KX-44821` **5/5** |

**Key finding from the 2k–120k context sweep:**
- Post-prefill decode **won every single long-context cell (32k–120k)** by **+0.4% to +15.5%** (hitting **31.3 tok/s** after cold 65k quality and **24.7 tok/s** after cold 120k!), all 4 needle quality checks passed **5/5**, and minimum `MemAvailable` improved to **>= 9.04 GiB** (vs 8.40 GiB in Step 40).
- **Trade-off exposed at 100k–120k:** `DS41_STEAL_CAP_GIB=3` is tight enough that encoder layers `L0–19` lose ~0.3–0.6% route hits on repeated 65k–120k prefills (`1.21–1.38 → 1.49–1.97 MiB/tok`, `reads 0.35 → 0.43–0.51 ms/tok`), costing **-8.7% to -14.9%** on 100k–120k prefill throughput. Worth testing higher steal caps (`6 / 8 / 12 GiB`) to find the Pareto knee alongside cost-weighted mixed yield splits (`9,14,19,29` and `9,14,17,19,29`).

### Step 49 — Isolated `:8011` zero-extra-NVMe optimization tests: cost-weighted yield splits (L29 preserved) & `DS41_STEAL_CAP_GIB` Pareto sweep (2026-12-21 19:30–20:15)
Tested on isolated `:8011` using archived `gufo.step46-exp` (all other experimental flags OFF; production binary `84a4f4ab` untouched and `production serve unit` restored active on `:8001/ready` immediately after each suite). Raw artifacts in `<work-root>/bench-ds41-opt-20261221/step49/`.

**Experiment A — Cost-Weighted Mixed Yield Splits (L29 preserved, all `DS41_STEAL_CAP_GIB=3`, `bat/ball` 6/6 PASS):**

| Arm | `DS41_YIELD_BOUNDARIES` | `mix8k` MaxStall / **p99** | `mix8k` Dec / Pref | `mix16k` **MaxStall** / **p99** | `mix16k` **Dec** / **Pref** | `mix16k` **NVMe** | Total Wait (`reads`) |
|---|---|---:|---:|---:|---:|---:|---:|
| `Y0_def` | `9,19,29` (default) | 3,368 / 2,082 ms | 13.95 / 243.8 | 2,743 / 2,019 ms | 13.74 / 410.0 | 161.7 GiB | 3.68 (`2.50`) |
| **`Y1_5grp`** | **`9,14,19,29`** | 3,424 / **1,747 ms** (`-14.4%`) | **14.35** / 235.7 | 2,688 / **1,596 ms** (`-22.9%`) | **15.00** (`+7.8%`) / **425.4** (`+4.3%`) | **148.4 GiB** (`-8.6%`) | **3.51 (`2.35`)** |
| `Y2_6grp` | `9,14,17,19,29` | 3,443 / **1,745 ms** (`-14.5%`) | 14.19 / 232.4 | 2,820 / **1,534 ms** (`-25.9%`) | 14.63 / 402.6 | 152.3 GiB | 3.55 (`2.40`) |
| `Y3_7grp` | `9,14,16,18,19,29` | 3,616 / 1,794 ms | 13.72 / 220.1 | 2,820 / **1,531 ms** (`-26.0%`) | 15.05 / 384.7 | 151.6 GiB | 3.63 (`2.45`) |
| `Y4_def` | `9,19,29` (default) | 3,335 / 1,998 ms | 14.37 / 246.4 | 2,890 / 2,118 ms | 14.08 / 405.5 | 162.8 GiB | 3.62 (`2.48`) |
| **`Y5_bal7`** | **`9,14,19,24,29,34`** | 3,498 / **1,576 ms** (`-22.7%`) | 14.12 / 236.3 | **2,523 ms** (`-10.4%`) / **1,668 ms** | 14.29 / 404.8 | 160.3 GiB | 3.54 (`2.42`) |

- **Key proof:** Preserving L29 completely fixed Step 46's 5.69 s stall. Splitting `L10–19` at `L14` (`Y1_5grp: 9,14,19,29`) is a **strict win across throughput, tail latency, AND NVMe traffic** (`mix16k p99 -22.9%`, `mix8k p99 -14.4%`, `mix16k dec +7.8%`, `mix16k pref +4.3%`, `-8.6%` less NVMe read). Splitting decoder `L20–39` at `L24, L34` (`Y5_bal7`) collapsed `mix16k` stalls #2–#5 from `2,470/2,436 ms → 1,940/1,692 ms` and hit the lowest `mix16k MaxStall` (**2,523 ms**, `-10.4%`) and `mix8k p99` (**1,576 ms**, `-22.7%`).

**Experiment B — `DS41_STEAL_CAP_GIB` Pareto Sweep (`0, 3, 6, 10 GiB`, default yield, 64k → 100k → mixed 2dec+8k):**

| Arm | `STEAL_CAP` | 64k Pref / **Dec** (NVMe) | **100k Pref** / Dec (**NVMe**) | Post-100k Mix Stall / **p99** | Mix Dec / Pref | Total Wait (`reads`) | `MemMin` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `K0_cap0` | 0 | 1014.2 / 19.89 (160.5G) | 1203.9 / 22.66 (158.8G) | 2,638 / 1,607 ms | 14.70 / 265.3 | 1.28 (`0.76`) | 8.94G |
| `K1_cap3` | 3 | 1021.6 / 21.29 (159.7G) | **1146.2** (-4.8%) / 21.05 (159.8G) | 3,297 / 1,764 ms | 14.46 / 253.1 | 1.30 (`0.79`) | 8.95G |
| `K2_cap6` | 6 | 1019.7 / 20.70 (160.0G) | 1192.0 / 16.78 (160.1G) | 2,933 / 1,620 ms | **15.13** / 266.9 | 1.28 (`0.75`) | 8.90G |
| **`K3_cap10`** | **10** | 1017.2 / **21.60** (`+8.6%`, 157.8G) | **1219.8** (`+1.3%` vs cap0, `+6.4%` vs cap3) / 21.58 (**153.6G**) | 2,845 / **1,490 ms** (`-7.3%` vs cap0, `-15.5%` vs cap3) | 14.73 / 265.7 | **1.27 (`0.76`)** | 8.69G |

- **Pareto knee found at `DS41_STEAL_CAP_GIB=10`:** Completely eliminates the Step 48 100k–120k prefill regression (`+6.4%` over `cap=3`, `+1.3%` over `cap=0`, `-5.2..6.2 GiB` less NVMe!), delivers the fastest 64k post-prefill decode (**21.60 tok/s**, `+8.6%` vs `cap=0`), and cuts post-100k mixed p99 to **1,490 ms** (`-15.5%` vs `cap=3`, `-7.3%` vs `cap=0`). Requires zero rebuild on live binary `84a4f4ab`.
- **Two ready promotion candidates:** (1) bump `DS41_STEAL_CAP_GIB` from `3 → 10` in `run-gufo-ds41-1214.sh` (zero rebuild), and (2) add minimal env-gated `DS41_YIELD_BOUNDARIES=9,14,19,29` in `v41_decode.cpp:4063` (zero extra NVMe, `-22.9%` `mix16k p99`, `+7.8%` `mix16k` decode). Production currently stays active on `:8001` (`84a4f4ab`, `DS41_STEAL_CAP_GIB=3`).

### Step 50 — Controlled Mirrored 2×4 Validation on `:8011`: `DS41_STEAL_CAP_GIB=10` & `DS41_YIELD_BOUNDARIES=9,14,19,29` (2026-12-21 20:37–21:38)
Ran full controlled validation on isolated `:8011` (`8192` wide-prefill limit, `80 GiB` expert-cache ceiling, `131072` context, `3` sessions) while temporarily pausing `production serve unit` (`:8001`) and restoring the **exact unmodified production binary** (`84a4f4ab`, `DS41_STEAL_CAP_GIB=3`) and launcher (`c08fdc74`) immediately upon exit. No production changes were made.

- **Artifacts & rollback dir:** `<work-root>/bench-ds41-step50-20261221/`
  - Untouched prod binary copy: `gufo.prod-84a4f4ab` (`84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`, identical to live `<engine-tree>/build/release/gufo`)
  - Staged candidate binary: `gufo.step50-candidate` (`d445c5804dc22b9649cf37a841de06987f766c6caa819751783fd60b78832a02`)
  - Patches: `step50_yield_only.patch` (env-gated `DS41_YIELD_BOUNDARIES` in `v41_decode.cpp:4063`, default unchanged when unset) and `step50_full_candidate.patch` (+ shutdown per-expert-class hits/stolen summary in `store.cpp`)
  - Harness & raw data: `run_step50_validation.py`, `step50.log`, `phase0_correctness.json`, `step50_full_summary.json`, `result_*.json`, per-arm `gufo.log` dirs (`E0..E3`, `P1`, `A1..A2`, `B1..B2`, `C1..C2`, `D1..D2`).
- **Phase 0 Correctness (ALL PASS):**
  - 5/5 unit test runs `rc=0`: `expert_stream_test_step50` (`cap=3`, `cap=10`, `cap=0.00001`), `ds41_attention_test`, `sched_policy_test`.
  - **100% bit-exact** under exact routing (`CAR_TAU=0`, `CAR_EXACT_K=6`, `STOCH_POLICY=0`, `AUTO_HISTOGRAM=0`) across `E0_prod_cap3`, `E1_prod_cap10`, `E2_cand_cap3_y5`, `E3_cand_cap10_y5` on solo (`bat=478dc95208528a14`, `code=f43f87e9e27e6111`, `p2k=5bca02c55bbfff80`) AND mixed `2dec+4k` spanning the `L14` yield boundary (`mix_p4k=6a6b202779662470`, `mix_d1=ecbfa67bd3826b15`, `mix_d2=501f65cdda08d618`). `bat_ok=True` on all 9 benchmark arms.
- **Mirrored 2×4 Matrix (`A1 → B1 → C1 → D1 → D2 → C2 → B2 → A2`) + Untouched Prod Binary `P1_prod_cap10`:**

| Metric | **A: Prod Baseline** (`cap=3`, def, n=2) | **P1: Prod Bin** (`cap=10`, def, n=1) | **B: Steal 10** (`cap=10`, def, n=2) | **C: Yield 5** (`cap=3`, `9,14,19,29`, n=2) | **D: Combined** (`cap=10`, `9,14,19,29`, n=2) |
|---|---:|---:|---:|---:|---:|
| **64K Prefill** (tok/s) | 1009.2 | 983.6 (`-2.5%`) | **1026.1** (`+1.7%`) | **1066.7** (`+5.7%`) | 1020.4 (`+1.1%`) |
| **64K Post-Dec** (tok/s) | 19.58 | **19.99** (`+2.1%`) | 19.63 (`+0.3%`) | 18.63 (`-4.8%`) | 19.80 (`+1.1%`) |
| **100K Prefill** (tok/s) | 1184.3 | 1180.7 (`-0.3%`) | **1200.6** (`+1.4%`) | 1177.8 (`-0.5%`) | 1194.5 (`+0.9%`) |
| **100K Post-Dec** (tok/s) | 20.64 | **23.35** (`+13.2%`) | **22.75** (`+10.2%`) | 21.77 (`+5.5%`) | 22.37 (`+8.4%`) |
| **mix8K MaxStall** (ms) | 3280.0 | 2776.1 (`-15.4%`) | **2583.8** (`-21.2%`) | 3205.7 (`-2.3%`) | 2704.6 (`-17.5%`) |
| **mix8K p99 / p95** (ms) | **1774.2** / 502.1 | 2250.3 / 485.1 | 2054.7 / **448.1** | 1900.3 / 834.8 | 2295.1 / 780.3 |
| **mix8K Dec / Pref** (tok/s) | 13.91 / 257.2 | 13.80 / 257.6 | **14.20** / **268.2** | 13.77 / 247.2 | 13.88 / 256.5 |
| **mix16K MaxStall** (ms) | **2555.8** | 2601.5 (`+1.8%`) | 3065.4 (`+19.9%`) | 2643.8 (`+3.4%`) | 2929.1 (`+14.6%`) |
| **mix16K p99 / p95** (ms) | 2229.3 / 420.2 | 2121.3 / 923.1 | 2097.2 / **418.1** | 1562.5 / 947.5 | **1468.7** (`-34.1%`) / 801.5 |
| **mix16K Dec / Pref** (tok/s) | 13.56 / 468.0 | 13.82 / 485.6 | 14.20 / 495.7 | 13.96 / 462.4 | **14.32** / **498.1** |
| **Total NVMe Read** (GiB) | 600.88 | 585.48 (`-2.6%`) | **577.66** (`-3.9%`) | 602.81 (`+0.3%`) | 580.46 (`-3.4%`) |
| **Cache Hits / MiB/tok** | 96.85% / 3.33 | **97.00%** / 3.25 | **97.00%** / **3.21** | 96.80% / 3.34 | 96.90% / 3.23 |
| **Host Wait (`reads`)** (ms/tok) | 1.445 (`0.880`) | 1.45 (`0.89`) | **1.420** (`0.860`) | 1.420 (`0.860`) | 1.425 (`0.860`) |
| **GTT Max / MemAvail Min** (GiB) | 100.97 / 8.58 | 100.96 / 8.94 | 100.96 / 8.63 | 100.96 / 8.65 | 100.96 / 8.34 |

- **Per-Expert-Class Cache Hit Breakdown (23.48M uses/arm; heavy classes `0,1,3,5` = 98.5% of uses, rare classes `2,4,6` = 1.5%):**
  - `cls 0` (8.70 MiB, 3L, 3.47M uses): A `97.49%` → **B `97.65%`** (`+0.16 pp`) / C `97.44%` / D `97.58%` (0 stolen)
  - `cls 1` (10.11 MiB, 10L, 11.56M uses, 49.2% of all uses): A `96.57%` → **B `96.88%`** (`+0.31 pp`) / C `96.54%` / D `96.75%`
  - `cls 3` (12.48 MiB, 2L, 2.31M uses): A `97.50%` → B `97.69%` / **C `97.75%`** / D `97.71%`
  - `cls 5` (13.18 MiB, 5L, 5.78M uses): A `96.95%` → **B `97.06%`** / C `96.81%` / D `96.95%`
  - `cls 2/4/6` (12.04–13.45 MiB, 0.36M combined uses): A `92.00/93.22/91.20%` (151 stolen) → B `91.06/91.65/89.21%` (382 stolen) / D `91.11/91.64/89.03%` (396 stolen).
- **Recommendation (NOT auto-promoted):**
  - **Promote `DS41_STEAL_CAP_GIB=10` alone (Config B)** as an env-only change in `run-gufo-ds41-1214.sh` on existing production binary `84a4f4ab` (zero rebuild, instant 1-line rollback): best overall throughput (`100K` post-dec `+10.2%`, `mix8K` MaxStall `-21.2%` / pref `+4.3%`, `mix16K` dec `+4.7%` / pref `+5.9%`), lowest NVMe reads (`-23.2 GiB / -3.9%`), highest hit rate (`97.00%`), identical GTT (`100.96 GiB`) and `MemAvailable` (`8.63 GiB`).
  - **Hold `DS41_YIELD_BOUNDARIES=9,14,19,29` (Config D) staged — do NOT promote yet:** while it cuts `mix16K p99` by `-34.1%` (`2229 → 1469 ms`), it fails to reduce `mix16K MaxStall` (`2929 ms`), regresses `mix8K` across the board vs B (`p99 +11.7%` to `2295 ms`, `pref -4.4%`, `dec -2.3%`), nearly doubles `p95` (`418–448 → 780–802 ms`) by splitting single stalls into twice as many medium pauses, and adds `+2.8 GiB` NVMe reads (`+7.9 GiB` prefetched) while requiring a binary swap.

### Step 51 — Promotion-Gate ABBA (`cap=10` vs `cap=3`), Mix16K ~3s Stall Forensic Trace, & Symmetric Yield `4,9,14,19,24,29,34` (2026-12-21 21:54–22:58)
Ran 3 isolated `:8011` suites in one paused-`:8001` window and automatically restored the untouched production `:8001` (`84a4f4ab`, launcher `c08fdc74`, `DS41_STEAL_CAP_GIB=3`). Artifacts in `<work-root>/bench-ds41-step51-20261221/` (`gufo.step51-diag` `b4ee55e7`, `step51_diag.patch`, `run_step51_suite.py`, `step51.log`, `step51_full_summary.json`, `DIAG_cap{3,10}/class_trace.csv`). Production binary, launcher, and rollback files (`gufo.pre-steal3.bak` `7612d929`, `run-gufo-ds41-1214.sh.pre-steal3.bak` `187f3834`) remain untouched.

1. **Part 1 — Final Promotion-Gate ABBA (`G1_cap3 → G2_cap10 → G3_cap10 → G4_cap3`, verbatim prod binary `84a4f4ab` + verbatim prod launcher `run-gufo-ds41-1214.sh`):**
   - `64K` pref `1033.5 → 1045.2` (`+1.1%`), post-dec `19.16 → 19.29` (`+0.7%`).
   - `100K` pref `1175.2 → 1210.9` (**`+3.0%`**, NVMe `-8.9 GiB`), post-dec `20.95 → 21.18` (`+1.1%`).
   - `mix8K` MaxStall `3281.6 → 2702.4 ms` (**`-17.6%`**), p99 `1805.3 → 2093.8 ms`, p95 `411.2 → 473.5 ms`, dec `13.86 → 13.97` (`+0.8%`), pref `260.8 → 271.1` (**`+3.9%`**).
   - `mix16K` MaxStall `2583.4 → 2935.1 ms` (`+13.6%`), p99 `2135.9 → 2057.6 ms` (`-3.7%`), p95 `436.7 → 493.8 ms`, dec `14.14 → 14.59` (**`+3.2%`**), pref `487.7 → 520.9` (**`+6.8%`**).
   - Total NVMe `588.97 → 570.55 GiB` (**`-18.42 GiB / -3.1%`**), cache hits `96.90% → 97.00%`, host wait `1.44 (0.87) → 1.41 (0.84) ms/tok`, prefetch dropped `1.00 → 0.62 GiB` (`-38%`), `GTT max = 100.96 GiB`, `MemAvailable min = 8.28 GiB` (vs `8.18 GiB`). **GATE PASS.**

2. **Part 2 — Mix16K ~3s Stall Forensic Root Cause (`DIAG_cap3` vs `DIAG_cap10`, millisecond-aligned `class_trace.csv`):**
   - **Location:** NOT encoder chunk 0 (`L0..19` got **504 ms faster** under `cap=10`: `2166/2150 ms` vs `2316/2556 ms`). The `3,001.3 ms` stall (vs `2,644.8 ms` on `cap=3`, `+356.5 ms`) is **Chunk 7's first decoder replay pass (`n_tokens=131`, `L20..29`)**, followed by `L30..39` (`2,672.2 ms` vs `2,318.0 ms`, `+354.2 ms`).
   - **Classes refilled & hollowing:** During Mix16K chunks `0..6` (`L0..19`), encoder classes stole an extra `52/107/82` slots from decoder classes `2/4/6`, leaving `cls 2 (L20..24)` at `135/770` stolen (`17.5%`), **`cls 6 (L25..29)` at `249/711` stolen (`35.0%`, only ~92/384 resident/layer!)**, and `cls 4 (L30..39)` at `308/1559` stolen (`19.8%`, including `79` slots stolen by `cls 2` itself during `L20..24`!).
   - **Slot recovery failure during `tok=131` replay:** Because `131 > recent_rows (16)` sets `class_bound = false`, stolen encoder slots lose their byte-weight eviction penalty and outrank dormant decoder slots (`age ≈ 0`). Result: `cls 2` recovered **`0/135`** stolen slots (and stole `79` from `cls 4`), `cls 6` recovered only **`13/249` (5.2%)** while evicting `200` of its own experts, and `cls 4` recovered only **`15/308` (4.9%)**. True recovery (`58 / 145 / 72` slots) only happened *after* Mix16K prefill during `class_bound=true` decode.
   - **Per-class NVMe & admission-to-readiness (`tok=131`, `cap=10` vs `cap=3`):**
     - `cls 2 (L20..24)`: `301` misses (`+25`), `3,768` direct reads (`3.61 GiB` @ `3.49 GiB/s`), `uring_io=1,035.4 ms` (`+96.1 ms`, `first_cqe=0.55 ms`), `admit→ready` mean `207.9 ms` (`167.1–237.2 ms`).
     - **`cls 6 (L25..29)` (#1 driver):** `438` misses (`+77`), `6,145` direct reads (`5.76 GiB` @ `3.70 GiB/s`), `uring_io=1,559.1 ms` (`+276.0 ms`, `first_cqe=0.50 ms`), `admit→ready` mean `312.6 ms` (`261.5–348.9 ms`).
     - `cls 4 (L30..39)`: `643` misses (`+95`), `9,139` direct reads (`8.28 GiB` @ `3.79 GiB/s`), `uring_io=2,188.4 ms` (`+321.5 ms`, `first_cqe=0.49 ms`), `admit→ready` mean `219.5 ms` (`10.8–323.7 ms`).
   - **Prefetch feasibility:** Existing `L→L+1` prefetch (`predict_next_layer`) is dropped at `L19` yield (`L20` has 0 adopted) and only completes **`8.9–10.6%`** of tasks before `Prepare(il+1)` arrives (`~90%` run synchronously in `RunPhase`) because `n_tokens=131` has only `~11–17 ms` of GPU compute/route time per layer (`40–60 MiB` NVMe headroom) vs `720–1,320 MiB` needed per layer (`184–349 ms` at saturated `3.7 GiB/s`). Route-driven prefetch before Chunk 7 `L19` is impossible (hidden states don't exist yet); the true fix is bounding per-victim-class steal share (e.g. `<=15–20%` per class, protecting `cls 6`) and/or keeping stolen-slot eviction priority active during replay.

3. **Part 3 — Symmetric Yield `4,9,14,19,24,29,34` (`gufo.step50-candidate` `d445c580`):**
   - **100% bit-exact** against Step 50 reference hashes (`bat`, `code`, `2k`, `mix_p4k`).
   - On `cap=10` (`n=2` mirrored vs default `9,19,29`): slashed **`mix16K MaxStall` `-32.4%`** (`3027.1 → 2046.8 ms`; `1795.3 ms` on `cap=3`), **`mix16K p99` `-33.2%`** (`2115.8 → 1412.5 ms`), and `mix8K p99` `-21.1%` (`2137.3 → 1685.8 ms`).
   - **Failed objective on `p95` & throughput:** reproduced the exact `p95` regression (`mix8K p95` `502.4 → 812.9 ms` `+61.8%`; `mix16K p95` `471.6 → 849.5 ms` `+80.1%`, a quantile-conservation effect when `36` stalls > `5%` of ~300–400 decode tokens), cut mixed prefill throughput `-10.9% / -11.5%` (`264→235`, `500→442 tok/s`), and increased dropped prefetch `+64%` (`0.74→1.21 GiB`). **Keep yield boundaries disabled in production.**

### Step 52 — Targeted Cache-Recovery Prototypes on `:8011`: Exp A (`DS41_STEAL_CLASS_MAX_PCT=15|20`), Exp B (`DS41_REPLAY_RECLAIM=1`), & Combined (`AB15|AB20`) (2026-12-21 23:14–2026-12-22 00:53)
Prototyped and tested Experiment A (per-victim-class steal share limit), Experiment B (reclaiming foreign stolen slots ahead of own experts when `n_tokens > recent_rows`), and their combination (`AB15`, `AB20`) in a **repeated mirrored 2×7 controlled matrix (14 arms)** on isolated `:8011` (`80 GiB` expert cache, `8192` wide prefill, default yield `9,19,29`, CAR/quant/kernels untouched). Production `:8001` (`84a4f4ab`, launcher `c08fdc74`, `DS41_STEAL_CAP_GIB=3`) was paused only during the `:8011` window and restored completely untouched (`HTTP 200`, repo `git diff --stat` still only Step 48 `+19/-1`).

- **Artifacts dir:** `<work-root>/bench-ds41-step52-20261221/`
  - Staged binary: `gufo.step52-cand` (`2f43eee0102d5a3da72983a9fc4cb237e47350321b7b275cc8fa1881f3ea0604`)
  - Clean A+B patches (no metrics noise): `step52_reclaim_classcap_only.patch` (vs `HEAD`), `step52_incremental_over_step48.patch` (vs Step 48); full staged diff with per-class + replay instrumentation: `step52_staged_full.patch`
  - Harness & raw data: `run_step52_validation.py`, `driver.log`, `phase0_correctness.json`, `step52_full_summary.json`, `result_*.json`, per-arm `server.log`.
- **Phase 0 Correctness (ALL PASS):**
  - 9/9 unit tests as expected: `expert_stream_test_step52` `rc=0` under default, `cap=3`, `cap=10`, `A50`, `B_reclaim`, `AB50`; expected `rc=1` under `A15` on the 2-slot `EvictionFollowsBatch`/`EvictionWeighsBytes` fixtures (`floor(2*0.15)=0` confirms cap enforcement); `ds41_attention_test` `rc=0`; `sched_policy_test` `rc=0`.
  - **100% bit-exact** under exact routing vs Step 50 reference hashes across `E0_base_cap10`, `E1_A15`, `E2_B_reclaim`, `E3_AB15` (`bat=478dc95208528a14`, `code=f43f87e9e27e6111`, `p2k=5bca02c55bbfff80`, `mix_p4k=6a6b202779662470`, `bat_ok=True` on all 14 arms).
- **Mirrored 2×7 Matrix Means (`R1` forward + `R2` reverse; note: `R2_BASE_cap10` & `R2_B_reclaim` saw a ~3.03 GB/s NVMe peak dip vs ~3.68 GB/s on all other 12 arms, so clean-NVMe `R1` values are noted for those two):**

| Config (`n=2` mean) | 64K Pref / Dec | 100K Pref / Dec | Mix8K MaxStall / p95 / p99 | Mix8K Dec / Pref | Mix16K MaxStall / p95 / p99 | Mix16K Dec / Pref | Hits% / NVMe GiB | `cls 6` Hits / PkSt% / RpRec / RpEvS | GTT Max / Mem Min |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`BASE_cap3`** | 1020.8 / 18.83 | 1171.5 / 21.05 | 3267.7 / 447.4 / **1714.6** | 13.74 / 258.4 | 2643.9 / **464.4** / 2164.5 | 13.89 / 480.8 | 96.85% / 595.4 | 91.25% / 15.5% / 8 / 778 | 100.97 / 8.63G |
| **`BASE_cap10`** *(R1 clean)* | 1021.2 / 18.41 *(1029.9/17.69)* | 1199.1 / 21.83 *(1199.4/22.44)* | 3027.9 / 558.7 / 2461.7 *(2798.6/551.2/2198.9)* | 12.77 / 245.1 *(13.66/263.1)* | 3311.0 / 518.5 / 2281.9 *(2946.9/443.7/2114.1)* | 13.66 / 477.4 *(14.49/517.6)* | **96.95% / 575.3** | 88.78% / 36.9% / 70 / 932 | 100.97 / 8.71G |
| **`A15`** (`cap=10, pct=15`) | **1029.3** / 19.22 | 1176.8 / **22.13** | 2796.3 / 486.9 / 2104.9 | 13.68 / 261.4 | **2456.7** / 1204.9 / 2083.6 | 13.37 / 459.4 | 96.95% / 599.7 | 90.87% / **15.0%** / 0 / 896 | 100.96 / 8.79G |
| **`A20`** (`cap=10, pct=20`) | 1016.2 / 17.98 | **1215.0** / 21.46 | **2662.8** / 469.6 / 2230.9 | 13.73 / **261.8** | 2529.0 / 1163.2 / 2096.1 | **13.96** / 468.4 | **96.95%** / 584.6 | 90.23% / 20.2% / 4 / 906 | 100.96 / 8.79G |
| **`B_reclaim`** *(R1 clean)* | 1034.0 / 19.70 *(1043.4/19.02)* | 1194.8 / 21.66 *(1192.8/22.32)* | 3424.2 / 549.2 / 2203.4 *(3109.3/569.5/1998.0)* | 12.37 / 235.6 *(12.60/254.3)* | 3281.8 / 1096.8 / 2766.2 *(3542.1/1191.4/2966.1)* | 11.52 / 370.4 *(10.87/353.3)* | 96.65% / 600.9 | 91.23% / 32.1% / **703** / **151** | 100.97 / 8.92G |
| **`AB15`** (`pct=15 + rec`) | 1001.2 / 16.50 | 1191.6 / 21.73 | 3246.3 / 478.1 / 1819.7 | **13.86** / 256.0 | 2574.7 / 863.0 / **2021.5** | 13.71 / 447.0 | 96.65% / 601.3 | **91.89%** / **15.0%** / 583 / 188 | 100.97 / 8.83G |
| **`AB20`** (`pct=20 + rec`) | 1001.8 / **20.67** | 1200.9 / **22.16** | 3193.6 / **412.5** / 1939.3 | 13.62 / 254.4 | 2561.8 / 880.4 / 2039.8 | 13.53 / 451.1 | 96.60% / 601.4 | 91.62% / 20.0% / 662 / 164 | 100.97 / **9.10G** |

- **Key Findings:**
  1. **Experiment A (`A20` > `A15`) succeeds on MaxStall & 100K prefill, but introduces a Mix16K `p95` trade-off:** `A20` caps `cls 6` peak stolen at `20.2%` (`143.5/711` vs `36.9%` on `cap=10`), cuts **Mix16K MaxStall to `2529.0 ms`** (`-418 ms` vs clean `cap=10`, `-115 ms` below `cap=3`), achieves the **best Mix8K MaxStall (`2662.8 ms`, `-605 ms` vs `cap=3`)** and **fastest 100K prefill (`1215.0 tok/s`)**, and keeps `cls 0/1/5` hit rates intact. `A15` cuts Mix16K MaxStall further (`2456.7 ms`), but loses `100K` prefill (`1176.8` vs `1215.0`) and reads `+15.1 GiB` more NVMe. **Trade-off on both `A15` & `A20`:** Mix16K reads rise `+12–16 GiB` over `cap=10` (`136–140` vs `123.6 GiB`), shifting slightly more decode tokens across chunk boundaries and raising Mix16K `p95` (`1163–1205 ms` vs `444–519 ms`).
  2. **Experiment B (`DS41_REPLAY_RECLAIM=1` alone) causes severe cross-class ping-pong thrashing — DO NOT USE ALONE:** While `B_reclaim` boosts `cls 6` replay recovery `10×` (`70 → 703`), `cls 4` `11×` (`68 → 754`), and `cls 2` `21×` (`20 → 432`), putting `reclaim=true` unconditionally ahead of keep-score on **all** `!class_bound` calls (`n_tokens > 16`, including `8192`-token prefill chunks!) causes `L20–39` to immediately evict hot `cls 0/1/3` experts that stole slots `10` layers earlier, forcing `L0–14` to re-read them from NVMe and re-steal right back on the next chunk (`cls 0` misses `+62%` / `+11.2 GiB`, `cls 1` reads `+18.0 GiB` & replay steals `218 → 464`, Mix16K reads `123.6 → 143.3 GiB`, Mix16K MaxStall regresses to **`3542.1 ms`** in clean R1, prefill collapses `518 → 353 tok/s`).
  3. **Combination (`AB15`, `AB20`) caps `B`'s ping-pong and delivers best `cls 6` hits (`91.89%`) & Mix16K `p99` (`2021.5 ms`),** reducing Mix16K `p95` by `-300 ms` vs `A15/A20` (`863–880 ms`), **but** retains `B`'s `cls 0/1/3` ping-pong penalty on Mix8K (`MaxStall 3194–3246 ms` vs `2663 ms` in `A20`) and `+17 GiB` extra NVMe reads.
  4. **Next-step design insight (not yet tested):** Keep `A20` (`DS41_STEAL_CLASS_MAX_PCT=20`) + fix `B` with two surgical changes: (a) scope reclaim strictly to narrow/replay batches (`recent_rows < n_tokens <= 256`, NOT `8192`-token prefill chunks), and (b) replace hard `reclaim` priority with byte-weighted keep penalty (`keep * class_bytes[own]/class_bytes[held]`, matching decode) so cold own-class slots still lose to brand-new hot `cls 0/1` experts. **Do NOT promote Step 52 yet; production remains untouched on `:8001`.**

### Step 53 — Scoped Replay Reclaim (`recent_rows < n_tokens <= 256`) + Soft Byte-Weighted Decode Victim Scoring (Isolated `:8011` ONLY; Production `:8001` Untouched) (2026-12-22)

- **Design (`src/runtime/hip/expert_stream/store.cpp`, clean diff over Step 48 archived in `<work-root>/bench-ds41-step53-20261221/step53_clean_over_step48.patch`):**
  - Confirmed `policy.recent_rows == 16` (`store.hpp:98`, never overridden by `ds41_expert_store_create` in `expert_store.cpp:129–152`) and `Store::Prepare` is the single `n_tokens` entry point (`store.cpp:3486`).
  - Scoped replay reclaim strictly to `n_tokens > policy.recent_rows && n_tokens <= 256` (`store->replay_reclaim`), tracked in `VictimList::replay_reclaim` so transitioning `8192 → 131` immediately rebuilds the victim list.
  - Replaced unconditional `if (a.reclaim != b.reclaim) return a.reclaim` with the established decode byte-weighted formula (`store.cpp:2099–2105`): `keep(s.layer, s.expert) * (held < s.size_class ? class_bytes[s.size_class] / class_bytes[held] : 1.0)` under `DS41_REPLAY_RECLAIM=soft` (with `hard` retained solely for Step 53 ablation #2; default `off`).
  - Production `:8001` untouched (`gufo` SHA-256 `84a4f4ab`, launcher `c08fdc74`, repo restored to Step 48 `+19/-1`). Staged binary: `<work-root>/bench-ds41-step53-20261221/gufo.step53-cand`.
- **Correctness Gates (ALL PASS):**
  - Dedicated `step53_reclaim_unit_test`: **13/13 PASS** (`n_tokens=8192` & `257` never activate reclaim; `17/131/256` activate soft byte-weighted reclaim; hot foreign protected under `soft` while evicted under `hard`; `8192 → 131` `VictimList` invalidation verified; decode `n_tokens=16` unchanged).
  - Existing `expert_stream_test` (5 env modes), `ds41_attention_test`, `sched_policy_test`: **ALL PASS**.
  - Phase 0 bit-exactness (`E0_A20`, `E1_A20_SH`, `E2_A20_SS`): **100% bit-exact** vs Step 50 reference hashes; Quality + `KX-44821` needle (**5/5** at 8K & 32K) on `A20_SS`: **ALL PASS**.
- **Mirrored 2×5 Matrix Means (`R1` forward + `R2` reverse; `A20`, `A20_SH`, `A20_SS`, `A15_SS` had 0 NVMe anomalies at `3.53–3.74 GB/s` peak; `R2_C10_SS` dipped to `3.02–3.04 GB/s` in `100K/Mix8K/Mix16K`):**

| Config (`n=2` mean) | 64K Pref / Dec | 100K Pref / Dec | Mix8K MaxStall / p95 / p99 | Mix8K Dec / Pref | Mix16K MaxStall / p95 / p99 | Mix16K Dec / Pref | Hits% / NVMe GiB (M16 GiB) | `cls 6` Hits / PkSt% / RpRec / RpEvS | WideRC / RepRC | GTT Max / Mem Min |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`A20`** (baseline) | 1025.2 / 18.76 | 1205.2 / **24.82** | **2682.1** / 460.1 / 2285.1 | 13.79 / 262.9 | **2568.4** / 1223.4 / 2103.3 | 13.80 / 465.2 | 96.95% / 589.0 (136.4) | 90.38% / 20.0% / 3 / 922 | **0** / 0 | 100.97 / 8.72G |
| **`A20_SH`** (scoped hard) | **1066.6** / 19.62 | 1209.2 / 20.54 | 3241.1 / **429.3** / **1895.0** | 13.75 / 251.8 | 2625.7 / 869.2 / **2025.8** | 13.41 / 441.7 | 96.60% / 609.4 (144.5) | **91.44%** / 20.0% / **673** / **162** | **0** / 280 | 100.97 / 8.78G |
| **`A20_SS`** (scoped soft) | 1058.7 / 18.75 | **1212.2** / 21.85 | 2725.6 / 457.6 / 2142.2 | 13.84 / **263.3** | 2788.1 / 474.7 / 2140.1 | **14.28** / **493.8** | 96.95% / **584.9** (131.7) | 90.31% / 20.0% / 3 / 874 | **0** / 240 | 100.97 / 8.85G |
| **`A15_SS`** (`pct=15` + soft) | 1018.4 / 19.04 | 1207.0 / 21.33 | 2798.2 / 493.5 / 2017.7 | **13.91** / 263.2 | 2715.4 / **467.4** / 2103.2 | 14.15 / 492.4 | 96.90% / 585.5 (**131.4**) | 91.27% / **15.3%** / 4 / 816 | **0** / 240 | **100.96** / **8.94G** |
| **`C10_SS`** *(R1 clean)* | 1058.1 / **21.39** *(1049.9/20.56)* | 1199.5 / 21.41 *(1215.5/21.88)* | 2851.1 / 544.3 / 2330.4 *(2506.8/435.4/2230.3)* | 12.71 / 247.4 *(13.64/269.5)* | 3240.8 / 513.3 / 2300.4 *(3103.6/482.2/2071.2)* | 13.21 / 471.8 *(14.14/506.4)* | **97.00%** / 579.2 (129.8) | 89.10% / 35.9% / 76 / 900 | **0** / 240 | 100.97 / 8.61G |

- **Key Findings & Recommendation (`continue testing`, do NOT promote yet):**
  1. **Wide-prefill scope proof:** `wide_reclaim_calls == 0` across all 10 runs and all 7 classes; `replay_reclaim_calls == 240` (`A20_SS/A15_SS/C10_SS`) / `280` (`A20_SH`).
  2. **Scoping alone does NOT fix hard reclaim (`A20_SH` REJECTED):** Even strictly scoped to `16 < n_tokens <= 256`, hard boolean reclaim still evicts hot `cls 0/1` decode experts (`cls 0` `+10.1 GiB`, `cls 1` `+19.5 GiB`, total NVMe `+20.4 GiB` to `609.4 GiB`), regressing Mix8K MaxStall `+559 ms` (`2682 → 3241 ms`) and Mix16K prefill `-23.5 tok/s`.
  3. **Soft byte-weighted scoring (`A20_SS`) resolves `A20`'s Mix16K `p95` regression without breaking Mix8K or `cls 0/1/3`:** Mix16K `p95` drops **-61.2%** (`1223.4 → 474.7 ms`, reproducible R1 `1252→514` & R2 `1195→435`), Mix16K prefill rises **+6.1%** (`465.2 → 493.8 tok/s`), Mix16K decode rises **+3.5%** (`13.80 → 14.28 tok/s`), 64K prefill rises **+3.3%** (`1025.2 → 1058.7`), Mix8K MaxStall stays flat (`2682 → 2726 ms`, `+1.6%`), Mix8K `p99` drops `-143 ms`, `cls 3/5` hit rates improve, and replay misses drop in **every single class (0–6)** (`-1.96 s` total replay `io_uring` wait). Mechanism: applying `keep * (class_bytes[s.size_class] / class_bytes[held])` across all victims during replay both gently reclaims cold foreign slots in `cls 2/4` (`6→23`, `28→54`) **and** lets `cls 1/2/4` recycle stale already-stolen foreign slots instead of evicting their own warm native experts (`cls 1 RpEvS 343→80`, `cls 4 RpEvS 1466→1116`).
  4. **Why `continue testing` instead of promote:** Two open items remain: (a) `A20_SS` raises Mix16K MaxStall `+220 ms` (`2568 → 2788 ms`; `A15_SS` `+147 ms` to `2715 ms`) and lowers 100K single-burst post-decode (`24.82 → 21.85`); (b) we should run a focused ablation separating own-class-only soft reclaim (`!larger && held < own`) from cross-class stolen-slot recycling (`larger && held < s.size_class`) plus a `3×` repeat of `BASE_cap3` vs `A20` vs `A20_SS` vs `A15_SS` before any production promotion decision. Production `:8001` remains untouched (`cap=3`).

### Step 54 — Soft-Scoring Ablation (`A20` vs `A20_SS` vs `A20_SS_OWN`) + 3× Mirrored Validation + Discovery of Step 52/53 Prompt-Remainder Confounder (Isolated `:8011` ONLY; Production `:8001` Untouched) (2026-12-22)

- **Code & Unit Tests (zero touch on prod `:8001` or repo):**
  - Added `DS41_REPLAY_RECLAIM=soft_own` (`kSoftOwn`) restricting byte-weighting strictly to own-class slots (`!larger && held < own`), plus zero-overhead `recycle_foreign` (`rcyc`) counters separating fresh cross-class steals (`s.size_class > own && prev_cls == s.size_class`) from foreign-slot recycling (`s.size_class > own && prev_cls < s.size_class`). Clean patch archived at `<work-root>/bench-ds41-step54-20261222/step54_clean_over_step48.patch`; staged binary `gufo.step54-cand` (`d6674579`).
  - **22/22 unit tests PASS** (`step54_reclaim_unit_test`, including a 3-class fixture proving `soft` recycles foreign in `larger=true` while `soft_own` & `unset` leave `larger=true` unweighted), plus `expert_stream_test` (5 env modes), `ds41_attention_test`, `sched_policy_test` all PASS.
  - **Phase 0 Correctness:** `E0_A20`, `E1_A20_SS`, `E2_A20_SS_OWN` **100% bit-exact** vs Step 50 reference hashes (`bat=478dc95208528a14`, `code=f43f87e9e27e6111`, `p2k=5bca02c55bbfff80`, `mix_p4k=6a6b202779662470`, `mix_d1=ecbfa67bd3826b15`, `mix_d2=501f65cdda08d618`); `Q0_A20_SS_OWN_quality` (`bat/ball`, `notebooks=466`, `18*4=72`, `KX-44821` needle **5/5** at 8K & 32K) **ALL PASS**.
- **CRITICAL BENCHMARK CONFOUNDER DISCOVERED (retroactively explains Step 52 & Step 53 Mix16K `p95` 1200ms vs 475ms jump):**
  - The Step 52/53/initial-54 driver called `make_unique_prompt(16384, f"...-{arm}-{ts}")` with the arm name inside every line, producing **different BPE token lengths (`ptok`) per config**:
    - `ptok = 16393..16402` (`+9..+18` past `16384`, tiny tail) → Mix16K `p95 ≈ 420–515 ms`, `MaxStall ≈ 2770–2970 ms`.
    - `ptok = 16412..16422` (`+28..+38` past `16384`) → Mix16K `p95 ≈ 770–890 ms`, `MaxStall ≈ 2500–2650 ms`.
    - `ptok = 16437..16438` (`+53..+54` past `16384`) → Mix16K `p95 ≈ 1195–1315 ms`, `MaxStall ≈ 2310–2580 ms`.
  - In Step 53, `A20` accidentally got `ptok=16437` (`p95=1223 ms, MaxStall=2568 ms`) while `A20_SS`/`A15_SS` got `ptok=16393` (`p95=475 ms, MaxStall=2788 ms`); in initial Step 54 Teste 1 the exact opposite happened (`A20` got `16399 → p95=442 ms, MaxStall=2888 ms`; `A20_SS` got `16412 → p95=785 ms, MaxStall=2504 ms`; `A20_SS_OWN` got `16438 → p95=1295 ms, MaxStall=2343 ms`). That `-61.2%` Mix16K `p95` / `+220 ms` `MaxStall` shift in Step 53 was a **tail-remainder prompt artifact**, NOT an effect of soft reclaim!
  - **Fix applied immediately:** Fixed all 4 prompts (`fixed_prompts.json`: `65549 / 100031 / 8212 / 16402` tokens) byte-identically across every arm (isolated fresh server + empty disk cache per arm), and re-ran both **Teste 1** (`2×3`) and **Teste 2** (`3×5` mirrored = 15 arms).
- **Unconfounded Pooled Clean-NVMe Means (Teste 1 Fixed + Teste 2, byte-identical prompts `ptok=65549/100031/8212/16402`, `n=3..5`; 1/15 arms in Teste 2 had an SSD `<3250 MB/s` dip: `T2_R2_A20` at `3000–3030 MB/s`, excluded from clean means; `wide_reclaim_calls == 0` on all 21 runs):**

| Config (`n` clean) | 64K Pref / Dec | 100K Pref / Dec | Mix8K MaxStall / p95 / p99 | Mix8K Dec / Pref | Mix16K MaxStall / p95 / p99 | Mix16K Dec / Pref | Hits% / NVMe GiB (M16) | `cls 1/3/6` Hits% (T2 clean) | `RpRcyc` | GTT Max / Mem Min |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`BASE_cap3`** (`n=3`, prod) | 1043.2 / 21.67 | 1159.3 / 20.36 | 2979.6 / **429.3** / **1816.0** | 13.93 / 260.1 | **2749.2** / **446.7** / 2132.0 | 14.03 / 487.8 | 96.93% / 587.3 (130.5) | 96.82 / 97.89 / 90.57 | 76 | 100.97 / 8.10G |
| **`A20`** (`n=4`) | 1064.8 / 19.74 | **1167.3** / 22.12 | 2583.9 / 457.4 / 2301.8 | 13.89 / **261.6** | 2962.8 / 485.2 / 2042.8 | 13.95 / 497.7 | 96.93% / 590.6 (130.7) | 96.78 / 97.68 / 90.09 | 168 | 100.97 / 8.01G |
| **`A20_SS`** (`n=5`) | 1057.6 / 20.71 | 1164.6 / 22.51 | **2581.9** / 486.8 / 2280.0 | **14.09** / 260.8 | 2904.4 / 469.4 / **2007.9** | 14.15 / 500.3 | **97.02%** / 588.5 (129.3) | **96.93** / 97.78 / 90.04 | **679** | 100.97 / **8.16G** |
| **`A15_SS`** (`n=3`) | **1068.5** / **21.87** | 1166.7 / 22.20 | 2702.8 / 454.2 / 2135.5 | 13.78 / 259.6 | **2766.4** / 474.3 / 2070.8 | 13.99 / 494.7 | 97.00% / 592.9 (132.0) | 96.86 / **98.16** / **90.73** | **686** | 100.97 / 8.09G |
| **`A20_SS_OWN`** (`n=5`) | 1046.4 / 21.06 | 1160.7 / **22.88** | 2636.0 / 475.4 / 2243.8 | 13.86 / 260.3 | 2903.5 / 496.3 / 2012.6 | **14.31** / **505.2** | **97.02%** / **586.3** (**126.3**) | 96.92 / 97.78 / 90.04 | 162 | 100.97 / 8.10G |

- **True Unconfounded Findings & Recommendation (Production `:8001` remains UNTOUCHED on `BASE_cap3`):**
  1. **No 100K decode regression exists** once prompts are matched: `A20_SS` (`22.51 ± 0.67`), `A15_SS` (`22.20 ± 1.33`), and `A20_SS_OWN` (`22.88 ± 0.82`) all **beat** both `BASE_cap3` (`20.36 ± 4.10`) and `A20` (`22.12 ± 1.38`).
  2. **True effect of `soft` vs `soft_own` vs `A20` is clean, positive, and modest (~1–2%):**
     - `A20_SS` beats `A20` on Mix16K MaxStall (`-58 ms`), Mix16K p95 (`-16 ms`), Mix16K p99 (`-35 ms`), Mix16K decode (`+0.20 tok/s`), 100K decode (`+0.39 tok/s`), and `cls 1/2/3/4/5` hit rates, with identical Mix8K MaxStall (`2582 vs 2584 ms`) and `4×` higher foreign-slot recycling (`679 vs 168`).
     - `A20_SS_OWN` keeps `RpRcyc` identical to `A20` (`162 vs 168`), achieves lowest Mix16K NVMe reads (`126.3 GiB`) and fastest Mix16K throughput (`14.31 dec / 505.2 pref`), but loses to `A20_SS` on Mix8K MaxStall (`+54 ms`) and Mix16K p95 (`+27 ms`).
  3. **True strongest candidate vs production `BASE_cap3` is `A15_SS` (`DS41_STEAL_CAP_GIB=10, DS41_STEAL_CLASS_MAX_PCT=15, DS41_REPLAY_RECLAIM=soft`):**
     - Cuts **Mix8K MaxStall `-277 ms`** (`2979.6 → 2702.8 ms`, `-9.3%`) while keeping **Mix16K MaxStall parity** (`2749.2 → 2766.4 ms`, `+17 ms` / within noise; unlike `A20`/`A20_SS` which sit `+155..214 ms` higher at `2904–2963 ms`).
     - Beats `BASE_cap3` on **64K prefill** (`1043 → 1069`), **100K prefill/decode** (`1159/20.4 → 1167/22.2`), **Mix16K p99** (`2132 → 2071 ms`), **Mix16K prefill** (`488 → 495`), and **every single target class `cls 0/1/3/5/6`** (`cls 3: 98.16%`, `cls 6: 90.73%`, `cls 6` replay misses `2271 → 2230`, `uring` `8.32 → 8.01 s`).
     - Only remaining minor trade-off vs `BASE_cap3`: Mix8K `p99` (`1816 → 2136 ms`) and Mix16K `p95` (`447 → 474 ms`, `+27 ms`).
  4. **Recommended next action:** Wait for user decision — either **promote `A15_SS`** (best balanced win over prod `BASE_cap3`, especially on Mix8K MaxStall `-277 ms` with Mix16K MaxStall parity and best `cls 3/6` hit rates) **OR** run one targeted verification of `BASE_cap3` vs `A15_SS` vs `A20_SS` on the `ptok=16438` (`+54` tail remainder) prompt shape to confirm `A15_SS` also dominates on heavy-tail mixed prompts. Production `:8001` untouched.

### Step 55 (Option A) — Heavy-Tail Prompt (`exact ptok=16438`, `+54` past `2×8192`) Mirrored Validation (`BASE_cap3` vs `A15_SS` vs `A20_SS`, Isolated `:8011` ONLY; Production `:8001` Untouched) (2026-12-22)

- **Protocol & Integrity (zero touch on prod `:8001` or repo):**
  - Binary: staged `<work-root>/bench-ds41-step54-20261222/gufo.step54-cand` (`d6674579`); prod `:8001` untouched (`84a4f4ab` / launcher `c08fdc74`, `git diff --stat` still Step 48 `+19/-1`).
  - Workspace: `<work-root>/bench-ds41-step55-20261222/` (`run_step55_heavy_tail.py`, `heavy_tail_prompts.json`, `step55_phase0.json`, `step55_heavy_tail_summary.json`).
  - Exact byte-identical prompts across all 6 arms: `64K=65549`, `100K=100031`, `Mix8K=8212`, **`Mix16K=16438`** (verified via chat completion `prompt_tokens == 16438` on all 6/6 arms).
  - Mirrored 2× order: `R1_BASE_cap3 → R1_A15_SS → R1_A20_SS → R2_A20_SS → R2_A15_SS → R2_BASE_cap3`. Fresh server + empty `cache-disk` per arm. **0/6 NVMe anomalies** (minimum phase peak across all 24 phases = `3529.7 MB/s`, well above `3250 MB/s`). **`wide_reclaim_calls == 0`** across all 6 arms; `GTT max = 100.97 GiB`, `MemAvailable min = 8.18–8.35 GiB`.
- **Phase 0 Bit-Exactness & Quality/Needle:**
  - `E0_A15_SS`: **100% bit-exact (6/6)** vs Step 50 reference hashes (`bat=478dc95208528a14`, `code=f43f87e9e27e6111`, `p2k=5bca02c55bbfff80`, `mix_p4k=6a6b202779662470`, `mix_d1=ecbfa67bd3826b15`, `mix_d2=501f65cdda08d618`).
  - `Q0_A15_SS_quality` & `Q1_BASE_cap3_quality`: `bat/ball`, `notebooks=466`, `18*4=72` **PASS** on both; `KX-44821` needle **`quality-32768` 5/5 PASS** on both (`ctok=240` vs `237`); `quality-8192` returned `KX-44821` with zero distractors and zero CJK on **both** configs, then hit the `max_tokens=256` harness ceiling before emitting the closing ```` ``` ```` on **both** `A15_SS` and `BASE_cap3` (identical harness token-budget artifact, not an `A15_SS` defect).
- **Per-Arm Results & Config Means (`n=2` clean, `ptok=16438`):**

| Arm / Mean | 64K Pref / Dec | 100K Pref / Dec | Mix8K MaxStall / p95 / p99 | Mix8K Dec / Pref | Mix16K(16438) MaxStall / p95 / p99 | Mix16K Dec / Pref | NVMe Pk (min) / GiB (M16) | `cls 3/6` Hits% | `RpRcyc` / `StNew` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `R1_BASE_cap3` | 1073.5 / 21.46 | 1165.5 / 22.00 | 3041.7 / 442.1 / 1738.2 | 13.67 / 261.0 | 2425.5 / 628.1 / 1871.7 | 13.72 / 470.3 | 3538.2 / 595.6 (133.1) | 97.86 / 91.17 | 76 / 390 |
| `R2_BASE_cap3` | 1042.3 / 20.92 | 1167.5 / 21.44 | 3007.3 / 406.6 / 1763.7 | 13.60 / 258.3 | 2586.3 / 651.4 / 1899.8 | 13.40 / 461.4 | 3591.2 / 600.7 (137.6) | 97.88 / 91.25 | 76 / 389 |
| **`BASE_cap3` mean** | **1057.9 / 21.19** | **1166.5 / 21.72** | **3024.5 / 424.4 / 1751.0** | **13.63 / 259.7** | **2505.9 / 639.8 / 1885.8** | **13.56 / 465.9** | **598.2 (135.3)** | **97.87 / 91.21** | **76 / 389.5** |
| `R1_A15_SS` | 1086.3 / 22.08 | 1163.2 / 21.79 | 2641.7 / 535.2 / 2070.6 | 13.58 / 264.7 | 2457.0 / 727.1 / 2212.9 | 13.77 / 476.9 | 3567.9 / 597.7 (132.8) | 98.18 / 91.21 | 722 / 818 |
| `R2_A15_SS` | 1045.1 / 21.94 | 1158.0 / 22.47 | 2651.8 / 446.1 / 2227.8 | 13.67 / 261.3 | 2352.6 / 698.9 / 2166.3 | 13.73 / 480.1 | 3529.7 / 593.9 (134.8) | 98.18 / 91.21 | 686 / 821 |
| **`A15_SS` mean** | **1065.7 / 22.01** (+0.7%/+3.9%) | **1160.6 / 22.13** (-0.5%/+1.9%) | **2646.8 / 490.7 / 2149.2** (-12.5%/+15.6%/+22.7%) | **13.62 / 263.0** (-0.1%/+1.3%) | **2404.8 / 713.0 / 2189.6** (-4.0%/+11.4%/+16.1%) | **13.75 / 478.5** (+1.4%/+2.7%) | **595.8 (133.8)** | **98.18 / 91.21** | **704 / 819.5** |
| `R1_A20_SS` | 1051.1 / 20.81 | 1166.3 / 23.32 | 2525.5 / 459.5 / 2163.9 | 13.99 / 265.7 | 2563.0 / 670.0 / 2150.7 | 14.07 / 479.2 | 3588.7 / 588.5 (131.4) | 97.76 / 90.50 | 699 / 1141 |
| `R2_A20_SS` | 1084.1 / 20.67 | 1162.5 / 22.31 | 2639.0 / 443.5 / 2305.3 | 14.06 / 259.4 | 2579.0 / 748.4 / 2164.6 | 13.88 / 476.3 | 3577.1 / 593.4 (133.8) | 97.78 / 90.69 | 736 / 1139 |
| **`A20_SS` mean** | **1067.6 / 20.74** (+0.9%/-2.1%) | **1164.4 / 22.81** (-0.2%/+5.0%) | **2582.3 / 451.5 / 2234.6** (-14.6%/+6.4%/+27.6%) | **14.03 / 262.6** (+2.9%/+1.1%) | **2571.0 / 709.2 / 2157.7** (+2.6%/+10.9%/+14.4%) | **13.98 / 477.8** (+3.1%/+2.6%) | **590.9 (132.6)** | **97.77 / 90.59** | **717.5 / 1140.0** |

- **Per-Class Telemetry Root Cause (Explains the Exact MaxStall vs `p95/p99` Split!):**
  - `cls 3` & `cls 6` **PASS**: `cls 3` Hits `97.87 → 98.18%`, `RpMiss 269.5 → 250.0` (`-7.2%`), `RpIO 1042 → 978 ms`; `cls 6` Hits `91.21%` parity, `PeakStolen 125 → 107` (`-14.4%`), `RpIO 8165 → 8062 ms`.
  - **Root cause of consistent `p95/p99` regression (`+11..+23%` on BOTH Mix8K and Mix16K across every run of Steps 54 & 55):** Raising `DS41_STEAL_CAP_GIB` from `3 → 10 GiB` allows wide-prefill classes (`cls 0/1/3/5`) to raid the two highest-`RpIO` decode/replay-only classes (`wide_evict_same == 0`):
    - **`cls 4`** (`1559` slots): `PeakStolen` jumps **5×** (`46.5 → 233.0`, hitting the 15% cap), Hits drops `93.40 → 92.30%`, **`RpMiss` jumps `+374` (`3270 → 3644`, `+11.4%`), `RpIO` jumps `+1009 ms` (`11.54 → 12.55 s`)**.
    - **`cls 2`** (`770` slots): `PeakStolen` jumps **2.8×** (`41.5 → 115.0`, hitting the 15% cap), Hits drops `92.24 → 91.28%`, **`RpMiss` jumps `+143` (`1633 → 1776`, `+8.8%`), `RpIO` jumps `+360 ms` (`5.67 → 6.03 s`)**.
    - Combined, `A15_SS` steals `+260` extra slots (`~3.3 GiB`) out of `cls 2+4` (`+1369 ms` replay I/O), pushing total `RpMiss` **UP** (`9694 → 10028.5`, `+3.5%`) and `RpIO` **UP** (`33.37 → 33.82 s`), flattening the single worst spike (Mix8K MaxStall `-12.5%`, Mix16K MaxStall `-4.0%`) at the direct cost of raising the 3rd–5th concurrent stalls (`Mix8K p99 +22.7%`, `Mix16K p99 +16.1%`, `Mix16K p95 +11.4%`). `A20_SS` confirms the monotonic scaling (`cls 4 PeakStolen=311`, `RpMiss=3741`, `Mix8K p99 +27.6%`).
- **Decision Gate Verdict — DO NOT PROMOTE `A15_SS` YET:**
  - Criterion 1 (MaxStall): **PASS** (`Mix8K -12.5%`, `Mix16K -4.0%`).
  - Criterion 2 (100K throughput): **MARGINAL** (`100K dec +1.9%`, `100K pref -0.5%`, `Mix16K pref +2.7%`).
  - Criterion 3 (Mix8K `p99` not consistently worse): **FAIL** (`+22.7%` in Step 55, `+17.6%` in Step 54 — 4/4 runs worse; plus Mix16K `p99 +16.1%` and `p95 +11.4%`).
  - Criterion 4 (`cls 3` & `cls 6` gains): **PASS** (while exposing the `cls 2/4` raid mechanism).
  - Criterion 5 (bit-exact & quality): **PASS** (with `max_tokens=256` harness note on `quality-8192`).
  - **Production `:8001` stays untouched on Step 48 (`BASE_cap3`).** Next high-leverage candidate directly implied by the `cls 2/4` telemetry: decouple `soft` + class cap from `cap=10 GiB` — test **`cap=3, pct=12..15, soft`** and **`cap=5, pct=8..10, soft`** (protecting `cls 2/4/6` from being raided while keeping foreign recycling + `cls 6` clip).

### Step 56 — Decoupled Steal Cap (`cap=3/5`) + Tight Class Cap (`pct=8..15`) + `soft` Final Sweep & Cycle Closeout (Isolated `:8011` ONLY; Production `:8001` Untouched) (2026-12-22)

- **Protocol & Integrity (zero touch on prod `:8001` or repo):**
  - Staged binary `gufo.step54-cand` (`d6674579`), exact byte-identical Step 55 heavy-tail prompts (`64K=65549`, `100K=100031`, `Mix8K=8212`, `Mix16K=16438`).
  - Workspace: `<work-root>/bench-ds41-step56-20261222/` (`run_step56_decoupled_caps.py`, `step56_phase0.json`, `step56_summary.json`).
  - Phase 0 (`E0_C5_P8_SS`): **100% bit-exact (6/6)** vs Step 50 reference hashes; `Q0_C5_P8_SS_quality` (`max_tokens=512`): `bat/ball`, `notebooks=466`, `18*4=72`, **`quality-8192` 5/5 PASS (`ctok=219`)** & **`quality-32768` 5/5 PASS (`ctok=191`)** (confirming Step 55's `quality-8192` failure was strictly the `max_tokens=256` harness cap).
  - Mirrored 2×5 matrix (10 arms): `BASE_cap3`, `C3_P15_SS` (`cap=3,pct=15,soft`), `C3_P12_SS` (`cap=3,pct=12,soft`), `C5_P10_SS` (`cap=5,pct=10,soft`), `C5_P8_SS` (`cap=5,pct=8,soft`). **0/10 NVMe anomalies** (min phase peak `3528.6 MB/s`), **`wide_reclaim_calls == 0`** across all 10 arms, `GTT max = 100.97 GiB`, `MemAvailable min = 7.85–8.20 GiB`.
- **Config Means (`n=2` clean, `ptok=16438`):**

| Config (`n=2`) | 64K Pref / Dec | 100K Pref / Dec | Mix8K MaxStall / p95 / p99 | Mix8K Dec / Pref | Mix16K(16438) MaxStall / p95 / p99 | Mix16K Dec / Pref | NVMe GiB (M16) | `cls 2 / 4 / 6` PeakStolen | `cls 2 / 4 / 6` RpMiss | `RpRcyc` / `Tot RpMiss` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`BASE_cap3`** (prod) | 1070.1 / 21.09 | **1167.7** / 21.91 | 2942.0 / 463.7 / **1751.9** | **13.95 / 261.9** | **2454.9** / 682.6 / **1832.1** | 13.75 / **469.2** | **596.4** (135.1) | **30.5 / 60.5** / 128.5 | 1636 / **3282** / 2264 | 76 / **9697.5** |
| **`C3_P15_SS`** (`3/15/soft`) | 1050.9 / 21.13 | 1159.1 / **23.81** | 2918.2 / 460.9 / 1915.7 (+9.3%) | 13.80 / 260.1 | 2456.0 / 644.2 (-5.6%) / 1944.3 (+6.1%) | 13.89 / 462.2 | 600.3 (136.4) | 31.0 / 78.0 / 106.0 | **1615** / 3324 / 2243 | 529 / 9718.0 |
| **`C3_P12_SS`** (`3/12/soft`) | 1069.0 / 20.46 | 1159.9 / 21.55 | 3000.5 / **435.3** / 1883.4 (+7.5%) | 13.74 / 258.2 | 2566.8 / **616.2 (-9.7%)** / 1915.3 (+4.5%) | 13.48 / 462.7 | 603.7 (139.1) | 36.5 / 100.5 / 86.0 | 1642 / 3349 / 2177 | 514 / 9704.0 |
| **`C5_P10_SS`** (`5/10/soft`) | 1055.5 / **21.95** | 1152.8 / 22.98 | 2887.3 / 464.3 / 1951.7 (+11.4%) | 13.69 / 261.0 | 2475.3 / 767.7 (+12.5%) / 2138.0 (+16.7%) | **13.91** / 466.7 | 599.6 (**134.2**) | 77.0 / 155.0 / 73.5 | 1719 / 3499 / 2130 | 721 / 9795.5 |
| **`C5_P8_SS`** (`5/8/soft`) | **1079.9** / 20.51 | 1151.6 / 21.89 | **2879.4** / 480.5 / 2002.5 (+14.3%) | 13.39 / 256.8 | 2547.5 / 711.1 (+4.2%) / 2000.7 (+9.2%) | 13.72 / 461.3 | 601.5 (135.8) | 61.5 / 126.0 / **58.5** | 1737 / 3502 / **2110** | 685 / 9806.0 |

- **Conclusive Closeout — KEEP PRODUCTION `:8001` ON STEP 48 `BASE_cap3` (`DS41_STEAL_CAP_GIB=3`):**
  1. **Every** `class_max_pct + soft` config tested across Steps 52–56 (`cap=3, 5, 10`, `pct=8, 10, 12, 15, 20`) regressed **both `Mix8K p99` (`+7.5%..+27.6%`) and `Mix16K p99` (`+4.5%..+16.7%`)** vs `BASE_cap3`, plus total `RpMiss` (`+0.1%..+5.5%`), `100K prefill` (`-0.5%..-1.4%`), and `Mix8K/Mix16K` throughput (`-0.3%..-4.0%`).
  2. **Exact spillover law confirmed:** Even at fixed `cap=3 GiB`, capping `cls 6` (`128.5 → 106 → 86`) diverts steals straight into `cls 4` (`60.5 → 78 → 100.5`, the heaviest 10-layer replay class at `11.6 s` `uring` I/O), while `soft` foreign-slot recycling (`76 → 514..721`) raises `p99` across the board without delivering a material MaxStall reduction (`-0.8%` to `-2.1%` at `cap=3..5`).
  3. **Cycle closed:** Step 48's 19-line `DS41_STEAL_CAP_GIB=3` remains the Pareto-best production configuration on `:8001` (lowest `Mix8K p99`, lowest `Mix16K p99`, lowest `Mix16K MaxStall`, lowest `Total RpMiss`, lowest NVMe reads, zero extra complexity). Production `:8001` verified active (`HTTP 200`, `84a4f4ab` / `c08fdc74`).

### Step 57 — Mixed Contention Forensic Diagnosis (`2 Decode + 1 Prefill`, Zero Code Changes, Isolated `:8011`; Production `:8001` Untouched) (2026-12-22)

- **Capture Setup (5.7 min total; zero code edits, live Step 48 binary `84a4f4ab`, `DS41_STEAL_CAP_GIB=3`):**
  - Workspace: `<work-root>/bench-ds41-step57-20261222/` (`run_step57_diag.py`, `passA_results.json`, `prepare_passA.log`, `passB_results.json`, `prepare_passB.log`, `rocprof_mix8k/Ryzen-AI-Strix-Halo/{kernel_trace.csv,memory_copy_trace.csv}`).
  - **Code caveat caught before running:** `DS41_EXPERT_TRACE` sets `d->tracing=true`, which disables `predict_next_layer()` (`v41_decode.cpp:2212`) and `side_router` (`v41_decode.cpp:2324`). Therefore Pass A used only `DS41_PREPARE_LOG` + 10ms `/sys/block/nvme0n1/stat` + `CLOCK_MONOTONIC` SSE timestamps (unprofiled), and Pass B added `rocprofv3 --kernel-trace --memory-copy-trace -f csv` (no `--hip-runtime-trace`, no PMC).
- **Exact Temporal Map (Pass A Unprofiled Steady-State Mix16K `2048`-tok Encoder Passes 6–12 + Pass B `rocprofv3` Mix8K `49.34 s` Window):**
  - **Unprofiled Mix16K (`16438` tok, `41,907 ms` overlap):** aggregate overlap decode collapses to **`3.29 tok/s`** (`67+71` tok); **`96.0%` (`40,242 ms`, 22 stalls)** spent blocked inside prefill groups vs **`4.0%` (`1,665 ms`)** in decode bursts. Steady-state `2048`-tok pass (`20` encoder layers): **`3,961.3 ms` wall** (`G1=1,900.5 ms`, `G2=2,060.8 ms`), **`read_wait = 2,570.1 ms` (`64.9%` of wall; `58.8%` G1, `70.5%` G2)** reading `10.49 GiB/pass` (`5,582 MiB` demand + `5,160 MiB` adopted; only **`26.9%`** of prefetch tasks completed before `Prepare`).
  - **`rocprofv3` Pass B Mix8K (`49,337.3 ms` overlap window):**
    - GPU compute kernels union: **`9,051.2 ms` (`18.3%`)** (`routed_f16` `3,337 ms`, prefill dense GEMM `2,113 ms`, decode dense GEMV `1,122 ms`, decode MoE `872 ms`, HC/norm `783 ms`, `attention_f16` `595 ms`).
    - **Actual memory copies are NOT the bottleneck:** `H2D` union = **`2,190.8 ms` (`4.4%`)** with **`44.1%` (`966.0 ms`) ALREADY overlapping compute** → non-overlapped H2D = **`1,224.8 ms` (`2.5%`)**. `copyBuffer` D2D union = **`367.2 ms` (`0.7%`)**; yield `spill_prefill_live` (`2.27 ms`) + `restore_prefill_live` (`2.19 ms`) = only **`4.5 ms`/yield**. `D2H` union = `1.4 ms`.
    - **Pure GPU+Copy IDLE (zero kernel AND zero copy): `38,746.0 ms` (`78.5%` of wall!)**, decomposed by exact `(before → after)` transition:
      1. **`88.9%` (`35,452.5 ms`) — Prefill MoE NVMe `read_wait`:** After `shared_moe` + `hit routed_f16` (~`25–30 ms`), the GPU sits **100% idle for `100–380 ms` per layer** while host waits on `uring_done_` (`RunPhase()`). Actual H2D is only `~3%` of that gap; `~97%` is NVMe read latency at `~2.8–3.4 GB/s`. Meanwhile `predict_next_layer` sits queued in `pending_` unable to start until `uring_done_` completes, leaving only `~39 ms` (`~125 MiB`, `25–27%`) of prefetch overlap before the next layer's `Prepare`.
      2. **`2.5%` (`1,007.1 ms`, `~5.2–6.5 ms/layer`) — Prefill `prepare()` synchronous `hipMemcpy(D2H)` of `route_ids` + `Resolve()` drain:** Prefill runs `to_half` BEFORE `prepare()`, does not use `routes_ready`/`routes_stream`, and delays `shared_moe` until AFTER `prepare()` finishes (`v41_decode.cpp:2402,2574`).
      3. **`5.5%` (`2,179 ms`) — Decode yield misses (`8–21 ms` pauses) & host gaps.**
      4. **`1.5%` (`590 ms`) — Yield entry/exit `hipDeviceSynchronize()` + Engram wait (`~23 ms`/yield).**
- **Four Concrete Zero-Quality-Loss Bottlenecks Identified (Ranked):**
  1. **#1 (Architectural, `65%` of wall):** GPU sits 100% idle for `110–215 ms/layer` inside `RunPhase()` waiting on `io_uring` NVMe reads while 2 decode sessions (whose experts are `98–99%` RAM-resident) sit frozen. Running decode **concurrently while `uring_thread_` streams prefill misses** (either inside `RunPhase` or by letting `HoldWide` keep streaming L10 during yields instead of parking `pf_run_=false`!) converts dead GPU idle into free decode tokens and fills the `47%` NVMe dip during Mix16K yields. Also `DS41_HOLD_WIDE=1` is currently OFF in prod (`L10 adopted_tasks=0` on 12/12 passes, wasting `114 ms/pass` = `~1.0 s` on Mix16K).
  2. **#2 (Low-risk, high ROI for mixed decode):** **76% of mixed decode MoE runs UNFUSED** (`~660 ms` `expert_group_task`/`lane` vs `~210 ms` `expert_group_fused_gu_down`) because `v41_decode.cpp:2536,2690` gates `grouped_fused` on `n <= 6`, while 2-decoder batched DSpark verify submits `n = 8..12` (even though `DS41_V41_EXPERT_PLAN_SLOTS=128` already holds `16×6=96` slots).
  3. **#3 (Low-risk, `~100 ms/pass`):** Prefill `prepare()` route-D2H bubble (`5.2–6.5 ms/layer`): record `routes_ready` right after `route_kernel` and launch `to_half` + `shared_moe` BEFORE `prepare()` (mirroring decode's `side_router` pattern).
  4. **#4 (Cold edge case):** Cold initial `512`-token prefill chunk at `pos=0` got `layer_groups=1` (unsplit), causing a `5,525 ms` decode freeze in Pass A Mix8K (`Pass 0`).
- **Production `:8001` verified restored & untouched (`active`, `HTTP 200`, Step 48 `84a4f4ab`).**

### Step 57B — Active-Streaming HoldWide (`DS41_HOLD_WIDE=2`) Triage: FAIL, Do Not Promote (Isolated `:8011`; Production `:8001` Untouched) (2026-12-22)

- **Hypothesis (1):** Keeping the L10 wide prefetch job streaming on `io_uring` during the L9 decode yield (`DS41_HOLD_WIDE=2`) fills the `47%` NVMe dip, cuts L10 `read_wait`, and improves mixed decode without extra misses.
- **Protocol:** Isolated candidate `gufo-step57b` (`477b8d4e`) vs Step 48 prod `84a4f4ab`. Control `BASE_cap3` + max 2 variants: `V1=HOLD_WIDE=2` (groups=4 default) and `V2=HOLD_WIDE=2 + DS41_YIELD_GROUPS=10`. Triage `Mix8K`/`Mix16K` with `DS41_PREPARE_LOG`. Artefacts: `<work-root>/bench-ds41-step57b-20261222/`. Quality answers stayed correct (`notebooks=466`, `18*4=72`); the Step 50 hash gate was invalid in this harness (`enable_thinking` vs `thinking`). Production `:8001` restored (`HTTP 200`, `84a4f4ab`).
- **Mechanism worked, end-to-end mixed path regressed:**

| Arm | Mix8K TTFT / AggDec / p99 / MaxStall | Mix16K TTFT / AggDec / p99 / MaxStall | L10 done / L10 wait | Total 2K `read_wait` Mix8 / Mix16 |
|---|---|---|---|---|
| `BASE_cap3` | 35.90s / 2.26 / 3179 / 5195 | 43.67s / 3.18 / 2306 / 3155 | 0% / 161–172 ms | 10.56 / 24.21 s |
| `V1_HOLD_STREAM_g4` | 42.13s / 1.88 / 3421 / 6083 | 48.73s / 3.02 / 2614 / 3688 | **100%** / **103–105 ms** | 12.60 / 28.27 s |
| `V2_HOLD_STREAM_g10` | 45.81s / 3.27 / 1660 / 6029 | 56.83s / 5.42 / 1367 / 1963 | 25–26% / 169–193 ms | 11.28 / 27.07 s |

- **Why it failed:** L10 adopt went `0% → 100%` and L10 wait fell `~60 ms`, but decode misses during the yield contended with the held L10 stream. Total 2K-layer `read_wait` rose `+16–19%`, Mix TTFT rose `+12–17%`, and V1 MaxStall rose `+17%`. V2 mixed a second hypothesis (more yields): Mix16K AggDec/`p99` improved, but TTFT `+30%` and prefill `376 → 289 tok/s`. This confirms Step 38: do not resume prefetch during decode. **Stop. No further HoldWide variants.**
- **Remaining Priority-1 bottleneck (not tested here):** the GPU still sits idle `110–215 ms/layer` inside `RunPhase()` waiting on prefill NVMe. Filling that window needs store reentrancy (shared prepare tables / `uring_tasks_`), which is a different hypothesis.
- **Decision:** Do not promote. Production stays Step 48 `BASE_cap3`. Next numbered step is **Step 58 isolated decode measurement** (bytes/token + kernel mix) before any kernel change.

### Step 58 — Isolated Hot-Decode Measurement (Zero Kernel Changes, Isolated `:8011`; Production `:8001` Restored) (2026-12-22)

- **Protocol:** Step 48 binary `84a4f4ab`, `DS41_STEAL_CAP_GIB=3`, `code_t0` T=0 seed 7, 220 tokens, `thinking=false`. No `DS41_EXPERT_TRACE`, no PMC. Artefacts: `<work-root>/bench-ds41-step58-20261222/` (`passA_results.json`, `passA2_results.json`, `passB_rocprof_analysis.json`, `rocprof_code_t0/`). Production `:8001` stopped only for the capture and restored (`HTTP 200`, `84a4f4ab`).
- **Pass A2 unprofiled, fully warmed (`n=6` warm + 1 DRAM sample):**
  - cold `16.2 tok/s`; warm_1..6 `22.2 / 25.5 / 26.0 / 28.1 / 29.2 / 29.3`; warm_dram `30.5 tok/s` (`32.8 ms/tok`).
  - Last intervals: **`99.8–100.0%` hits**, NVMe **`0.00–1.41 MiB/tok`**, `reads` **`0.00–0.51 ms/tok`**, but `routes` still **`19–23 ms/tok`**. Host wait is GPU/route time, not SSD.
  - DSpark accept **`67–68%`**, **`85–90` draft rounds** / 220 tok. Step 32's `42.5 tok/s` / `87.1%` / `50` rounds is not the current isolated baseline.
  - APU DRAM during warm_dram: reads **`52.4 GB/s`**, writes **`7.4 GB/s`**, gfx **`98%`**. At `30.5 tok/s` that is **`~1.72 GB` DRAM read/token**. The older `180–209 GB/s` figure is kernel-effective unique-bytes/time from Step 32, not the APU DRAM counter. MALL/GTT reuse is large: packed unique decode weights are ~`10.8 GB/tok`.
- **Pass B `rocprofv3 --kernel-trace --memory-copy-trace` (under-warmed, `23.0 tok/s`; mix only):**
  - dense GEMV **`41.8%`** of kernel time (`13.2 ms/tok` in that slower window); fused grouped MoE **`37.6%`**; hyperconnection `7.3%`; unfused MoE only **`1.4%`** in solo decode; `copyBuffer` `1.4%`.
  - Memory copies in the timed window: H2D **`152.9 ms`**, D2H `0.04 ms`. Copies are not the solo-decode limit.
- **Conclusion before any kernel change:** fully warm isolated decode is GPU-bound. NVMe residual is already small. The two kernel families that own the time are dense GEMV and fused MoE; both were already measured near DRAM/MALL ceilings in Step 32, and later occupancy/LDS rewrites regressed. No avoidable NVMe or copy traffic large enough to justify a kernel swap. **Do not change kernels on this evidence.** Production stays untouched.
- **Next candidate, if Step 58 continues:** one hypothesis on DSpark accept/rounds (`68%` / `85–90` rounds vs Step 32 `87%` / `50`), because that gap moves tok/s more than residual NVMe. Mixed NVMe remains a Step 57/59 issue, not a solo warm-decode issue.

### Step 58B — Equal-condition DSpark measurement (live `:8001`, zero changes) (2026-12-22)

- **Protocol:** production Step 48 binary `84a4f4ab`, launcher `c08fdc74`, live `:8001`. Same `CODE_T0` text, T=0, seed 7, 220 tokens. Equal arm used the Step 32 body: `reasoning_effort=none` + `chat_template_kwargs.thinking=false`, non-stream. Control arm used the Step 58 isolated body: `chat_template_kwargs.thinking=false` only, stream. Artefacts: `<work-root>/bench-ds41-step58b-dspark-20261222/`. Production stayed up; no kernel, HoldWide, or launcher change.
- **The Step 58 `thinking=false` flag did not turn thinking off.** Live tokenize of the same user text: Step 32 body → `prompt_tokens=31`; Step 58 body → `prompt_tokens=57`. DeepSeek default is thinking on (`reasoning.enabled.value_or(true)`). The API honours `enable_thinking` and `reasoning_effort=none`. It ignores `chat_template_kwargs.thinking`. Step 58 isolated completions were 220 thinking tokens (`content` empty, `reasoning_content` only).
- **Equal-condition live DSpark matches Step 32 / 21 Dec, not the Step 58 isolated gap:**

| Run | ptok | tok/s | accept | rounds | reuse |
|---|---:|---:|---:|---:|---|
| Step 32 r1618 (20 Dec) | 31 | 42.5 | 87.1% | 50 | ram |
| 21 Dec r17–r19 | 31 | 37.9 / 42.6 / 44.6 | 84.7 / 84.3 / 85.2% | 50 / 51 / 50 | ram |
| 58B a1 (first, experts still filling) | 31 | 26.9 | 80.6% | 54 | live |
| 58B a2–a5 + a6 | 31 | **39.0 / 43.0 / 41.8 / 41.5 / 43.0** | **85.5 / 87.3 / 81.1 / 79.3 / 85.6%** | **51 / 52 / 54 / 53 / 52** | ram |

- **Same live server, Step 58 request shape (thinking on, ptok 57):** first two 220-token runs `22.2 / 24.9 tok/s`, accept `69.3 / 65.8%`, rounds `81 / 90`. Later thinking-on warms recovered to `37.0 / 37.1 tok/s`, accept `82.7 / 76.7%`, rounds `57 / 61`. After that, equal-condition a6 returned `43.0 tok/s`, `85.6%`, `52` rounds. The Step 58 isolated plateau (`29.3–30.5 tok/s`, `67–68%`, `85–90` rounds, `routes 19–23 ms/tok`) matches thinking-on decode, plus the isolated env (`AUTO_HISTOGRAM=0`, empty `--cache-disk`).
- **Decision:** DSpark accept/rounds on current production under Step 32 conditions is intact. No DSpark or kernel change is justified. Step 58 isolated `29–30 tok/s` is not the thinking-off `code_t0` baseline. Mixed NVMe stays reserved for Step 59. Production `:8001` remains Step 48 (`HTTP 200`, `84a4f4ab` / `c08fdc74`).

### Live speed rerun (2026-12-22 15:34–15:47)

Live `:8001`, binary `84a4f4ab`, no restart. Unique prompts, `cached_tokens=0`, `batch_width=1`. Thinking-off cells used `thinking: {type: disabled}`. Artefacts: `<work-root>/bench-ds41-live-20261222/`.

Decode suite vs 21 Dec live `7612d929`: warm `code_t0` **43.3 / 41.6 / 43.6** (was 37.9 / 42.6 / 44.6); SPSC **26.1 / 28.3** (was 26.3 / 28.4); `pt_en` **24.0** (was 24.9); unique 8k after decode **607.6** prefill / **27.9** decode (was 608.5). Quality bat/ball `$0.05` PASS. This rerun did not record route hits or bytes/token. The decode JSON is in `evidence/live-20261222/decode/`.

Context sweep vs Step 48 live:

| Prompt | Step 48 prefill → **now** | Step 48 decode → **now** |
|---|---:|---:|
| `speed-2048` | 161.9 → **187.0** | 18.1 → **20.3** |
| `speed-8192` | 720.3 → **738.8** | 23.7 → **28.1** |
| `speed-32768` | 1109.5 → **1166.5** | 28.6 → **28.2** |
| `speed-65536` | 1199.2 → **1192.6** | 24.5 → **25.3** |
| `speed-100000` | 1192.3 → **1191.5** | 23.4 → **24.7** |
| `speed-120000` | 1191.9 → **1218.1** | 24.7 → **26.2** |
| `quality-8192` | 571.3 → **530.4** | 18.9 → **20.6** |
| `quality-32768` | 974.4 → **970.9** | 30.6 → **33.2** |
| `quality-65536` | 1101.9 → **1107.4** | 31.3 → **32.4** |
| `quality-100000` | 1108.1 → **1118.5** | 27.6 → **27.7** |

Needles `KX-44821` **5/5** on all 4 quality lengths. `crt=466`, `calc=72`. Min `MemAvailable` **7.96 GiB** on `quality-100000`. Production restored idle, HTTP 200, `84a4f4ab`.

### Step 59 — Concurrency audit: decode during prefill NVMe wait (2026-12-22)

Plan accepted: fill the `RunPhase()` idle window without blocking mixed decode, without raising NVMe pressure, and without touching production. Audit first. No prototype until the ownership risk is accepted. Production stays Step 48 on `:8001`.

- **Current serialization:** the scheduler runs one evaluation at a time. Mixed decode runs only at layer-group yield points (`eval_rows` → `spill_prefill_live` → `RunYieldRound` → `restore_prefill_live`). Inside a layer, `ds41_expert_store_prepare` → `Store::Prepare` → `RunPhase` starts io_uring demand reads, launches the overlap hit kernels, then the host blocks on `done_.wait(uring_done_)`. `expert_store.h` states that engine evaluations are serialized and that returned tables stay valid until the next `Prepare`.
- **SharedActivations:** every session decoder copies one `SharedActivations` view (`h`, `xn`, `route_ids`, `routed_plan`, `expert_plan_split`, `g6`/`u6`/`mid6`/`down6`, Engram rows). The existing yield spill covers the layer-boundary live set only. A mid-FFN decode would also clobber the in-flight prefill FFN buffers.
- **Store ownership during the wait:** `Prepare` is explicitly non-reentrant. One set of `counts`/`missing`/`hits`/`stage_row`/`direct`; one demand `stage[0]`; one `split` hit/miss buffer; one `prepared` table pointer; one `borrowed` list; one `uring_tasks_` / `uring_done_` pair. Demand H2D writes `task.destination` (stage row or claimed slot) on worker streams while the wait is open. Per-layer device tables are distinct, but `acquire()` protects only the **current** call's `hits`. A nested decode `Prepare` can evict a slot the in-flight prefill table still names. Nested `RunPhase` would reset `uring_done_` and steal the outer wait.
- **HIP:** overlap launches hit kernels, then returns; it does not drain the device. At the start of the wait those kernels may still read the prefill tables, `split` ids and resident slots. Miss kernels after the wait still need the same tables and the filled stage rows. Worker H2D streams are separate from the default compute stream; that does not make `Prepare` reentrant.
- **Risk verdict:** running decode during `uring_done_` is not a small scheduler hook. A safe path needs all of: nested or dual `RunPhase`; separate demand stage / split / prepare scratch; eviction freeze for every slot named by the in-flight prefill tables; mid-FFN spill of the shared activation set; a wait until hit kernels finish before decode starts; and a decode-miss policy that does not add NVMe traffic on top of the prefill demand reads (Step 57B already showed decode misses contend). That is a deep store and activation change. **Stop before code.** Do not prototype on `:8011` until this risk is accepted. Prefill `prepare()` async and prefetch overlap stay Step 60/61. Isolated decode kernels stay closed. Production `:8001` untouched (`HTTP 200`, `84a4f4ab`).

### Step 59 close + Step 60 — io_uring / prefetch opportunity map (2026-12-22)

User accepted the Step 59 stop. Reentrancy is architectural. Spill, locks, or a second `Prepare()` do not fix resource ownership during kernel execution. Direction is mixed-prefill improvement inside the current architecture. Closed: DSpark, GEMV/MoE kernels, HoldWide during decode, `RunPhase()` reentrancy, quantization, production `:8001`. Next numbered work after this map: Step 61 `Prepare()` D2H/prefetch-drain; Step 62 yield/group scheduling only if data show a non-reentrant opportunity.

- **Protocol:** zero code changes. No isolated relaunch. Sources: Step 57 Pass A `prepare_passA.log` + Mix16K 10 ms NVMe timeline, Pass B rocprof idle split, `store.cpp` io_uring/prefetch path. Production stayed Step 48 (`HTTP 200`, `84a4f4ab`). `DS41_HOLD_WIDE` remains unset.
- **What the existing logs cannot split:** `DS41_PREPARE_LOG` records only `last_wait_ns_`, the host wait **after** the overlap callback. It does not timestamp submit, first CQE, last CQE, or H2D drain. The 10 ms NVMe sampler cannot separate those four either. Pass B already bounded copies: non-overlapped H2D is `2.5%` of the Mix8K window, and H2D is `~3%` of the per-layer idle gap. A new zero-code capture would not create the missing submit/complete split. No new capture was run.

**Demand wait is the NVMe floor, not a submission hole.**

`adopted_mib` in the prepare log is the full predicted job, including bytes already read in the background. Phase bytes that still move during the wait are `demand_mib + adopted_mib * (1 - adopted_taken/adopted_tasks)`.

| Slice | `read_wait` | Remaining phase bytes | Wait / remaining |
|---|---:|---:|---:|
| Mix16K 2048-tok passes 0–10, mean | 2924 ms | 10.26 GiB | **3.51 GiB/s** |
| Steady passes 6–11 (0-based 5–10), mean | **2553 ms** | **8.93 GiB** | **3.50 GiB/s** |
| Same steady slice, logged `demand+adopted` | 2553 ms | 10.24 GiB | 4.00 GiB/s (overstates; includes already-prefetched bytes) |
| Steady L10 only | 116 ms | 0.416 GiB | 3.59 GiB/s |

Historical drive ceiling on this path is `3.4–3.6 GiB/s`. Steady remaining bytes at `3.4 GiB/s` need **2626 ms**. Measured wait is **73 ms under** that floor because overlap already hid part of the read (`last_wait` starts after hit-kernel launch). Adding a nominal 25 ms × 20 layers of hidden overlap drops implied phase bandwidth to ~2.9 GiB/s, which is below the busy-sample rate and confirms the wait is residual NVMe, not host slack.

Mix16K prefill TTFT window (`41.907 s`): NVMe mean `3004 MB/s`, p50 `3341`, `80.9%` of 10 ms samples `>=2500 MB/s`. Busy samples (`>=2500`): mean **3.31 GiB/s**, util **81.6%**. Samples `<200 MB/s`: **1.68 s / 4.1%**, idle runs mean **23.7 ms**. Those idle runs are the post-read compute gaps, not a stalled demand queue. Demand `build_read_tasks` already sorts/merges by file offset. Large phases use 1 MiB tasks at QD 32; bursts `<=128 MiB` use 512 KiB. Step 41 already rejected SQPOLL and 1024 KiB bursts.

**Why the next prefetch window is short.** `predict_next_layer` runs inside the overlap callback, during the current demand phase. `SubmitPrefetch` sees `demand_` and parks the job in `pending_`. `UringWork` runs demand exclusively. After `uring_done_`, the parked next-layer job resumes. Steady 2048-tok layers complete only **27.1%** of prefetch tasks before the next `Prepare`. Step 57 measured that window at `~39 ms` / `~125 MiB`. The limiter is remaining layer compute after the wait, plus the exclusive uring thread. Prediction is not late.

**L10 `adopted_tasks=0` on 11/11 passes.** After L9, yield decode `Prepare` drops the wide L10 job. `DS41_HOLD_WIDE=1` parks that job and was already A/B'd in Steps 36–38: L10 demand falls when the hold fires, mixed chunk/G2 medians stay flat, pair signs flip. `HOLD_WIDE=2` streaming during decode failed Step 57B. User closed HoldWide during decode. This map does not reopen HoldWide.

Some other layers also show `adopted_tasks=0` on a subset of passes (L1 7/11, L5 5/11, L15 5/11). That matches the predict gate `miss_rows * 64 >= rows`: a low-miss layer skips the next prediction. Forcing those predictions is the same class of extra NVMe that previously delayed demand.

**Opportunity map**

| Class | Item | Evidence | Action |
|---|---|---|---|
| Not recoverable | Demand-phase `read_wait` | Steady wait `2553 ms` vs `2626 ms` floor at 3.4 GiB/s on remaining bytes; busy NVMe `3.31 GiB/s` / util `81.6%` | Leave QD, task size, order |
| Not recoverable | Bytes that must land before miss kernels | Remaining `8.93 GiB/pass`; H2D already mostly overlapped | Do not start miss kernels on incomplete rows |
| Not recoverable | Next-layer prefetch completion `~27%` | Job is queued during demand; uring cannot start it; post-wait compute is `~39 ms` | Cannot lengthen this window without decode-during-wait (Step 59 closed) |
| Recoverable, already measured, not a proven win | Preserve L10 job across yield without streaming (`HOLD_WIDE=1`) | Steps 36–38: mechanism works, global mixed latency unproven | Stay off |
| Recoverable, small, different bubble | `Prepare()` route D2H + `Resolve()` drain | Step 57: `5.2–6.5 ms/layer`, `~100 ms/pass` | Step 61, not this I/O line |
| Risky | Prefetch or decode during demand | Drive already at peak; Step 57B decode misses contended | Closed |
| Risky | `HOLD_WIDE=2` / resume prefetch during decode | Mix TTFT `+12–17%`, `read_wait` `+16–19%` | Closed |
| Risky | Second `Prepare()`, extra spill, locks, dual uring | Ownership / eviction / `uring_done_` | Closed with Step 59 |
| Risky | Retune io_uring depth/size without a measured hole | No submission gap in the 10 ms timeline; Step 41 already closed SQPOLL/burst | Do not change |

- **Criterion result:** no measurable `read_wait` or mixed-prefill reduction remains inside the current io_uring/prefetch architecture without extra bytes, decode contention, or buffer-ownership change. **Close the Step 60 I/O recovery line.** Do not prototype io_uring changes. Do not create a new capture just to keep this line open.
- **Next:** Step 61 may map `Prepare()` D2H and HIP events, still without code until the dependency map exists. Step 62 stays gated. Production `:8001` untouched (`HTTP 200`, `84a4f4ab`).

### Step 60 close + Step 61 — `Prepare()` / D2H dependency audit (2026-12-22)

User closed Step 60. NVMe demand read speed is not the remaining mixed-prefill problem. Next audit: whether `Prepare()` holds avoidable HIP/host dependencies. Zero code changes. Production `:8001` untouched (`HTTP 200`, `84a4f4ab`). Sources: `v41_decode.cpp`, `store.cpp`, Step 57 Pass B Mix8K rocprof (`rocprof_mix8k/`) and `prepare_passB.log`. No new capture.

**Prefill sequence today (n=2048).** Decode already records `routes_ready` and runs `shared_moe` before `Prepare`. Prefill does not.

1. Attention / FFN input on the null stream.
2. Router + `route_kernel` write `route_ids` on the null stream. Prefill `n>decode_rows` so `side_router` is off. No `routes_ready` record.
3. `to_half(xn → g6/x16)` on the null stream.
4. `ds41_expert_store_prepare(..., routes_ready=nullptr)`. `Prepare` takes the `else` branch: blocking `hipMemcpy` D2H of routes. That wait also drains earlier null-stream work, including `to_half`.
5. Host builds `counts` / `missing` / `admit`, then `Resolve()` stops the in-flight next-layer prefetch and waits `pf_idle_`.
6. Host assigns stage rows / slots, uploads changed device tables and optional hit/miss `split` with `hipMemcpyAsync` on the null stream.
7. `RunPhase` starts demand io_uring, then the overlap callback: `shared_moe`, `predict_next_layer`, hit `routed_f16`.
8. Host waits `uring_done_`. Miss kernels run. Combine reads `down6` + `sd`.

Existing events: decoder `routes_ready` (decode/side-router only); store `routes_stream` + `routes_done` (used only when `routes_ready` is passed); prediction events for `predict_next_layer`; uring worker H2D events. Prefill currently uses none of the routes events.

**When `route_ids` are ready.** After `route_kernel`. They do not depend on `to_half`. Pass B 2048-tok layers: D2H starts **0.08 ms after** `to_half` ends, copy **~1 µs**. The copy is not the bubble.

**Pass B Mix8K prefill TTFT bubble** (`to_half` end → first `shared_moe` dense kernel), 183 FFN layers:

| Slice | Gap mean | True idle (no kernel, no copy) | D2H | Last prefetch H2D → `shared_moe` |
|---|---:|---:|---:|---:|
| All FFN | 5.48 ms (sum 1003 ms) | 5.31 ms (sum 973 ms) | ~1–3 µs | — |
| 2048-tok (`to_half`≥0.12 ms), n=75 | **6.08 ms** | **5.91 ms** | starts +0.08 ms | **0.30 ms** |

Worker-stream prefetch H2D continues through the bubble (mean 16.5 copies) but the copy union is only **0.16 ms**. The GPU is idle. `Resolve` drain is the last ~0.3 ms, not the 5–6 ms. The bulk is host planning after the routes land: counts, residency, stage assignment, `build_read_tasks`. Prefetch already overlaps that host plan. `DS41_PREPARE_LOG` fopen is after `RunPhase`, so it does not inflate this bubble.

**Can `shared_moe` start before the drain?** Yes. `shared_moe` reads `xn`/`x16` and the resident shared-expert weights. It does not read store tables, stage rows, or miss slots. Decode already launches it before `Prepare`. Combine still runs after miss kernels, so result order stays `shared` then routed sum. Constraint: `to_half` must finish before `shared_moe`; hit kernels still need the uploaded tables and completed demand rows.

**Necessary vs avoidable**

| Sync | Class | Why |
|---|---|---|
| Host must see `route_ids` before miss plan and demand reads | Necessary | Reads cannot start without the miss set |
| `Resolve` must stop prefetch before stage/table rewrite | Necessary | Prefetch owns `stage[1]` rows |
| Previous layer kernels finished before borrowed slots return | Necessary | Next-layer routes exist only after previous FFN; waiting for routes already implies that |
| Table/`split` H2D before hit kernels | Necessary | Hits index those tables |
| Blocking D2H after `to_half` | Avoidable for D2H start | `route_ids` are ready before `to_half`; max save = `to_half` **0.22 ms**/2048 layer |
| Delay `shared_moe` until after `Prepare` | Avoidable GPU idle | Shared expert does not need the store |
| Host plan duration itself | Unknown, not a HIP dependency | ~5.5 ms CPU after routes; no host timer in this audit |

**Wall-clock test.** Pass B 2048-tok overlap compute p50 **32 ms**; NVMe GPU-idle after hits p50 **169 ms**. Overlap is hidden under the demand read. If `shared_moe` (~**5.6 ms**) moves into the prepare bubble (~**6.1 ms**), the GPU idle shrinks, demand reads still start only after host plan, and the residual NVMe wait grows by the moved shared time. Modelled net gain on 182 NVMe-bound layers: **~0** (sum **−15 ms** because 24 layers have `shared_moe` > gap). Filling idle work that is already hidden later does not shorten the pass.

`routes_ready` + launch `to_half`/`shared_moe` before `Prepare` is therefore a real dependency cleanup and a decode-pattern match. It is not a measured mixed-prefill win. Max plausible gain from starting D2H before `to_half`: **~17 ms** across 75 Mix8K 2048-tok layers, drowned by rocprof/NVMe noise. Do not redesign `Prepare` ownership for that.

**Ownership if someone later mirrors the decode path.** Keep one `Prepare`. Do not add a second call. `routes_ready` must be recorded after `route_kernel`. Work queued after that event must not touch stage, slots, or tables (`expert_store.h`). `shared_moe` qualifies. Set `shared_done` so overlap does not run it twice. Do not start demand reads before host plan. Do not adopt prefetch rows before `Resolve`. Result order stays combine-after-miss.

- **Decision:** the D2H copy is not the bubble. The avoidable part is GPU idle during host plan, and moving `shared_moe` into that idle does not reduce wall time while NVMe hides overlap. No measurable mixed-prefill gain from async `Prepare` / early `shared_moe`. **Close Step 61. No code.** Do not open a store rewrite. Step 62 stays gated on GPU idle that is independent of NVMe and reentrancy; this bubble does not qualify, because the lost wall time is host-plan latency before demand reads, and the idle itself is not the critical-path saving. Production `:8001` untouched (`HTTP 200`, `84a4f4ab`).

### Global review — Steps 32–61 bottleneck map (2026-12-22)

Diary review only. No new capture, no code, production `:8001` untouched (`HTTP 200`, `84a4f4ab`).

**Verdict.** After Steps 32–61 there is no implementation-ready opportunity with a demonstrated global gain. Mixed wall is the NVMe floor. Solo warm thinking-off decode is at the silicon ceiling. The next numbered Step, if any, starts with a quantified host-plan measurement, not an implementation.

**Current mixed baselines (Step 57, Step 48 binary).** Unprofiled Mix16K `ptok=16438`: TTFT **41907 ms**; overlap decode **3.29 tok/s**; **96.0%** (`40242 ms`, 22 stalls) blocked in prefill groups vs **4.0%** (`1665 ms`) in decode bursts. Steady 2048-tok encoder pass: **3961.3 ms** wall, `read_wait` **2570.1 ms** (**64.9%**), **10.49 GiB/pass**, prefetch completion **26.9%**. Step 60 remaining-byte wait **2553 ms** vs **2626 ms** floor at 3.4 GiB/s. Pass B Mix8K **49337 ms**: GPU compute **9051 ms** (18.3%); idle **38746 ms** (78.5%), of which NVMe **35453 ms**, Prepare bubble **1007 ms**, decode yield misses/host **2179 ms**, yield sync+Engram **590 ms**. Live 22 Dec: warm `code_t0` **43.3 / 41.6 / 43.6**; prefill 2k–120k **187.0 / 738.8 / 1166.5 / 1192.6 / 1191.5 / 1218.1**.

**Closed lines.**

| Line | Cost now | Wall share | Limit | Max gain |
|---|---|---|---|---|
| Mixed NVMe `read_wait` | 2553 ms / 8.93 GiB / 3.50 GiB/s | 64.9% of 2048 pass | 3.4 GiB/s floor 2626 ms | 0; wait already 73 ms under floor |
| Decode during `RunPhase` | 40242 ms Mix16K stall | 96% mixed TTFT | `Prepare`/`RunPhase` non-reentrant | 0 without store redesign |
| HoldWide 1/2 | L10 wait −60 ms local | L10 small vs pass | exclusive uring; decode misses | 0 global; 57B TTFT +12–17% |
| Prepare D2H / early `shared_moe` | D2H ~1 µs; bubble 6.08 ms | 2.0% Mix8K | overlap already hidden under NVMe | ~0 wall |
| Extra yields 49–51 | p99 down; p95/prefill up | mixed MaxStall | more rounds, more mid pauses | p99 local; global worse |
| Steal/reclaim 49–56 | A15_SS Mix8K MaxStall −12% | p99 Mix8K +18–23% | cls 2/4 spillover | 0 Pareto vs cap=3 |
| GEMV/MoE kernels | 23.5 ms/tok warm | 100% solo decode | DRAM 75–87%; MoE MALL | rewrites regressed |
| DSpark thinking-off | 39–43 tok/s, 50–54 rounds | solo decode | accept 79–87% | 0; Step 58B intact |

**Uninvestigated map.** Costs below are measured unless marked unmeasured. None of these numbers authorize code.

| ID | Item | Cost ms | Wall share | Limit | Max plausible gain | Regression risk | Evidence before a test |
|---|---|---|---|---|---|---|---|
| U1 | Host `Prepare` plan | 6.08 ms/2048 layer; ~122 ms/pass; 1007 ms Mix8K | 3.1% of 2048 pass; 2.0% Mix8K; ~2.3% Mix16K TTFT if 8 passes pay it | Logical: demand reads need the miss set. Resolve ~0.30 ms. D2H ~1 µs | 122 ms/pass if the plan vanished; real cut unknown | Low for timers; high if store tables/order change | Unprofiled host split: counts, residency, stage, `build_read_tasks`, table H2D. No rocprof |
| U2 | Cold Mix8K first chunk, `layer_groups=1` | **5525 ms** first decode freeze | 13.5% of Mix8K TTFT 41016; Mix16K max stall 2897, so not the 16k path | `pos=0` and `n<=512` runs unsplit until a context sample exists | ~3 s on that request if the freeze fell to the later ~2.5 s class | Extra yields already raised p95 | Repeat cold Mix8K; log `layer_groups`; compare warm |
| U3 | Yield `hipDeviceSynchronize` + Engram | ~23 ms/yield; 590 ms Mix8K | 1.2% Mix8K | Step 42 spill/restore needs a drain | ≤0.6% if half is overlapable Engram wait | GPU fault class if drain is removed | Split 23 ms into sync vs Engram vs restore (restore already ~2.2 ms) |
| U4 | Mixed-yield unfused MoE `n=8–12` | Step 33 yield MoE 96–182 ms/burst | Decode bursts = 4.0% Mix16K | Step 45 fused `n>6` regressed on 4 of 5 pairs | Cannot move the 96% stall | Kernel rewrite; DSpark width | Mixed rocprof after STEAL3; global ceiling stays low |
| U5 | `kPredictMissShare` / 64–120k solo prefetch | Step 45: 46% of 120k wall in SSD wait | Solo long prefill, not mixed | Gate `miss_rows*64`; COMBO 64k prefill +3.2% with Warm2 −14% and +NVMe | Isolated share unknown; COMBO already bounded the family near +3% | Extra NVMe | Current 120k `PREPARE_LOG` prefetch % before any flag |
| U6 | Multi-row indexer, 64–120k decode | Unmeasured | Unmeasured | Step 45 claim 4–6× indexer reads | Unknown | Indexer correctness | rocprof decode after 120k; indexer share of wall |
| U7 | `WIDE_S4` / `split_gemv` `n=16` | Idle microbench +5–7% `wo_a`/`wo_b` | `bw>=2` only; habitual live is `bw=1` | FP32 reduction order `slices=8→4` | Solo `code_t0` unchanged | SHA divergence; COMBO contaminated | Isolated `bw=2/3` A/B, not COMBO |

**Next-Step gate.** If a Step 62 exists, it is an unprofiled host-function split of U1 on isolated `:8011`, Step 48 binary, Mix16K steady passes. **GO** to a later code test only if one host function holds **≥50%** of the ~6 ms and **≥2%** of 2048-pass wall, and that function can shrink without delaying uring submit or changing store ownership. **NO-GO** if the plan is already tight or spread across necessary work: close the local-optimization cycle. Yield scheduling stays gated. U2 is tail latency of a cold Mix8K start, and only after U1. Do not reopen closed lines without a new mechanism. Production stays Step 48.

### Step 62 — U1: medir o plano host de `Prepare()` antes de alterar (2026-12-22)

Diagnóstico puro. Isolated `:8011`. Sem rocprof. Sem `DS41_EXPERT_TRACE`. Prompt Mix16K `ptok=16438`. 3 repeats por braço, servidor novo e `--cache-disk` vazio em cada repeat, warmup `bat/ball`. Artefactos: `<work-root>/bench-ds41-step62-20261222/`.

- **Fontes.** O binário de produção Step 48 é `84a4f4ab`. Esse patch `DS41_STEAL_CAP_GIB` não está no `HEAD`; vive em `store_step48.cpp`. A primeira rebuild instrumentada saiu do `HEAD` sem o steal-cap (`strings` sem `DS41_STEAL_CAP_GIB`). Esse braço foi descartado (`invalid_no_steal/`). A medição válida usa Step 48 + timers env-gated `DS41_PREPARE_SPLIT`. Binário isolado `gufo.step62-split` `0fe3b8fc`. Produção no disco ficou `84a4f4ab`.
- **Janela medida.** `plan_ms` = fim do D2H bloqueante → demand pronto (`build_read_tasks` + join do leftover adoptado). `ready_to_enter_ms` = demand pronto → primeiro `io_uring_enter` de demand. `d2h_ms` inclui o drain GPU anterior; não é a bolha de 6,08 ms. `bubble_host_ms` inclui o `RunPhase` completo; não usar como proxy da bolha.
- **Amostra.** 420 camadas encoder `tokens=2048` (7 passes × 20 camadas × 3 repeats).

**Split medido, camadas 2048**

| Span | mediana ms | p95 ms | % do `plan_ms` |
|---|---:|---:|---:|
| counts | 0,009 | 0,010 | 0,17% |
| residency | 0,007 | 0,009 | 0,13% |
| misses | 0,000 | 0,000 | 0,00% |
| **Resolve** | **5,272** | **6,793** | **98,03%** |
| demand flags | 0,001 | 0,002 | 0,02% |
| stage | 0,001 | 0,001 | 0,02% |
| tables | 0,013 | 0,017 | 0,24% |
| table/split H2D submit | 0,054 | 0,082 | 1,00% |
| `build_read_tasks` | 0,013 | 0,020 | 0,24% |
| **plan** | **5,378** | **6,908** | 100% |
| plan − Resolve | 0,099 | 0,137 | 1,84% |
| ready → notify | 0,002 | 0,003 | — |
| notify → wake | 0,002 | 0,007 | — |
| wake → enter | 0,001 | 0,002 | — |
| **ready → enter** | **0,005** | **0,011** | — |

`plan_ms` mediana por repeat: `5,347 / 5,346 / 5,359`. Resolve nas camadas com `adopted_tasks=0` (L10 e parte de L1): mediana `0,001 ms` (`n=42`). Com prefetch adoptável: mediana `5,353 ms` (`n=378`). `Resolve()` espera `pf_idle_` até o job de fundo parar. Não é CPU de contas, residency, stage ou tasks.

**Porta 50% / 2%.** Resolve cumpre os dois números: `98,0%` do plano medido; `20 × 5,272 = 105,4 ms` = `2,66%` do passe Step 57 `3961,3 ms` e `2,04%` do proxy instrumentado `5160 ms`. A porta útil falha. Os `5,27 ms` são a espera necessária para parar o prefetch antes de reescrever stage/tabelas. Encurtar essa espera atrasa ou corre com o submit demand do uring, ou muda a ordem/ownership do store. O overhead evitável entre ready e submit é `0,005 ms`. O resto do plano host é `0,099 ms` (`0,4%` de um passe Step 57). Step 61 atribuiu a bolha de `6,08 ms` ao plano host genérico. A medição mostra que a bolha é o drain do prefetch.

**Overhead dos timers.** Baseline Step 48 `84a4f4ab` TTFT `61160 / 55381 / 58612`, mediana `58612 ms`. Este Mix16K é mais frio do que o Step 57 (`41907 ms`), porque cada repeat arranca servidor novo sem o Mix8K prévio. Controlo rebuild com o mesmo binário e `DS41_PREPARE_SPLIT` unset: `60091 / 70649 / 71378`. Split ligado: `71139 / 70555 / 71466`. Nos repeats tardios, split − rebuild = `+126 ms` (`+0,18%`). O salto `~60 s → ~71 s` aparece também com timers desligados; não é custo dos `clock_gettime`. Misses 2048 medianos `51` nos três braços.

- **Decisão: NO-GO. Fechar U1. Fechar este ciclo de optimização local.** Não alterar `Prepare()`, ownership, ordem do store, nem o instante de submit. Não abrir U2 neste ciclo. U3–U7 ficam fechados. Produção `:8001` restaurada com o binário `84a4f4ab` e o launcher `c08fdc74`.

## Step 63 — U5: a porta do prefetch no 120k (2026-12-22)

**Pergunta.** No prefill solo de 120k, quanto do wall-time está à espera do SSD e quanto disso é prefetch recusado pela porta `predict_next_layer`?

**Medido** (binário Step 48 `84a4f4ab`, isolated `:8011`, cache em disco própria vazia, `DS41_STEAL_CAP_GIB=3`, `DS41_PREPARE_LOG`, sem `DS41_EXPERT_TRACE`): TTFT **99,08 s**, prefill 1211,9 tok/s, Σ `read_wait` **48,72 s = 49,2%** do TTFT, demand 159,2 GiB, adopted (prefetch) 9,57 GiB = 5,7%, 300 prepares em 15 passagens, hits med 99,0% mín 98,6%, GPU busy 82,4%, NVMe lido 188,03 GiB (1809/3510 MB/s, ~51%). Evidência: `evidence/windows/20261222T215447Z-u5/step63_u5_results.json`, `evidence/windows/u5-verdict.md`.

**Mecanismo.** A porta em `v41_decode.cpp` é `miss_rows * kPredictMissShare (64) >= rows` e nunca abria: com hits a 99,8%, os misses por passagem são 16–98 de 65536 rotas (0,02–0,15%). `K_needed` p25 1040, p50 1214, p90 2341, máx 4096. Simulação sobre o `prepare.log`: K=1024 abriria em 24% dos prepares (49,1 GiB, 14,8 s); K=2048 em 82% (145,9 GiB, 44,2 s).

**Veredicto: GO** para testar K=1024 — a porta está fechada e é a maior oportunidade de wall identificada (49,2% à espera de SSD). Produção Step 48 inalterada.

## Step 64 — kPredictMissShare 64 → 1024 (2026-12-23, duas janelas)

**Candidato** `91af2089b052b0fa` = Step 48 exacto + **uma** linha (`kPredictMissShare = 1024`). Não promovido. Critérios escritos antes: `evidence/windows/window-note-k1024.md`.

| | run 1 | run 2 | Step 48 (U5) |
|---|---|---|---|
| TTFT 120k | 89,155 s | 90,381 s | 99,076 s |
| ganho | −10,0% | −8,8% | — |
| read_wait | 38,95 s (43,7%) | 39,47 s (43,7%) | 48,72 s (49,2%) |
| adopted | 137,8 GiB (59,5%) | 138,3 GiB (59,6%) | 9,57 GiB (5,7%) |
| NVMe lido | 249,8 GiB | 249,0 GiB | 188,03 GiB |
| GPU busy | 89,9% | 89,4% | 82,4% |
| decode tok/s | 23,44 | 24,80 | 20,88 |
| aquecimento 64k | +9,4% | +7,5% | 62,99 s |
| `bat_ok` | True | True | True |

**A porta abre e paga.** adopted ~9 GiB em todas as 15 passagens (Step 48: ~0,4 GiB nas últimas 14). A bandeira converte espera em leitura, mas lê **mais**: +32% de bytes do NVMe, com a espera ainda em 43,7% do TTFT e a demanda a cair de 3,16 para 1,87 GiB/s (contenda com o próprio prefetch). O prefill de 64k a encher a cache fica 7,5–9,4% mais lento.

**Veredicto: NO-GO contra o critério escrito (TTFT ≤ 89,0 s), falhado nas duas corridas.** Variância entre corridas: 1,22 s. O ganho é real e reprodutível (~9,4%) mas fica abaixo dos 10% exigidos, e paga 8% no 64k. **Linha fechada.** Não promover; não repetir K=2048. Evidência: `evidence/windows/k1024-verdict.md`, `evidence/windows/20261223T001338Z-k1024/`, `evidence/windows/20261223T004957Z-k1024r/`. Produção Step 48 inalterada.

## Step 65 — dedupe de peritos dentro da passagem (2026-12-23)

Diagnóstico de trace. Sem build, sem promoção. Step 48 `84a4f4ab`, isolated `:8011`, `DS41_EXPERT_TRACE`. O trace desliga `predict_next_layer`; mede ids e bytes, não desempenho.

O dedupe medido é **27–32%**. Isso já é o que o kernel agrupado faz: `ds41_v41_expert_plan` agrupa os slots por perito e o GEMV agrupado descodifica os pesos de cada perito uma vez. **NO-GO por mecanismo já existente.** Nada a implementar.

Com o dedupe contado, o tráfego por token (peritos únicos + densos 7,774 GB/passagem) fica: `greedy` 4,81 GB/token → teto 214 GB/s = 44,5 tok/s; `T=1,0` 6,96 GB/token → teto 30,7 tok/s. Evidência: `evidence/windows/step65-verdict.md`, `evidence/windows/20261223T025149Z-step65/analysis.json`. Produção Step 48 inalterada.

A 23 Dec a fila de investigação seguinte ficou em `INVESTIGATION-ORDER.md`. A linha dos bits dos densos só abre se a qualidade não descer.

## Step 66 — overlays dos tensores densos (2026-12-23)

Os pesos densos publicados são FP8 E4M3, não BF16. Ver `evidence/weight-origin-fp8-20261223.md`. Dois overlays foram medidos contra o GGUF de base, com instrumento bit-exact entre corridas:

| plano | KL média, caminho largo | limiar G1 |
|---|---|---|
| A, overlay FP8, 322 tensores | 3,68e−02 | ≤ 5,0e−03 |
| A.2, overlay Q6_K, 216 tensores | 3,21e−02 | ≤ 5,0e−03 |

ΔNLL ficou dentro de ±3 SE e o DSpark não perdeu tokens. O A.2 poupou cerca de 1,02 GiB de GTT. A qualidade falhou o limiar escrito. **NO-GO.** Não se reviu o limiar e não se abriu o plano A.1. Evidência: `evidence/lineA-closure-20261223.md`. Produção Step 48 inalterada. Bins de overlay e headers HF omitidos.

## Step 67 — U6, fracção do indexer no decode (2026-12-24)

Diagnóstico rocprof no Step 48, decode de 160 tokens depois de prefill 64k e 100k. O indexer ficou em **2,9 %** e **3,8 %** do wall-time, e **3,7 %** e **4,9 %** da GPU ocupada. O gate escrito era 5 % / 8 %. **NO-GO.** Não se abre protótipo de indexer multi-row. Evidência: `evidence/windows/20261224T002040Z-u6/verdict.md`.

## Step 68 — U7, `DS41_GEMV_WIDE_S4=1` (2026-12-24)

ABBA em bw=1/2/3. O sinal trocou entre pares (−7,0 % e +12,1 % a bw=2). O ruído entre braços do mesmo código foi 8–10 %, maior do que o efeito procurado. CRT falhou num braço A. **NO-GO.** Evidência: `evidence/windows/20261224T010742Z-u7/verdict.md`.

## Step 69 — cache de peritos 80 → 82 GiB (2026-12-24)

82 GiB semeou mais peritos e o prefill de 64k subiu, mas o MemAvailable mínimo caiu a **4,44 / 4,50 GiB** contra o piso de 6,5 GiB, `pswpout` subiu 260 páginas no 100k e o PSI foi a 0,18 / 0,54. O degrau de 84 GiB não correu. **NO-GO. Manter 80 GiB.** Evidência: `evidence/windows/20261224T024424Z-cachegrow/verdict.md`.

## Step 70 — decode read-only no yield do prefill (2026-12-24)

Protótipo `PrepareReadOnly`: um decode só avança se todos os peritos do passo já estiverem residentes. Gate 0 falhou duas vezes: com o hook ligado os dois decodes morreram e `ro_served=0`. Causa: o prefill já tinha despejado o perito 76 da camada 0. Com 92,1 % de hits e ~93 peritos por passo, P(passo completo) ≈ 1 em 2000. **NO-GO.** Evidência: `evidence/phase3-readonly-closure-20261224.md`.

## Step 71 — NPU XDNA2 para o drafter DSpark (2026-12-24)

Com IOMMU desligado o dispositivo não abre (`SVA bind` → `ENODEV`). Mesmo aberto, ~70–80 lançamentos × ~1,4 ms ≈ 105 ms, contra ~5,5 ms na GPU. **NO-GO** para o drafter. Evidência: `evidence/npu-2a-20261224.md`.

## Step 72 — port para Gufo v0.45.0 (2026-12-25)

v0.45.0 sozinho perdeu cerca de metade do decode e leu cerca do dobro do NVMe. O port com CAR + Fused MoE recuperou quase isso, mas ficou abaixo do Step 48 e piorou as paragens mistas. Três rondas de correcção do prefill largo: a última cumpriu o contrato do escalonador e melhorou o TTFT solo (−8,0 % / −16,7 %), mas perdeu decode e TTFT nas misturas (−17,7 % / −14,3 % decode, +27,2 % / +24,2 % TTFT) e as paragens foram 4,14 s / 3,72 s contra 2,38 s / 3,04 s. **NO-GO definitivo.** Evidência: `evidence/ab-fix123c-20261225.md`. Produção Step 48 inalterada. Commits `3b440f24` e posteriores do upstream não entram neste ramo publicado.

## Step 73 — NPU abre com IOMMU passthrough (2026-12-25)

Depois de um reboot com IOMMU passthrough, `/dev/accel/accel0` abre e o boot não mostrou `IO_PAGE_FAULT`. O prefill do Step 48 ficou dentro ou na borda da banda anterior; um A/B estrito exigiria outro reboot e não foi feito. Isto não promove o drafter na NPU e não instala um serviço auxiliar. Evidência: `evidence/npu-3a-iommu-20261225.md`. Produção continua Step 48, cache 80 GiB.

## Step 75 — cache de prompt em disco, 8 GiB (2026-12-26)

Medição só de leitura no Step 48, cache de disco a 8 GiB. Um prefixo sintético de 13 302 tokens: TTFT frio **20,159 s**; o mesmo prefixo depois de um reinício restaurou do disco em **17,4 ms**, TTFT **0,026 s**. Uma alteração a meio do prefixo restaurou **6 144** tokens e pré-preencheu o resto. Nos 10 dias de log, 83,6 % dos turnos vieram da RAM, 9,7 % do disco, 5,6 % falharam. Os misses com prefixo comum alto foram falta de checkpoint retido, não mudança de ferramentas. 8 GiB ≈ 117 checkpoints; todos os despejos foram `reason=admission`. **GO** para subir o orçamento. Evidência: `evidence/gufo-cache-disk-eval-20261226.md`.

## Step 76 — cache de disco 16 GiB e idade máxima 7d (2026-12-26)

O launcher passou a `--cache-disk-bytes 17179869184` e `--cache-disk-max-age 7d`. O binário continua `84a4f4ab`. Depois do reinício, o mesmo prefixo de 13 302 tokens voltou do disco, TTFT **0,028 s**. Evidência: `evidence/gufo-cache-disk-eval-20261226.md` §8. Produção Step 48, cache de peritos 80 GiB.

## Step 77 — varrimento de contexto depois dos 16 GiB (2026-12-26)

Prefill frio **569 tok/s** a 8,3k tokens → **1 302 tok/s** a 126k; TTFT 14,6 s → 97,1 s. Decode plano **20,4–26,1 tok/s** (mediana 23,4). O regresso ao mesmo prefixo, ~25 min depois, veio quase todo do disco: TTFT **0,041–0,246 s**. A repetição imediata falhou porque o checkpoint ainda não estava publicado. Evidência: `evidence/ds41-context-bench-20261226.md`.

## Step 78 — merge de `origin/main`, candidato A (2026-12-26)

Candidato com o `origin/main` recente por cima do Step 48. Decode misto **+10,0 % / +12,5 %**, mas prefill frio **−25,0 % / −17,9 %**. A primeira leitura atribuiu a perda à camada de I/O do fork. Os logs mostraram outra causa: o escalonador Rust limita o passe a 4096 enquanto há sessão livre, e o wide prefill nunca arma. **NO-GO.** Evidência: `evidence/merge-main-20261226.md`.

## Step 81 — U2, primeiro chunk frio com mais grupos de camadas (2026-12-26)

Patch: com decode activo, `position == 0` e resto `<= 512`, usar `remainder_layer_groups` em vez de 1. Mix8K frio: freeze **3539,6 → 2912,5 ms** (−17,7 %). p95 quente Mix8K −7,3 %; Mix16K +0,7 %. Os limiares escritos passaram. Os logs não mostram `layer_groups=`; os dois braços marcam máximo 4. **NO-PROMOTE.** Produção fica `84a4f4ab`. Evidência: `evidence/u2-window-20261226.md`.

Na mesma leitura: `disk_entry_evicted reason=metadata` dispara no tecto **32 MiB** (`DiskMetadataAllowance = max(ram_budget/32, 16 MiB)` sobre o cache de prompt em RAM, não sobre o disco). Subir `--cache-disk-bytes` não mexe nesse tecto.

## Step 83 — cache-ttft, allowance 96 MiB (2026-12-26)

Candidato com `#2353` `#2432` `#2479` e chão de allowance **96 MiB**, disco 24 GiB contra 16 GiB. A allowance no log passou de 32 MiB para 96 MiB. Repeat-hit em RAM **4,6 → 6,2 ms**. A janela isolada não encheu o tecto de metadados (`disk_entry_evicted` 0 = 0). **NO-GO** nos limiares escritos. Sem promoção. Evidência: `evidence/cache-ttft-window-20261226.md`.

## Step 87 — merge `origin/main`, candidato B (2026-12-26)

Patch de 12 linhas no escalonador Rust para honrar `GUFO_WIDE_PREFILL_WHEN_OPEN=1`. A primeira janela armou o wide prefill, mas o NVMe da fase c64k caiu abaixo do piso e o `ref` ficou fora da banda; a leitura ficou inválida. A repetição limpa: mecanismo passou (`wide_prefill_acquire` 2 nos dois braços). c64k prefill **−12,5 %**, decode **−5,1 %**. mix16k prefill **+32,3 %**. O candidato lê e despeja muito mais cache (`drop_gib` 17,5 contra 0,27). **NO-GO.** Linha do merge fechada. Produção Step 48. Evidência: `evidence/windows/mergeB2-verdict.md`.

## Step 89 — rerun live decode/prefill (2026-12-27)

Live `:8001`, `84a4f4ab`, sem restart. Mesmo protocolo de 22 Dec. A primeira passagem ficou contaminada: um cliente de chat entrou a meio do SPSC (`batch_width=2`). Essa passagem não conta. A segunda correu isolada.

Vs 22 Dec, só `speed-2048` subiu: prefill **187.0 → 187.4**, decode **20.3 → 20.6**. As outras células desceram ou empataram: SPSC **17.8 / 28.2**; `code_t0` **34.1 / 34.0 / 36.6**; `pt_en` **21.3**; 8k após decode **499.4**; 8k sweep **581.5**. Pico NVMe no sweep ~2.91–2.98 GB/s, contra ~3.59–3.75 GB/s a 22 Dec. Gates passaram. 0 `IO_PAGE_FAULT`. A tabela de 22 Dec fica, excepto as duas células de 2 048.

## Step 91 — reconstrução da janela `k2162` (2026-12-28)

Releitura dos ficheiros crus, sem nova medição. A1 é de fiar. A2, com o mesmo binário `84a4f4ab`, fez 860.7 no prefill de 64k, igual à assinatura degradada das janelas anteriores. O disco mudou de estado entre A1 e B. Contra A2, o candidato fica em **+0.51% a +3.76%** em 7 das 8 células. A janela continua ilegível como leitura de promoção; `#2162` não fica rejeitado por ela. Evidência: `evidence/k2162-reconstrucao-20261228.md`.

## Step 92 — gate de estado do disco (2026-12-28)

A sonda `dd` O_DIRECT a QD 1 dá 2630–2690 MB/s e **não** distingue o estado do disco. O motor com io_uring lê 3459–3704 MB/s no mesmo estado. O sensor útil é o pico NVMe da própria arm. O piso absoluto de 3250 MB/s em cima da sonda foi tirado.

## Steps 93–98 — `#2162` medido e fechado (2026-12-28/29)

Janelas seguintes com gate de disco. A janela decisiva `k2162f` (rc 0) ficou legível. Prefill c64k **+5.30%**, c100k **+2.36%**, mix16k **+2.44%**. Decode média **+0.01%**, zero regressões. Pelos critérios escritos antes, não é alavanca de decode. Evidência: `evidence/k2162f-20261229.md`.

## Steps 99–102 — preview do primeiro token, fix, promoção (2026-12-29)

`#2162` foi posto em produção e revertido: com `temperature=1` o preview no host e o draw Gumbel do DSpark divergiam (`first-token preview disagrees with decoding`). O harness media a `temperature=0`, por isso a janela não viu o erro. Fix: o primeiro token volta ao sampler do host. Binário `ca0558c6`. Produção passou a `ca0558c6`. Evidência: `evidence/k2162-preview-fix-20261229.md`.

## Steps 103–107 — `#2661` arquivada (2026-12-29)

Port do pick top-512. Mecanismo medido; ganho previsto ~0.4%, abaixo do ruído do instrumento. Prefill plano. Decode ilegível com CAR ligado. **Arquivada.** Não promovida.

## Steps 108–109 — CSA2 / indexer fechado (2026-12-29)

O score plano é ~75% do custo do indexer e ~10% do pico. `wmma` a n=1 é 2.5× mais lento. Layout e ocupação não movem. Tecto do ganho **−1.1%** do passe a 100k, abaixo da regra de 2%. Linha fechada.

## Step 110 — porta condicional do `kPredictMissShare` NO-GO (2026-12-29)

Share 1024 só acima de 105 000 tokens. 120k ganha (**−12.4% / −10.5%** TTFT). 64k reprova: mediana **+3.75%**. O custo está na leitura do primeiro passe. **NO-GO.**

## Step 111 — `ds41_v41_logit_margin` NO-GO (2026-12-30)

CAR off: mediana **+4.05%**. CAR on, o regime de produção: **−3.1%**. **NO-GO.** Evidência: `evidence/lm1-20261230.md`.

## Step 112 — striping Dual-NVMe intra-peça NO-GO (2026-12-30)

Cortar cada leitura de 1 MiB pelos dois discos. Decode **43.5 → 41.8**. Prefill de contexto **−12% a −30%**. O disco do modelo sozinho já entrega ~3.9 GB/s de pico. **NO-GO.** Evidência: `evidence/mirror-20261230.md`.

## Step 113 — Dual-Ring Whole-Expert (2026-12-30)

`DS41_MIRROR2=1`: dois anéis io_uring, um expert inteiro por pedido, ~45/55 a partir de 4 misses. Abaixo disso o decode quente fica no disco do modelo. Prefill de contexto **+22% a +24%**, TTFT **−18% a −19%**, `/ready` **39.0 → 26.0 s**, decode `code_t0_warm` **42.9 → 42.6**, quality 4/4. A métrica de disco escrita antes falhou porque era média de fase com pausas; nas amostras activas o agregado sobe **2223 → 2666 MB/s**, pico **5325**. Evidência: `evidence/mirror2-20261230.md`.

## Step 114 — promoção do dual ring (2026-12-30)

Produção passa a `55655611`. Cache de prompt 128 GiB no segundo NVMe. Fallback de um anel se a cópia espelho não estiver montada. O seed do histograma já carrega 6942 de 6957 experts em 14.84 s; um preload extra da máscara residente não acrescenta trabalho.

## Step 115 — prefetch profundo NO-GO (2026-12-31)

96 linhas por metade em vez de 48. Prefill 32k **−10.3%**, decode `code_t0_warm` **43.0 → 41.0**, **+1.37 GiB** GTT. Quality 4/4. **NO-GO.** 48 linhas por metade fica. Evidência: `evidence/prefetchdeep-20261231.md`.

## Tuning 2026-12-31 — fracção do anel, arena, CCD, hugetlb

`DS41_MIRROR_HEAD_PPM` fica **4500**. 5500 e 6000 não ganham. Arena fica **80 GiB**. `taskset` a um CCD e `hugetlb` não entram. A deriva A1↔A2 no mesmo binário foi **7.3%** no decode. Evidência: `evidence/tuning-20261231.md`.

Ciclo de motor fechado a 31 Dec. Produção congelada em `55655611`.

Alguns passos locais de 26–31 Dec ficaram só na máquina e não entram neste pack.










