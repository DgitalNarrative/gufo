# Janela `dense-quality` — Fase 2 do plano dos densos (escrita antes de medir)

Objectivo: medir, na mesma máquina e nas mesmas sequências, o afastamento do modelo
**com** `overlay-fp8` e **com** `overlay-q8` face ao modelo **de base** (UD-Q2_K_XL de
produção, sem sobreposto), e ver se a aceitação do DSpark se mantém.

Instrumento: `ds41_load_probe` do worktree `feat/tensor-overlay` (o mecanismo lê
`GUFO_TENSOR_OVERLAY` no arranque do runtime; sem a variável nada muda) e
`tools/models/deepseek41flash/compare_logits.py`.

- Rotas: exactas, sem `DS41_CAR_*` (a produção usa CAR tau 0,08/0,42; aqui quer-se o
  modelo exacto nos três braços). Todas as variáveis `DS41_*` são limpas antes de correr.
- Peritos: `--stream-experts --expert-cache-bytes 85899345920`, igual nos três braços.
- Modelo: `~/…/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf`
- Rascunho DSpark: `~/…/DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf`
- Corpus: `harness/dense-quality-corpus.txt` (6 blocos: PT técnico, PT cálculos, código
  Python, EN técnico, aritmética resolvida, ticket KX-44821). Tokenizado pelo próprio
  motor (`--tokenize`), ids guardados em `ids.txt`.

Medições por braço (`base`, `fp8`, `q8`):

- **M1 — caminho largo (prefill)**: `--decode IDS --batch --wide --context 4096 --out <arm>-wide`.
  Dump de logits para cada posição do corpus.
- **M2 — caminho de um ficha (decode)**: `--decode IDS256 --context 1024 --out <arm>-dec`
  (sem `--batch`): os primeiros 256 ids, para o teste de coerência entre os dois kernels.
- **M3 — DSpark**: `--decode IDS_PT --dspark DRAFT --dspark-generate 256 --dspark-sweep`.
  Devolve a aceitação por largura (1..5), tokens por ciclo e comparação com o decode simples.

Critério GO/NO-GO (escrito antes de ver os números):

- **G1** (M1, braço vs base): concordância de argmax ≥ 99,0 %; KL média ≤ 5,0e-3;
  KL p99 ≤ 5,0e-2.
- **G2**: |ΔNLL| ≤ 3× erro padrão (blocos de 100 posições).
- **G3** (coerência de instrumento, M2): o mesmo braço pelos dois caminhos, sobre os
  mesmos 256 ids: KL média ≤ 5e-3 e argmax ≥ 99 %. O base tem de passar o mesmo teste;
  se o base falhar, o instrumento não vale e não se lê mais nada.
- **G4** (M3): o decode com rascunho tem de dar exactamente os mesmos tokens que o decode
  simples (o probe verifica); a aceitação e os tokens/ciclo do braço não podem cair mais
  de 1,0 ponto percentual face ao base.

Interpretação:

- Um braço passa se G1+G2+G3+G4 passarem para esse braço. Passar aqui não é promoção:
  autoriza a janela seguinte (portões fixos E2, agulha E3, `chat_goldens.py`) e a
  medição de tempo de parede.
- Se um braço falhar, a leitura é por onde falhou: G1/G2 falhados ⇒ o sobreposto muda
  logits acima do limite; G4 falhado ⇒ muda a aceitação do rascunho; G3 falhado no braço
  mas não no base ⇒ o kernel Q5_K lê mal num dos caminhos.
- Se os dois braços falharem, a linha fecha e gasta-se a janela a escolher entre o Plano
  A.1 (sobreposto selectivo, subconjunto de tensores) e o Plano A.2 (Q8_0→Q6_K).

Limitações declaradas: 6 blocos e ~1 400 posições não são um benchmark público; mede-se o
afastamento face ao quant actual (não a qualidade absoluta face ao BF16); a variação de
tempo de parede não entra nesta janela (só na seguinte, com a produção a servir).
