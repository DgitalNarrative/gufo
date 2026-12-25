# Veredicto — Fase 1: cache de peritos 80 → 82 → 84 GiB (`:8011` isolado)

Janela `20261224T024424Z-cachegrow`: aberta 02:45:05Z, fechada 02:52:36Z
(experiência 417 s; `restore_ok=true` via systemd, 36 s). `:8001` reposto: 200,
binário Step 48 `84a4f4ab…35f5`, `--expert-cache-bytes 85899345920` (80 GiB),
`--sessions 3`, `--context 131072`. Nada compilado; launcher de produção intocado.

## O que correu
Degrau 1A só: `grow-82G` (88046829568). O degrau 1B (84 GiB, 90194313216) **não
correu** — o 1A falhou critérios. Antes dele correu o braço de referência `ref-80G`
na mesma janela, com o mesmo harness.

Ordem real: `ref-80G` (02:45) → `grow-82G` (02:47) → paragem.

## Tabela comparativa

| Métrica | 80 GiB ref (U6, 00:40Z) | 80 GiB ref (esta janela) | 82 GiB (esta janela) |
|---|---|---|---|
| peritos semeados (idle) | 6937 / 6951 | 6939 / 6952 | **7105 / 7125** |
| MemAvailable idle | 10,3 (máx) | 10,37 GiB | **8,67 GiB** |
| GTT idle | — | 97,43 GiB | 99,42 GiB |
| MemAvailable mín 64k | 6,2 GiB | 6,24 GiB | **4,44 GiB** |
| MemAvailable mín 100k | 6,4 GiB | não correu | **4,50 GiB** |
| GTT máximo | — | 100,92 GiB | 102,92 / 102,96 GiB |
| pswpout delta nas fases | — | 2511 (64k) | 0 (64k) / 260 (100k) |
| SwapUsed (idle → máx) | — | 9,720 → 9,753 GiB | 9,883 → 9,965 GiB |
| memory PSI máx (some avg10) | — | 0,33 | 0,18 / 0,54 |
| released_bytes (wide_prefill_acquire) | — | 0 (1 evento) | 0 (2 eventos) |
| code_t0 1ª / 2ª | — | 18,85 / 30,39 tok/s | 21,66 / 28,88 tok/s |
| 64k prefill / decode | 1017 / 18,97 tok/s | 933,8 / 21,54 tok/s | 1042,1 / 18,26 tok/s |
| 100k prefill / decode | 1099 / 18,71 tok/s | não correu | 1140,7 / 20,97 tok/s |
| Mix8K (MaxStall/p99/Dec/Pref) | — | não correu | não correu |

Prompt tokens: 64k = 65573 (ref) e 65548 (82); 100k = 100012. `wide_bytes` =
4 236 378 112 B (3,94 GiB) nos dois eventos do 82 GiB; `available_before` 8,46 GiB
(64k) e 8,40 GiB (100k).

## Critérios — Degrau 1A (82 GiB)
| Critério | Medido | Resultado |
|---|---|---|
| MemAvailable mín nos prefills 64k/100k ≥ 6,5 GiB | 4,44 / 4,50 GiB | **FAIL** |
| Zero swap (pswpout == 0, SwapUsed não sobe) | 0 no 64k, **260** páginas no 100k; swap 9,883 → 9,965 GiB | **FAIL** |
| memory PSI == 0 | 0,18 / 0,54 | **FAIL** |
| released_bytes == 0 em todos os wide_prefill_acquire | 0 em 2 de 2 | PASS |
| Sem regressão de desempenho vs 80 GiB | 64k prefill +11,6 %; decode 18,26 vs 18,97 (U6) e 21,54 (ref desta janela); code_t0 2ª 28,88 vs 30,39 | PASS no que correu; Mix8K e 100k ref não existem |

**Degrau 1A = NO-GO.** **Degrau 1B (84 GiB) não corre** (a regra exige 1A completo).
**Recomendação: manter 80 GiB.**

## Duas coisas que é preciso dizer sem rodeios

1. **Os pisos absolutos são mais exigentes do que a produção actual já cumpre.** Em
   80 GiB, o mesmo protocolo já desce a 6,2 GiB (U6) e 6,24 GiB (esta janela) no
   prefill de 64k, já faz `pswpout` subir (2511 páginas ≈ 10 MB) e já tem PSI 0,33.
   Ou seja: com os pisos escritos (6,5 GiB, swap zero, PSI zero), o próprio 80 GiB
   seria reprovado. O piso de 84 GiB (5,5 GiB) é ainda mais estranho: é **mais baixo**
   que o mínimo medido hoje em 80 GiB.
   O número que decide é o outro: 82 GiB custa **−1,8 GiB** de headroom
   (6,24 → 4,44 GiB) e deixa o mínimo 0,94 GiB acima do kill-switch de 3,5 GiB.
   A 84 GiB, por esta aritmética, o mínimo ficaria em ~2,4 GiB — **abaixo** do
   próprio kill-switch. Não vale a pena correr.

2. **O kill-switch disparou por 10 MB de swap.** No braço `ref-80G`, `pswpout` subiu
   2511 páginas (≈ 10 MB) em duas amostras seguidas e o kill-switch do harness
   abortou o braço. A máquina já trazia 9,72 GiB de swap ocupada antes da janela.
   Isto é o critério «pswpout > 0 sustentado» lido à letra. Não é pressão de memória
   (havia 10 GiB disponíveis); é o kernel a mexer em páginas antigas. Fica registado
   como está, sem o arredondar: o efeito prático foi o `ref-80G` ficar sem 100k e sem
   Mix8K nesta janela.

## Ganho medido a favor do 82 GiB
- Mais peritos semeados: 7105/7125 contra 6939/6952 (+166).
- Prefill mais rápido: 64k 1042 vs 934 tok/s (+11,6 %); 100k 1141 vs 1099 tok/s (U6).
- Decode sem conclusão: 18,26 (82) contra 18,97 (U6 80) e 21,54 (ref 80 desta janela)
  — uma amostra por braço, ruído de 8–10 % conhecido do U7; não se lê sinal.

## Ficheiros
- `cachegrow.json` (tudo, com telemetria por fase), `result_ref-80G.json`,
  `result_grow-82G.json`, `experiment.log`, `window.log`,
  `ref-80G/server.log`, `grow-82G/server.log` (com os 3 eventos
  `wide_prefill_acquire`: 1 em 80 GiB, 2 em 82 GiB).
- Nota prévia com critérios fechados antes de medir:
  `evidence/windows/window-note-cachegrow.md`.
- Harness: `harness/run_cache_grow.py`, `harness/run_cachegrow.sh`.
