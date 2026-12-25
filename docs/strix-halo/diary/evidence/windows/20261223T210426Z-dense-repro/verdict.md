# Veredicto da janela `20261223T210426Z-dense-repro` — reprodutibilidade

Corrida: 7 execuções do `ds41_load_probe`, 432 s, rc 0, CAR fixado a 0 (`TAU=0`,
`TAU_0=0`, `EXACT_K=6`), produção reposta por systemd em 39 s, `:8001` = 200.

## Resultado R1–R6 (critérios escritos antes em `window-note-dense-repro.md`)

| teste | resultado |
|---|---|
| R1 `base-wide-a` vs `base-wide-b` | **bit a bit iguais** (KL 0, argmax 1,0000) |
| R1 atravessado: `base-wide` da janela anterior vs `base-wide-a` | **bit a bit iguais** |
| R4 `base-dec-a` vs `base-dec-b` | **bit a bit iguais** |
| R6 `fp8-dec-a` vs `fp8-dec-b` | **bit a bit iguais** |
| R3 `base-wide-exact` vs `base-wide-a` | **bit a bit iguais** — o `--exact-prefill` não toca neste caminho |
| R3 coerência `base-wide-exact` vs `base-dec-a` | KL 8,81e-2, argmax 0,8706 — igual ao base (não muda) |
| R5 limpo `base-dec` vs `fp8-dec` (255 posições) | KL 8,10e-2 (mediana 3,51e-2, p99 1,05), argmax 0,8588, ΔNLL −0,0382 ± 0,0142 (2,7 SE) |

Conclusão R1: **não há ruído entre corridas**. O instrumento é determinístico bit a bit,
no caminho largo, no caminho de um passo e com sobreposto, inclusive entre sessões
diferentes. Logo a KL de 3,7e-2 (largo) e 8,1e-2 (um passo) medidas na janela anterior é
**efeito real dos pesos Q5_K**, não ruído.

## Sanidade dos dados do sobreposto (fora da janela, em Python)

`quants.py` do worktree desquantiza Q8_0 (8), Q6_K (14) e Q5_K (13). Comparação
elemento a elemento com o tensor de base, 8 tensores (8–12 M elementos cada):

| tensor | tipo base | fp8 ~ base | q8 ~ base | fp8 ~ q8 |
|---|---|---|---|---|
| blk.0.attn_kv | Q8_0 | 3,64 % | 3,59 % | 3,88 % |
| blk.20.attn_kv | Q8_0 | 3,63 % | 3,58 % | 3,84 % |
| blk.39.attn_kv | Q6_K | 4,00 % | 3,59 % | 4,98 % |
| blk.0.ffn_gate_shexp | Q8_0 | 3,63 % | 3,59 % | 3,87 % |
| blk.39.ffn_down_shexp | Q6_K | 4,59 % | 3,92 % | 5,73 % |

(valores em rms relativo). Um Q5_K correcto dá ~3,2–3,6 % de erro relativo em pesos
uniformes; os dois sobrepostos têm esse tamanho e diferem entre si ~√2 vezes mais. Os
dados estão sãos: é o custo próprio do Q5_K, e explica-se (5 bits ⇒ ~3,4 % de rms).
(Nota: o sobreposto `q8` sai dos Q8_0/Q6_K do próprio GGUF e fica ligeiramente mais
perto do base do que o `fp8`, que herda o arredondamento E4M3 — como esperado.)

## Julgamento contra os limiares escritos

- **G1** (KL média ≤ 5e-3, argmax ≥ 99 %): **falha** — 7× acima no caminho largo
  (3,68e-2; 90,8 % de argmax) e 16× no caminho de um passo (8,10e-2; 85,9 %).
- **G2** (|ΔNLL| ≤ 3 SE): **passa** — 1,28 SE (largo, fp8), 0,66 SE (largo, q8),
  2,69 SE (um passo, fp8). O NLL não piorou: largo −0,017 ± 0,013; um passo
  −0,038 ± 0,014 (ligeira melhoria, dentro do limiar).
- **G4** (DSpark): da janela anterior — 256/256 tokens idênticos ao decode simples nos
  três braços, aceitação 59,2 → 69,8 → 72,7 % (largura 1). Sem regressão.
- **G3** (coerência de caminhos): **o base falha** — 8,81e-2. É propriedade intrínseca
  do motor (o `--exact-prefill` não altera nada), não do sobreposto. O passe largo do
  prompt e o passo a passo já diferem entre si mais do que o sobreposto difere do base.

Veredicto: pelo protocolo escrito antes de medir, **o Plano A completo não passa o G1**
e a linha fecha para esta forma do sobreposto. Passa ao **Plano A.1** (sobreposto
selectivo) ou **A.2** (Q8_0→Q6_K), a medir com este instrumento — que agora é
determinístico e calibrado (o chão de ruído é zero).

Observação anexa (matéria própria, não decide esta linha): o motor já entrega saídas
diferentes consoante o caminho (largo vs 1 passo) com 8,8e-2 de KL e 87 % de argmax no
mesmo modelo de base. O limiar do G1 (5e-3) é 18× mais estreito do que essa diferença
interna.
