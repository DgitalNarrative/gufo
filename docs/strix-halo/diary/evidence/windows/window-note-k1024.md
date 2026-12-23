# Step 64 — janela de medição: kPredictMissShare 64 → 1024

**Escrito antes de correr (2026-12-22 ~23:50 UTC).** Mandato aprovado pelo user depois do
build `kb1024b` (candidato `91af2089b052b0fa` = Step 48 + uma linha).

## O que se mede
Prefill solo de 120k a frio com o candidato carregado em `:8011`, cache em disco próprio vazio,
`DS41_STEAL_CAP_GIB=3`, `DS41_PREPARE_LOG` ligado. Protocolo idêntico ao U5
(`run_step63_u5_120k.py` → `run_step64_k1024_120k.py`): porta `bat`, aquecimento 64k, medição 120k.

## Baseline (U5, Step 48, mesmo protocolo)
TTFT **99,08 s** · prefill 1211,9 tok/s · Σ read_wait 48,72 s (49,2%) · demand 159,2 GiB ·
adopted 9,57 GiB (5,7%) · 300 prepares · hits med 99,0%.

## Critérios (GO / NO-GO)
| # | Critério | Limiar | Veredicto |
|---|---|---|---|
| 1 | TTFT do 120k | ≤ 89 s (≥ 10% de ganho sobre 99,08 s) | GO se cumprir |
| 2 | Qualidade (bat, thinking on) | `bat_ok` = True, ptok igual ao baseline | NO-GO se falhar |
| 3 | Decode no 120k | `decode_tps` ≥ baseline − 3% | NO-GO se pior |
| 4 | Pré-aquecimento 64k | TTFT 64k dentro de ±10% do U5 | aviso se sair |
| 5 | Mecanismo | adopted_gib e prepares sobem (a porta abriu) | diagnóstico |

- **GO** = 1 e 2 e 3. **NO-GO** = 2 falha, ou 3 piora, ou 1 não alcança.
- A porta tem de mostrar efeito: `adopted_gib` deve subir de 9,57 GiB (5,7%) para ordem de
  15–50 GiB. Se o adopted subir e o TTFT não: a porta abriu e não paga → fecha-se a linha.

## Risco declarado
O `predict_next_layer` gasta um router pass extra na GPU e lê experts que a camada seguinte
não encaminha. Com hits a 99,8% a parte errada é pequena — mas é isso que a experiência mede.
