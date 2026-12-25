# U7 — ABBA de `DS41_GEMV_WIDE_S4=1` (bw=1/2/3) em `:8011`

Janela: `20261224T010742Z-u7` — aberta 01:08:01Z (1 s de espera, `:8001` já
ocioso), experiência 638 s, `restore_ok=true` via systemd (36 s), fim 01:19:20Z.
Binário: `bench-ds41-opt-20261221/gufo.step46-exp` (sha256 `cdd0af60…3da9e`,
verificado pelo script). Só o lever U7 em jogo; as outras flags de
experimentação removidas do ambiente em cada braço. `:8011`, cache de peritos em
disco apagada por braço, `--sessions 3`, `DS41_STEAL_CAP_GIB=3` nos dois braços.

## Números por braço

| Braço | bw=1 (tok/s) | bw=2 agregado | bw=3 agregado | aceitação DSpark | gates | NVMe pico |
|---|---|---|---|---|---|---|
| A1 (`STEAL=3`) | 25,83 | 30,81 | 40,56 | 71,7 % | 2/3 (CRT FAIL, deu 30) | 3025 MB/s |
| B1 (`+WIDE_S4=1`) | 26,05 | 28,66 | 38,65 | 71,4 % | 3/3 | 2990 MB/s |
| B2 (`+WIDE_S4=1`) | 24,00 | 32,52 | 42,13 | 69,8 % | 3/3 | **3686 MB/s** |
| A2 (`STEAL=3`) | 23,27 | 29,00 | 37,51 | 70,5 % | 3/3 | 3011 MB/s |

Ganho B vs A, por par ABBA:

| Par | bw=1 | bw=2 | bw=3 |
|---|---|---|---|
| A1 → B1 | +0,85 % | **−6,98 %** | **−4,71 %** |
| B2 → A2 | +3,14 % | **+12,14 %** | **+12,32 %** |

## Critério fixado antes de medir, e o que se obteve

1. bw=2 ou bw=3 ≥ +3 % **com o mesmo sinal nos dois pares** → **falha**: o
   braço B piora no 1.º par (−7,0 % / −4,7 %) e melhora no 2.º (+12,1 % /
   +12,3 %). O sinal troca de par para par.
2. bw=1 sem regressão (≥ −1 %) → passa (+0,85 % e +3,14 %); aceitação DSpark sem
   queda → passa (71,7→71,4; 70,5→69,8; quebra < 2 pp); NVMe sem aumento →
   **falha** à justa: média de NVMe em bw=3 sobe 1524→1582 e 1582→1687 MB/s
   (+3,8 % e +6,6 %, contra o tecto de +5 %). Nota de correcção (24 dez, the operator):
   o pico de 3686 MB/s do B2 **não** é falha — os 3250 MB/s são o piso de saúde
   do NVMe num braço de cache limpa, não um tecto. Ler depressa é bom; só
   invalidaria um braço se o pico ficasse abaixo do piso.
3. Gates de qualidade 100 % PASS → **falha**: o CRT falhou no A1 (respondeu 30
   em vez de 466), com temperatura 0. O A2, mesmo braço, passou 466 — a
   aritmética do gate não é determinística entre arranques.

## O achado que manda em tudo: o ruído é maior que o efeito

Os dois braços A, que são o mesmo código com o mesmo ambiente, dão
25,83 / 30,81 / 40,56 e 23,27 / 29,00 / 37,51 tok/s — 8 a 10 % de diferença
entre si. Os dois B dão 26,05 / 28,66 / 38,65 e 24,00 / 32,52 / 42,13 — até
12 %. Qualquer ganho de 3 % fica enterrado nesta dispersão: nem um ganho real
de 3 % seria distinguível com uma medição por braço. O tempo entre braços é de
2 a 3 min e o NVMe lê 68–75 GiB por braço em solo (cache limpa); a temperatura
sobe de 45,9 para 48,9 °C ao longo da janela, sem ordem clara — o ruído é local
(relógio, leitura, aquecimento), não uma tendência que se corrija com a ordem.

## Veredicto: **NO-GO** — U7 fechado

Três motivos: o sinal troca entre os pares ABBA; a média de NVMe sobe acima do
tecto de +5 % num dos pares; os gates não ficam a 100 % (CRT falhou no A1).
E, por cima, o desenho não tem resolução para 3 %: repetir com este tamanho de
amostra daria o mesmo empate. Fechar U7. Se algum dia se quiser retomar
`DS41_GEMV_WIDE_S4`, seria preciso outro desenho (mais repetições curtas
alternadas, cache de peritos preservada entre braços, leitura NVMe igualada) —
fora do mandato de hoje.
