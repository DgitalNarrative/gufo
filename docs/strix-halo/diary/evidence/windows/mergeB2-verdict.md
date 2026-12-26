# Merge candidate B, clean repeat — 26 Dec 2026 — NO-GO

Same harness and written criteria as the first candidate B window.
Production restored to Step 48 `84a4f4ab`.
Host paths, process IDs, and live unit state are omitted.

Candidate B = `origin/main` merge plus a 12-line Rust scheduler patch
that honours `GUFO_WIDE_PREFILL_WHEN_OPEN=1`.

The first candidate B window armed wide prefill, but the c64k NVMe peak
fell below the 3250 MB/s floor and the reference sat 2.5–9% below its
prior band. That reading was discarded. This repeat was clean: no NVMe
anomaly, reference back in band (c64k 1090.2 tok/s; c100k 1181.5;
mix8k 14.02; mix16k 13.70).

## Gates

| Gate | Result |
|---|---|
| mechanism | PASS — `wide_prefill_acquire` = 2 on both arms |
| smoke | PASS |
| start | PASS |
| exactness | informational, same order as the earlier merge window |
| performance | **NO-GO** — c64k prefill **−12.5%**, decode **−5.1%** |
| sanity | 0 `generation_failed`, 0 `invalid_prefill` |

## Numbers, clean repeat next to the discarded first window

| Phase | ref | cand | Δ clean | Δ first window |
|---|---:|---:|---:|---:|
| c64k prefill tok/s | 1090.2 | 954.1 | **−12.5%** | −14.6% |
| c64k decode tok/s | 20.11 | 19.08 | **−5.1%** | −11.3% |
| c100k prefill tok/s | 1181.5 | 1224.1 | +3.6% | +5.1% |
| c100k decode tok/s | 22.90 | 22.04 | −3.8% | +12.9% |
| mix8k prefill tok/s | 259.9 | 287.7 | +10.7% | +12.0% |
| mix8k decode agg | 14.02 | 14.62 | +4.3% | +12.4% |
| mix16k prefill tok/s | 498.7 | 659.9 | **+32.3%** | +32.8% |
| mix16k decode agg | 13.70 | 16.18 | +18.1% | +11.7% |

## Reading

- The 64k cold-prefill loss is real and repeated: −14.6% then −12.5%.
  The written floor was 5%. **NO-GO.**
- The candidate still reads and drops far more cache than Step 48:
  `pf_gib` 230.3 vs 154.8, `drop_gib` **17.5** vs **0.27**. With healthy
  NVMe the disk averages matched, so the 64k cost is the expert-admit
  path the merge does not carry, not the drive itself.
- Mixed prefill gains held across both windows: mix8k **+10.7%**,
  mix16k **+32.3%**. Decode moved from −3.8% to +18.1% and is not a
  stable 4-phase win.
- The `origin/main` merge line is closed. Nothing promoted.
