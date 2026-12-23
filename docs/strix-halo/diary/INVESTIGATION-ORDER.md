# Ordem de investigação — actualizada 2026-12-23

Ordem pedida em 23 dez 2026. Estado à data.
A alavanca tem de ser medida em tempo de parede antes de promover qualquer coisa.
Produção `:8001` fica em Step 48 (`84a4f4ab`) até um ganho medido.

## Abertas, por ordem

| # | Linha | Estado | Alavanca quantificada | Próximo passo |
|---|---|---|---|---|
| 1 | **Bits dos densos** — Q8_0 (4,648 GB/token) e Q6_K (2,529 GB/token) → Q5_K/Q4_K | **Aberta hoje**, a pedido do user, com condição de qualidade | −1,96 GB de 10 761 GB/token (−18,2 %, plano A) → teto +22 %; −2,81 GB (−26,1 %, plano C) → teto +35 % | `evidence/investigation-dense-bits-20261223.md`: orçamento exacto + gate de qualidade a fixar antes de medir |
| 2 | **CSA2 attention and indexer** — caminhos Full, Reindex e Reuse | Aberta (pedido 23 dez) | Sem número ainda: procurar cópias desnecessárias, indexação repetida e tráfego de memória | Mapear os três caminhos no código (`ds41_v41_indexer_score*`, `ds41_fp4_rows`, cache de KV) e medir bytes/lançamentos por caminho |
| 3 | **Mixed-format MoE decode** — dispatch MXFP4, IQ2 e IQ3 | Aberta (pedido 23 dez) | Sem número ainda: verificação agrupada e reutilização de dados | Ver se o dispatch agrupa peritos por formato e se a verificação repete leituras de peso |
| 4 | **Joint verification data reuse** — o agrupamento de peritos pode reduzir tráfego de pesos sem mudar o comportamento numérico? | Aberta (pedido 23 dez) | Sem número ainda | Provar com trace: bytes por passagem de verificação já depois do dedupe do kernel (Step 65) |
| 5 | **Staged layer fusion** — pequenos grupos de operações que partilham dados e poupam lançamentos | Aberta (pedido 23 dez) | Sem número ainda | Medir o custo de lançamento por camada (rocprof) antes de fundir nada |
| 6 | **Aceitação do DSpark** | Pendente | Aceitação 61–82 % no resumo; polimento do tau esbarra na aceitação (0,12 e 0,45 pioram) | Sem alavanca nova desde o Step 7 |
| 7 | **TP2 por USB4** | Pendente | Não quantificado | — |

Nota sobre o ponto 4: o dedupe **dentro da mesma passagem** está fechado (Step 65, NO-GO) — o kernel já não repete peritos. O ponto 4 só se justifica se apontar a reutilização **entre passagens de verificação**, onde a cache de peritos é o mecanismo que já usamos.

## Fechadas — não reabrir sem mecanismo novo

- Dedupe de peritos na passagem (Step 65): o `ds41_v41_expert_plan` + GEMV agrupado já o fazem.
- `kPredictMissShare` 64 → 1024 (Step 64): NO-GO.
- U5, porta do prefetch no 120k (Step 63): fechada.
- Protótipos dos Steps 50–56 (steal/yield/reclaim): todos perdem ou empatam.
- `#2297` (cherry-pick): não faz falta — a porta wide abre a frio com `DS41_WIDE_PREFILL_MIN_ROWS=0` (evidência: `evidence/wide-prefill-cold-check-20261223.md`).
- Contextos KernelBench (0 de 7 abrem alavanca): `evidence/review-kernel-contexts-20261223.md`.
