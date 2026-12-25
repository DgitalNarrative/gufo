# U7 — ABBA isolado de `DS41_GEMV_WIDE_S4=1` (bw=1/2/3) em `:8011`

Nota escrita **antes** de medir (regra da casa: critérios primeiro, output depois).

## Pergunta

`DS41_GEMV_WIDE_S4=1` (S=8 → 4 em `split_gemv` para n > 8) ganha ≥ 3 % de
rendimento agregado em decode concorrente (bw=2 ou bw=3) sem regredir bw=1, sem
perder aceitação DSpark e sem aumentar leitura no NVMe?

## Porquê este binário

O lever não existe no binário de produção (Step 48, `84a4f4ab`): só está em
`step46_experiments.patch` → `<work-root>/bench-ds41-opt-20261221/gufo.step46-exp`
(sha256 `cdd0af60af49a41b45cb323c54df144ef02a504f5ba07fc342e944b16bd3da9e`),
autorizado como alternativa. Leva o lever U7 e mais nada: todas as
outras flags de experimentação ficam OFF (removidas do ambiente antes de cada
braço: `DS41_PREDICT_ALL_WIDE`, `DS41_PF_SLOTS`, `DS41_PF_ORDER_FREQ`,
`DS41_STEAL_CLASS_MAX_PCT`, `DS41_REPLAY_RECLAIM`, `DS41_EXPERT_TRACE`,
`DS41_YIELD_BOUNDARIES`).

O script verifica o sha256 do binário e aborta se não bater.

## Braços (ABBA espelhado, A1 → B1 → B2 → A2)

- **A** = `DS41_STEAL_CAP_GIB=3` (WIDE_S4 por omissão = 0)
- **B** = `DS41_STEAL_CAP_GIB=3` + `DS41_GEMV_WIDE_S4=1`

Ambiente comum aos dois: `BASE_ENV` do harness Step 47 (prefill largo 8192,
DSpark activo, `DS41_FUSED_MOE=1`, `DS41_IO_URING=1`, etc.). Cache de peritos
em disco **limpa por braço** (`cache-disk` apagada e recriada antes de cada
arranque), `--sessions 3`, `:8011`, `DS41_STEAL_CAP_GIB=3`.

## Carga por braço (prompts byte-idênticos em todos os braços)

1. **bw=1 solo** — `code_t0` (31 ptok): frio, quente 1, quente 2; tok/s e
   SHA-256 do texto greedy (controlo de zero regressão).
2. **bw=2 concorrente** — 2 sessões de decode simultâneas (`DEC_PEER_A/B`,
   200 tokens, temperatura 0, seeds 11/12); tok/s por sessão + agregado.
3. **bw=3 concorrente** — 3 sessões (`DEC_PEER_A/B/C`, seeds 21/22/23);
   tok/s por sessão + agregado.
4. **Gates de qualidade** — CRT (`$23.30 / $0.05 = 466`), CALC (`18*4 = 72`),
   bat/ball (`$0.05`), temperatura 0.

Telemetria contínua em cada fase: GPU ocupada, NVMe MB/s (limiar de braço
limpo ≥ 3250 MB/s), GTT, MemAvailable (aborta se < 3 GiB), temperatura.

Diferenças pequenas na ordem de redução FP32 em n > 8 são esperadas e
aceitáveis, desde que a qualidade e a aceitação DSpark se mantenham.

## Critério GO / NO-GO (fixado antes de medir)

**GO** para candidato de promoção apenas se as três condições se cumprirem:

1. bw=2 ou bw=3 agregado ganha **≥ 3 %** de forma consistente nos dois pares
   ABBA (mesmo sinal em A1→B1 e em B2→A2);
2. zero regressão em bw=1 (≥ −1 %, dentro do ruído), sem queda de aceitação
   DSpark (≥ −2 pp) e sem aumento de NVMe (≤ +5 %);
3. gates de qualidade 100 % PASS.

**NO-GO** e fechar U7 se o ganho for < 3 %, mudar de sinal entre pares, ou
regredir bw=1/DSpark.

## Execução

`harness/run_u7.sh` (wrapper) → `harness/run_u7_wide_s4_abba.py`, dentro de uma
janela the omitted window harness com watchdog, `:8011` isolado, `:8001` reposto no fim pelo
próprio the omitted window harness (Step 48 `84a4f4ab`). Saída em
`evidence/windows/<STAMP>-u7/{u7_abba.json,u7_verdict.json,result_*.json,server.log}`.
