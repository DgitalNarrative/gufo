# NAPKIN / Crucible comparative audit — 2026-12-20

Read-only. Live Gufo on `:8001` was not stopped, restarted, signaled, profiled, or sent any HTTP/benchmark request. No compile, no `ninja`, no `hipcc`. NAPKIN and Crucible were shallow-cloned into `/tmp` and not built or installed. Gufo source, launcher, systemd, chat-agent and coding-agent configs were not edited. Expert cache stays `85899345920`. `DS41_WIDE_PREFILL_BATCH` stays `8192`.

Quality rule: current Gufo is the reference. Prefer bit-identical ideas. Anything that can change logits needs the 6-benchmark average `>= 87.49%` (KLD `0.0369`).

Project context lookup succeeded. Search failed twice; audit continued from source and diary.

## 1. LiveBaseline

| Field | Value |
|---|---|
| PID | `<pid>` (unchanged from survey; rechecked with `pgrep` at start and end) |
| Binary | `<engine-tree>/build/release/gufo` mtime `2026-12-19 03:07:05` |
| Command | `gufo serve --port 8001 ... --sessions 3 --expert-cache-bytes 85899345920` |
| Cache | `85899345920` (80 GiB) |
| Wide prefill | launcher `DS41_WIDE_PREFILL_BATCH=8192` |
| Sessions | `3` |
| `/proc/<pid>/environ` | permission denied; knobs taken from `<scripts>/run-gufo-ds41-1214.sh` |
| Last load | `2026-12-20 14:55:16` `load_completed` `sessions=3` (`<work-root>/logs/gufo-ds41-1214.log`) |
| `:8001` | **no request was sent to :8001** |

NPU inventory, no device open: `/dev/accel/accel0` exists (`crw-rw----+ root render 261,0`). `libxrt-npu2` and `libxrt-dev` `1:2.21.75+dfsg-4` installed. No XRT kernel was run.

## 2. Clone SHAs

| Tree | Path | SHA |
|---|---|---|
| NapkinSha | `/tmp/napkin-audit` (`mavizao/napkin`) | `530364976ec6175e92da2de12d69dfeeeecd5ef1` |
| CrucibleSha | `/tmp/crucible-audit` (`jaedync/crucible-strix-halo`) | `c95d0e1c90fbdbc206c0bcbcc6b33dfd3cdf8150` |

Confirmed present: `engine/model/deepseekv41/{gpu_kernels.h,engram_prefetch.h,decode_graph.h,prefill_policy.h}`, `kernels/native/gfx1151`.

Format: Crucible DeepSeek kernels are EXL3 `mul1` (`gpu_kernels.h:2557` `DecodeLane<K, ..., kCbMul1>`). NAPKIN is Windows Qwen MXFP4 / INT8 (`ARCHITECTURE.md:10-16`). Gufo decode is GGUF IQ2/IQ3/MXFP4. Kernel source cannot be copied.

## 3. Technique matrix

Status: `present` / `closed` / `incompatible` / `gap` / `quality-risk`.

### DecodeMoe

