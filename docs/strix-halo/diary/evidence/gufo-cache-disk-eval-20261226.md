# Disk prompt cache evaluation — Step 48 — 26 Dec 2026

Read-only measurement on the Step 48 binary, then a launcher-only change.
Expert cache stayed 80 GiB. Host paths, process IDs, and live unit state
are omitted.

## Verdict

**GO** for a larger disk budget. The disk cache survived a SIGTERM restart
and was already used by live traffic. The launcher later moved from 8 GiB
to 16 GiB with `--cache-disk-max-age 7d`.

## Controlled turns, one session

Stable synthetic prefix of **13 302 tokens**, `max_tokens=64`, temperature 0.

| Turn | TTFT | cached | disk hit | restore | decode |
|---|---:|---|---|---:|---:|
| cold | **20.159 s** | 0 / 13 302 | no | 0 ms | 21.1 tok/s |
| warm RAM | **0.193 s** | 13 299 | no | 0.9 ms | 20.4 tok/s |
| after restart | **0.026 s** | 13 302 | **yes** | 17.4 ms | 22.4 tok/s |
| mid-prefix edit | 17.118 s | 6 144 | **yes** | 12.2 ms | 19.5 tok/s |

The restart restored 13 302 tokens from disk and prefilled 0. TTFT fell
from 20.16 s to 0.026 s. A mid-prefix change restored the deepest
compatible boundary (6 144 tokens, multiple of 1024) and prefilled the
remaining 7 157.

## Persistence

SIGTERM drained in 4 s. Reload took 46 s. After the restart the same
prefix hit disk. Live traffic after that restart also restored long
prefixes from disk.

## Miss diagnosis, 10 days of log, 7 799 turns

| Class | Turns | Share |
|---|---:|---:|
| RAM hit | 6 518 | 83.6% |
| disk hit | 754 | 9.7% |
| miss | 439 | 5.6% |
| unlabeled | 88 | 1.1% |

Miss reasons: `no_compatible_boundary` 403, `no_checkpoint` 20.
High common-prefix misses (≥200 tokens): 28 / 7 799 (0.36%), all with
`nearest_checkpoint_tokens=0`. Those were missing retained checkpoints,
not tool or system-prompt changes. A mid-prefix edit produced a partial
hit, not a miss.

## Cost at 8 GiB

- 15 219 evictions, all `reason=admission`
- median evicted checkpoint 72.9 MB
- 8 GiB ≈ 117 checkpoints
- 763 disk restores in 10 days; median restore 53.5 ms
- disk cache writes were small next to expert streaming reads

## Apply, 26 Dec 2026 02:55 UTC

Launcher flags:

```diff
-  --cache-disk-bytes 8589934592
+  --cache-disk-bytes 17179869184
+  --cache-disk-max-age 7d
```

Binary stayed `84a4f4ab`. After restart, the old 13 302-token prefix
restored from disk, TTFT **0.028 s**. A new 13 403-token prefix missed
and prefilled cold, TTFT 19.384 s.

`--cache-disk-staging-bytes` stayed at the 8 MiB default.
`--expert-cache-bytes` stayed 80 GiB.
