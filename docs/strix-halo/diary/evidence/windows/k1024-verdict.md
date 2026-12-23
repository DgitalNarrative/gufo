# Step 64 — kPredictMissShare 64 → 1024 (janela 00:13:38 UTC 2026-12-23)

Evidência: `evidence/windows/20261223T001338Z-k1024/` (`prepare.log`,
`step64_k1024_results.json`). Isolated `:8011`. Production restored afterwards.
Critérios escritos antes: `evidence/windows/window-note-k1024.md`.
Candidato `91af2089b052b0fa` = Step 48 + uma linha (`v41_decode.cpp` `kPredictMissShare=1024`),
`DS41_PREPARE_SPLIT` ausente (verificado por `strings`), `DS41_STEAL_CAP_GIB` presente.
Protocolo idêntico ao U5: `:8011`, cache em disco próprio vazio, `DS41_STEAL_CAP_GIB=3`,
`DS41_PREPARE_LOG` ligado, sem `DS41_EXPERT_TRACE`.

## Critérios → veredicto

| # | critério | limiar | medido | veredicto |
|---|---|---|---|---|
| 1 | TTFT 120k | ≤ 89,0 s | **89,155 s** (−10,0% vs 99,076 s) | **falhou por 0,155 s (0,17%)** |
| 1b | idem, por token (ptok difere: 120001 vs 120071) | −10% | 0,7430 vs 0,8251 ms/tok = **−9,96%** | na linha |
| 2 | qualidade `bat_ok` | True, ptok 68 | True, ptok 68 | GO |
| 3 | `decode_tps` 120k | ≥ base − 3% | 23,44 vs 20,88 (+12%) | GO |
| 4 | aquecimento 64k dentro de ±10% | ±10% | 68,90 s vs 62,99 s = **+9,4%** | aviso, no limite |
| 5 | mecanismo: adopted sobe | ordem 15–50 GiB | **137,8 GiB (59,5%)** | GO, disparou forte |

## Números (120k)

| | candidato | baseline U5 |
|---|---|---|
| TTFT | 89,155 s | 99,076 s |
| prefill | 1346,0 tok/s | 1211,9 tok/s |
| Σ read_wait | 38,95 s = 43,7% TTFT | 48,72 s = 49,2% |
| demand | 93,87 GiB | 159,2 GiB |
| adopted (prefetch) | 137,82 GiB (59,5%) | 9,57 GiB (5,7%) |
| prepares / passes | 300 / 15 | 300 / 15 |
| hits (intervalos) | med 98,9% mín 98,5% | med 99,0% mín 98,6% |
| GPU busy | 89,9% | 82,4% |
| NVMe lido (telemetria) | 249,8 GiB | 188,03 GiB |
| demand BW | 1,87 GiB/s | 3,16 GiB/s |
| tasks adopted/taken | 139280/165192 (84,3%) | 10332/15408 (67,1%) |

Por passagem, `adopted_gib`: candidato ~9 GiB em **todas** as 15 passagens (9,5 → 8,4);
baseline só na primeira (2,8) e depois ~0,4. A porta, antes fechada (K=64: 0,0% dos prepares),
abre agora em todas as passagens — como a simulação do `prepare.log` do U5 previa.

## Leitura honesta

- A bandeira **paga** 10% de wall-time no 120k, mas o critério escrito (≤ 89,0 s) foi falhado por
  0,155 s. Per-token é −9,96%: na linha, não acima dela.
- O ganho vem de **ler mais**: +61,8 GiB de NVMe (+33% de bytes lidos). O prefetch acertado
  (hits 98,9%) compensa os experts errados que a camada seguinte não encaminha.
- A espera de SSD continua a ser **43,7% do TTFT** (38,95 s). A parte que sobra fica mais lenta
  por byte (demand BW 1,87 vs 3,16 GiB/s) — contenda com o próprio prefetch no NVMe.
- Segunda bandeira vermelha: o aquecimento de 64k **piorou 9,4%** (68,90 vs 62,99 s). Com a cache
  a encher-se, o prefetch lê experts errados e disputa o SSD com a leitura que está a fazer falta.
  Um ganho de 10% num prefill grande não se promove com uma pioria de 9% num prefill médio.
- `decode_tps` +12% (23,44 vs 20,88) é provavelmente ruído (160 tokens por medição, sem repetição).

## Repetição (run 2) — janela 01:17:45–01:22:10 UTC, `evidence/windows/20261223T004957Z-k1024r/`

Mesmo candidato, protocolo idêntico, bench dir novo (cache em disco frio, 0 MB).
Repeat evidence: `evidence/windows/20261223T004957Z-k1024r/`. Production restored
afterwards (`84a4f4ab`, `/ready` 200, `/v1/models` 200).

| | run 1 | run 2 | baseline U5 |
|---|---|---|---|
| TTFT 120k | 89,155 s | **90,381 s** | 99,076 s |
| ganho vs base | −10,0% | **−8,8%** | — |
| ms/tok | 0,7430 | 0,7532 | 0,8251 |
| prefill tok/s | 1346,0 | 1327,7 | 1211,9 |
| Σ read_wait | 38,95 s (43,7%) | 39,47 s (43,7%) | 48,72 s (49,2%) |
| adopted | 137,8 GiB (59,5%) | 138,3 GiB (59,6%) | 9,57 GiB (5,7%) |
| NVMe lido | 249,8 GiB | 249,0 GiB | 188,03 GiB |
| GPU busy | 89,9% | 89,4% | 82,4% |
| decode tok/s | 23,44 | 24,80 | 20,88 |
| aquecimento 64k | 68,90 s (+9,4%) | 67,73 s (+7,5%) | 62,99 s |
| `bat_ok` / ptok | True / 68 | True / 68 | True / 68 |

**Variância do candidato**: TTFT 89,16–90,38 s (spread 1,22 s; ~0,6 s de desvio por corrida).
O desvio entre corridas é **maior** que os 0,155 s de falhanço do limiar — mas o limiar foi
falhado nas duas: o candidato vive a ~89,8 s e o critério era ≤ 89,0 s.

**Veredicto: NO-GO contra o critério escrito.** O mecanismo está provado e é reprodutível
(adopted 59,5/59,6%, prepara em todas as 15 passagens), o ganho é real e estável em ≈9,4%
(média das duas: 89,77 s), mas fica abaixo dos 10% exigidos, e paga:
- **+32% de bytes lidos do NVMe** (188 → 249 GiB), com a espera de SSD ainda a ser 43,7% do TTFT;
- **aquecimento de 64k 7,5–9,4% mais lento** — o register que interessa à produção mista, onde a
  cache está a encher e o prefetch disputa o SSD com a leitura que faz falta;
- atenção: `decode_tps` subiu +12% e +19% nas duas corridas (consistente, mas o decode é medido
  só em 160 tokens por corrida — fica como observação, não como prova).

O ganho de ≈9% no 120k não se promove pagando 8% no 64k. A linha fica fechada para produção.

## Estado

- Produção intacta: `build/release/gufo` = `84a4f4ab` ✓, `/ready` 200, launcher inalterado.
- Candidate binary omitted from this repo. Hash `91af2089b052b0fa`. Not promoted.
- Linha fechada depois das duas corridas. Não promover. Não repetir K=2048.
