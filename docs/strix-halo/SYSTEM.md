# System characteristics

Public machine name: **Ryzen AI Strix Halo**.

These notes describe the box that produced the diary. They are not a
claim that every Strix Halo machine will match these numbers.

## Hardware

| Item | Value |
|---|---|
| CPU / iGPU | AMD Ryzen AI Strix Halo, `gfx1151` |
| Memory | 121 GiB unified LPDDR5X, about 256 GB/s |
| Disk | Samsung NVMe, sequential read about 3.7 GB/s |
| GPU stack | ROCm 10.2 |
| OS | Linux x86-64 |

Q2 routed experts for DeepSeek-V4.1-Flash-1214 are about 178–190 GiB.
They do not fit in 121 GiB. The engine streams experts from NVMe and
keeps a bounded expert cache in unified memory.

## Model pack

| Piece | Role |
|---|---|
| `DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL` | target weights, experts on SSD |
| `DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K` | speculative draft |
| `mmproj-BF16` | vision projector |

Weights stay under their publisher terms. They are not in this repo.

## Why this quant

`UD-IQ3_XXS` did not fit the local NVMe free space at bring-up.
`UD-Q2_K_XL` did. IQ2 can be faster on 128 GiB when the cache holds
almost every expert, and it failed the Q2 quality gate used here
(Top-1 **92.93%** vs **94.52%**, KLD **0.0635** vs **0.0369**).
The live gate stayed Q2. Speed work keeps that Q2 quality.

## Production serve shape

Measured 30 Dec identity, frozen 31 Dec:

- binary sha256 `55655611a331bd90be0c20dc7e403bc5773a702489efffaacb8ce5647ba93973`
- original launcher sha256 `81268bf9138805a30b0dd18bfd54b8ec121d59d0051230ee76f8ac71628cad8a`
- Step 48 fallback binary `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`
- `DS41_STEAL_CAP_GIB=3` is required. A rebuild from an older HEAD
  without that env drops the steal cap.
- `DS41_MIRROR2=1` needs a second copy of the seven Q2 shards on a
  second NVMe. Without that copy the engine stays on one ring.

Placeholders below replace local paths.

```bash
export DS41_CAR_EXACT_K=0
export DS41_CAR_TAU_0=0.08
export DS41_CAR_TAU=0.42
export DS41_CAR_MAX_TOKENS=16

export DS41_STOCH_POLICY=4
export DS41_STOCH_DRAFT_MS_EMA=1
export DS41_VERIFY_STEP_FLOOR_MS=5.0

export DS41_IO_URING=1
export DS41_FUSED_MOE=1
export DS41_AUTO_HISTOGRAM=1

export DS41_STEAL_CAP_GIB=3

# optional second drive; omit these four lines to stay on one ring
export DS41_MIRROR2=1
export DS41_MIRROR_DIR=<mirror-shard-dir>
export DS41_MIRROR_HEAD_PPM=4500
export DS41_MIRROR_MIN_EXPERTS=4

export GUFO_WIDE_PREFILL_WHEN_OPEN=1
export DS41_WIDE_PREFILL_BATCH=8192
export DS41_WIDE_PREFILL_MIN_MIB=4
export DS41_WIDE_PREFILL_MIN_ROWS=0

export GUFO_EARLY_CACHE_ANCHORS=1

# serve flags
--context 131072
--sessions 3
--max-tokens 32768
--expert-cache-bytes 85899345920    # 80 GiB
--cache-ram-reserve-bytes 10737418240
--cache-disk <cache-dir>
--cache-disk-bytes 137438953472     # 128 GiB when a second NVMe holds the cache
--cache-disk-max-age 7d
# single-drive fallback: --cache-disk-bytes 17179869184
```

A fourth concurrent request waits. Three sessions beat four on this box
in the diary measurement (37.2 vs 33.8 aggregate tok/s).

## Reproduction

1. Build this branch for `gfx1151`.
2. Point the launcher at your own GGUF paths.
3. Confirm `strings <binary> | grep DS41_STEAL_CAP_GIB`.
4. Run the quality gates in [`QUALITY.md`](QUALITY.md) before you trust a
   speed number.

See [`diary/production/`](diary/production/) for the redacted launcher
and hashes. Binaries are omitted on purpose.
