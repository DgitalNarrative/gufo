#!/usr/bin/env bash
# DeepSeek-V4.1-Flash-1214 UD-Q2_K_XL on :8001.
# Published copy: local paths replaced with placeholders. Point ROOT, BIN,
# CACHE_DISK_DIR, and MIRROR_DIR at your own files before you run this.
# gufo-runtime:0.42.0 and :edge (engine 4cff752c, 2026-12-14) predate
# gufo#2053. This binary is main 787bffe, extension deepseek41flash 0.7.0,
# built against /opt/rocm-10.2 for gfx1151.
#
# UD-IQ3_XXS does not fit this NVMe (367 GiB weights, ~363 GiB free before
# this download) and Gufo has no install id for it. UD-Q2_K_XL is the quant
# #2053 added. Experts stream; the Engram shard stays on the SSD.
# ComfyUI / MiniMax H3 stays stopped. One engine on :8001.
set -euo pipefail

export LD_LIBRARY_PATH="/opt/rocm/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

# Bounded Cache-Aware Routing (decode/verify only, prefill stays 100% exact):
# - rank 0 only substitutes resident experts within 0.08 (near-ties only)
# - ranks 1..5 substitute resident experts within 0.35 (~99.9% hits, ~3 MiB/tok)
# - DS41_STOCH_POLICY=3 enables lossless dynamic best_width() for T=1.0 DSpark
export DS41_CAR_EXACT_K="${DS41_CAR_EXACT_K:-0}"
export DS41_CAR_TAU_0="${DS41_CAR_TAU_0:-0.08}"
export DS41_CAR_TAU="${DS41_CAR_TAU:-0.42}"
export DS41_CAR_MAX_TOKENS="${DS41_CAR_MAX_TOKENS:-16}"
export DS41_STOCH_POLICY="${DS41_STOCH_POLICY:-4}"
export DS41_STOCH_DRAFT_MS_EMA="${DS41_STOCH_DRAFT_MS_EMA:-1}"
export DS41_VERIFY_STEP_FLOOR_MS="${DS41_VERIFY_STEP_FLOOR_MS:-5.0}"

# Verified decode/IO winners (Options 2, 4A, 5):
# - DS41_IO_URING=1: Linux io_uring O_DIRECT + IORING_REGISTER_BUFFERS (+52% NVMe miss BW)
# - DS41_FUSED_MOE=1: fused gate/up+SwiGLU+down routed expert kernel with down preloading
# - DS41_AUTO_HISTOGRAM=1: 120 KiB live decode counter, atomically EMA-blended on shutdown/25k tok
export DS41_IO_URING="${DS41_IO_URING:-1}"
export DS41_FUSED_MOE="${DS41_FUSED_MOE:-1}"
export DS41_AUTO_HISTOGRAM="${DS41_AUTO_HISTOGRAM:-1}"
export DS41_AUTO_HISTOGRAM_FLUSH_TOKENS="${DS41_AUTO_HISTOGRAM_FLUSH_TOKENS:-25000}"
export DS41_AUTO_HISTOGRAM_DECAY="${DS41_AUTO_HISTOGRAM_DECAY:-0.95}"
export DS41_AUTO_HISTOGRAM_WEIGHT="${DS41_AUTO_HISTOGRAM_WEIGHT:-1.0}"

# Cap cross-class victim stealing (small encoder layers stealing large decoder slots)
# at 3 GiB so cold prefills keep L20-39 decode slots resident (Step 46-47 ABBA winner).
export DS41_STEAL_CAP_GIB="${DS41_STEAL_CAP_GIB:-3}"

# Early prefix-cache anchors (1024 + 4096/12288) inside the 4-slot grid budget
# so shared ~1.5k system prompts and ~13k post-compression prefixes hit RAM cache.
export GUFO_EARLY_CACHE_ANCHORS="${GUFO_EARLY_CACHE_ANCHORS:-1}"

