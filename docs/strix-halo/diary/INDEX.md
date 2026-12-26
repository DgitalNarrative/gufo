# DS41 diary pack — 2026-12-26

This directory is the handoff root. Start with `HANDOFF.md`, then `README.md`.

## Layout

| Path | What it is |
|---|---|
| `README.md` | Decision diary, Steps 0–87 |
| `HANDOFF.md` | Paste brief for the next reader |
| `INDEX.md` | This map |
| `REDACTION.md` | What was redacted or omitted for publication |
| `INVESTIGATION-ORDER.md` | Open and closed investigation lines as of 26 Dec |
| `production/` | launcher, `store_step48.cpp`, hashes. Binaries omitted |
| `prompts/` | Mix16K `ptok=16438` and Step 54 fixed prompts |
| `harness/` | Shared isolated `:8011` helpers |
| `evidence/` | Logs, JSON, patches, rocprof. Prefix-cache dumps are excluded |
| `gufo-handoff-prompt-2026-12-20.md` | Older off-box prompt. Superseded by `HANDOFF.md` |
| `napkin-crucible-audit-2026-12-20.md` | Older audit |

## Evidence

| Dir | Source bench |
|---|---|
| `evidence/opt-20261221` | Steps 46–47 |
| `evidence/step48-steal3-rollout` | Step 48 validation logs |
| `evidence/step48-ctx-steal3` | Step 48 live context sweep |
| `evidence/step50` … `evidence/step56` | Steal/yield/reclaim cycle |
| `evidence/step57` | Mixed contention Pass A/B + Mix8K rocprof |
| `evidence/step57b` | HoldWide=2 triage |
| `evidence/step58` | Isolated decode + rocprof |
| `evidence/step58b` | Equal-condition DSpark |
| `evidence/step62` | U1 Prepare split |
| `evidence/live-20261222` | Live speed rerun |
| `evidence/windows/` | Steps 63–65 isolated 120k / trace windows |
| `evidence/windows/u5-verdict.md` | Step 63: 120k prefetch gate closed |
| `evidence/windows/k1024-verdict.md` | Step 64: `kPredictMissShare=1024` NO-GO |
| `evidence/windows/step65-verdict.md` | Step 65: in-pass expert dedupe already in the kernel |
| `evidence/quality-review-20261223.md` | Quality review of Steps 0–65 |
| `evidence/investigation-dense-bits-20261223.md` | Dense-bit budget and quality gate |
| `evidence/weight-origin-fp8-20261223.md` | Dense weights are FP8 E4M3, not BF16 |
| `evidence/lineA-closure-20261223.md` | Step 66: dense overlays NO-GO |
| `evidence/dense-tensor-inventory.json` | Dense tensor inventory from GGUF headers |
| `evidence/review-kernel-contexts-20261223.md` | KernelBench contexts: 0 of 7 open a lever |
| `evidence/wide-prefill-cold-check-20261223.md` | `#2297` cherry-pick not needed |
| `evidence/windows/20261224T002040Z-u6/verdict.md` | Step 67: decode indexer share NO-GO |
| `evidence/windows/20261224T010742Z-u7/verdict.md` | Step 68: `DS41_GEMV_WIDE_S4` NO-GO |
| `evidence/windows/20261224T024424Z-cachegrow/verdict.md` | Step 69: 82 GiB cache NO-GO, keep 80 GiB |
| `evidence/phase3-readonly-closure-20261224.md` | Step 70: read-only decode on prefill yield NO-GO |
| `evidence/npu-2a-20261224.md` | Step 71: NPU DSpark drafter NO-GO |
| `evidence/ab-fix123c-20261225.md` | Step 72: v0.45.0 port closed NO-GO |
| `evidence/npu-3a-iommu-20261225.md` | Step 73: NPU device opens; no Gufo promotion |
| `evidence/gufo-cache-disk-eval-20261226.md` | Steps 75–76: 8 GiB disk cache measured; 16 GiB + 7d applied |
| `evidence/ds41-context-bench-20261226.md` | Step 77: context sweep after the 16 GiB flags |
| `evidence/merge-main-20261226.md` | Step 78: `origin/main` merge candidate A NO-GO |
| `evidence/u2-window-20261226.md` | Step 81: U2 freeze −17.7%; NO-PROMOTE |
| `evidence/cache-ttft-window-20261226.md` | Step 83: 96 MiB metadata allowance NO-GO |
| `evidence/windows/mergeB2-verdict.md` | Step 87: merge candidate B clean repeat NO-GO |
| `evidence/disk-metadata-allowance-20261226.md` | 32 MiB metadata cap, not the 16 GiB disk budget, limits retention |

## Production identity

- Binary sha256 `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`
- Launcher sha256 `7abcae2c407f5c1c1c8ee8bda87af8784f291a4452d99dbe697e19217635c1f0`
- Previous launcher sha256 `c08fdc7415fcb6d184aea2195abb29268ca521f994d3af359dbbda982d8b1084`
- This published branch contains `DS41_STEAL_CAP_GIB` in `src/runtime/hip/expert_stream/store.cpp`
- `production/store_step48.cpp` is the archived Step 48 copy
- Step 64 candidate hash `91af2089b052b0fa` was not promoted. Binary omitted
- Later candidates from Steps 66–87 were not promoted. Binaries omitted

## What was left out on purpose

- `--cache-disk` trees
- extra candidate binaries from closed A/B arms
- original bench dirs under `<work-root>/bench-ds41-*` still exist
- window restore logs, process IDs, and the live-service window harness
- Hugging Face header caches, overlay weight bins, and rocprof CSV traces
- failed prototype branches `feat/tensor-overlay`, `feat/phase3-readonly-decode`, and `upstream/port-v0.45.0`
- local host-only notes from 25–26 Dec that are not Gufo engine measurements
