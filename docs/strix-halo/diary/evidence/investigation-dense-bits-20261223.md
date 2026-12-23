# Bits dos densos — abertura da linha (2026-12-23)

Pedido do user: «Abre, desde que não impacte qualidade.» Esta nota fixa o orçamento
exacto, o gate de qualidade (escrito **antes** de medir) e os passos. Nada disto toca
`:8001`. Não há janela armada.

## 1. Orçamento — de onde vêm os bytes

Inventário do GGUF (7 shards, UD-Q2_K_XL), `evidence/dense-tensor-inventory.json`
(script `harness/dense_inventory.py`, lê só cabeçalhos). Densos = tudo o que não é
perito encaminhado (`*_exps`) nem a tabela Engram (`per_layer_token_embd`, 135,17 GB,
lida no prefill).

| Tipo | Tensores | Bytes | Lido por token |
|---|---:|---:|---:|
| Q8_0 | 217 | 5,351 GB | 4,648 GB (menos `token_embd`, que só lê uma linha) |
| Q6_K | 107 | 2,529 GB | 2,529 GB (inclui `output.weight` 0,543 GB) |
| F32 | 571 | 0,474 GB | 0,474 GB (routers `ffn_gate_inp` 0,315 + `hc_*` 0,158) |
| BF16 | 27 | 0,124 GB | 0,124 GB (indexer, compressor) |

Total activo por token hoje: **10,761 GB** (densos 7,774 GB = **72 %**; peritos encaminhados
6/384 = 2,987 GB).

Os densos, por nome (layers 0–26 em Q8_0, 27–39 em Q6_K):

- MLA `attn_output_b` + `attn_q_b` + `attn_output_a`: **4,621 GB/token** (Q8_0 3,369 + Q6_K 1,252)
- perito partilhado `ffn_{gate,up,down}_shexp`: **1,392 GB/token** (Q8_0 1,014 + Q6_K 0,378)
- `output.weight` (lm_head): 0,543 GB Q6_K
- `attn_q_a` + `attn_kv`: 0,361 GB; `engram_kv` (2 camadas): 0,258 GB
- F32 routers e BF16 indexer: 0,598 GB

## 2. Planos e ganho de teto

`lm_head` fica em Q6_K em todos os planos (é o tensor mais sensível a logits).

| Plano | Conversão | Poupado | Total/token | Corte | Teto de tok/s |
|---|---|---:|---:|---:|---:|
| A | Q8_0→Q5_K, Q6_K (sem lm_head)→Q5_K | 1,96 GB | 8,80 GB | 18,2 % | **+22 %** |
| B | Q8_0→Q5_K, Q6_K (sem lm_head)→Q4_K | 2,26 GB | 8,50 GB | 21,0 % | **+27 %** |
| C | Q8_0→Q4_K, Q6_K (sem lm_head)→Q4_K | 2,81 GB | 7,95 GB | 26,1 % | **+35 %** |

Teto = ganho se o decode estiver 100 % limitado a banda. O decode real de hoje (26 tok/s
em produção, 40–42 tok/s quente em `code_t0`) anda em 84–97 % dos tetos de DRAM, por isso o
tetos são plausíveis mas não são promessa.

Kernels: `ds41_gemv.hip.cpp` já serve densos em **Q5_K, Q6_K e Q8_0** (decode de um token) e
`ds41_dense_f16.hip.cpp` serve os mesmos três na matriz FP16 (prefill). **O plano A não
precisa de kernel novo.** Os planos B/C usam Q4_K, que existe no bloco do drafter e em
`ds41_dense_f16` (linha 133), mas precisa de confirmar o dispatch para tensores do modelo.

## 3. Gate de qualidade — escrito antes de medir

Instrumento: `tools/models/deepseek41flash/compare_logits.py` sobre dumps teacher-forced de
`ds41_load_probe --decode` — candidato contra a produção actual (UD-Q2_K_XL), nas mesmas
prompts e nos mesmos tokens. Métricas que o script dá: ppl, ΔNLL + erro padrão, KL (média,
p99, máxima), concordância de argmax.

Critério proposto (a fixar pelo user antes de correr):

1. Concordância de argmax ≥ **99,0 %**
2. KL média ≤ **5,0e−3** e KL p99 ≤ **5,0e−2**
3. |ΔNLL| ≤ 3× erro padrão (o candidato não se distingue do actual na NLL média)
4. Gates fixos passam todos: `bat/ball` `$0.05`, `((347*29)-1843) mod 97` = **72**,
   `notebooks` = 466, `18*4` = **72**, CRT `$23.30 / $0.05` = 466
5. `needle` `KX-44821` 5/5 a 8k/32k/64k/100k
6. Nenhuma regressão no golden de código longo (`chat_goldens.py`)

Se algum dos 1–6 falhar, a linha fecha e não se gasta janela em tempo de parede.

Nota honesta: o nosso gate local mede **o afastamento do candidato face ao quant actual**,
não a qualidade absoluta contra o BF16 (o teacher BF16 são ~698 GB; não cabe aqui). O custo
do quant actual é o do fabricante: KLD 0,0369, Top-1 94,52 %, Avg 6 benchmarks 87,49 % vs
87,68 % do base (−0,19 pp).

## 4. Riscos

- **Unsloth manteve os densos altos de propósito** (Q8_0 nas 27 primeiras, Q6_K nas 13
  últimas). Descer as projecções MLA é ir contra a política de qualidade do fabricante, e
  as MLA são 4,62 GB/token. É o maior risco e o maior prémio ao mesmo tempo.
- A matemática de Q5_K não é a de Q8_0: muda o arredondamento de cada valor. Não há
  «sem impacto» físico — há «abaixo do limiar medido» ou «acima».
- Sem importance matrix, Q5_K/Q4_K degradam mais. Uma imatrix exigiria uma passagem
  completa do modelo em memória (não cabe: 311,8 GB de pesos, 128 GB de RAM).

## 5. Passos (fase A offline, sem janela)

A1. Construir o utilitário de quantização: não há build do llama.cpp em `<work-root>/llama.cpp`
    (só fonte; cmake/ninja/g++ presentes). Compilar **fora de produção** (nunca com o gufo a
    correr — regra do diary).
A2. Escrever um GGUF «overlay» só com os densos (copiar os tensores tal como estão, ~8,5 GB)
    e quantizá-lo com `llama-quantize --tensor-type` para o plano A (~6,7 GB). Disco livre:
    147 GB — não cabe um GGUF completo (311,8 GB), e é por isso que o overlay é necessário.
A3. Hook no gufo: em `required_tensorf` (`runtime/model_data.cpp:1551` e afins), se
    `DS41_DENSE_OVERRIDE=<overlay.gguf>` estiver definido e o tensor existir lá, ler do
    overlay. Candidato em `production/gufo.cand-*`, nunca em `build/release/gufo`.
A4. Janela isolada em `:8011`: gates de qualidade + `compare_logits` + tempo de parede
    (decode SPSC, `code_t0` quente, 120k TTFT). Se falhar o gate, fecha.
