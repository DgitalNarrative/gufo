# DS41 diary pack — 2026-12-23

This directory is the handoff root. Start with `HANDOFF.md`, then `README.md`.

## Layout

| Path | What it is |
|---|---|
| `README.md` | Decision diary, Steps 0–65 |
| `HANDOFF.md` | Paste brief for the next reader |
| `INDEX.md` | This map |
| `REDACTION.md` | What was redacted or omitted for publication |
| `INVESTIGATION-ORDER.md` | Open and closed investigation lines as of 23 Dec |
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
| `evidence/investigation-dense-bits-20261223.md` | Dense-bit budget and quality gate, not measured yet |
| `evidence/dense-tensor-inventory.json` | Dense tensor inventory from GGUF headers |
| `evidence/review-kernel-contexts-20261223.md` | KernelBench contexts: 0 of 7 open a lever |
| `evidence/wide-prefill-cold-check-20261223.md` | `#2297` cherry-pick not needed |

## Production identity

- Binary sha256 `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`
- Launcher sha256 `c08fdc7415fcb6d184aea2195abb29268ca521f994d3af359dbbda982d8b1084`
- This published branch contains `DS41_STEAL_CAP_GIB` in `src/runtime/hip/expert_stream/store.cpp`
- `production/store_step48.cpp` is the archived Step 48 copy
- Step 64 candidate hash `91af2089b052b0fa` was not promoted. Binary omitted

## What was left out on purpose

- `--cache-disk` trees
- extra candidate binaries from closed A/B arms
- original bench dirs under `<work-root>/bench-ds41-*` still exist
- window restore logs, process IDs, and the live-service window harness
