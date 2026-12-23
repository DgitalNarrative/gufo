# Step 65 — dedupe de peritos dentro da passagem (medição de trace)

Fecha em **NO-GO por mecanismo já existente**: o dedupe medido (27–32 %) já é feito
pelo kernel agrupado em produção. Não há nada a implementar.

- Isolated `:8011` window: `evidence/windows/20261223T025149Z-step65/` — rc=0, 83 s.
  Production restored afterwards (`/ready` 200).
- Binário: Step 48 `84a4f4ab` (sha256 `84a4f4abba9950e0`), `BASE_ENV` +
  `DS41_STEAL_CAP_GIB=3` + `DS41_EXPERT_TRACE=<out>/trace.bin`.
- Pedidos: `bat` ptok 68 / ctok 40 (thinking) · `code_t0_greedy` ptok 57 / ctok 200 ·
  `code_t0_t1` ptok 57 / ctok 200 (T=1,0). O 3.º pedido não tem prefill: acertou na
  cache de prompt (`ttft_ms` 2,0) — não há passagem com n > 16 a marcar a fronteira.
- Trace: 7 240 registos `P`, 181 passagens, 43,3 s de extensão → cobre os três pedidos
  (12,3 + 20,4 + 10,6 s de parede). Fronteiras por alinhamento de relógio:
  `--splits 0,16,85` (passagens 16 e 85).
- Bytes por perito: `harness/expert_layer_bytes.json` — gate+up+down do GGUF por
  camada, 178,01 GiB no total, 11,87 MiB por fatia (384 peritos).

| fase | tok/pass. | unique/slot | dedupe | unique/token | GiB/token único | GiB/token ingénuo |
|---|---|---|---|---|---|---|
| 0 `bat` (40 tok, 15 pass.) | 2,67 | 0,678 | 32,2 % | 199,2 | 2,318 | 3,403 |
| 1 `greedy` (200 tok, 68 pass.) | 2,94 | 0,734 | 26,6 % | 174,3 | 2,020 | 2,753 |
| 2 `T=1,0` (200 tok, 96 pass.) | 2,08 | 0,712 | 28,8 % | 259,0 | 3,002 | 4,214 |

- `unique_per_slot` mediano 0,72–0,75; p10–p90 0,65–0,92 (fase 1) e 0,62–0,86 (fase 2);
  slots descartados ≤ 0,10 %. `group_size_hist` da fase 1 (grupos = peritos distintos):
  1 voto 25 598 · 2 6 788 · 3 1 725 · 4 589 · 5 109 · 6 43 → 73 % dos peritos distintos
  é usado por uma só linha; os restantes 27 % dos slots repetem um perito já no grupo.
  `rows_hist` da fase 1: 7 passagens com 1 linha, 28 com 2, 12 com 3, 12 com 4, 3 com 5,
  6 com 6.
- Critério escrito na nota (≥25–30 % de dedupe e ≥0,35 GB/8 passagens) é cumprido com
  folga (2,16 GiB de leitura evitada por passagem) — **mas a poupança já está feita**:
  `ds41_v41_expert_plan` agrupa os slots por perito e o GEMV agrupado "decodes each
  expert's weights once for all slots routed to it" (`ds41_v41.h:138-151`), plano para
  ≤ 128 slots (as nossas passagens têm 12–36 slots). Logo o dedupe não é um mecanismo
  novo: é o que o kernel já faz.

## Consequência para a contabilidade de tráfego

Com o dedupe contado, o tráfego por token (peritos únicos + densos 7,774 GB/passagem)
fica: `greedy` 4,81 GB/token → teto 214 GB/s = 44,5 tok/s; `T=1,0` 6,96 GB/token →
teto 30,7 tok/s. Produção faz mediana 26,0 tok/s → continua a 85 % do teto no
sampling com T>0; o `greedy` tem folga. A conclusão anterior ("decodificação perto do
teto de DRAM") mantém-se para T>0; o número antigo de 42,5 tok/s no teto vinha da
contagem ingénua.

## Limites do que foi medido

- `DS41_EXPERT_TRACE` desliga `predict_next_layer`: mede ids e bytes, não desempenho.
- Uma corrida, três pedidos, cache de 80 GiB recém-carregada (`hits_pct` 91,3 %);
  não é amostra de produção.
- `per_layer_token_embd.weight` (PLE, 125,89 GiB) só entra no prefill — não medido aqui.
