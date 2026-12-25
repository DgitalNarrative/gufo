# Fecho da Fase 3 (read-only cache-hit decode) — NO-GO, 24 dez 2026

Pergunta: durante a janela de espera de leitura do prefill (entre grupos de
camadas), um decoder podia dar um passo de decode usando apenas peritos já
residentes na cache, sem esperar pelo fim do prefill (`Store::PrepareReadOnly`).

## O que foi construído

Protótipo isolado, ramo `feat/phase3-readonly-decode` (arquivo morto, commit
`a097851c`), binário separado em `build/proto-phase3/gufo`, porta `:8011`.
`DS41_READONLY_DECODE_HOOK=1`, OFF por omissão. Produção `:8001` nunca foi
tocada (sha `84a4f4abba9950e0` antes e depois).

- `Store::PrepareReadOnly` (lock-free, sem evicções, sem steal, sem io_uring) e
  `SetIdleHook` (espelho de 16×512 ponteiros, 64 KiB, pinned, + 2 eventos).
- Máquina de estados read-only em `v41_session.cpp` (1 passo por janela, ciclo
  `ro` sem draft, `n_emitted=0` nos restantes ciclos do lote).
- Ramo read-only em `moe()` com tabelas de device privadas (3 KB) e scratch
  próprio (logits à parte, ~46 MiB).
- Contadores dos 6 contadores do hook no fim de cada janela de yield.

## Gate 0 (bit-exactness) — FALHOU duas vezes

Protocolo: prompts byte-idênticos, cache em disco limpa por braço, Mix8K com
2 decode + 1 prefill em paralelo, HOOK=0 vs HOOK=1 no mesmo binário.

- Prefill: saída idêntica nos dois braços (`3217dc32`), 0 faults de kernel,
  CAR=0.
- Decodes com HOOK=1: os dois pedidos acabam com
  `[ERROR] [chat] DeepSeek DSpark decode produced no tokens` →
  `outcome=stream_error error_code=generation_failed`; saídas de 3 e 30 bytes,
  contra 1047 bytes em HOOK=0.
- Perf: HOOK=0 stall 6085 ms / dec 7,58 t/s · HOOK=1 stall 7031 ms / dec 0.
- Hook: 42 chamadas, 33 ms no total, `event_misses=358`, **`ro_served=0`** em
  todos os ensaios (nunca serviu um único passo read-only).

## Causa raiz

1. O hook disparou 42 vezes; só 2 abriram um ciclo read-only (um caiu por
   `next=-1`).
2. Na única tentativa a sério, `PrepareReadOnly` recusou:
   `layer=0 expert=76 noslot=1` — o perito que o decode queria já tinha sido
   despejado pelo prefill em streaming.
3. A recusa deixa o ciclo sem emitir token → a sessão termina vazia → o pedido
   morre. O passo read-only não é aditivo: substitui o passo normal da rodada
   de yield, e quando falha mata o pedido.

## Porque não vale a pena corrigir o fallback

A regra de prontidão é "todos os peritos roteados do passo estão residentes e
nenhum está reclamado", com recusa ao primeiro em falta. Com 92,1 % de route
hits medidos e ~93 peritos por passo (15,48 rotas × 6 experts):

- P(passo completo) ≈ 0,921^93 ≈ 5e−4 → **~1 em 2000**.
- Para o passo passar a maior parte das vezes era preciso residência
  ≥ 99,5 % (0,995^93 ≈ 0,63), o que exigiria fixar o conjunto de trabalho do
  decode, não a cache inteira. Isso é outro desenho (pinning por sessão), não
  uma correcção desta linha.

## Decisão

NO-GO da Fase 3 (24 dez 2026). Motor GUFO congelado no Step 48
(`84a4f4ab`, cache de 80 GiB) como tecto local de software. Fase 1 (cache
80→82→84 GiB) e Fase 2A (NPU) também fechadas em NO-GO.

## Artefactos

- Harness: `<work-root>/bench-ds41-phase3-20261224/` (`run_phase3.py`,
  `run_all.sh`, `run_diag.py`, `run.log`).
- Braços Gate 0: `gate0/G0_H0/`, `gate0/G0_H1/` (server.log, out8k/*.txt).
- Braço de diagnóstico: `diag/D_H1/`.
- Código: ramo `feat/phase3-readonly-decode` (commit `a097851c`), arquivo morto;
  `cursor/q2-opt` é o ramo base limpo.
- Archives em `build/release` (`libgufo_expert_stream_hip.a`,
  `extensions/build/deepseek41flash/build/libgufo_deepseek41flash_hip.a`)
  reconstruídos do ramo base depois do fecho (0 símbolos do protótipo); o
  binário de produção não foi relinkado.
