# Prompt para outra máquina — Gufo DS41 / NAPKIN-Crucible (2026-12-20)

Copia o bloco abaixo na íntegra. Não assumes que podes contactar o servidor desta máquina.

---

Trabalhas noutra máquina. Não tens acesso a este host, ao código, nem ao servidor de inferência. Não tentes ligar a `port 8001`, a `:8001`, nem a qualquer endpoint Gufo. Não peças logs em tempo real. Trabalha só com o que está neste prompt. Se um facto não estiver aqui, marca-o como desconhecido. Não inventes medições.

## 1. Host e stack

- Máquina: Ryzen AI Strix Halo
- GPU: AMD Strix Halo, `gfx1151`
- Memória: 121 GiB unified LPDDR5X, 256 GB/s
- Disco: NVMe `Samsung NVMe`
- ROCm: 10.2 (`/opt/rocm-10.2`; o binário também resolve libs em `/opt/rocm/lib`)
- Motor: fork local `<engine-tree>`
- Serviço: `production serve unit` → `<scripts>/run-gufo-ds41-1214.sh`
- Endpoint existe em `port 8001`. Tu NÃO podes assumir que consegues chamar este servidor. Não envies HTTP, não faças bench, não peças restart.

## 2. Modelo e configuração live

Fonte: `<scripts>/run-gufo-ds41-1214.sh` e `docs/strix-halo/diary/README.md`.

- Modelo: `DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL` (7 shards GGUF)
- Quant: `UD-Q2_K_XL`. Expertos routed: `IQ3_XXS` / `IQ2_XXS` / `IQ2_S` / `IQ3_S` / `MXFP4` / `IQ2_XS`. 0 tensores `Q2_K` no checkpoint live (diário Step 10).
- Draft: `DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf`, `--speculative dspark`
- Visão: `mmproj-BF16.gguf`
- `--context 131072`
- `--sessions 3` (o 4.º pedido espera)
- `--max-tokens 32768`
- `--expert-cache-bytes 85899345920` (80 GiB)
- `--cache-ram-reserve-bytes 10737418240`
- `--cache-disk <cache-dir> --cache-disk-bytes 8589934592`
- Wide prefill: `GUFO_WIDE_PREFILL_WHEN_OPEN=1`, `DS41_WIDE_PREFILL_BATCH=8192`, `DS41_WIDE_PREFILL_MIN_MIB=4`, `DS41_WIDE_PREFILL_MIN_ROWS=0`
- Decode/IO: `DS41_IO_URING=1`, `DS41_FUSED_MOE=1`, `DS41_AUTO_HISTOGRAM=1`
- CAR (só decode/verify; prefill exacto): `DS41_CAR_EXACT_K=0`, `DS41_CAR_TAU_0=0.08`, `DS41_CAR_TAU=0.42`, `DS41_CAR_MAX_TOKENS=16`
- DSpark: `DS41_STOCH_POLICY=4`, `DS41_STOCH_DRAFT_MS_EMA=1`, `DS41_VERIFY_STEP_FLOOR_MS=5.0`
- Prefix cache: `GUFO_EARLY_CACHE_ANCHORS=1`
- Sampling do launcher: `--temperature 1.0 --top-p 1.0 --top-k 0`
- Binário live: `<engine-tree>/build/release/gufo`, mtime `2026-12-19 03:07:05` (auditoria 2026-12-20, live PID nessa altura; não reconfirmado neste handoff)

Números já medidos (não os trates como um bench novo):

- Step 15, 552 completions: bw1 26.6 tok/s/req e 26.6 agregado; bw2 16.6 / 33.2; bw3 12.4 / 37.2; bw4 8.4 / 33.8. Por isso `--sessions 3`.
- Step 24, cache 80 GiB, 1 stream: SPSC 768 thinking mediana 27.8 (n=8, max 33.9); warm `code_t0` 40.2–42.7; prefill 8k 584, 32k 1118, 120k 1301 tok/s.
- Qualidade de referência do quant: Unsloth 6-benchmark average `UD-Q2_K_XL` = **87.49%**, KLD **0.0369** (diário, secção Reference Comparison).

## 3. Resposta directa: código-fonte dos kernels MoE e prefill

Pergunta original: tens acesso ao código-fonte dos kernels MoE e prefill que estão efectivamente a ser executados, ou algumas dessas partes vêm de bibliotecas compiladas separadamente?

