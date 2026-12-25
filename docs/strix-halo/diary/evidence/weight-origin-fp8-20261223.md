# Origem dos pesos densos — FP8 E4M3 (não existe BF16/F16) — 2026-12-23

## Repositório oficial

`deepseek-ai/DeepSeek-V4.1-Flash-1214` (HF), público, commit `1589ebaad349c28fa53ee02584ff0b48c1728522`.
42 shards contêm tensores densos (não peritos).

`config.json`: `dtype=bfloat16` (só se aplica a norms/sinks/embeddings),
`quantization_config = {quant_method: fp8, activation_scheme: dynamic,
weight_block_size: [32,32], scale_fmt: ue8m0, expert_dtype: fp4}`.

Dtypes observados nos headers (ex.: shard 3): `F8_E4M3` (pesos densos),
`F8_E8M0` (escalas, vector uint8), `I8` (peritos fp4 empacotados), `BF16`, `F32`.

→ **Não existem pesos BF16/F16 dos densos.** A base mais precisa publicada é
FP8 E4M3 com escala de bloco 32×32 `2^(e-127)`.

## Mapeamento GGUF → HF (322/322 tensores, 0 problemas)

| GGUF | HF (por camada) |
|---|---|
| `blk.N.attn_q_b.weight` | `layers.N.attn.wq_b.weight` |
| `blk.N.attn_q_a.weight` | `layers.N.attn.wq_a.weight` |
| `blk.N.attn_kv.weight` | `layers.N.attn.wkv.weight` |
| `blk.N.attn_output_a.weight` | `layers.N.attn.wo_a.weight` |
| `blk.N.attn_output_b.weight` | `layers.N.attn.wo_b.weight` |
| `blk.N.ffn_gate_shexp.weight` | `layers.N.ffn.shared_experts.w1.weight` |
| `blk.N.ffn_up_shexp.weight` | `layers.N.ffn.shared_experts.w3.weight` |
| `blk.N.ffn_down_shexp.weight` | `layers.N.ffn.shared_experts.w2.weight` |
| `blk.N.engram_kv.weight` | `layers.N.engram.wkv.weight` |

- Layout idêntico: a memória do GGUF é `[rows=out][cols=in]` contígua, igual ao
  tensor torch `[out, in]`; não há transposição. Escala `[ceil(out/32), ceil(in/32)]`.
- Todos os 322: `rows % 256 == 0` e `cols % 256 == 0` (alinhamento exigido por
  `quantize_row_q5_K_ref` e por `dense_f16` do runtime).
- Plano completo: `harness/hfmeta/dense_fp8_plan.json` (tensor, shard HF, offsets,
  forma HF, shard GGUF de origem, tipo GGUF).

## Verificação numérica (camada 0, 8 tensores densos)

`harness/probe_fp8.py` (FP8 dequant verde → GGUF) e `harness/q5k_noise.cpp`.
Artefactos: `harness/hfmeta/probe0/*.bin`, `probe0_results.json`, `q5k_noise_layer0.txt`.

| tensor | Q8_0 vs FP8 (rmse/rms) | cos | Q5_K do FP8 vs FP8 | Q5_K via Q8_0 vs FP8 | A vs B |
|---|---|---|---|---|---|
| attn.wq_b | 0,5803 % | 0,99998322 | 3,5869 % | 3,6289 % | 3,8576 % |
| attn.wo_a | 0,5476 % | 0,99998518 | 3,5952 % | 3,6377 % | 3,8582 % |
| attn.wo_b | 0,5736 % | 0,99998358 | 3,5870 % | 3,6299 % | 3,8751 % |
| attn.wq_a | 0,5744 % | 0,99998353 | 3,6017 % | 3,6444 % | 3,8958 % |
| attn.wkv  | 0,5791 % | 0,99998327 | 3,5968 % | 3,6371 % | 3,8634 % |
| shexp w1 (gate) | 0,5837 % | 0,99998301 | 3,5886 % | 3,6310 % | 3,8558 % |
| shexp w2 (down) | 0,5901 % | 0,99998264 | 3,6745 % | 3,7192 % | 3,9786 % |
| shexp w3 (up) | 0,5847 % | 0,99998296 | 3,5859 % | 3,6271 % | 3,8538 % |

Leituras:

1. O GGUF Q8_0 reproduz o FP8 de origem com o ruído próprio do Q8_0
   (0,55–0,59 % rms, correlação 0,99998) → mapeamento e convenção de escala
   confirmados (32×32, `2^(e-127)`).
2. `Q8_0 → Q5_K` **não é** idêntico a `FP8 → Q5_K`: 0 de ~50 mil linhas são
   bit a bit iguais; as duas quantizações divergem 3,86 % rms entre si.
3. O erro estatístico adicional é pequeno: +0,041 pp de rms (3,59 % → 3,63 %),
   ou seja `sqrt(3,59² + 0,58²) = 3,64`; +1,1 % do próprio erro do Q5_K.
   O erro dominante é o do Q5_K.

## Custo

- FP8 + escalas dos 322 tensores: **6,801 GB** (6,795 GB de pesos + 6,6 MB de escalas).
- 42 headers já em cache: `harness/hfmeta/shdr/*.json`.
- Medido: ~40–50 MB/s com 1 stream (`curl` Range) → poucos minutos.
- Disco livre: 147 GB (descarregar 6,8 GB é aceitável; apagável depois de gerar o overlay).

## Decisão pendente do utilizador

- A) gerar `overlay-fp8.gguf` (Q5_K directo do FP8) **e** `overlay-q8.gguf`
  (Q5_K do GGUF local Q8_0/Q6_K) como controlo do erro adicional; candidato = FP8;
- B) gerar só o overlay FP8.

## Nota para a validação estrutural

O hook `DS41_DENSE_OVERRIDE` **não existe** no runtime (grep sem resultados em
`gufo-1214/src/models/deepseek41flash`). A validação estrutural exige código novo
(ler o overlay em `required_tensorf`, `runtime/model_data.cpp`) e um binário
candidato em `production/gufo.cand-*`; a árvore de `gufo-1214` está suja
(HoldWide) → precisa de worktree limpo.
