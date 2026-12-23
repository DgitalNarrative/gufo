# Revisão de qualidade do diary — Steps 0–65 (2026-12-23)

Pergunta do user: «revê todos os pontos do nosso diary até agora e confirma-me que nenhum
tocou em qualidade». Resposta curta: **nenhum passo promovido alterou pesos**; o único que
muda a matemática de propósito é o CAR, e só nos quase-empates do routing em decode/verify.
Fica abaixo o que sustenta isto, e o que não foi medido.

## Instrumentos de qualidade que o diary usa

| Sigla | Instrumento |
|---|---|
| E1 | sha256 bit-exact sob routing exacto (`DS41_CAR_TAU=0`, `DS41_CAR_EXACT_K=6`, `DS41_STOCH_POLICY=0`, `AUTO_HISTOGRAM=0`) em `bat`, `code`, `2k`, `mix_p4k` |
| E2 | gates fixos: `bat/ball` `$0.05`, `((347*29)-1843) mod 97` = 72, `notebooks` = 466, `18*4` = 72, CRT `$23.30 / $0.05` = 466 |
| E3 | `needle` `KX-44821` 5/5 a 8k/32k/64k/100k |
| E4 | `first_diff` e `lp_mae` contra o upstream (`CAR tau=0`: `first_diff=-1`, `lp_mae=0`) |

## Classes de passo e o que cada uma mexe

| Classe | Exemplos | Muda a conta? | Prova |
|---|---|---|---|
| Cache e agendamento | histograma v1/v2, `AUTO_HISTOGRAM`, âncoras de RAM, `--cache-disk` | Não — só decide qual perito está em cache | E1 |
| Ordem e fusão | `DS41_FUSED_MOE`, `io_uring`, split GEMV, yield do prefill, steal/reclaim | Não — mesma conta, ordem diferente | E1 (+ Step 47 ABBA: 4/4 arms sha `86670f4ac1755539`) |
| Porta wide do prefill | `GUFO_WIDE_PREFILL_*` | Não — muda o chunking do prefill | E2, E3 |
| Routing cache-aware (CAR) | `TAU_0=0.08`, `TAU=0.42`, `MAX_TOKENS=16` | **Sim, de propósito** — só em decode/verify; prefill fica exacto | `tau=0` é E4 bit-exact; com `tau>0`, E2 + E3 passam |
| Decisão de draft (DSpark) | `STOCH_POLICY=4`, EMA do `draft_ms` | Não — o token só é aceite quando bate com a predição do próprio modelo | Step 47 ABBA bit-exact |
| Bits e formato | quant UD-Q2_K_XL do fabricante, fix CJK no `output.weight` | O fix CJK muda o peso | Fica fora desta diary (é do quant, não do motor) |

## O que muda a matemática: CAR, e só ele

O CAR escolhe, entre peritos com pontuação quase igual (dentro de `tau`), um que já esteja
em cache. No topo o `tau` é 0,08; nos lugares 1–5 é 0,42. Não corre no prefill. Com `tau=0`
é bit-exact contra o upstream (`first_diff=-1`, `lp_mae=0`). Com `tau>0` a prova é indirecta:
os gates e as needles passam, e a aceitação do DSpark serve de sentinela (subir o `tau` para
0,12 ou 0,45 piora a aceitação).

## Sustos, e o que se passou

- **Step 39**: o `mod97` devolveu 58. Era artefacto do harness com o thinking desligado — o
  valor certo é 72. Não houve regressão de qualidade.
- **Step 42**: faltava fazer spill de `topk`/`candidates` no yield do prefill (buffers
  partilhados entre sessões). A falha que se viu foi um `HSA_STATUS_ERROR_MEMORY_FAULT` com
  reload do serviço; a correção fechou também o risco de corrupção em pedidos mistos.
- **Step 26**: nota de identidade — código longo em T=0 **não** é bit-estável mesmo no
  binário antigo (dois arranques frios divergiram). Logo, E1 vale para os prompts de gate,
  não é garantia universal.

## O que NÃO foi medido (lacunas)

1. Nenhum benchmark público (AIME/GPQA/MMLU) correu esta linha. Os gates são curtos e as
   needles medem recuperação de contexto, não raciocínio.
2. CAR com `tau>0` nunca foi comparado em logits com a rota exacta (o `compare_logits.py`
   não foi usado para isso).
3. A qualidade absoluta de referência é a do quant do fabricante, não medida aqui: KLD
   0,0369, Top-1 94,52 %, Avg 6 benchmarks 87,49 % contra 87,68 % do base (−0,19 pp).

## Veredicto

- Nenhum passo promovido tocou nos pesos. O quant é o UD-Q2_K_XL do fabricante, com o fix
  CJK feito fora desta diary.
- O CAR é o único ponto que troca exactidão por velocidade. Está limitado aos quase-empates
  e fora do prefill, com gates a passar; nunca foi medido por logits.
- Para a linha nova dos densos, esta revisão mostra qual é o gate que falta: o
  `compare_logits.py` contra a produção actual. É o gate fixado em
  `evidence/investigation-dense-bits-20261223.md`.
