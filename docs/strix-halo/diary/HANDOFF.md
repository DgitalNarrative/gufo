# Handoff — DS41 Gufo optimization, 2026-12-25

Copy the block below. The pack root is `docs/strix-halo/diary`.

---

You are continuing the DeepSeek-V4.1 Gufo investigation on Ryzen AI Strix Halo.

Pack root: `docs/strix-halo/diary`
Read first: `HANDOFF.md`, `INDEX.md`, then `README.md` from the global review of Steps 32–61 through Step 73.

Machine: Ryzen AI Strix Halo, gfx1151, 121 GiB unified memory.
Model: DeepSeek-V4.1-Flash-1214 UD-Q2_K_XL + DSpark draft + mmproj-BF16.

Measured Step 48 identity:
- binary `84a4f4ab`
- launcher `c08fdc74`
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

Current mixed wall, Step 57 Pass A, Step 48:
- Mix16K TTFT 41907 ms
- 2048-tok pass 3961 ms, `read_wait` 2570 ms (64.9%)
- remaining bytes 8.93 GiB at 3.50 GiB/s vs 3.4 GiB/s floor
- mixed decode 96% blocked in prefill groups
- evidence: `evidence/step57/`

Step 72 final mixed check, v0.45.0 port with a valid scheduler contract:
- solo TTFT better: c64k −8.0%, c100k −16.7%
- mixed decode worse: mix8k −17.7%, mix16k −14.3%
- mixed TTFT worse: +27.2% / +24.2%
- mixed max stall 4.14 s / 3.72 s vs Step 48 2.38 s / 3.04 s
- evidence: `evidence/ab-fix123c-20261225.md`

Step 73:
- IOMMU passthrough lets the XDNA2 device open
- Step 48 prefill stayed inside prior window noise; no strict reboot A/B
- no Gufo promotion and no auxiliary NPU service installed
- evidence: `evidence/npu-3a-iommu-20261225.md`

Open queue: `INVESTIGATION-ORDER.md`. Lines 2–5 still have no wall number. Do not start them from an implementation idea.

Last diary instruction: production stays Step 48. Do not reopen closed lines without a new mechanism.

Read order:
1. `README.md` global review Steps 32–61
2. `README.md` Steps 57, 57B, 58B, 59, 60, 61, 62, 63, 64, 65, 66–73
3. `evidence/step62/step62_summary.json`
4. `evidence/ab-fix123c-20261225.md`
5. `INVESTIGATION-ORDER.md`

---
