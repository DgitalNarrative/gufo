# Nota prévia — Fase 1: cache de peritos 80 → 82 → 84 GiB (`:8011` isolado)

Escrita **antes** de medir. Critérios fechados aqui; o veredicto não se muda depois de
ver o output.

## 0. Limpeza prévia (feita antes da janela)
- `evidence/windows/20261224T002040Z-u6/`: apagados `rocprof-ctx65k/`,
  `rocprof-ctx100k/` e as duas `cache-disk` — 354 MiB (33,6 + 34,5 + 127,5 + 158,4).
  Ficaram `verdict.md`, `u6_reanalysed.json`, `u6_indexer.json`,
  `kernel_names_full.json`, `summary.json`, `experiment.log`, `window.log` e os dois
  `server.log` (13 MiB, evidência da experiência). `harness/analyze_u6_offline.py`
  fica no harness.
- Skill `llamacpp-rocm-bench`: a nota NVMe foi corrigida — ≥ 3250 MB/s é o **piso**
  de saúde do NVMe num braço de cache limpa, não um tecto; picos acima (3686 MB/s do
  B2 no U7) são bons. Só invalida um braço um pico **abaixo** do piso. Corrigida
  também a redacção equivalente em `verdict.md` do U7; o NO-GO do U7 não depende
  disto (sinal troca entre pares; gates 2/3; média de NVMe +6,6 % num par).

## 1. Objectivo
Ver se o sistema aguenta subir `--expert-cache-bytes` de 80 GiB (85899345920) para
82 GiB (88046829568) e, só se 82 GiB passar todos os critérios, para 84 GiB
(90194313216). Nada é promovido para `:8001` nesta janela.

## 2. Protocolo
- Binário: `production/gufo.step48-84a4f4ab`, sha256
  `84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5` (o de produção).
  O script verifica o sha antes de começar e aborta se não bater.
- `:8011` isolado; `:8001` / `production serve` pausados pela the omitted window harness e repostos no fim.
- Env: `BASE_ENV` do `run_step54_common.py` + `DS41_STEAL_CAP_GIB=3`,
  `DS41_WIDE_PREFILL_BATCH=8192`; flags de experimentação OFF.
- Flags: `--sessions 3`, `--context 131072`, `--speculative dspark`,
  `--cache-ram-reserve-bytes 10737418240`, `--cache-disk <arm>/cache-disk`
  (8 GiB, apagada antes de cada braço).
- Três braços, um processo de servidor por braço, nesta ordem:
  `ref-80G` (80 GiB) → `grow-82G` (82 GiB) → `grow-84G` (84 GiB, só se 82 passar).
  A referência de 80 GiB corre na **mesma** janela e com o mesmo harness para a
  comparação de desempenho não depender de dados de outra janela.

## 3. Os 5 passos, por braço
1. **idle**: `MemAvailable`, `GTT`, `SwapUsed`, `pswpout`, PSI e peritos semeados
   (linha `cached N of M experts` do log);
2. **code_t0 quente** ×2 (`CODE_T0`, 256 tokens, sem pensar) → controlo solo;
3. **64k**: prefill frio (`make_unique_prompt(65536, nonce)`) + decode de 160 tokens;
4. **100k**: prefill frio (`make_unique_prompt(100000, nonce)`) + decode de 160 tokens;
5. **Mix8K**: 2 decode em paralelo (`DEC_PEER_A`, `DEC_PEER_B`, 280 tokens) + 1 prefill
   de 8192 tokens → `MaxStall`, `p99`, `Dec` (soma dos dois decode), `Pref`.

## 4. Telemetria a 1 Hz (em todas as fases)
`MemAvailable`, `GTT` usada, `SwapUsed`, `pswpout` (páginas), memory PSI (`some avg10`
de `/proc/pressure/memory`), GPU ocupada, NVMe MB/s (a partir de setores lidos em
`/sys/block/nvme0n1/stat`), temperatura do NVMe. Registados por fase: mínimo de memória,
máximo de GTT, máximo de swap, delta de `pswpout`, máximo de PSI, média e pico de NVMe.

## 5. Kill-switch (1 Hz)
`MemAvailable < 3,5 GiB` em 3 amostras seguidas **ou** `pswpout` a subir em duas
amostras seguidas → aborta imediatamente aquele degrau: mata o servidor, o degrau fica
`aborted=true` e `NO-GO`, e não se corre o degrau seguinte.

## 6. Critérios de aprovação (fechados agora)
**Degrau 1A — 82 GiB** (todos):
- `MemAvailable` mínimo durante os prefills 64k/100k ≥ **6,5 GiB**;
- zero swap: `pswpout` delta = 0 nas fases e `SwapUsed` não sobe acima do idle;
- memory PSI máximo = **0** (`some avg10`);
- `released_bytes` = 0 em **todos** os eventos `wide_prefill_acquire` do braço;
- sem regressão de desempenho: cada número (`code_t0`, prefill e decode de 64k e 100k,
  `Dec` e `Pref` do Mix8K) ≥ **0,97 ×** o de 80 GiB, e `MaxStall` do Mix8K ≤ 1,10 × o
  de 80 GiB.

**Degrau 1B — 84 GiB**: os mesmos critérios com piso de **5,5 GiB**; só corre se 82 GiB
passar tudo. Falha de memória em 84 → para e marca 84 GiB como NO-GO.

## 7. Notas de leitura
- A máquina já tem swap ocupada (~9,7 GiB) e `pswpout` antigo no `vmstat`. Por isso o
  critério é **delta**: swap não sobe durante o braço. O valor absoluto fica na tabela.
- `MemAvailable` mínimo usa a fase inteira (prefill + decode), mais exigente que só o
  prefill; `GTT` máximo idem.
- `released_bytes` lê-se do log do servidor (`event=wide_prefill_acquire …`) e cobre o
  braço inteiro, não só as fases registadas.
- A tolerância de 3 % é a do ruído medido nas janelas anteriores (U7: 8–10 % entre
  braços de código igual). Se um número falhar por pouco, isso fica escrito na
  tabela; não se arredonda para passar.

## 8. Decisão
- 82 GiB passa tudo e 84 GiB passa tudo → recomendação **promover 84 GiB**;
- 82 passa, 84 falha → recomendação **promover 82 GiB**;
- 82 falha → recomendação **manter 80 GiB**.
- Em qualquer dos casos, a promoção de `:8001` exige aprovação.
