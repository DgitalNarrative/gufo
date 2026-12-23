# Handoff — DS41 Gufo optimization, 2026-12-23

Copy the block below. The pack root is `docs/strix-halo/diary`.

---

You are continuing the DeepSeek-V4.1 Gufo investigation on Ryzen AI Strix Halo.

Pack root: `docs/strix-halo/diary`
Read first: `HANDOFF.md`, `INDEX.md`, then `README.md` from the global review of Steps 32–61 through Step 65.

Machine: Ryzen AI Strix Halo, gfx1151, 121 GiB unified memory.
Model: DeepSeek-V4.1-Flash-1214 UD-Q2_K_XL + DSpark draft + mmproj-BF16.

Measured Step 48 identity:
- binary `84a4f4ab`
- launcher `c08fdc74`
- files: `production/hashes.txt`

Do not rebuild from an older HEAD and call it Step 48. This published branch includes `DS41_STEAL_CAP_GIB` in `src/runtime/hip/expert_stream/store.cpp`. Confirm `strings <binary> | grep DS41_STEAL_CAP_GIB`. HoldWide leftovers from later experiments are not in this branch.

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

Current mixed wall, Step 57 Pass A, Step 48:
- Mix16K TTFT 41907 ms
- 2048-tok pass 3961 ms, `read_wait` 2570 ms (64.9%)
- remaining bytes 8.93 GiB at 3.50 GiB/s vs 3.4 GiB/s floor
- mixed decode 96% blocked in prefill groups
- evidence: `evidence/step57/`

Step 62:
- 2048-tok `Prepare` plan median 5.378 ms
- `Resolve` 5.272 ms, 98% of plan: wait for prefetch stop
- other host work 0.099 ms
- ready → first demand `io_uring_enter` 0.005 ms
- NO-GO. Do not change Prepare ownership, store order, or submit timing
- evidence: `evidence/step62/step62_summary.json`
- ignore `evidence/step62/invalid_no_steal/`

Step 63:
- solo 120k prefill on Step 48: TTFT 99.08 s, `read_wait` 48.72 s = 49.2% of TTFT
- `predict_next_layer` fired in 0% of prepares at K=64
- evidence: `evidence/windows/u5-verdict.md`

Step 64:
- candidate `91af2089b052b0fa` = Step 48 + one line; not promoted
- two runs: TTFT 89.155 s and 90.381 s
- NO-GO against the written gate TTFT ≤ 89.0 s
- evidence: `evidence/windows/k1024-verdict.md`

Step 65:
- in-pass unique/slot 0.68–0.73, dedupe 27–32%
- already implemented by `ds41_v41_expert_plan` + grouped GEMV
- evidence: `evidence/windows/step65-verdict.md`

Open queue, quality-gated: `INVESTIGATION-ORDER.md`. Dense-bit work is unmeasured.

Last diary instruction: production stays Step 48. Do not reopen closed lines without a new mechanism.

Read order:
1. `README.md` global review Steps 32–61
2. `README.md` Steps 57, 57B, 58B, 59, 60, 61, 62, 63, 64, 65
3. `evidence/step62/step62_summary.json`
4. `evidence/windows/k1024-verdict.md`
5. `INVESTIGATION-ORDER.md`

---
