# Janela `dense-a2` — overlay A.2 (216 × Q8_0 → Q6_K a partir dos FP8), critérios escritos antes de medir

Overlay novo e independente: `overlays/overlay-a2-q6k-fp8/` (216 tensores densos Q8_0 →
`q6_k`, a partir dos pesos FP8 E4M3 + E8M0 originais; os 106 tensores densos que já são
Q6_K, `lm_head`, peritos roteados, routers, drafter e DSpark ficam como estão; os dois
overlays Q5_K antigos não são tocados). Manifesto `overlay.json`, alinhamento 4096,
fingerprint do base `b1f5ca14…`, dados sha256 `a8317deb…`, 3 588 381 672 B (3,342 GiB).

Teste estrutural antes da janela: `tensor_overlay_model_test` → **PASS** com o overlay
A.2 (216 de 1043 tensores movidos, 3,588 GB) e **PASS** com `overlay-fp8` (322, 4,671 GB)
depois de aceitar `q5_k` **ou** `q6_k` na verificação de tipo (o teste assumia Q5_K à
letra). Quatro rejeições de manifesto continuam a rejeitar.

Servidor candidato: `production/gufo.cand-a2` (sha256 `8319b249…`), o `gufo` do worktree
`gufo-1214-wt-overlay` (main + o mecanismo de sobreposto). Produção `:8001` fica em baixo
durante a janela e é reposta intacta no fim.

CAR forçado a zero em todas as corridas: `DS41_CAR_TAU=0`, `DS41_CAR_TAU_0=0`,
`DS41_CAR_EXACT_K=6`; restantes `DS41_*` limpas.

Corridas (uma janela, `:8001` parado, cache de peritos 80 GiB, fichas da janela anterior:
`ids.txt` 1 625, `ids-256.txt` 256):

1. `base-wide`, `base-dec` — probe, sem sobreposto.
2. `a2-wide-a`, `a2-wide-b`, `a2-dec-a`, `a2-dec-b` — probe com `GUFO_TENSOR_OVERLAY` = A.2.
3. Servidor candidato em `:8011`, braço `base` (sem sobreposto) e braço `a2` (com A.2):
   GTT e `MemAvailable` em idle (depois de pronto + 40 s) e gates fixos.

Critérios GO / NO-GO (escritos antes; o veredicto sai de todos):

1. **Reprodutibilidade** — `a2-wide-a` == `a2-wide-b` e `a2-dec-a` == `a2-dec-b` bit a bit
   (KL 0, argmax 1,0000). Controlo do instrumento: `base-wide` e `base-dec` desta janela
   iguais ao bit aos da janela `dense-repro`. Se falhar, nada abaixo vale.
2. **G1** — caminho largo: KL média ≤ 5,0e-3 (reportar p99 e argmax %). Caminho de um
   passo: reportar KL média, p99 e argmax % (só diagnóstico, não fecha a linha).
3. **G2** — |ΔNLL| ≤ 3 SE nos dois caminhos.
4. **G4** — DSpark: saída 256/256 idêntica ao decode simples, aceitação ≥ base
   (59,2 % medidos no base; comparação no mesmo binário).
5. **G5** — gates fixos: CRT `$23.30 / $0.05 = 466`, `((347*29)-1843) mod 97 = 72`,
   `18*4 = 72`, agulha `KX-44821` a 8k e 32k com 5/5 nos testes e sem caracteres CJK.
6. **Memória** — em idle, GTT do braço `a2` abaixo do `base` em ~1,06 GB (0,99 GiB):
   são os Q8_0 originais (4 647,5 MB) trocados por Q6_K (3 588,2 MB); o valor medido
   tem de ficar dentro de ±0,25 GiB do previsto, senão os originais ficaram pinados.

Veredicto: **GO** para a fase de benchmarks ABBA se 1, 3, 4, 5 e 6 passarem e o G1 do
caminho largo cumprir o limiar; **NO-GO** se o G1 do caminho largo falhar (o limiar é
5e-3 — 18× mais estreito do que os 8,8e-2 que o próprio motor já dá entre o caminho
largo e o de um passo; se falhar, decide-se entre A.1 e fechar a linha). Sem benchmarks
de velocidade nesta fase.
