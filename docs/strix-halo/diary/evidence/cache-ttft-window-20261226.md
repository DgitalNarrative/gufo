# cache-ttft window — 96 MiB metadata allowance — 26 Dec 2026

A/B on isolated measurement. Production restored to `84a4f4ab`.
**NO-GO.** Host paths, process IDs, and restore commands are omitted.

Candidate: cherry-picks `#2353` `#2432` `#2479` plus a 96 MiB floor on
`DiskMetadataAllowance`. Arm B used a 24 GiB disk budget. Arm A was
Step 48 with 16 GiB.

The harness sanity check returned `code_t0` `ptok=57` on both arms
instead of 31. Mix16K still used `ptok=16438`.

## A/B

| Metric | ref | cand | Δ |
|---|---:|---:|---:|
| `disk_metadata_allowance_bytes` | 32 MiB | **96 MiB** | mechanism ok |
| disk capacity | 16 GiB | 24 GiB | — |
| cold repeat TTFT | 26124.9 ms | 25347.1 ms | −3.0% |
| RAM repeat-hit TTFT | **4.6 ms** | **6.2 ms** | **+34.8%** |
| Mix8K warm p95 | 263.5 ms | 236.5 ms | −10.2% |
| Mix16K warm p95 | 234.8 ms | 215.4 ms | −8.3% |
| Mix8K mixed decode | 16.22 tok/s | 16.76 tok/s | +3.3% |
| Mix16K mixed decode | 19.49 tok/s | 20.86 tok/s | +7.0% |
| Mix16K prime TTFT | 27758 ms | 26731 ms | −3.7% |
| solo `code_t0` decode | 19.48 tok/s | 17.42 tok/s | −10.6% |
| `staging_exhausted` / `frontier_capture_refused` | 0 / 0 | 0 / 0 | same |
| `disk_entry_evicted` | 0 | 0 | window did not fill the 32 MiB cap |

## Gates

| # | Criterion | Result |
|---|---|---|
| 1 | `staging_exhausted` / headroom falls | did not fall (0 = 0). Isolated window did not reproduce production pressure |
| 2 | repeat-hit TTFT ≤ baseline + 5% | **FAIL** as written: 4.6 → 6.2 ms. Both hits were RAM and both were under 10 ms |
| 3 | mixed decode and p95 not worse than 5% | PASS |
| 4 | no wide-prefill / session regression | Mix16K `ptok=16438`, `generation_failed=0`. The short wide probe did not exercise 12288 |

**NO-GO.** Written GO required gates 1+2+3. Gate 2 failed. Gate 1 showed
no drop. The log confirms the 96 MiB allowance. This window did not
measure `reason=metadata` evictions, because each arm started with an
empty disk cache.

Production launcher stayed at 16 GiB. Candidate not promoted.