| Technique | Status | Evidence |
|---|---|---|
| Wave32 | present | Gufo `ds41_expert_gemv.hip.cpp:35-36` `kWave=32`, `kWaves=8`; launches `__launch_bounds__(kWave*kWaves)` at `:1180`, `:2160`. HSACO `wavefront_size: 32`. |
| `channel_stagger` | quality-risk, not a ranked gap | Crucible `gpu_kernels.h:2490` `off_c = stagger ? phase % n_chunks : 0`; accumulation walks `c_at(c)` (`:2545-2548`). Crucible `engine/gfx1151/channel_stagger.h:12` says **"Changing the starting chunk changes FP32 accumulation order."** `gpu_model.h:298` disables stagger in `exact_mode`. Gufo IQ GEMV starts at `blk = 0` (`ds41_expert_gemv.hip.cpp:1247-1248`, fused GU `:2225-2226`). No `stagger` / `phase %` in that file. Rotating IQ 256-wide blocks would change the FP32 reduction. |
| `fused_gu_down` | present | Gufo `expert_group_fused_gu_down_kernel` `:2150-2161`; down preloads `pre[3]` `:2337-2340`. Live launcher `DS41_FUSED_MOE=1`. Dispatch `v41_decode.cpp:2489-2496` and `:2642-2649`. Crucible still stages EXL3 `w1`/`w3` then SwiGLU then `w2` (`gpu_model.h:889-908`); not a missing Gufo fusion. Gufo still writes `mid` (`:2152`); that is the SwiGLU buffer the down half reads, not an extra unfused launch. |
| `expert_dedup` | present | Gufo `expert_plan_kernel` `:1341-1390`, slots `DS41_V41_EXPERT_PLAN_SLOTS 128` (`ds41_v41.h:147`). Header: grouped result equals ungrouped **bit for bit** (`:145-146`). Crucible `Dsv41MoeGroupSmallRowsKernel` `:3010-3040` is the same idea for `rows<=8`, `total_slots<=64`. |
| `weight_reuse` | present | Grouped GEMV reads each expert once for its columns (`ds41_v41.h:138-146`). Prefill WMMA reuses one decoded fragment across live rows (`ds41_routed_f16.hip.cpp:22-26`). |
| `joint_batch_grouping` | present | Scheduler batches compatible decoders (`text_generation_scheduler.cpp:2291-2328`). `ds41_sessions_dspark_step_batch` packs cycles into `DS41_DECODER_MAX_JOINT 16` rows (`v41_session.cpp:1455-1550`, `model.h:424`). Joint eval concatenates rows (`v41_decode.cpp:4358-4378`). `moe()` sets `rows = n * used` (`:2252`) and, when `n>1 && n<=decode_rows`, builds **one** `expert_plan` over those rows (`:2274-2276`, `:2586-2592`). Two sessions that pick the same expert share one weight read inside that joint step. |
| `slc\|dlc` (`kDsv41StreamOnceAux=6`) | closed | Crucible uses aux 6 on EXL3 decode GEMV (`prefill_policy.h:49-54`, `gpu_kernels.h:2502`). Diary dead end 8: `DLC=4` cost **-5% to -10%** on Gufo IQ2/IQ3; `SLC=2` flat. No new IQ load path found. |
| Decode / verify next-layer expert prefetch | closed | Gufo `kPrefillPredictTokens=1024` (`v41_decode.cpp:73`); `predict_next_layer` returns when `n <= DS41_DECODER_MAX_JOINT` (`:2179`). Comment `:69-72`: prefetch used 21% of reads, DSpark `14.6 → 18.0` without it. Crucible `engram_prefetch.h:139`: **"Decode and DSpark verify issue no hints or expert predictions."** |

### Prefill

