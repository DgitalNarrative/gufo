# #2297 — verificação na produção (leitura do log, sem janela)

Pergunta: a porta wide já abre num primeiro prompt frio? **Sim, já abre** — e sem
precisar de cherry-pick. Prova no log de produção `<work-root>/logs/gufo-ds41-1214.log`:

- `DS41_WIDE_PREFILL_MIN_ROWS` tem por defeito **0** no launcher (`run-gufo-ds41-1214.sh:52`),
  e o nosso ramo tem `cold_opt_in = (stats.narrow_tokens == 0 && min_measured_rows == 0)`
  (`runner.cpp:327`), introduzido pelo commit local `31100b8` (17-12, ancestral do HEAD).
  Isso é o mesmo comportamento que o #2297 traz: com 0 rows medidas, aceita o caminho wide.
- Arranque mais recente da produção: 23-12 02:56:23 (`event=listening`). Entre esse arranque e
  as 08:40 não houve atividade de `[prefill]` (só `[http]` e 3 linhas `[cache]`) → o pedido das
  08:40:11 foi o primeiro depois do arranque, com `measured_rows = 0`.
- 08:40:11: `event=wide_prefill_acquire mapped=1 remaining_tokens=17034 wide_bytes=4236378112
  map_ms=670.2 available_before_bytes=1022…` → a porta abriu a frio.
- Total no log: 858 `wide_prefill_acquire` (todos `mapped=1` na amostragem) e **6**
  `wide_prefill_skip`, todos de 17-12 (00:24–02:37, `measured_rows=0`,
  `read_mib_per_row=0.000000`), isto é, do código anterior ao `31100b8`. Depois disso, zero.
- Janela das 08:40: cache de peritos com 73,3 % de acertos, 6,54 MiB/token, 17 031 tokens.

Conclusão: o ganho de −15 a −25 % no TTFT do primeiro prompt frio que o cron atribui ao
#2297 já está em produção pela via do `DS41_WIDE_PREFILL_MIN_ROWS=0`. O cherry-pick do
`cfd131e` não acrescenta nada nesse caso (e traz o risco medido de −12 % no decode Q4).

Nota: a medição foi feita por inspeção do log de produção; não foi corrida janela.
