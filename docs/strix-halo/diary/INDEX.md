# DS41 diary pack — 2026-12-22

This directory is the handoff root. Start with `HANDOFF.md`, then `README.md`.

## Layout

| Path | What it is |
|---|---|
| `README.md` | Decision diary, Steps 0–62 |
| `HANDOFF.md` | Paste brief for the next reader |
| `INDEX.md` | This map |
| `REDACTION.md` | What was redacted or omitted for publication |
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

## Production identity

- Binary sha256 `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`
- Launcher sha256 `c08fdc7415fcb6d184aea2195abb29268ca521f994d3af359dbbda982d8b1084`
- This published branch contains `DS41_STEAL_CAP_GIB` in `src/runtime/hip/expert_stream/store.cpp`
- `production/store_step48.cpp` is the archived Step 48 copy
- `production/gufo.step62-split` is diagnostic only. Do not promote it
- `evidence/step62/invalid_no_steal/` is a discarded rebuild. Do not use it as Step 48 data

## What was left out on purpose

- `--cache-disk` trees
- extra candidate binaries from closed A/B arms
- original bench dirs under `<work-root>/bench-ds41-*` still exist