| Technique | Status | Evidence |
|---|---|---|
| `wmma_path` | present | Routed: `ds41_routed_f16.hip.cpp:67` `v_wmma_f32_16x16x16_f16`; `#2138` LDS swizzle `:42-56`, `:683`. Dense: `ds41_dense_f16.hip.cpp:575` `__builtin_amdgcn_wmma_f32_16x16x16_f16_w32`. Decode stays on GEMV (`n <= decode_rows`). |
| `tile_height` | present, different crossover; not a proven gap | Crucible `Dsv41RouteHeightFor`: 32 vs 128 when `slots >= 32 * experts` (`prefill_policy.h:43-47`); measured on EXL3. Gufo `ds41_v41_routed_tile_slots`: 128 iff `slots >= 64 * n_experts`, else 64 (`ds41_v41.h:196-204`). Header: width changes which workgroup writes an output, **not its sum order**. A 32-row IQ tile is an idle A/B only; Crucible EXL3 timings do not transfer. |
| `weight_decode_reuse` | present | Same WMMA path; one decoded fragment feeds live 16-slot tiles (`ds41_routed_f16.hip.cpp:22-26`). |
| `adaptive_chunk_under_decode` | present for width; **gap** for mid-pass yield | Beside decoders, policy forces `max_tokens = pass_tokens` (`policy.cpp:103-114`). DS41 `pass_tokens = PrefillBatch()` = `2048` (`runner.cpp:659`, `model.h:72`). Wide 8192 is refused while `max_input_tokens` is not `> PrefillBatch()` (`runner.cpp:894-896`). **But** DS41 sets `max_layer_groups = 1` and comments **"Passes run unsplit"** (`runner.cpp:656-661`). `LayerGroups` is then clamped to 1 (`policy.cpp:58-59`). Scheduler only installs `PrefillYield` when `layer_groups > 1` (`text_generation_scheduler.cpp:2637-2638`). DS41 runner never reads `prefill_yield_groups` (no match under `src/models/deepseek41flash` except the profile). Qwen/inkling2 do yield. Survey claim "PrefillYield between layer groups" is true of the serving scheduler and of Qwen, **not** of live DS41. |
| `approximate_prefill` | closed | Gufo already replays decoder layers over the last 140 positions (`QUALITY.md:62`, `DS41_DECODER_REPLAY_ROWS 140` `model.h:377`, `runner.cpp:95` `decoder-swa-replay-140-per-pass`) and skips last-layer routed experts for rows that produce no logits (`v41_decode.cpp:2330-2336`). Crucible documents the same 140-row fast prefill and says it **can change logits** (`deepseekv41/README.md:68-78`). Do not extend. |
| NAPKIN 2048 slice under concurrent decode | present as 2048 cap; unsplit | NAPKIN `ARCHITECTURE.md:14` adaptive 2048 under concurrent decode. Gufo already drops 8192→2048 beside decode. Remaining issue is the unsplit 2048 streamed pass, not the missing 2048 constant. |

### MemoryIo

| Technique | Status | Evidence |
|---|---|---|
| `engram_overlap` | present | `EngramPool` up to 32 workers, FIFO, L-order (`v41_decode.cpp:361-367`). Rows submitted before the layer loop; wait only at Engram layers (`:3936-3942`, `:4044-4047`, joint `:4362-4365`). Lookahead of the next prompt batch (`:3952-3977`). Cache hit skips disk (`:517-522`). Existing logs have no Engram wait counter. |
| `engram_cache` | present | `EngramRowCache` 4 ways, raw rows (`engram_row_cache.h:17-19`). Sized `256 MiB` before expert cache (`model_data.cpp:1817`). Do not raise. |
| `engram_hints` | not a measured gap | Crucible `AdviseRow` only if batch `>= 128` rows, 32-row lookahead (`engram_prefetch.h:140-150`, `engram_reader.h:916-927`). Gufo `posix_fadvise` in this file is embedding rows (`v41_decode.cpp:976-990`), not Engram. Logs do not show Engram on the critical path. Plan rule: gap only with measured wait. |
| `staging_bound` | present / not copied | Crucible `stream_loader.h:86-87` `<= 64 MiB` safetensors staging. Gufo streams GGUF expert shards through the expert store + io_uring. Different loader. |
| `scratch_reuse` | present | Shared activations allocated at capacity (`v41_decode.cpp:3288-3316`). Wide scratch mapped per prompt (`runner.cpp:155-207`), not per token. |
| `delta_e8m0` | incompatible | NAPKIN compresses MXFP4 E8M0 scale banks (`ARCHITECTURE.md:10`). Gufo routed experts are IQ2/IQ3/MXFP4 GGUF blocks. Live checkpoint has 0 Q2_K tensors (diary Step 10). |
| Crucible 8 `pread` Engram workers | present equivalent | Gufo pool is larger (`kMaxWorkers=32`) and already overlaps GPU. |

