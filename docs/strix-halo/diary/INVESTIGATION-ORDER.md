# Ordem de investigação — actualizada 2026-12-31

Estado à data. A alavanca tem de ser medida em tempo de parede antes de promover qualquer coisa.
Produção congelada em `55655611` (dual ring). Cache de peritos: 80 GiB.
Cache de prompt em disco: 128 GiB no segundo NVMe quando essa cópia existe; fallback 16 GiB.
A allowance de metadados continua 32 MiB.

## Abertas

Nenhuma frente de código do motor está aberta. CSA2 Full/Reindex/Reuse, Mixed-format MoE, joint verification reuse, staged layer fusion, aceitação DSpark, TP2 e NPU auxiliar ficam sem número de parede novo. Não as começar a partir de uma ideia de implementação.

## Fechadas — não reabrir sem mecanismo novo

- Prefetch profundo 96 linhas (Step 115, 31 dez 2026): NO-GO. Prefill 32k −10.3%, decode −4.7%. `evidence/prefetchdeep-20261231.md`.
- Tuning 31 dez: manter `DS41_MIRROR_HEAD_PPM=4500` e cache 80 GiB. `evidence/tuning-20261231.md`.
- Dual-ring whole-expert (Steps 113–114): promovido. Prefill de contexto ~+22%, decode plano. `evidence/mirror2-20261230.md`.
- Striping Dual-NVMe intra-peça (Step 112): NO-GO. `evidence/mirror-20261230.md`.
- `ds41_v41_logit_margin` (Step 111): NO-GO com CAR on. `evidence/lm1-20261230.md`.
- Porta condicional `kPredictMissShare` (Step 110): NO-GO no 64k.
- CSA2 / indexer (Steps 108–109): tecto −1.1% a 100k.
- `#2661` (Steps 103–107): arquivada.
- `#2162` (Steps 91–102): prefill sobe, decode plano; promovido depois do fix do preview. `evidence/k2162-preview-fix-20261229.md`.
- Merge `origin/main` candidatos A e B (Steps 78 e 87): NO-GO.
- cache-ttft / allowance 96 MiB (Step 83): NO-GO.
- U2 (Step 81): não promovido.
- Port Gufo v0.45.0 (Step 72): NO-GO.
- NPU drafter, decode read-only, cache 82/84 GiB, `DS41_GEMV_WIDE_S4`, indexer decode, overlays densos, Steps 63–65: fechados.