# Allow wide prefill passes when no decoder or short peer is queued, even
# with open --sessions slots. 8192-row wide pass cuts passes 4x (2048 -> 8192)
# using ~3.9 GiB scratch (zero expert-cache evictions vs 9.4 GiB at 16384).
export GUFO_WIDE_PREFILL_WHEN_OPEN="${GUFO_WIDE_PREFILL_WHEN_OPEN:-1}"
export DS41_WIDE_PREFILL_BATCH="${DS41_WIDE_PREFILL_BATCH:-8192}"
export DS41_WIDE_PREFILL_MIN_MIB="${DS41_WIDE_PREFILL_MIN_MIB:-4}"
export DS41_WIDE_PREFILL_MIN_ROWS="${DS41_WIDE_PREFILL_MIN_ROWS:-0}"

ROOT=<model-root>/DeepSeek-V4.1-Flash-1214
BIN=<engine-tree>/build/release/gufo
MODEL="$ROOT/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf"
DRAFT="$ROOT/DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf"
MMPROJ="$ROOT/mmproj-BF16.gguf"

# YaRN window is 65536 * 16 = 1048576. KV state is the compressed rows of
# four source layers (~356 B/row): about 116 MiB at 131072 tokens. Four
# sessions are ~0.5 GiB of KV, inside the 1 GiB prompt-cache floor. The
# expert cache is shared. Vision is ~0.9 GiB.
# One pool of 3. Chat agent and coding agent may each ask for up to 3; idle slots are
# not reserved. A 4th request waits for a free session. Both busy at once
# batches up to 3 (measured better than 4: 37.2 vs 33.8 aggregate tok/s).
# Expert cache 80 GiB (user request 2026-12-19). Wide prefill stays 8192.
EXPERT_CACHE_BYTES="${GUFO_EXPERT_CACHE_BYTES:-85899345920}"
# --cache-disk keeps prefill checkpoints across reload.
# Dual-ring production uses 128 GiB on the second drive when that drive
# holds the prompt cache. Single-drive fallback stays 16 GiB.
CACHE_DISK_DIR="${GUFO_CACHE_DISK_DIR:-<cache-dir>}"
CACHE_DISK_BYTES="${GUFO_CACHE_DISK_BYTES:-137438953472}"
mkdir -p "$CACHE_DISK_DIR"

# Dual-NVMe whole-expert ring (DS41_MIRROR2=1). Whole experts split 45/55
# across two io_uring rings from 4 misses up. Warm decode stays on the
# model drive. Without a complete 7-shard mirror copy, leave MIRROR2 unset.
MIRROR_DIR="${GUFO_MIRROR_DIR:-<mirror-shard-dir>}"
MIRROR_PREFIX="$MIRROR_DIR/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-0000"
MIRROR_SHARDS=0
for i in 1 2 3 4 5 6 7; do
  if [ -f "${MIRROR_PREFIX}${i}-of-00007.gguf" ]; then
    MIRROR_SHARDS=$((MIRROR_SHARDS + 1))
  fi
done
if [ "$MIRROR_SHARDS" = 7 ]; then
  export DS41_MIRROR2="${DS41_MIRROR2:-1}"
  export DS41_MIRROR_DIR="$MIRROR_DIR"
  export DS41_MIRROR_HEAD_PPM="${DS41_MIRROR_HEAD_PPM:-4500}"
  export DS41_MIRROR_MIN_EXPERTS="${DS41_MIRROR_MIN_EXPERTS:-4}"
else
  echo "run-gufo-ds41-1214: mirror copy incomplete (shards=$MIRROR_SHARDS/7); single ring" >&2
fi

exec "$BIN" serve --host 0.0.0.0 --port 8001 llm \
  --model "$MODEL" \
  --mmproj "$MMPROJ" \
  --speculative dspark \
  --dspark-model "$DRAFT" \
  --context 131072 \
  --sessions 3 \
  --max-tokens 32768 \
  --reasoning-budget "${GUFO_REASONING_BUDGET:-8192}" \
  --expert-cache-bytes "$EXPERT_CACHE_BYTES" \
  --cache-ram-reserve-bytes 10737418240 \
  --cache-disk "$CACHE_DISK_DIR" \
  --cache-disk-bytes "$CACHE_DISK_BYTES" \
  --cache-disk-max-age 7d \
  --temperature 1.0 \
  --top-p 1.0 \
  --top-k 0 \
  --served-model-name DeepSeek-V4.1-Flash-1214