Resposta: **sim, o código-fonte HIP dos kernels DS41 de MoE decode e de prefill está in-tree e é compilado para o binário `gufo`.** Não são carregados em runtime a partir de `.hsaco` separados. Não há `hipModuleLoad` / `hiprtc` / `.hsaco` em `src/models/deepseek41flash`. Os objectos HIP entram em bibliotecas estáticas e o linker mete-os no executável.

Não é verdade que o caminho MoE/prefill seja “só rocBLAS / hipBLASLt / CK”. CK (Composable Kernel) não aparece como dependência CMake do Gufo (`find_package` só pede `hipblas`, `hipblaslt`, `rocblas`). O binário live **liga** `libhipblas.so.3`, `librocblas.so.5` e `libhipblaslt.so.1` (`ldd` / `readelf -d` de `build/release/gufo`). Isso não significa que o GEMV MoE ou o WMMA de prefill sejam kernels rocBLAS.

### 3.1 Ficheiros exactos

Árvore: `<engine-tree>/src/models/deepseek41flash/kernels/rocm/`

| Papel | Ficheiro | Símbolos |
|---|---|---|
| Decode MoE GEMV | `ds41_expert_gemv.hip.cpp` | `expert_gemv_kernel` ~1180; `kWave=32`, `kWaves=8` em `:35-36` |
| Expert plan / grouped GEMV | mesmo ficheiro | `expert_plan_kernel` `:1341-1390`; `ds41_v41_expert_plan`; `ds41_v41_gemv_experts_grouped` |
| Fused MoE | mesmo ficheiro | `expert_group_fused_gu_down_kernel` `:2150-2161`; `ds41_v41_gemv_experts_fused_n1`; `ds41_v41_gemv_experts_grouped_fused` |
| Prefill routed WMMA | `ds41_routed_f16.hip.cpp` | `routed_f16_kernel` `:668`; WMMA `v_wmma_f32_16x16x16_f16` `:67`; LDS swizzle `:42-56` |
| Prefill dense WMMA | `ds41_dense_f16.hip.cpp` | `dense_f16_kernel` `:427`; `__builtin_amdgcn_wmma_f32_16x16x16_f16_w32` `:575` |
| ABI / tile rule | `ds41_v41.h` | `DS41_V41_EXPERT_PLAN_SLOTS 128`; `ds41_v41_routed_tile_slots`: 128 se `slots >= 64 * n_experts`, senão 64 (`:196-204`) |
| Outros kernels DS41 | `ds41_gemv.hip.cpp`, `ds41_v41.hip.cpp`, `backend.hip.cpp` | GEMV denso decode, atenção/ops, init |
| Fallback mmvq vendored | `kernels/rocm/mmq/` (`ds41_mmq.hip.cpp`, `mmvq.hip.cpp`, `quantize.hip.cpp`, `ds41_ggml_stubs.hip.cpp`) | llama.cpp `5c0e946` HIP; `VENDOR.md` diz que os kernels batched `mmq` **não** foram importados |

Dispatch live em `src/models/deepseek41flash/runtime/v41_decode.cpp`:

- `kDecodeRows = 8` (`:63`). `small = (n == 1 || grouped)`; `grouped` quando `n > 1 && n <= decode_rows` (`:2274-2277`). Joint decode sobe `decode_rows` até `DS41_DECODER_MAX_JOINT 16` (`model.h:424`, `v41_decode.cpp:4351`).
- Prefill routed (`n` grande): `ds41_v41_routed_f16` (`:2437-2451`, `:2717-2721`, `:2858`).
- Decode streamed com `DS41_FUSED_MOE=1`: fused n1 / grouped fused (`:2453-2496`, `:2642-2661`).
- Fallback mmvq `ds41_mmq_moe_vec_typed` só se o GEMV nativo falhar **e** o caminho **não** for streamed (`:2694-2709`). No live o expert store está ligado, portanto o MoE streamed usa os kernels in-tree, não rocBLAS.
- Prefill/decode denso: `n <= decode_rows` → `ds41_v41_gemv`; senão `ds41_v41_dense_f16`; mmvq denso só como último fallback (`:1094-1107`).

Símbolos confirmados no binário live com `nm -C`: `ds41_v41_gemv_experts`, `ds41_v41_expert_plan`, `ds41_v41_gemv_experts_grouped_fused`, `ds41_v41_gemv_experts_fused_n1`, `ds41_v41_routed_f16`, `ds41_v41_dense_f16`, `expert_plan_kernel`, `expert_group_fused_gu_down_kernel`, `expert_gemv_kernel`, `dense_f16_kernel`.

### 3.2 Alvos CMake / ninja

