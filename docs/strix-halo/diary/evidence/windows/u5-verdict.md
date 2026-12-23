# U5 — Step 48, binário de produção, 120k prefill a frio (janela 22:28 UTC 2026-12-22)

Evidência: `evidence/windows/20261222T215447Z-u5/` (`prepare.log`,
`step63_u5_results.json`). Isolated `:8011`. Production restored afterwards,
hash `84a4f4ab`.
`DS41_STEAL_CAP_GIB=3`, cache-disk próprio vazio, `DS41_PREPARE_LOG` ligado, sem `DS41_EXPERT_TRACE`.

## Critérios escritos antes (`window-note-u5.md`)

| critério | medido | veredicto |
|---|---|---|
| prefetch < 30% dos bytes | **5,7%** (9,57 de 168,77 GiB) | GO |
| espera SSD ≥ 20% do TTFT | **49,2%** (48,72 s de 99,08 s) | GO |
| hits ≥ 98,4% (linhas `expert cache interval`) | med 99,0% / mín 98,6% | GO |
| (NO-GO) prefetch ≥ 50% ou espera < 10% | 5,7% / 49,2% | não disparou |

## Números (120k, ptok=120071)

- TTFT **99,08 s**, prefill **1211,9 tok/s**
- Σ `read_wait_ms` **48,72 s** = **49,2%** do TTFT
- demand **159,2 GiB**, adopted **9,57 GiB** (5,7%); NVMe média 1809 MB/s, pico 3510 (~51%)
- GPU busy médio 82,4%; 300 prepares (20 camadas × 15 passagens: 8192×14 + 5380×1)
- 64k de aquecimento (corrida 1, cache frio): TTFT 62,99 s, espera 29,73 s (47,2%), prefetch 33,9%

## A porta está fechada neste regime — a razão dos 5,7%

`v41_decode.cpp:2457` só chama `predict_next_layer` quando
`miss_rows * kPredictMissShare >= rows` (K=64 ⇒ misses ≥ 1,56% das rotas).
Nestes 300 prepares: `misses` 16–98 de 65536 rotas (**0,02–0,15%**), K necessário
mediano **1214**. Com K=64 a porta dispara em **0,0%** dos prepares.
Predict está morto durante o prefill; os 9,57 GiB adopted são resíduo de `predict_first_layer`.

Sensibilidade medida no log (o que K destravaria):

| K | prepares que disparam | demand coberta | read_wait coberta |
|---|---|---|---|
| 64 (actual) | 0,0% | 0 GiB | 0 s |
| 1024 | 24,0% | 49,1 GiB | 14,8 s |
| 2048 | 82,0% | 145,9 GiB | 44,2 s |

## Veredicto: GO para um mandato de código, uma bandeira

Experiência única proposta: `kPredictMissShare` 64 → 1024 (e, se o sinal for positivo, 2048).
Medir: TTFT 120k contra 99,08 s de hoje, com o mesmo prompt e cache vazio.
Critério de vitória: TTFT ≤ 89 s (≥10% do wall) sem perda no decode e sem instrumentação ligada.
`rows` aqui é `n_routes` (n_tokens × 8) e `miss_rows` conta rotas para experts ausentes
(`store_step48.cpp:3628–3631`), portanto a comparação acima é exacta.

Risco declarado: o predict corre um router pass extra na GPU e lê experts que a camada seguinte
não vai encaminhar; com hits a 99,8% a parte errada é pequena, mas é o que a experiência mede.
