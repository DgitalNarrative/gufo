# Context-depth speed sweep — Step 48 — 26 Dec 2026

Non-destructive sweep after the 16 GiB disk-cache flags. No restart.
Host paths, process IDs, and live unit state are omitted.

## Result

- Cold prefill: **569 tok/s** at 8.3k tokens → **1 302 tok/s** at 126k.
  TTFT 14.6 s → 97.1 s.
- Decode stayed flat at **20.4–26.1 tok/s** (median 23.4). DSpark
  acceptance 60–70%, 2.1–3.1 tokens per round.
- Return to the same prefix ~25 min later: TTFT **0.018–0.382 s**.
  13 of 14 samples came from disk (restore 21.8–122.4 ms); one came
  from RAM (1.8 ms at 67k).
- The immediate repeat inside the sweep missed with
  `no_compatible_boundary`. The checkpoint is published asynchronously.
  Twenty minutes later the same prefix hit.

## Method

Synthetic deterministic prompt, unique nonce per depth, temperature 0,
seed 7, `max_tokens` 192, prompt cache on. Each request waited until the
engine was idle. 14/14 cold and 14/14 return samples stayed at
`batch_width=1`.

## Cold prefill

| target | real tokens | prefill tok/s | TTFT s | decode tok/s | accept |
|---|---:|---:|---:|---:|---:|
| short | 153 | — | 11.18 | 20.4 | 66.5% |
| 8 192 | 8 298 | 569 | 14.60 | 25.2 | 68.3% |
| 16 384 | 16 409 | 898 | 18.28 | 23.5 | 60.9% |
| 32 768 | 33 092 | 1 084 | 30.55 | 23.5 | 65.4% |
| 65 536 | 67 286 | 1 180 | 57.06 | 24.1 | 62.4% |
| 98 304 | 101 092 | 1 255 | 80.59 | 22.9 | 64.3% |
| 122 880 | 126 386 | **1 302** | **97.12** | 20.5 | 61.8% |

Prefill tok/s rises with depth because the synthetic 20-word vocabulary
reuses the same expert routes and the expert cache warms. The 8k point
is the conservative cold number.

The 16 GiB flags change prompt-cache retention, not cold prefill. Do not
read the 16k vs earlier 13k comparison as a flag win.

## Return to the same prefix

| tokens | cached | source | restore ms | TTFT s | decode tok/s |
|---:|---:|---|---:|---:|---:|
| 153 | 150 | disk | 23.7 | 0.382 | 28.7 |
| 8 298 | 8 298 | disk | 32.8 | **0.041** | 20.3 |
| 16 406 | 16 406 | disk | 42.5 | 0.182 | 24.1 |
| 33 089 | 33 089 | disk | 51.0 | 0.159 | 23.3 |
| 67 283 | 67 283 | disk | 75.7 | 0.191 | 25.5 |
| 67 101 | 67 101 | **RAM** | **1.8** | **0.018** | 22.6 |
| 101 089 | 101 089 | disk | 98.9 | 0.246 | 24.5 |
| 126 386 | 126 386 | disk | 122.4 | 0.144 | 25.6 |

Disk restore grows about 1 ms per 1k tokens. Checkpoint size is about
2.3 KB per token. At 126k, cached TTFT fell from 97 s to 0.14 s.

## Immediate repeat

Seconds after the original request, every depth missed:
`cache_hit=false`, `no_compatible_boundary`, `cache_checkpoint_tokens=0`.
The snapshots existed and were published seconds later. Prompt cache
does not help a second call that arrives before publication.

## Live traffic in the same window

One resident request: decode p50 **23.6 tok/s**, matching the sweep.
Two resident requests: decode p50 **18.4 tok/s** per request.
