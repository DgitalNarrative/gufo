# Merge of recent `origin/main` onto Step 48 — candidate A — 26 Dec 2026

Candidate only. Production stayed Step 48 `84a4f4ab`.
Host paths, worktree names, process IDs, and build logs are omitted.

## Goal

Bring later upstream decode work onto the local Step 48 patches and
measure it off production.

## What the merge kept and dropped

Kept from the local tree: CAR route rewrite, fused MoE flags in the
launcher, steal-cap and io_uring on the production binary, wide-prefill
scratch cap 8192, early cache anchors.

Dropped on the candidate store: the local `io_uring` path,
`DS41_STEAL_CAP_GIB`, and auto-histogram. Those env vars stay on the
production launcher and are ignored by this candidate.

## Window result — NO-GO

| phase | ref | cand | Δ |
|---|---:|---:|---:|
| c64k prefill tok/s | 1051.7 | 788.3 | **−25.0%** |
| c64k decode tok/s | 18.85 | 19.21 | +1.9% |
| c100k prefill tok/s | 1165.6 | 956.7 | **−17.9%** |
| c100k decode tok/s | 22.44 | 22.45 | +0.0% |
| mix8k decode agg | 13.50 | 14.85 | **+10.0%** |
| mix8k prefill tok/s | 259.1 | 289.6 | +11.8% |
| mix16k decode agg | 14.07 | 15.83 | **+12.5%** |
| mix16k prefill tok/s | 486.1 | 665.4 | **+36.9%** |

The written floor was 5% on any phase. Cold prefill missed it by a wide
margin.

## Cause, reassigned

The first reading blamed the missing local I/O layer. The logs showed
`wide_prefill_acquire` twice on the reference and **zero** times on the
candidate, with no `wide_prefill_skip` either. Wide prefill was never
requested.

The Rust scheduler caps `max_tokens` at `pass_tokens` (4096) whenever a
session slot is free. With `--sessions 3` that is the common case, so
`max_input_tokens > PrefillBatch()` (8192) never becomes true. The local
tree had handled this in `policy.cpp` with
`GUFO_WIDE_PREFILL_WHEN_OPEN=1`. Upstream deleted that file. The Rust
crate did not read the env var.

Candidate A therefore prefilled in 4096-row passes instead of 8192.
The line was reopened as candidate B. See
`evidence/windows/mergeB2-verdict.md`.
