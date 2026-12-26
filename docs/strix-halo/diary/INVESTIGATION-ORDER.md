# Ordem de investigação — actualizada 2026-12-26

Estado à data. A alavanca tem de ser medida em tempo de parede antes de promover qualquer coisa.
Produção fica em Step 48 (`84a4f4ab`) até um ganho medido. Cache de peritos: 80 GiB.
Cache de prompt em disco: 16 GiB, idade máxima 7d. A allowance de metadados continua 32 MiB.

## Abertas, por ordem

| # | Linha | Estado | Alavanca quantificada | Próximo passo |
|---|---|---|---|---|
| 2 | **CSA2 attention and indexer** — caminhos Full, Reindex e Reuse | Aberta; a parte do indexer em decode ficou medida e fechada (Step 67) | Sem número de parede para os caminhos Full/Reindex/Reuse | Mapear os três caminhos no código e medir bytes/lançamentos por caminho |
| 3 | **Mixed-format MoE decode** — dispatch MXFP4, IQ2 e IQ3 | Aberta | Sem número ainda | Ver se o dispatch agrupa peritos por formato e se a verificação repete leituras de peso |
| 4 | **Joint verification data reuse** — reutilização entre passagens | Aberta; o dedupe dentro da mesma passagem está fechado (Step 65) | Sem número ainda | Trace de bytes por passagem de verificação depois do dedupe do kernel |
| 5 | **Staged layer fusion** | Aberta | Sem número ainda | Medir o custo de lançamento por camada antes de fundir nada |
| 6 | **Aceitação do DSpark** | Pendente | Aceitação 61–82 % no resumo; polimento do tau esbarra na aceitação | Sem alavanca nova desde o Step 7 |
| 7 | **TP2 por USB4** | Pendente | Não quantificado | — |
| 8 | **NPU XDNA2 como serviço auxiliar**, fora do Gufo | Dispositivo abre depois do Step 73 | Tirar chamadas auxiliares que forçam `batch_width=2` no DeepSeek; ~5,8 % de contenda GPU/NPU é figura não medida aqui | Só com um modelo pequeno na NPU, sem mexer no motor de produção |
| 9 | **Allowance de metadados do cache de disco** | 32 MiB no Step 48; o candidato de 96 MiB falhou a janela isolada (Step 83) | 926 despejos `reason=metadata` num dia de produção; 81 restores | Nova janela só desta alavanca, com o tecto cheio |

## Fechadas — não reabrir sem mecanismo novo

- Merge `origin/main` candidatos A e B (Steps 78 e 87, 26 dez 2026): NO-GO. Wide prefill reposto no candidato B; c64k prefill −12,5 % na repetição limpa. `evidence/windows/mergeB2-verdict.md`.
- cache-ttft / allowance 96 MiB (Step 83): NO-GO. `evidence/cache-ttft-window-20261226.md`.
- U2, primeiro chunk frio (Step 81): limiares passaram, sem prova de log do mecanismo, não promovido. `evidence/u2-window-20261226.md`.
- Port Gufo v0.45.0 (Step 72, 25 dez 2026): NO-GO definitivo. Contrato do escalonador cumprido na última ronda; TTFT solo melhor; decode e TTFT piores nas misturas; paragens 4,14 s / 3,72 s contra 2,38 s / 3,04 s. `evidence/ab-fix123c-20261225.md`.
- NPU para o drafter DSpark (Step 71): NO-GO. `evidence/npu-2a-20261224.md`.
- Decode read-only no yield do prefill (Step 70): NO-GO. `evidence/phase3-readonly-closure-20261224.md`.
- Cache 82/84 GiB (Step 69): NO-GO. Manter 80 GiB. `evidence/windows/20261224T024424Z-cachegrow/verdict.md`.
- `DS41_GEMV_WIDE_S4=1` (Step 68): NO-GO. `evidence/windows/20261224T010742Z-u7/verdict.md`.
- Indexer em decode a 64k–100k (Step 67): NO-GO. `evidence/windows/20261224T002040Z-u6/verdict.md`.
- Overlays de tensores densos (Step 66): NO-GO pela regra G1. `evidence/lineA-closure-20261223.md`.
- Dedupe de peritos na passagem (Step 65): o `ds41_v41_expert_plan` + GEMV agrupado já o fazem.
- `kPredictMissShare` 64 → 1024 (Step 64): NO-GO.
- U5, porta do prefetch no 120k (Step 63): fechada.
- Protótipos dos Steps 50–56 (steal/yield/reclaim): todos perdem ou empatam.
- `#2297` (cherry-pick): não faz falta — a porta wide abre a frio com `DS41_WIDE_PREFILL_MIN_ROWS=0` (`evidence/wide-prefill-cold-check-20261223.md`).
- Contextos KernelBench (0 de 7 abrem alavanca): `evidence/review-kernel-contexts-20261223.md`.
