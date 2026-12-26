# Handoff — DS41 Gufo optimization, 2026-12-26

Copy the block below. The pack root is `docs/strix-halo/diary`.

---

You are continuing the DeepSeek-V4.1 Gufo investigation on Ryzen AI Strix Halo.

Pack root: `docs/strix-halo/diary`
Read first: `HANDOFF.md`, `INDEX.md`, then `README.md` from the global review of Steps 32–61 through Step 87.

Machine: Ryzen AI Strix Halo, gfx1151, 121 GiB unified memory.
Model: DeepSeek-V4.1-Flash-1214 UD-Q2_K_XL + DSpark draft + mmproj-BF16.

Measured Step 48 identity:
- binary `84a4f4ab`
- launcher `7abcae2c` (16 GiB disk cache, `--cache-disk-max-age 7d`)
- files: `production/hashes.txt`

Do not rebuild from an older HEAD and call it Step 48. This published branch includes `DS41_STEAL_CAP_GIB` in `src/runtime/hip/expert_stream/store.cpp`. Confirm `strings <binary> | grep DS41_STEAL_CAP_GIB`. HoldWide leftovers from later experiments are not in this branch. The published production shape stays Step 48 with an 80 GiB expert cache.

Rules:
- No kernel / DSpark / HoldWide / quant / production promotion unless a new measured wall-time win appears.
- `DS41_EXPERT_TRACE` disables `predict_next_layer`. Do not use it for mixed I/O diagnosis.
- Mix16K prompt must be `ptok=16438`. See `prompts/heavy_tail_prompts.json`.
- Thinking-off `code_t0` is `prompt_tokens=31`. `chat_template_kwargs.thinking=false` does not turn thinking off.
- Next step starts from a quantified wall opportunity, not an implementation idea.
- Closed lines stay closed unless there is a new mechanism.

Closed:
- GEMV/MoE kernels, DSpark thinking-off, steal/reclaim 49–56, extra yields 49–51
- HoldWide 1/2 during decode
- Decode during `RunPhase` / `Prepare` reentrancy
- NVMe demand QD/task-size/SQPOLL
- async Prepare / early `shared_moe`
- U1 host `Prepare` plan (Step 62)
- U5 120k prefetch gate measurement (Step 63)
- `kPredictMissShare` 64 → 1024 (Step 64, NO-GO: −9.4% TTFT on 120k, +32% NVMe bytes, −8% on 64k fill)
- in-pass expert dedupe (Step 65, already done by the grouped kernel)
- `#2297` cherry-pick (wide prefill already opens cold with `DS41_WIDE_PREFILL_MIN_ROWS=0`)
- dense tensor overlays (Step 66, KL 3.68e-02 and 3.21e-02 vs gate 5.0e-03)
- decode indexer share at 64k–100k (Step 67, 2.9% / 3.8% of wall)
- `DS41_GEMV_WIDE_S4=1` (Step 68, ABBA sign flips, 8–10% same-code noise)
- expert cache 82/84 GiB (Step 69, keep 80 GiB)
- read-only cache-hit decode on prefill yield (Step 70, Gate 0 failed)
- NPU drafter for DSpark (Step 71)
- Gufo v0.45.0 port (Step 72, mixed decode and stalls worse than Step 48)
- U2 first cold chunk layer-groups patch (Step 81, freeze −17.7%, no log proof of the mechanism, not promoted)
- cache-ttft 96 MiB metadata allowance (Step 83, isolated window did not fill the 32 MiB cap)
- `origin/main` merge candidates A and B (Steps 78 and 87, c64k prefill −12.5% on the clean repeat)

Current mixed wall, Step 57 Pass A, Step 48:
- Mix16K TTFT 41907 ms
- 2048-tok pass 3961 ms, `read_wait` 2570 ms (64.9%)
- remaining bytes 8.93 GiB at 3.50 GiB/s vs 3.4 GiB/s floor
- mixed decode 96% blocked in prefill groups
- evidence: `evidence/step57/`

Step 76 disk cache:
- `--cache-disk-bytes 17179869184`
- `--cache-disk-max-age 7d`
- binary unchanged `84a4f4ab`
- evidence: `evidence/gufo-cache-disk-eval-20261226.md`

Step 87 clean merge repeat:
- wide prefill armed on both arms
- c64k prefill −12.5%, decode −5.1%
- mix16k prefill +32.3%
- candidate dropped 17.5 GiB of expert cache vs 0.27 GiB on Step 48
- evidence: `evidence/windows/mergeB2-verdict.md`

Open queue: `INVESTIGATION-ORDER.md`. Lines 2–5 still have no wall number. Do not start them from an implementation idea.

Disk-cache metadata allowance is 32 MiB on Step 48. Raising `--cache-disk-bytes` does not raise that cap. A later allowance candidate needs its own window.

Last diary instruction: production stays Step 48. Do not reopen closed lines without a new mechanism.

Read order:
1. `README.md` global review Steps 32–61
2. `README.md` Steps 57, 57B, 58B, 59, 60, 61, 62, 63, 64, 65, 66–87
3. `evidence/step62/step62_summary.json`
4. `evidence/windows/mergeB2-verdict.md`
5. `INVESTIGATION-ORDER.md`

---
