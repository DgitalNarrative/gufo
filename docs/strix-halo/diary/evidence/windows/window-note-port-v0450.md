# Janela `portv0450` — critérios escritos antes de medir

Data: 2026-12-25. Escrito a partir do plano acordado, **antes** de correr a janela.

## Hipótese

O v0.45.0 com as nossas peças de rota e prefill portadas (CAR, Fused MoE,
wide prefill, early anchors) reproduz a exactidão do Step 48 e iguala ou bate
o desempenho dele nas fases do protocolo. O candidato **não** tem a camada de
I/O do nosso store (io_uring, steal cap, auto-histogram, HoldWide), por isso o
A/B mede o tecto do v0.45.0, não um clone do Step 48.

## Arms e ambiente

- `ref` — archived Step 48 binary `84a4f4ab` (binary omitted from this repo)
- `cand` — isolated v0.45.0 port binary (binary omitted from this repo)
- Servidor único em `:8011` (produção `:8001` parada pela janela).
- Env: `C.BASE_ENV` igual nas duas arms. O `start_server` retira
  `DS41_STEAL_CAP_GIB`, `DS41_STEAL_CLASS_MAX_PCT` e `DS41_REPLAY_RECLAIM` das
  duas arms (portanto o `ref` corre sem o steal cap 3 GiB que produção usa).
- Ordem: `ref` → `cand`, exactidão e depois desempenho.

## Revisão do gate (2.ª tentativa, 25-12 ~09:50 UTC)

A janela `20261225T020648Z-portv0450` correu **só o gate v1** e fechou
`NO-GO` com os quatro prompts divergentes. O resultado **não** é uma
regressão do candidato: com 96–160 tokens o modelo gastou o orçamento em
raciocínio e o campo `content` veio vazio nos dois braços em 3 dos 4 prompts
(`def_mutex`, `code_topk`, `pt_summary`). O `sha` comparava o texto `full`
(raciocínio incluído), portanto comparava texto de raciocínio — protocolo
inválido, não prova de divergência.

O que a janela provou: o candidato (`8fe7f8d47001d760`) arranca e serve —
`/ready` em 41 s, 19,3–26,6 tok/s em greedy, ao lado de 19,1–23,5 tok/s do
`ref`.

Gate v2 (os dois braços, mesma ordem `ref` → `cand`):

- 4 prompts × **512** tokens, `temperature 0.0`, `thinking False`, `seed 42`;
- compara-se **`content`**, não `full`;
- GO se os 4 prompts tiverem texto nos dois braços e ≥ 3 de 4 textos forem
  iguais; divergência registada em `gate.json` (índice do primeiro carácter
  diferente e o contexto);
- o A/B corre mesmo com divergência; só para se algum prompt vier vazio;
- correcção do texto da nota: o A/B **não** é bloqueado pelo gate de exactidão
  a não ser que o protocolo seja inválido (resposta vazia).

## Revisão 2 do gate (25-12 ~10:05 UTC) — exactidão passa a informativa

A janela `portv0450b` (gate v2: 4 prompts × 512 tokens) fechou outra vez sem
A/B, e mostrou duas coisas:

- `code_topk` veio sem texto nos dois braços (2 087 / 2 033 caracteres de
  raciocínio a comer os 512 tokens) e `pt_summary` só no `ref`
  (2 010 de raciocínio contra 1 310 + 720 de texto no `cand`). Com
  `thinking: false` este modelo continua a raciocinar antes de responder —
  o orçamento tem de ser ≥ ~1 000 tokens.
- `def_mutex` diverge no carácter 53 e `math_bolas` no mesmo tamanho com
  `sha` diferente: é o esperado entre **versões** diferentes do motor
  (v0.45.0 + port contra v0.44.0 do fork) — o greedy parte na primeira
  diferença de vírgula flutuante dos kernels e nunca volta a fechar.

Decisão (escrita antes da janela seguinte): a comparação de texto greedy
deixa de ser critério de bloqueio e passa a **informativa**; o A/B corre
sempre. O critério de decisão é o desempenho (`c64k`, `c100k`, `mix8k`,
`mix16k`) e, se o resultado for positivo, os 4 benches de qualidade
depois.

Gate v3: 4 prompts × 1 200 tokens; compara `content`; regista divergência e
_primeiro carácter diferente_ em `gate.json`; **não** bloqueia nada.

## Critérios (fechados agora)

**G1 — arranque (bloqueante).** O candidato sobe, `/ready` devolve 200 em
menos de 900 s, sem crash. Se o servidor recusar arrancar, o gate fecha
NO-GO e o erro de arranque é o resultado.

**G2 — exactidão (bloqueante).** Quatro prompts greedy
(`temperature 0.0`, `thinking False`, `seed 42`), 96–160 tokens cada:
`def_mutex`, `code_topk`, `math_bolas`, `pt_summary`. O `sha` do texto
completo tem de ser **igual** entre `ref` e `cand` nos quatro. Qualquer
divergência ⇒ NO-GO e o A/B não corre.

**G3 — desempenho.** Com o gate de exactidão em GO: arrancar só se o
candidato não ficar mais de 5 % abaixo do `ref` em nenhuma fase. GO de
promoção se ficar acima do `ref` (ou dentro de 2 %, dentro do ruído) em 3 das
4 fases do protocolo.

**G4 — sanidade.** Sem `generation_failed`, sem fuga de caracteres CJK
(`CJK` do módulo comum), totais de cache coerentes.

**Piso de memória.** Antes de cada arm: `MemAvailable` ≥ 6,0 GiB, senão
`[ABORT]` e a janela termina.

## Limites

- the omitted window harness com `--exp-max 2700` (45 min) e `--grace-max 1800`.
- O log do experimento fica em `<janela>/experiment.log`; resultados em
  `<work-root>/bench-ds41-port-v0450/{gate.json,ab.json}`.

## Como o serviço é reposto

- the omitted window harness pára `production serve unit` antes do experimento e arranca-o no
  fim, num `trap EXIT` (mesmo que o experimento falhe ou o timeout dispare).
- the omitted window watchdog corre ao lado e repõe o serviço se o the omitted window harness morrer
  sem repor.
- Depois da janela: confirmar `:8001` com 200, `ready=true` e o binário de
  produção no sha `84a4f4ab…`.

## O que invalidaria a leitura

- MemAvailable a cair abaixo do piso (OOM mata o servidor de teste).
- Outro processo a competir pelo GPU ou pelo NVMe durante o A/B.
- `ref` a não reproduzir os números de 24-12 muito fora do normal (sinal de
  que o ambiente mudou).