Ficheiro: `<engine-tree>/src/models/deepseek41flash/extension.cmake`

- `gufo_deepseek41flash` — host
- `gufo_deepseek41flash_mmq` — STATIC, fontes `mmq/*.hip.cpp`, `LANGUAGE HIP`, liga `hip::host roc::hipblas`
- `gufo_deepseek41flash_hip` — STATIC; `gufo_extension_hip_sources` compila:
  - `kernels/rocm/backend.hip.cpp`
  - `kernels/rocm/ds41_expert_gemv.hip.cpp`
  - `kernels/rocm/ds41_gemv.hip.cpp`
  - `kernels/rocm/ds41_v41.hip.cpp`
  - `vision/encoder.hip`
  - `vision/lt_gemm.hip`
  - `kernels/rocm/ds41_dense_f16.hip.cpp`
  - `kernels/rocm/ds41_routed_f16.hip.cpp`
  - liga `gufo_deepseek41flash_mmq`, `roc::hipblas`, `roc::hipblaslt`
- `gufo_deepseek41flash_text` — runner/serving
- ninja: `HIP_COMPILER__gufo_deepseek41flash_hip_*` com `--offload-arch=gfx1151`; objectos em `build/release/extensions/build/deepseek41flash/build/CMakeFiles/gufo_deepseek41flash_hip.dir/.../*.hip.cpp.o`; arquivo `libgufo_deepseek41flash_hip.a`; o target `gufo` liga esse `.a`
- `CMakeCache.txt`: `CMAKE_HIP_ARCHITECTURES=gfx1151`, `ENGINE_ENABLE_HIP=ON`

Objectos do build live (mtimes 2026-12-19 03:04–03:07, alinhados com o binário 03:07): `ds41_expert_gemv.hip.cpp.o`, `ds41_routed_f16.hip.cpp.o`, `ds41_dense_f16.hip.cpp.o`, `ds41_gemv.hip.cpp.o`, `ds41_v41.hip.cpp.o`.

### 3.3 Bibliotecas compiladas à parte que o processo DS41 realmente liga

O executável é um único `gufo`. Liga shared libs ROCm:

- `libamdhip64.so.7`, `libhsa-runtime64.so.1`
- `libhipblas.so.3`, `librocblas.so.5`, `libhipblaslt.so.1` (e deps rocBLAS/Tensile: `librocsolver`, `libtensilelite-host`, `liborigami`, `librocroller`)

Uso conhecido no código DS41:

- MoE decode GEMV e prefill WMMA: kernels HIP in-tree, **não** rocBLAS/hipBLASLt.
- Visão: `vision/encoder.hip:674` chama `hipblasGemmEx`; `vision/lt_gemm.hip` chama `hipblasLtMatmul`. Isto é o encoder de imagem, não o MoE de texto.
- mmq: inclui `<hipblas/hipblas.h>` e tem `hipblas_handle()` nos stubs ggml; **não** há `hipblasGemm` / `rocblas_*` nos fontes `mmq/` nem em `v41_decode.cpp`. Se o handle chega a ser criado no live: desconhecido sem traçar o processo.
- rocBLAS no caminho texto DS41: nenhuma chamada `rocblas_*` encontrada em `v41_decode.cpp` nem nos `.hip.cpp` DS41. Continua ligado ao binário porque o CMake global e outros alvos o pedem.
- Há `build/release/src/platform/npu/libgufo_npu_xrt.so` (NPU/XRT). A auditoria **não** abriu o NPU. Não há evidência de que o MoE/prefill DS41 live corra nesse `.so`.
- Nenhum `.hsaco` DS41 na árvore de kernels.

### 3.4 Git (só leitura, 2026-12-20)

