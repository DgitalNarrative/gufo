# Handoff — DS41 Gufo optimization, 2026-12-22

Copy the block below. The pack root is `docs/strix-halo/diary`.

---

You are continuing the DeepSeek-V4.1 Gufo investigation on Ryzen AI Strix Halo.

Pack root: `docs/strix-halo/diary`
Read first: `HANDOFF.md`, `INDEX.md`, then `README.md` from the global review of Steps 32–61 through Step 62.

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

Last diary instruction: close the local optimization cycle. U2, cold Mix8K first-chunk freeze 5525 ms, was next only after U1, and Step 62 said not to open it in that cycle. If you continue, get an explicit new mandate. U3–U7 have no current justification for code.

Read order:
1. `README.md` global review Steps 32–61
2. `README.md` Steps 57, 57B, 58B, 59, 60, 61, 62
3. `evidence/step62/step62_summary.json`

---
