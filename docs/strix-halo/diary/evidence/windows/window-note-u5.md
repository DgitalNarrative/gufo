# Janela U5 — critérios escritos ANTES de abrir (Step 63)

Data: 2026-12-22, ~20:15 UTC. Pacote: `docs/strix-halo/diary`.
Mandato: **B** (user) — janela de diagnóstico U5, zero código, binário Step 48.

## Pergunta

A 120k tokens, o prefill solo do Step 48 passa quanto tempo à espera da SSD e que
percentagem dos bytes vai prefetchada? (Step 45, binário anterior: 46% do wall em espera
de SSD, 7,1% prefetchado a 120k, 98,9–99,5% de hits; a porta `kPredictMissShare=64` desliga
o `predict_next_layer` acima de 98,44% de hits.)

## Protocolo (isolado :8011, binário Step 48 = `84a4f4ab`)

1. Cópia do binário de produção para o directório do bench (`bench-ds41-step63-20261222`).
   Nunca se compila para `build/release/gufo`.
2. Arranque com as bandeiras da produção (`--context 131072 --sessions 3 --max-tokens 32768
   --reasoning-budget 8192 --expert-cache-bytes 85899345920 --cache-ram-reserve-bytes 10737418240
   --cache-disk-bytes 8589934592 --speculative dspark`), na porta 8011, cache-disk próprio
   (vazio), ambiente `BASE_ENV` do harness comum + `DS41_STEAL_CAP_GIB=3` (como o launcher de
   produção; o harness comum tira-a por defeito) + `DS41_PREPARE_LOG=<dir>/prepare.log`.
   `DS41_AUTO_HISTOGRAM=0` como nos Steps 45–62.
3. Porta de qualidade: `BAT` com thinking ligado (tem de responder `0.05` / `5 cents`).
4. Aquecimento: prefill único de 64k (`make_unique_prompt(65536, nonce-64k)`), 160 tokens.
   Serve para encher a cache de especialistas e dá o ponto dos 64k da curva do Step 45
   (20,2% prefetch).
5. Medição: prefill único de **120k** (`make_unique_prompt(120000, nonce-120k)`), 160 tokens
   com thinking desligado. `PhaseTelemetry` ligada (GPU %, NVMe MB/s, GTT, memória, temperatura).
6. Contagem de linhas do `PREPARE_LOG` antes do pedido de 120k → as linhas do pedido de 120k
   são as que vêm depois (o `BAT` não escreve, tem menos de 512 tokens).
7. Fim: SIGINT no servidor, ler os totais da cache do log.

## Métricas (contas fixadas agora)

Dos `PREPARE_LOG` do pedido de 120k (uma linha por camada por passagem):

- `prefetch_pct` = Σ`adopted_mib` / (Σ`demand_mib` + Σ`adopted_mib`)
- `read_wait_share` = Σ`read_wait_ms` / `ttft_ms`
- `misses` / `demands` totais; `demand_gib` = Σ`demand_mib` / 1024
- `demand_bw_gibs` = Σ`demand_mib` / 1024 / (`ttft_s` − Σ`read_wait_ms`/1000) — o que não é espera
- passagens: histograma de `tokens=` (esperado 8192 largo ×14 + cauda 5312), espera por passagem
  (soma das 20 camadas), mediana/p95/máx por preparação
- hits: das linhas `expert cache interval` … `% route hits` no log do servidor, cortadas pelo
  mesmo marcador

## Critérios de decisão (escritos antes do resultado)

**GO para um mandato de código U5** — e só para uma bandeira de cada vez, numa janela seguinte —
se as três condições se verificarem:

- `prefetch_pct` < 30%, e
- `read_wait_share` ≥ 20% do TTFT, e
- hits ≥ 98,4% (a porta `miss_rows*64 < rows` está a disparar: é este o regime do U5)

Então a oportunidade mede-se em `read_wait × (1 − prefetch_pct)`: com 90 s de prefill e 20% em
espera, são ≥ 14 s por pedido de 120k. Só aí se propõe `kPredictMissShare` (uma bandeira).

**NO-GO (fechar o U5)** se:

- `prefetch_pct` ≥ 50%, ou
- `read_wait_share` < 10%, ou
- hits < 98,4% (a porta não está a actuar: o mecanismo do U5 não descreve este caso)

**Zona cinzenta** (não fecha nem abre código): qualquer resultado entre os dois — registar o
número no README e não abrir linha.

## Abortar (sem tocar em mais nada)

- `MemAvailable` < 3 GiB durante a experiência (`PhaseTelemetry` levanta a bandeira de aborto).
- Servidor não fica pronto em 240 s.
- Porta de qualidade falha.

## Segurança da produção

The isolated measurement runs on `:8011` while production `:8001` is paused.
After the run, production is restored and checked: HTTP 200, `/ready` 200,
process hash `84a4f4ab`.
