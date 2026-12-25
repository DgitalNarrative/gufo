# U6 — fracção do indexer no decode a 64k e 100k (só diagnóstico)

Janela: `20261224T002040Z-u6` (aberta 00:39:48Z, fechada 00:45:22Z, espera por
ociosidade 1147 s, experiência 290 s, `restore_ok=true` via systemd, 39 s).
Binário: `production/gufo.step48-84a4f4ab` (sha256 `84a4f4abba9950e0…35f5`),
`:8011` isolado, `DS41_STEAL_CAP_GIB=3`, cache de peritos 80 GiB, prefill largo
8192, `--sessions 3`, DSpark activo, cache em disco limpa.
Perfil: `/opt/rocm/bin/rocprofv3 --kernel-trace -f csv` (sem `--hip-runtime-trace`,
sem PMC, sem `DS41_EXPERT_TRACE`).

## Como foi medido

Jedecode de 160 tokens em largura de lote 1, sem pensar, depois de um prefill
largo (~65 600 e ~99 990 tokens de prompt). A janela medida é do primeiro ao
último token de resposta: 8,38 s a 64k (18,97 tok/s) e 8,50 s a 100k
(18,71 tok/s) — velocidade igual à de produção, o que mostra que a trace não
alterou o ritmo.

A primeira passagem de análise deu 0 kernels na janela. Causa: a trace do
rocprofv3 usa `CLOCK_MONOTONIC` (ns desde o arranque), não o relógio epoch, e
os nomes de kernel têm vírgulas (obrigam a ler o CSV com o módulo `csv`). Corrigido
em `harness/analyze_u6_offline.py`, com o desvio monotonic→epoch medido na mesma
máquina: 1 797 641 521 s de uptime. Os números abaixo são dessa re-análise
(`u6_reanalysed.json`), feita sem janela nova sobre os CSV guardados (368 MB).

## Decomposição da janela de decode (soma dos kernels)

| Família | 64k: ms | 64k: % wall | 64k: % GPU | 100k: ms | 100k: % wall | 100k: % GPU |
|---|---|---|---|---|---|---|
| dense GEMV (dense_f16, gemv, split_gemv, matmul) | 2786 | 33,3 | 42,7 | 2873 | 33,8 | 43,5 |
| MoE (routed, expert_group_fused, swiglu, markov) | 2336 | 27,9 | 35,8 | 2250 | 26,5 | 34,1 |
| hyperconnection (hc_*, init_hc, engram_gate) | 470 | 5,6 | 7,2 | 476 | 5,6 | 7,2 |
| **indexer** (score, topk, máscaras, pool, fp4) | **242** | **2,9** | **3,7** | **323** | **3,8** | **4,9** |
| router (route, route_car, router_bf16) | 251 | 3,0 | 3,8 | 247 | 2,9 | 3,7 |
| attention (f16, split, combine) | 218 | 2,6 | 3,3 | 218 | 2,6 | 3,3 |
| norm/rope | 33 | 0,4 | 0,5 | 34 | 0,4 | 0,5 |
| attention DSpark (dspark_*) | 10 | 0,1 | 0,2 | 8 | 0,1 | 0,1 |
| memcpy/memfill (HIP) | 67 | 0,8 | 1,0 | 72 | 0,8 | 1,1 |
| bridge do driver (kernel vazio) | 115 | 1,4 | 1,8 | 98 | 1,2 | 1,5 |
| outros | 3 | 0,0 | 0,0 | 3 | 0,0 | 0,0 |
| **ocioso / NVMe / intervalos** | 1850 | **22,1** | — | 1895 | **22,3** | — |

Dentro do indexer, o essencial é o *score* e o *top-k*: 220 ms a 64k (2,6 % do
wall) e 300 ms a 100k (3,5 %). Máscaras, lista de índices, `compress_pool` e
`fp4_fake_quant` juntos ficam em 22–23 ms (0,3 %).

## Critério fixado antes de medir

GO para protótipo de multi-row indexer apenas com indexer ≥ 5 % do wall-time, ou
≥ 8 % do tempo ocupado de GPU, a 64k–100k.

Obtido: 2,9 % e 3,8 % do wall-time; 3,7 % e 4,9 % do tempo ocupado de GPU.

## Veredicto: **NO-GO** — U6 fechado

O indexer não chega a 5 % do wall-time nem a 8 % da GPU mesmo a 100k. Um
multi-row indexer teria por cima destes números um tecto de ganho de
3–4 %, insuficiente para justificar o trabalho e o risco de comportamento
novo. Não se abre protótipo; U6 fica fechado.

Ressalvas registadas: (1) os CSV de kernel dão a soma das durações, não a
união — com duas filas pode haver sobreposição, aqui pequena (soma = 77,9 % do
wall a 64k e 77,7 % a 100k); (2) os 22 % de "ocioso" incluem arranque de kernels e espera
de NVMe/P2P, que a trace de kernels não separa (a trace de cópias foi omitida
por protocolo); (3) ficaram 368 MB de CSV em `evidence/windows/20261224T002040Z-u6/`.
