# Review — os 7 contextos do KernelBench para o gufo (2026-12-23)

Origem das imagens: KernelBench (kernelbench.com) / blog orcarouter 16-12. Os três nomes são
**modelos** a escrever kernels (Neon = Gemini 4 Neon, Astra = GPT-6.3 Astra, DeepSeek =
V4.1 Flash 1214), numa NVIDIA RTX PRO 6000 (1 ou 4 placas), em CUDA/PTX, contra baseline
PyTorch. Os 1,8×–731× medidos lá são de um motor CUDA Blackwell com pesos FP8/MXFP4 — não
dizem nada por si sobre gufo (ROCm, gfx1151, GGUF UD-Q2_K_XL).

| contexto | no nosso modelo? | no nosso hardware? | já em gufo? | ganho esperado |
|---|---|---|---|---|
| block-sparse attention (prefill) | não: usamos DSA sparse MLA com máscara por blocos | sim (WMMA fp16) | sim: `ds41_v41_indexer_score_masked` (bloco 8, `ds41_v41.h:428`) e `indexer_score_candidates` (`:438`) | nenhum — já existe |
| fp8 MoE (prefill+decode) | não: GGUF Q2_K_XL (IQ2/IQ3/Q4), zero tensores FP8 | **não**: gfx1151 (RDNA 3.5) só tem WMMA fp16/bf16/i8/i4; FP8 só na RDNA 4 (gfx1201) | — | nenhum; um FP8 nosso gastaria ~4× mais bytes e o decode está preso a bytes |
| gated deltanet (decode) | não: 40 camadas MLA esparsa + MoE (+Engram); zero atenção linear | — | — | nenhum — não há camadas para substituir |
| sparse MLA attention (prefill+decode) | sim | sim | sim (MLA + indexador top_k 512, janela 128) | ~nada: no prefill o lado GPU já corre a 43,7 TF = 81,5 % do pico WMMA e 46 % do tempo de parede é espera do SSD; no decode, a atenção é ~1,7 dos 32,3 GFLOPs/token |
| fp4 indexer (prefill) | sim | sim | sim: chaves `ds41_fp4_rows` (`ds41_v41.h:422`) | nenhum — já é fp4 empacotado e o prefill espera pelo SSD |
| mxfp4 MoE (decode) | não (GGUF inteiro-quantizado) | **não**: sem MFMA fp4 (nem na RDNA 4) | — | nenhum; o kernel agrupado já faz 343 GB/s únicos = 96,8 % do teto MALL |
| full decoder layer (prefill+decode) | sim | sim | por fases, não fundido | ~nada: fundir não corta bytes; decode já a 84–97 % dos tetos de DRAM |

**Fecho:** 0 de 7 abre alavanca nova. O que limita o gufo continua a ser bytes: DRAM/GTT na
decodificação (mediana 26 tok/s contra teto 30,7 com dedupe) e SSD no prefill e na
decodificação pós-prefill (46 % do tempo de parede).

Base: Step 45/46 do README (tetos ociosos: DRAM 240,3 GB/s; MALL 832,8 GB/s; WMMA fp16
53,96 TF; `split_gemv` 208,6 GB/s = 86,8 %; prefill GPU-only 43,7 TF); `ds41_v41.h`; log de
produção; documentação RDNA (sem FP8/FP4 MFMA até à RDNA 3.5).
