# Nota prévia da janela — U6 (indexer em decode a 64k e 100k)

Escrita antes de medir. Diagnóstico apenas: não se altera código nem se
implementa nada nesta janela.

## Pergunta

Que fracção do tempo de decode (tempo de parede e tempo ocupado de GPU) é
gasta pelo indexer da atenção esparsa da CS A2, depois de prefill de 64k e
de 100k tokens?

## Protocolo

- Binário de produção Step 48 (`84a4f4ab`), em `:8011` isolado; `:8001`
  parado durante a janela e reposto no fim.
- Configuração de produção: `DS41_STEAL_CAP_GIB=3`, cache de peritos
  80 GiB, prefill largo 8192, `--sessions 3`, DSpark activo.
- `rocprofv3 --kernel-trace -f csv` a envolver o servidor; sem
  `--hip-runtime-trace`, sem PMC, sem `DS41_EXPERT_TRACE`.
- Dois contextos: prefill de ~65 536 e ~100 000 tokens (`make_unique_prompt`,
  o mesmo gerador das janelas anteriores), seguido de decode de 160 tokens
  em largura de lote 1, `temperature=0`, `thinking=off`.
- Janela medida: do primeiro token ao último token da resposta (o prefill
  fica fora da janela por construção).
- Cache em disco limpa por contexto.

## Classificação por família de kernel

- `indexer` — `indexer_score*`, `block_max`, `apply_mask`, `fill_mask`,
  `clear_mask`, `clear_index_scores`, `compact_candidate`,
  `compress_pool`, `copy_list`, `topk_kernel`
- `dense_gemv` — `matmul_kernel`, `mul_mat_vec_q`, `matmul_bf16_vec8`,
  `matmul_f32_row_token`, `split_gemv`
- `moe_fused` — `mul_mat_vec_q_moe`, `expert_group_*`, `routed_*`,
  `expert_plan`, `swiglu`, `slot_sum`
- `attention` — `attention_*` (o do DSpark separado em `attention_dspark`)
- `hyperconnection` — `hc_*`, `init_hc`, `engram_gate`
- `router` — `router_*`
- `norm_rope_quant`, `copyBuffer`, `other` — resto
- `idle/NVMe` — tempo de parede menos tempo ocupado de GPU

## Critério GO / NO-GO (fixado antes de medir)

- **GO** para abrir protótipo de multi-row indexer apenas se o indexer
  representar **≥ 5 % do tempo de parede** de decode a 64k–100k, **ou**
  **≥ 8 % do tempo ocupado de GPU**.
- **NO-GO** e fechar U6 definitivamente se ficar abaixo desse limiar.

Leitura do critério: conta o valor mais favorável dos dois contextos
(64k e 100k) para a fracção de parede, e o valor mais favorável para a
fracção de GPU ocupada; se nenhum dos dois chegar ao limiar, é NO-GO.
Registam-se também os dois contextos em separado, para não esconder
diferenças entre eles.
