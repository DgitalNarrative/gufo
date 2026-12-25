# Janela `dense-repro` — reprodutibilidade do instrumento (escrita antes de medir)

Contexto: na janela `20261223T201104Z-dense-quality` as três comparações do caminho
largo deram o mesmo tamanho (base→fp8 3,68e-2; base→q8 3,70e-2; fp8→q8 3,92e-2) e o
base contra si próprio pelos dois caminhos deu 8,81e-2 de KL. Antes de decidir se o
Plano A falha o G1, tem de se saber quanto disso é ruído entre corridas.

CAR forçado a zero em todas as corridas: `DS41_CAR_TAU=0`, `DS41_CAR_TAU_0=0`,
`DS41_CAR_EXACT_K=6`, e todas as outras `DS41_*` limpas. (No código, o CAR só liga com
`tau > 0`, `n ≤ 16` e camada ≥ `min_layer`; com `tau = 0` nunca corre.)

Corridas (uma janela, `:8001` em baixo, cache de peritos 80 GiB, mesmas fichas da janela
anterior: `ids.txt` 1 625 fichas, `ids-256.txt` 256):

1. `base-wide-a`, `base-wide-b` — caminho largo, mesma configuração, duas vezes.
2. `base-wide-exact` — caminho largo com `--exact-prefill` (sem o passo SWA limitado).
3. `base-dec-a`, `base-dec-b` — caminho de um passo, duas vezes.
4. `fp8-dec-a`, `fp8-dec-b` — caminho de um passo com `overlay-fp8`, duas vezes.

Leitura (critérios escritos antes):

- **R1** — `base-wide-a` vs `base-wide-b`: se bit a bit iguais (KL 0, argmax 100 %), o
  caminho largo não tem ruído e a KL de 3,7e-2 da janela anterior é **efeito real dos
  pesos Q5_K** ⇒ o Plano A completo falha o G1 (limiar 5e-3) e a linha passa a decidir
  entre A.1 (sobreposto selectivo) e A.2 (Q8_0→Q6_K).
- **R2** — se R1 diferir, comparar o tamanho com o efeito medido: ruído ≥ 1e-2 ⇒ o
  instrumento não distingue braços no caminho largo; nesse caso vale o resultado do
  caminho de um passo (R4/R5) e o caminho largo só volta com `--exact-prefill` (R3).
- **R3** — `base-wide-exact` vs `base-dec-a`: se a coerência subir de 8,81e-2 para
  < 5e-3, a origem da incoerência era o passo SWA limitado e o instrumento passa a ser
  o caminho exacto. Se não mudar nada, o `--exact-prefill` não toca este caminho.
- **R4** — `base-dec-a` vs `base-dec-b`: esperado bit a bit iguais (experiências
  anteriores: decode bit-exacto sob encaminhamento exacto). Se não for, tudo o que se
  mediu no caminho de um passo não vale.
- **R5** — `fp8-dec-a` vs `base-dec-a` (com R4 = 0 e R6 = 0): é a **primeira medição
  limpa** do efeito do sobreposto; compara-se com o limiar G1 (KL ≤ 5e-3,
  argmax ≥ 99 %) tal como escrito na nota da janela anterior.
- **R6** — `fp8-dec-a` vs `fp8-dec-b`: ruído do caminho de um passo com sobreposto.
- Comparação atravessada: `base-wide-a` vs o `base-wide` da janela anterior — mesma
  configuração, sessões diferentes.

O DSpark desta janela não é medido (a janela é só reprodutibilidade). Os números de
velocidade da janela anterior (7,86 → 10,98 → 11,73 tok/s, aceitação 59,2 → 69,8 →
72,7 %) ficam como pista a confirmar à parte: a primeira corrida (base) tem a cache de
peritos fria, por isso a diferença de velocidade não se pode atribuir ao sobreposto sem
corridas alternadas.
