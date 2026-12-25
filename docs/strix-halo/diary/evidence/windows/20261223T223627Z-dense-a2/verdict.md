# Veredicto da janela `dense-a2` (20261223T223627Z) — overlay A.2 (216 × Q8_0 → Q6_K)

Janela única de 1190 s, `:8001` parado durante todo o tempo, reposto em 38 s
(`restore_ok=true`, `:8001` = 200). CAR forçado: `DS41_CAR_TAU=0`, `DS41_CAR_TAU_0=0`,
`DS41_CAR_EXACT_K=6`. Sem benchmarks de velocidade.

## 1. Overlay e teste estrutural

| item | valor |
|---|---|
| caminho | `overlays/overlay-a2-q6k-fp8/` |
| tensores | 216 (todos Q8_0 → `q6_k`, origem FP8 E4M3 + E8M0) |
| `weights.bin` | 3 588 380 672 B (3,342 GiB), sha256 `a8317deb…ef12c72` |
| `overlay.json` | sha256 `d207b8a5…0ea526`; base `b1f5ca14…` (7 shards, 1043 tensores) |
| quantização (offline) | rel_rmse mediana 1,737 % (1,725–1,911), cos mediana 0,999849 |
| teste estrutural | **PASS** — 216 de 1043 tensores movidos, 3,588 GB; rejeições esperadas mantidas |
| regressão `overlay-fp8` | **PASS** — 322 de 1043, 4,671 GB |
| overlays antigos | `overlay-fp8` e `overlay-q8` intactos |

## 2. Reprodutibilidade e controlo do instrumento

| comparação | KL média | argmax | veredicto |
|---|---|---|---|
| a2-wide-a vs a2-wide-b | 0,00e+00 | 1,0000 | idêntico bit a bit |
| a2-dec-a vs a2-dec-b | 0,00e+00 | 1,0000 | idêntico bit a bit |
| base-wide agora vs `base-wide-a` (janela `dense-repro`) | 0,00e+00 | 1,0000 | idêntico bit a bit |
| base-dec agora vs `base-dec-a` (janela anterior) | 0,00e+00 | 1,0000 | idêntico bit a bit |

## 3. G1 — divergência de logits base vs A.2

| caminho | ppl base → A.2 | ΔNLL (SE) | KL média | KL p99 | KL máx | argmax | critério |
|---|---|---|---|---|---|---|---|
| largo (1625 posições) | 5,656 → 5,625 | −0,0056 (0,0073) | **3,21e−02** | 2,50e−01 | 2,81 | 0,9230 | limiar 5,0e−03 → **FALHA** (6,4×) |
| um passo (256 posições) | 14,737 → 15,872 | +0,0742 (0,0510) | 1,26e−01 | 2,11e+00 | 7,38 | 0,8510 | diagnóstico |

ΔNLL dentro de ±3 SE nos dois caminhos (0,77 SE e 1,45 SE) → **G2 passa**.

Onde está a divergência (análise por posição, caminho largo): posições 0–3 com KL
1,7–2,8 (a primeira predição é a mais sensível); média das posições ≥ 64 é 2,2e−02,
≥ 256 é 2,1e−02. 65 % das posições acima de 5e−03; 5,5 % acima de 1e−02; 4,6 % acima
de 0,1. Não é um outlier: o deslocamento é largo.

## 4. G4 — DSpark

Saída 256/256 idêntica ao decode simples nas cinco larguras, nos dois braços.
Aceitação (largura 1): base 66,7 % (18/27) → A.2 71,4 % (15/21). Larguras 1–5,
base 66,7 / 50,3 / 57,5 / 56,8 / 51,1 %; A.2 71,4 / 67,6 / 62,8 / 64,3 / 61,4 %.
→ **G4 passa** (sem queda de aceitação).

## 5. G5 — gates funcionais a `:8011` (servidor candidato, CAR=0)

| gate | base | A.2 |
|---|---|---|
| CRT `$23.30 / $0.05` | 466 ✔ | 466 ✔ |
| CALC `18*4` | 72 ✔ | 72 ✔ |
| agulha KX-44821 8k | 5/5, id ok, sem CJK ✔ | 5/5, id ok, sem CJK ✔ |
| agulha KX-44821 32k | 5/5, id ok, sem CJK ✔ | 5/5, id ok, sem CJK ✔ |
| `((347*29)-1843) mod 97` | resposta vazia (80 tokens gastos em raciocínio) | igual |

O último gate ficou inconclusivo por falha do harness (limite de 80 tokens), não do
modelo: os dois braços se comportaram exactamente igual. Repetir com mais tokens.

## 6. Memória em idle

| medida | base | A.2 | Δ |
|---|---|---|---|
| GTT servidor `:8011` (idle) | 97,43 GiB | 96,41 GiB | −1,02 GiB |
| MemAvailable servidor (idle) | 10,98 GiB | 11,91 GiB | +0,93 GiB |
| GTT probe (`loaded`) | 89,73 GiB | 88,72 GiB | −1,01 GiB |
| MemAvailable probe | 19,28 GiB | 20,56 GiB | +1,28 GiB |
| RSS probe | 1,07 GiB | 4,46 GiB | +3,39 GiB |

Previsto: 4 647,5 MB (Q8_0) → 3 588,2 MB (Q6_K) = **1,06 GB = 0,99 GiB**. Medido 1,01–1,02
GiB → dentro de ±0,25 GiB: os Q8_0 originais não ficam pinados. Nota: o overlay é lido
para RAM do hospedeiro (RSS +3,39 GiB ≈ 3,342 GiB do `weights.bin`), por isso a
MemAvailable só sobe ~1 GiB apesar de a GTT descer 1 GiB.

## 7. Veredicto

**NO-GO para a linha dos densos, pela regra escrita** — o G1 do caminho largo falha:
KL média 3,21e−02 contra o limiar 5,0e−03 (6,4×). Passam reprodutibilidade, G2, G4,
G5 (com a excepção do gate de harness) e o critério de memória.

Factos a favor de rever o limiar, para decisão registada:

- A.2 (Q6_K, rel_rmse 1,74 %) contra o Q5_K do `overlay-fp8` (base→fp8 largo 3,68e−02,
  dec 8,10e−02): o largo melhora 13 %, mas o caminho de um passo **piora** (1,26e−01
  contra 8,10e−02) e a ppl de um passo sobe 7,7 %. O `overlay-fp8` mexia em 322 tensores
  (converte também os 106 Q6_K para Q5_K), o A.2 só em 216 — a comparação não é limpa.
- ppl do caminho largo praticamente igual (5,656 → 5,625) e ΔNLL dentro de 1 SE: o
  modelo não piora de forma mensurável, mas 7,7 % das predições de topo mudam.
- O próprio motor tem 8,81e−02 de KL entre o caminho largo e o de um passo no base: o
  limiar de 5e−03 é 18× mais estreito do que a discordância interna do instrumento.

Se o the operator aceitar o limiar como está, a linha fecha em NO-GO. Se quiser, o passo
seguinte natural é o A.1 (sobreposto selectivo: só os tensores densos de maior efeito).