- Branch: `strix-halo/ds41-q2`
- HEAD: `13b94ae20929e1a38641233a0b209b7f5803cf48` (`Merge origin/main: #2126 ...`)
- Tracking: `strix-halo/ds41-q2...origin/main [ahead 5, behind 77]`
- `origin/main` actual: `c36468e50bd4d6a394d759b1330a6efe743b2318`
- Merge **não commitado**: `.git/MERGE_HEAD` = `8cfa8604d756e9534deb9d75520ab0e606d0fd34` (`feat(bench): ... #2175`). `MERGE_MSG`: `Merge remote-tracking branch 'origin/main' into strix-halo/ds41-q2`
- Working tree: merge staged; `git diff` unstaged vazio. Relativamente a HEAD, o merge altera entre outros `ds41_dense_f16.hip.cpp`, `ds41_gemv.hip.cpp`, `ds41_routed_f16.hip.cpp`, `ds41_v41.h`, `v41_decode.cpp`. `ds41_expert_gemv.hip.cpp` **não** aparece nesse diff vs HEAD.
- Commits locais à frente do merge-base `3803461`: `58e2db1`, `f8ce34d`, `b1a9d56`, `31100b8`, `13b94ae` (CAR/wide prefill, io_uring + fused MoE, fused v2, cold-start wide, merge #2126).
- O binário 03:07 foi construído **depois** deste merge `--no-commit` (diário Step 23). O código em disco dos kernels prefill já inclui o merge; HEAD git continua `13b94ae` porque o merge não foi commitado.

## 4. O que a auditoria NAPKIN/Crucible realmente concluiu

Relatório: `docs/strix-halo/diary/napkin-crucible-audit-2026-12-20.md`

A shortlist de 3 itens **não** é o inventário completo. É só o que restou como gap depois de classificar o resto. NAPKIN SHA `530364976ec6175e92da2de12d69dfeeeecd5ef1`. Crucible SHA `c95d0e1c90fbdbc206c0bcbcc6b33dfd3cdf8150`. Os kernels deles **não se copiam**: Crucible DeepSeek é EXL3 `mul1`; NAPKIN é Qwen MXFP4/INT8 Windows; Gufo decode é GGUF IQ2/IQ3/MXFP4.

### 4.1 Já presente no Gufo

- Wave32 (`ds41_expert_gemv.hip.cpp:35-36`)
- `fused_gu_down` / `DS41_FUSED_MOE=1`
- `expert_dedup` / `expert_plan` 128 slots, resultado grouped igual ao ungrouped bit a bit (`ds41_v41.h:145-146`)
- `weight_reuse` (GEMV grouped + WMMA reusa fragmento descodificado)
- `joint_batch_grouping` / continuous batching de decode: scheduler junta decode compatível; joint até 16 rows; um `expert_plan` sobre as rows juntas
- WMMA prefill routed + dense; decode fica em GEMV
- `tile_height` 64/128 (crossover diferente do Crucible 32/128; não é gap provado)
- `weight_decode_reuse`
- Adaptive 8192→2048 quando há decoder ao lado (a constante 2048 existe; o passe 2048 é que não parte)
- Engram overlap (`EngramPool` até 32 workers) + cache 4 ways / 256 MiB
- Scratch reuse (activações à capacidade; wide scratch por prompt)
- Equivalente aos 8 `pread` Engram do Crucible (pool Gufo maior)
- Decode GEMV: 273 kernels, 0 spill VGPR/SGPR (lido dos `.o` já compilados, sem recompilar)

### 4.2 Fechado / incompatível / quality-risk / sem candidato

- `channel_stagger`: **quality-risk**, não gap. Crucible `channel_stagger.h` diz que mudar o chunk inicial muda a ordem FP32. Gufo IQ GEMV começa em `blk = 0`.
- `slc|dlc`: **closed**. Dead end 8: `DLC=4` custou −5% a −10% em IQ2/IQ3; `SLC=2` flat.
- Decode/verify next-layer expert prefetch: **closed**. Dead end 17; Crucible também não emite hints em decode/verify.
- `approximate_prefill` além do replay de 140: **closed**. Já existe `DS41_DECODER_REPLAY_ROWS 140`; alargar muda logits.
- `delta_e8m0`: **incompatible**. NAPKIN comprime escalas MXFP4 E8M0; o live é GGUF IQ/MXFP4.
- `hip_graphs`: **closed**. Dead end 4. Cada prepare faz D2H dos route IDs e spin-wait (`store.cpp:3132-3163`). Sem `hipGraph` no DS41.
- HIP graphs / DFlash2 / `think_moe_top_k`: incompatível ou fechado (mudam contrato de decode/routing).
- `npu_linux`: nó `/dev/accel/accel0` e pacotes XRT existem; **não aberto**; present-unproven.
- `npu_deepseek_op`: **no-candidate**. NPU NAPKIN é Qwen GDN Layer-0; V4.1 não tem GDN.
- `engram_hints`: **não é gap medido**. Logs não mostram Engram no caminho crítico.
- `staging_bound` Crucible safetensors: loader diferente; Gufo faz stream GGUF + io_uring.
- Spill decode: presente (0 spill). Não é gap.

### 4.3 Os 3 gaps que restaram

1. **Prefill streamed DS41 corre unsplit ao lado de decode.** Largura já cai 8192→2048, mas `runner.cpp:656-661` põe `max_layer_groups = 1` (“Passes run unsplit”). O scheduler só instala `PrefillYield` se `layer_groups > 1`. Qwen/inkling2 fazem yield; DS41 live não. Isto baixa a espera do decoder, não sobe tok/s quando todas as sessões já estão a descodificar. Split ingénuo relê expertos. Não mexer em `DS41_WIDE_PREFILL_BATCH`.
2. **Spill WMMA MXFP4 tile 128:** 5 kernels `routed_f16_kernel<39, 128, ...>`, `vgpr_spill_count=3`, private 16 B. Só prefill, só MXFP4 no tile 128. Occupancy não medida com o servidor up.
3. **Tile IQ routed 32 vs 64/128 live.** Hipótese importada do timing EXL3 do Crucible. Não medida neste IQ. Header Gufo diz que a largura do tile não muda a ordem da soma.

Não sobreviveu 4.º nem 5.º gap.

### 4.4 Limite de concorrência

Não dá para subir o agregado e manter o tok/s por sessão. Joint grouping e reuse do mesmo experto entre sessões **já existem**. Step 15: bw1 26.6 → bw3 12.4 por pedido. Dead end 12: `verify_ms(n)` cresce ~+14 ms/slot por ~5–6 expertos distintos extra × 60 camadas MoE. Um iGPU + um NVMe. NAPKIN/Crucible não trazem um scheduler que preserve 26.6 tok/s em cada sessão.

## 5. Dead ends do diário (não reabrir sem mecanismo novo)

Resumo de `docs/strix-halo/diary/README.md` “Dead Ends”:

1. Cortar contexto 131k→64k
2. `CAR_TAU >= 0.45` ou `CAR_TAU_0 >= 0.12`
3. Expert cache `>= 88 GiB`
4. HIP Graphs no decode
5. Magnitude / Vulkan
6. MFlashKV-PLE-RDNA
7. Compilar com Gufo a correr
8. DLC/SLC em IQ2/IQ3
9. Padding +256 B
10. DSpark agressivo (`CONF_POWER=0.75` ou `w=5` fixo)
11. Block-Union CAR
12. Árvore 2-branch
13. DFly2 / CECAR / prefetch-steered routing
14. Rebuild só para A/B `#2126`
15. `cp && mv` defrag dos shards
16. `e4defrag` dos shards
17. CoPrune / LuckySpec / draft prefetch / SpecFit / BigRabbit
18. Cache ~91 GiB
19. Wide prefill 12288 depois do corte de cache
20. Rebuild `#2137` para perseguir o 21 tok/s do sweep (esse 21 é bench frio curto; `#2137` já entrou no rebuild do Step 23)

Também rejeitado na auditoria DoNotCopy: copiar GEMV/WMMA EXL3, kernels Quark NAPKIN, Delta-E8M0, requant INT8/MXFP4 dos densos, approximate prefill extra, DFlash2, MTP k=3, NPU GDN, stream_loader Crucible, regra de tile 32 sem medição IQ, subir cache ou wide prefill.

## 6. Regra de qualidade

O Gufo actual é a referência. Prefere ideias bit-identical. Qualquer mudança que possa alterar logits precisa da média dos 6 benchmarks **`>= 87.49%`** (KLD de referência `0.0369`). Não baixes o quant. Não mudes o formato KV. Não mudes o routing (CAR live incluso: prefill exacto, decode/verify com os taus acima).

## 7. O que te peço

Propõe **apenas** alterações que mantenham:

- quant `UD-Q2_K_XL`
- formato KV actual
- routing actual (incluindo CAR nos valores live)

Para **cada** proposta diz explicitamente:

1. se é bit-identical em relação ao Gufo actual, ou se precisa do gate 87.49%
2. que ficheiros/kernels tocaria (usa os paths da secção 3)
3. se o ganho esperado é decode, prefill, ou só latência de decode enquanto outra sessão faz prefill
4. porque não cai num dead end da secção 5
5. o que ficaria desconhecido sem medir nesta máquina

Não proponhas copiar kernels EXL3/NAPKIN. Não proponhas subir cache acima de 80 GiB nem wide prefill acima de 8192. Não assumes que podes validar no `:8001`. Os 3 gaps da auditoria são candidatos, não um plano fechado: podes rejeitá-los se tiveres um argumento de código/qualidade melhor, e podes acrescentar ideias novas só se respeitarem as restrições acima.

Responde em português, concreto, com paths e com o veredicto bit-identical por proposta.
