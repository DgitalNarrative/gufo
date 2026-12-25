# Inspecção upstream — base v0.44.0 → origin/main (25-12-2026)

Leitura rápida do remoto `gufo-org/gufo` depois do `git fetch --all --tags`.
Sem alterar ramos, sem recompilar, sem tocar em `:8001`.

## Estado das pontas

| ponta | commit | nota |
|---|---|---|
| base nossa (cursor/q2-opt) | `5aedcaa1` = `v0.44.0-8-g` | v0.44.0 é ancestral |
| v0.45.0 | `3b440f24` | já portada em `beb3c061` |
| origin/main | `c8fe0858` | 17 commits depois da v0.45.0 |
| pós-v0.45.0 que tocam DS41/expert_stream/serving text | `c8fe0858`, `02a649aa` | nenhum é melhoria de decode |

## Melhorias de decode/prefill desde a base (todas já dentro da v0.45.0)

Todas vêm no mesmo commit grande, `c8e9575c` (#2162) — «speed up prefill and
decode, read streamed experts once per prompt» — mais três commits de cache e
um de prefill a frio:

| commit | assunto | aplica-se a 1× Strix Halo gfx1151, UD-Q2_K_XL + DSpark? |
|---|---|---|
| `c8e9575c` #2162 | kernels de decode (atenção fundida, argmax no device, head screen 2-bit, contadores entre kernels, HC expand/collapse), prefill (passes 4096/8192, checkpoints em passe residente), `drive_keeper` | **sim** — é HIP/gfx1151; os números do upstream incluem UD-Q2_K_XL e DSpark |
| `cfd131e6` #2297 | passe largo no primeiro prompt frio | sim |
| `3855184c` #2479 | guardar o checkpoint mais fundo com orçamento de RAM pequeno | sim |
| `0d51e972` #2432 | manter o checkpoint do prompt quando um passe de decode é cancelado | sim |
| `6874701b` #2353 | só evictar checkpoints que devolvem memória | sim |
| `3931b2c7` #2296 | revarrer a lista de vítimas sem os hits do lote | sim |

Números do upstream (commit #2162):
- `UD-Q2_K_XL`, 160 GB de cache, **DSpark**: 23,77/23,78 → **24,12/24,65** tok/s;
  AR 16,73 → 17,23. Medidos num host de 192 GiB — **outra máquina, não a nossa**.
- No Strix Halo de 128 GiB do CI, com GTT a mapear a 0,6-0,8 GB/s, o passe
  largo tornou lento um prompt frio de 12K — mesma classe da nossa máquina.
- `UD-Q2_K_XL`, 95 % em cache, prompt de 58 110 tokens **sem a regra dos 90 %**:
  123,3 → 124,0 s e as respostas seguintes 16,4 → 14,9 e 17,1 → 16,3 tok/s.

Não aplicável directamente: `0a0b3ced` (#2366, qwen4exp), `87d79697`
(minimax-h3), `1a8fdb17` (#2428, `--reasoning-budget` — *breaking*, é o que o
port já aceita), refactors de Rust/HTTP/serve (#2409, #2460, #2470, #2504,
#2506).

## Depois da v0.45.0 (17 commits, `3b440f24..c8fe0858`)

- nada toca `deepseek41flash`, `expert_stream` nem o texto do servidor;
- `31052b4a` (#2508) `perf(cache)` — ordena e fixa checkpoints de disco em vez
  de comparar todos (catálogo de disco, não a retenção em RAM que usamos);
- `c8fe0858` (#2523) replay alinhado dentro do orçamento de estado partilhado;
- `02a649aa` (#2522) limite de compilação de JSON schemas;
- o resto é CI, testes, fuzz e refactors de Rust.

**Conclusão da inspecção: não há melhoria de decode nova para trazer.**

## Conflitos previstos

`git merge-tree 5aedcaa1 origin/main` → **9 ficheiros** em conflito:

1. `src/models/deepseek41flash/kernels/rocm/ds41_v41.h`
2. `src/models/deepseek41flash/kernels/rocm/ds41_v41.hip.cpp`
3. `src/models/deepseek41flash/runner.cpp`
4. `src/models/deepseek41flash/runtime/v41_decode.cpp`
5. `src/models/deepseek41flash/runtime/v41_session.cpp`
6. `src/models/deepseek41flash/tests/attention_test.cpp`
7. `src/runtime/cache/retention.cpp`
8. `src/runtime/hip/expert_stream/store.cpp`
9. `src/runtime/sched/profile.hpp`

Mais 16 ficheiros entram sem conflito (entre eles `engine.cpp/h`,
`expert_store.cpp/h`, `store.hpp`, `policy.cpp`, `ds41_expert_gemv.hip.cpp`).

## Recomendação: nem cherry-pick, nem merge novo

O trabalho de decode que o upstream tem está todo dentro da v0.45.0, e essa
portagem já existe em `upstream/port-v0.45.0` (`beb3c061`). Os 17 commits
seguintes não trazem decode; um ramo `merge/upstream-decode-20261225` só
apanharia CI, testes e refactors, com os mesmos 9 conflitos a resolver.

O trabalho que falta é outro: **corrigir o port** (ver
`review-port-v0450-20261225.md` — o port desligou a regra dos 90 % no
`Worthwhile`, anulou o teto da admissão aberta e força passe largo de 8192
com gate permissivo) e, antes disso, ler o A/B do vanilla v0.45.0 que está a
correr (`20261225T112029Z-v0450van`) para saber o tecto do upstream nesta
máquina.

## Se for para avançar (à espera de aprovação)

- sem ramo novo: corrigir o port em `upstream/port-v0.45.0`, rebuild `-j 3`,
  A/B com o mesmo protocolo;
- só se o vanilla mostrar ganho e a correcção o reproduzir, levar para o
  `cursor/q2-opt` por cherry-pick dos commits do fork + a v0.45.0.