### LaunchAndNpu

| Technique | Status | Evidence |
|---|---|---|
| `hip_graphs` | closed | Diary dead end 4. Gufo `store.cpp:3132-3163`: every prepare D2H-copies route IDs and spin-waits `routes_done`. No `hipGraph` / `hipStreamBeginCapture` under DS41. Crucible graphs still split before NVMe upload (`decode_graph.h:26-56`) **and** still D2H + `hipStreamSynchronize` when `expert_store != nullptr` (`gpu_model.h:865-870`). Route IDs are not host-free. Do not reopen. |
| `register_spill` | decode present (0 spill); prefill gap on MXFP4 128-slot WMMA | Existing `ds41_expert_gemv.hip.cpp.o` gfx1151 image, `llvm-readobj --notes`, no recompile: 273 kernels, **all** `vgpr_spill_count=0`, `sgpr_spill_count=0`, `private_segment_fixed_size=0`. Fused n1 up to 220 VGPR, grouped fused 174-189 VGPR, still 0 spill. `ds41_routed_f16.hip.cpp.o`: 89/94 kernels 0 spill; **5** kernels spill: `routed_f16_kernel<39, 128, ...>` (`DS41_TENSOR_MXFP4=39`, tile 128), `vgpr_count=256`, `vgpr_spill_count=3`, `private_segment_fixed_size=16`. 64-slot MXFP4 and IQ kernels did not spill. NAPKIN `0 B/lane` is a Qwen compiler claim (`ARCHITECTURE.md:10`). |
| `npu_linux` | present-unproven | Node + packages exist. Not opened. |
| `npu_deepseek_op` | no-candidate | NAPKIN NPU is Qwen GDN Layer-0 dense (`ARCHITECTURE.md:15`, `npu_e3_prefill/plug_prefill_e3.h:30-34`). DeepSeek V4.1 has no GDN. |
| HIP graphs / DFlash2 / think_moe_top_k | incompatible or closed | NAPKIN DFlash2 and Crucible `think_moe_top_k` change the decode/routing contract. |

## 4. RankedShortlist

At most five remaining gaps. Ordered by expected concurrency/prefill/decode gain, then quality risk. Already-present and closed items are omitted.

1. **DS41 streamed prefill runs unsplit beside decode.**  
   Potential: lower decode wait while another session prefills. Does **not** raise per-session tok/s once every session is decoding.  
   Quality: bit-identical if the same kernels run on the same rows; layer-group split of a streamed pass **re-reads experts** (`runner.cpp:650-651`), so a naive `max_layer_groups>1` can slow prefill. Token-slicing below 2048 repeats expert reads (`runner.cpp:656-658`).  
   Later files: `src/models/deepseek41flash/runner.cpp` (profile + honor yield), DS41 eval loop if layer groups are added. Idle A/B only. Do not change `DS41_WIDE_PREFILL_BATCH`.

2. **MXFP4 128-slot routed WMMA spill (3 VGPR / 16 B private).**  
   Potential: prefill only, and only on MXFP4 down/projections that take the 128-row tile (`slots >= 64 * n_experts`). Decode GEMV does not use this kernel.  
   Quality: bit-identical if the rewrite keeps the same FP32 WMMA sum order; otherwise needs the 87.49% gate.  
   Later file: `src/models/deepseek41flash/kernels/rocm/ds41_routed_f16.hip.cpp`. Occupancy win unmeasured while Gufo stays up.

3. **IQ routed tile 32 vs live 64/128.**  
   Potential: short expert lists on prefill, if Gufo IQ matches Crucible's EXL3 32-row win. Unproven here.  
   Quality: Gufo header says tile width does not change sum order (`ds41_v41.h:200-201`) — treat as bit-identical until a logit check.  
   Later file: `ds41_v41.h` `ds41_v41_routed_tile_slots` + `ds41_routed_f16.hip.cpp`. Idle A/B only.

