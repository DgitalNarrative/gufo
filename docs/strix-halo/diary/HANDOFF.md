# Handoff — DS41 Gufo optimization, 2026-12-31

Copy the block below. The pack root is `docs/strix-halo/diary`.

---

You are continuing the DeepSeek-V4.1 Gufo investigation on Ryzen AI Strix Halo.

Pack root: `docs/strix-halo/diary`
Read first: `HANDOFF.md`, `INDEX.md`, then `README.md` from the global review of Steps 32–61 through Step 115.

Machine: Ryzen AI Strix Halo, gfx1151, 121 GiB unified memory.
Model: DeepSeek-V4.1-Flash-1214 UD-Q2_K_XL + DSpark draft + mmproj-BF16.

Measured 30 Dec identity, frozen 31 Dec:
- binary `55655611`
- original launcher `81268bf9`
- files: `production/hashes.txt`
- Step 48 fallback binary `84a4f4ab`

Do not rebuild from an older HEAD and call it the frozen dual-ring build. This published branch includes `DS41_STEAL_CAP_GIB` and `DS41_MIRROR2` in `src/runtime/hip/expert_stream/store.cpp`. Confirm `strings <binary> | grep DS41_STEAL_CAP_GIB` and `strings <binary> | grep DS41_MIRROR2`. The dual ring needs a second copy of the seven Q2 shards. Without that copy the engine stays on one ring.

Rules:
- No kernel / DSpark / HoldWide / quant / production promotion unless a new measured wall-time win appears.
- `DS41_EXPERT_TRACE` disables `predict_next_layer`. Do not use it for mixed I/O diagnosis.
- Mix16K prompt must be `ptok=16438`. See `prompts/heavy_tail_prompts.json`.
- Thinking-off `code_t0` is `prompt_tokens=31`. `chat_template_kwargs.thinking=false` does not turn thinking off.
- Window smokes must include sampled seeds at `temperature=1`. `temperature=0` hides the first-token preview mismatch.
- Next step starts from a quantified wall opportunity, not an implementation idea.
- Closed lines stay closed unless there is a new mechanism.

Closed since 26 Dec:
- `#2162` kernels: prefill gain, decode flat; promoted only after the preview fix
- `#2661` top-512 pick: archived, predicted gain below instrument noise
- CSA2 / indexer: ceiling −1.1% of the 100k pass
- conditional `kPredictMissShare` gate: 120k wins, 64k loses
- `ds41_v41_logit_margin`: CAR-on −3.1%
- Dual-NVMe intra-piece striping: NO-GO
- deep prefetch 96 rows per half: NO-GO
- 31 Dec tuning: keep `DS41_MIRROR_HEAD_PPM=4500` and 80 GiB cache

Promoted:
- dual-ring whole-expert `DS41_MIRROR2=1`, 45/55 split from 4 misses
- 128 GiB prompt cache on the second drive when that drive is present
- context prefill about +22%, restart `/ready` 39.0 → 26.0 s, decode flat

Last diary instruction: production stays `55655611`. Do not reopen closed lines without a new mechanism.

Read order:
1. `README.md` Steps 89–115
2. `evidence/mirror2-20261230.md`
3. `evidence/k2162-preview-fix-20261229.md`
4. `INVESTIGATION-ORDER.md`

---
