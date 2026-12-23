# Janela Step 65 — dedupe de peritos dentro da passagem (trace de rotas)

**Data**: 2026-12-23 (UTC). **Tipo**: diagnóstico. **Sem build, sem promoção, produção intacta.**

## Pergunta

Dentro de uma passagem de verificação (n posições × 6 peritos = 6n fatias por camada),
quantas fatias são o *mesmo* perito? O kernel agrupado já decodifica o peso uma vez por
grupo (expert_plan), por isso o valor medido diz quanto do MoE é lido de facto por token
— e se o teto de DRAM de 214,3 GB/s está ou não a ser atingido com os bytes certos.

## Montagem

- Binário: produção Step 48 `84a4f4abba9950e0` (cópia em `bench-ds41-step65-20261223/`).
- Env: `BASE_ENV` + `DS41_STEAL_CAP_GIB=3` (como o launcher de produção) +
  `DS41_EXPERT_TRACE=<out>/trace.bin`. `DS41_AUTO_HISTOGRAM=0` → o `.expert-histogram`
  do modelo não é escrito por esta corrida (lido apenas).
- `:8011`, cache 80 GiB, contexto 131072, sessões 3 — igual aos passos anteriores.
- O trace desliga a predição (`predict_next_layer`) e acrescenta trabalho de router;
  não muda a decisão do modelo. Pode aumentar misses — irrelevante para ids/bytes.
- Pedidos: (1) bat thinking 128 (sanidade, como sempre); (2) `code_t0` greedy 200 tok,
  thinking off, T=0; (3) `code_t0` 200 tok, thinking off, **T=1.0**.
- Fase = começa numa passagem com n > 16 (prefill); passagens com n ≤ 16 = decode.

## Critérios de aceitação da medição

- `bat_ok` verdadeiro; 3 fases no trace; ≥ 40 passagens de decode na fase greedy;
  `dropped_pct` < 1% (ids -1 fora da conta); `layers_per_pass` ≈ 40.
- Se falhar um destes, a medição não fecha e repete-se.

## Contas (feitas depois, sobre o trace)

- `unique_per_slot` = ids distintos / fatias com id ≥ 0; `dedupe_pct` = 1 − esse valor.
- `moe_gib_unique` = Σ passagens Σ camadas (distintos × bytes_do_perito_da_camada),
  com `bytes_do_perito = snapshot.expert_bytes[layer] / 384`.
- bytes de peritos por token = `moe_gib_unique` × 1024 / `ctok` do pedido.
- Comparação com a conta sem dedupe (6 × 40 × 11,9 MiB ≈ 2,987 GB/token).

## Limites da medição

- Um pedido de ~200 tokens por regime: mede a estrutura do routing, não um banco de
  qualidade nem um veredicto de velocidade.
- T=0 e T=1.0 diferem na aceitação (a largura n vem do DSpark); a comparação entre
  eles é informativa, não é promessa.