No fourth or fifth gap survived the source check. Channel stagger, Engram hints, joint grouping, spill-on-decode, HIP graphs, DLC/SLC, and NPU did not.

## 5. Concurrency: can aggregate rise without collapsing per-session tok/s?

**No. Source and the existing diary both say per-session tok/s falls as soon as a second decoder shares the GPU and the expert working set.** Aggregate can still rise from 1→3 sessions; that is already live. It cannot keep bw1 tok/s on each session.

Evidence:

- Joint decode is already the sharing path: `evaluate_joint` → `ds41_decoder_eval_joint` (`v41_session.cpp:1060-1093`) packs up to 16 rows; `moe()` plans **all** joint slots once (`v41_decode.cpp:2252`, `:2586-2592`). Same-expert reuse across sessions is already done. There is no leftover "each session rereads the same expert" hole.
- Diary Step 15, 552 completions: bw1 **26.6** tok/s/req and 26.6 aggregate; bw2 **16.6 / 33.2**; bw3 **12.4 / 37.2**; bw4 **8.4 / 33.8**. `--sessions 3` is live.
- Dead end 12: `verify_ms(n)` grows about **+14 ms/slot** from ~5-6 extra distinct routed experts × 60 MoE layers. Extra sessions add distinct experts even after grouping.
- Warm single-stream is routes-bound plus a smaller SSD miss term (diary 2026-12-18: routes ~15-23 ms, reads ~3-10 ms). Concurrent sessions share one iGPU and one NVMe. Existing 2026-12-20 log lines still show `batch_width=3` decode **5.6-11.5** tok/s and `batch_width=2` **14.7-24.3** (chat-agent-length chats, not the SPSC bench).
- Prefill beside decode already drops 8192→2048, but the 2048 pass is unsplit (`max_layer_groups=1`). That hurts **latency of the waiting decoder**, not the all-decode tok/s split.

Physically: more concurrent decode cannot keep 26.6 tok/s each on this box. The opposite of today's per-session cut is not available from NAPKIN/Crucible scheduling. Raising aggregate further would need a second GPU/NVMe or a smaller expert union, which CAR/block-union already rejected on quality.

## 6. DoNotCopy

- Crucible EXL3 `mul1` GEMV / WMMA / `Dsv41Exl3FastGemvBody` channel stagger
- NAPKIN Quark MXFP4 kernels, Windows XRT, `.mkg1` graphs
- Delta-E8M0 scale compression
- INT8 / MXFP4 requant of dense weights
- Crucible / NAPKIN fast or approximate prefill beyond Gufo's shipped 140-position replay
- DFlash2, MTP k=3 as a Gufo drafter swap, `think_moe_top_k`
- HIP Graphs for DS41 decode (dead end 4; route IDs still host-visible)
- `DLC`/`SLC` on IQ2/IQ3 (dead end 8)
- `+256 B` stride padding (dead end 9)
- Decode/verify next-layer expert prefetch (dead end 17; Crucible also issues none)
- Raising expert cache or `DS41_WIDE_PREFILL_BATCH`
- NAPKIN NPU GDN Layer-0 path
- Crucible `stream_loader.h` safetensors stager
- Copying Crucible 32-row tile rule without an IQ measurement

## 7. What was not measured

Because live Gufo had to stay untouched:

- No new tok/s, TTFT, occupancy, or `rocprof` sample
- No HTTP to `:8001` (the existing log's `/v1/models` lines are other clients)
- No Engram wait histogram (logs only record table open: 125.89 GiB, 176 B rows)
- No idle-machine A/B of tile 32, MXFP4 spill, or prefill yield
- `/proc/PID/environ` unreadable; wide/fused knobs taken from the launcher
- NPU not opened
- Spill numbers are from already-built `.hip.cpp.o` notes, not a fresh compile

Diary dead ends 4, 8, 9, and decode expert prefetch stay closed. No new mechanism reopened them.
