# Revisão da proposta de outro agente — DSpark (aceitação) e bytes por token (2026-12-23)

Proposta externa, duas linhas: (1) política de draft/aceitação para mais tokens úteis por ciclo;
(2) reduzir os dados que a GPU lê por token, não lê-los mais depressa. Auditoria estática ao código
antes de qualquer benchmark.

## Factos verificados hoje nesta máquina

**Arquitectura** (`config.json` do GGUF UD-Q2_K_XL, lido com parser próprio):
`block_count=40`, `expert_count=384`, `expert_used_count=6`, `expert_shared_count=1`,
`embedding_length=5120`, `context_length=1 048 576`, DSpark `expert_count=128`/`used=3`,
engram `vocab_size=16 000 000` (comprimido 99 092), indexer `top_k=512`,
`candidate_top_k_blocks=2048`, `sliding_window=128`. A proposta acerta: 6 de 384 por camada mais
um partilhado; 20 camadas encoder + 20 decoder.

**Contabilidade do ficheiro** (7 shards, 1043 tensores, **311,8 GiB**):
- peritos roteados (gate+up+down × 40 camadas): **178,02 GiB** (IQ2_XXS/XS/S, IQ3_XXS/S, MXFP4)
- `per_layer_token_embd` (PLE / engrama): **125,89 GiB** — 40% do ficheiro, ausente da proposta
- densos + `lm_head`: **7,9 GiB** (diário: 7,774 GB = Q8_0 4,648 + Q6_K 2,529 + outros 0,598)

**Tetos medidos (Step 45, `bench_hw_ceilings`)**: DRAM 256,0 GB/s teórico; **214,3** leitura fria
256 MiB (83,7%); **240,3** no melhor teste isolado (93,9%); MALL quente 354–833 GB/s.

**Decode solo (code_t0, 42,5 tok/s, 23,5 ms/tok)**: `split_gemv` (densos Q8_0+Q6_K) **180,7 GB/s =
84,3%** do teto empírico; `wo_a`/`wo_b`/`lm_head` **196–203 GB/s = 91–95%**; `moe_fused_grouped`
**343 GB/s únicos = 96,8%** do MALL. Decode saturado.

**Histograma de especialistas vivo** (`*.gguf.expert-histogram`, 40 camadas × 384 peritos,
99,63 M selecções ≈ 415 mil tokens desde o arranque das 01:17):
- entropia **12,4 bits** (máx 13,9); top-1 por camada mediana **5,7%** (mín 2,0%, máx 14,6%)
- **90%** do tráfego em 6052 fatias (**39,4%** das 15 360); 99% com mediana 251 peritos/camada
- cache de 80 GiB = 6902 fatias (45%); hits medidos 99,0% → o cache já cobre o conjunto de 90%.

**Contas de bytes por token (derivadas)**: densos **7,774 GB por passagem** (lidos uma vez para
as n posições verificadas) + **2,987 GB por token** de peritos (6/384 × 40 camadas). Com ~4,4
tokens por passagem (220 tokens em 50 rondas, aceitação 87,1%): 7,774/4,4 + 2,987 ≈ **4,76 GB por
token** → 42,5 tok/s × 4,76 = **202 GB/s ≈ teto**. O valor de 1,72 GB/token da proposta é só a
parcela dos densos e esconde 2,99 GB/token de peritos.

## Veredicto

Certo e a manter: a fórmula de throughput; «reduzir bytes, não ganhar velocidade»; cada leitura
servir mais tokens; não misturar T=0 com T=1; largura adaptativa com memória do pedido.

Já respondido pelos nossos dados: política de aceitação adaptativa por pedido (tau 0,08/0,35,
`best_width`, dois patamares 26,6–27,8 tok/s, aceitação 78–87%) e o acoplamento CAR (mexer no
router afasta os logits do alvo e faz cair a aceitação 7–31 pp). Localidade marginal dos peritos
já colhida: distribuição plana, cache a 99% de hits.

Erros de leitura: o teto é 214–240 GB/s e não 240 «com espaço»; 1,72 GB/token não é o tráfego
total; a lista de auditoria não inclui os densos Q8_0/Q6_K (4,648 + 2,529 GB por passagem) nem os
125,9 GiB de PLE.

## Candidatos que sobram, por (ganho × certeza) / custo

1. **Dedupe de peritos dentro da passagem** — medir unique/(6n) por camada nas n posições de uma
   passagem de verificação. Potencial até ~1 GB/token; risco de qualidade zero; custo: leitura de
   código + uma janela instrumentada.
2. **Bits dos densos** — 7,774 GB por passagem em Q8_0/Q6_K; descer para IQ5/IQ4 corta ~2 GB por
   passagem (≈0,45 GB/token, ~10% de decode). Exige banco de qualidade (Top-1 94,5%, 6-bench).
3. **Aceitação** — já no ponto; só volta a compensar com draft mais barato.
4. **TP2 por USB4** — mais tarde; o próprio histórico regista custo na verificação especulativa.
