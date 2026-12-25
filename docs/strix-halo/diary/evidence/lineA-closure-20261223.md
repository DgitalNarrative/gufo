# Linha A (overlays de tensores densos) — fecho NO-GO, 23 dez 2026

Decisão de 23 dez 2026: fechar a linha A em NO-GO.
Não se revê o limiar G1, não se testa A.1 e não se repete o mod97.

## Resultado que fecha a linha

| Janela | Plano | KL média (caminho largo) | Limiar G1 | Veredicto |
|---|---|---|---|---|
| `evidence/windows/20261223T210426Z-dense-repro` | A — overlay FP8 (322 tensores) | 3,68e−02 | ≤ 5,0e−03 | NO-GO (7,4× acima) |
| `evidence/windows/20261223T223627Z-dense-a2` | A.2 — overlay Q6_K (216 tensores) | 3,21e−02 | ≤ 5,0e−03 | NO-GO (6,4× acima) |

Caminho de 1 passo (A.2): KL média 1,26e−01, p99 2,11, max 7,38, argmax 0,8510
— pior do que o overlay FP8 (8,10e−02). ΔNLL ficou dentro de ±3 SE nas duas
janelas, e o DSpark não perdeu nada (256/256 tokens idênticos; aceitação
66,7 % → 71,4 % em largura 1). O que falha é o instrumento de qualidade, não a
velocidade nem a memória: o A.2 desceu a GTT em 1,02 GiB, mas os logits afastam-se
do base muito acima do limiar fixado antes de medir.

Nenhum dos dois planos chega perto do limiar. Como o limiar não foi revisto,
não há terceiro plano a testar: a linha fecha aqui.

## O que fica

- Código do mecanismo de overlay no ramo `feat/tensor-overlay`, commit
  `e24996c` (`<engine-tree>-overlay`), inactivo por omissão:
  só actua quando `GUFO_TENSOR_OVERLAY` está definido.
- Produção `:8001` fica no Step 48 (`84a4f4ab`), como estava. Nada foi promovido.
- Os verdicts públicos desta linha estão em `evidence/windows/`.
  Overlay bins, headers HF e logs de janela ficaram de fora.
- `evidence/investigation-dense-bits-20261223.md` fica como registo do
  orçamento e do gate; o número do teto (+22 % / +35 %) continua válido como
  orçamento, mas o caminho escolhido (overlay) não passou a qualidade.

## Correção de estado encontrada durante a limpeza

`production/gufo.step48-84a4f4ab` (o exemplar de reposição usado por
the omitted window library) estava com o conteúdo errado: tinha o sha256 `894d2c9a…` e
estava ligado por hardlink a `bench-ds41-step62-20261222/gufo.step48-84a4f4ab`,
apesar do nome. O `hashes.txt` dizia `84a4f4ab…`. Reposto por cópia do binário
vivo verificado (`<engine-tree>/build/release/gufo`), que tem o
sha256 `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5`;
hardlink desfeito; `hashes.txt` volta a bater com o ficheiro. Produção não
foi tocada — o processo em `:8001` já corria o Step 48 correcto.
