# Quality under the three workflow tasks

Speed is not a pass by itself. A change that raises tok/s and fails a
quality gate is a reject.

## Three tasks

These are the tasks that mattered for the live workflows.

### 1. Coding

Code generation and code repair. Thinking may be on or off.
The diary `code_t0` benches are one coding slice, with thinking off.
They are not the whole coding task.

Need: correct code, stable answers, no silent quality drop when decode
gets faster.

### 2. Thinking / agent work

Long reasoning, tool use, multi-step agent turns.
The diary `spsc_t1` benches are one thinking slice.

Need: the model still finishes the task. Draft acceptance and cache hits
matter because a fast wrong turn is still a failed turn.

### 3. Multilingual

Work in more than one language, not only Portuguese and English.
The diary `pt_en` benches are the multilingual slice that was measured.
The quality bar is multilingual. Extra languages should be checked
before anyone treats PT/EN as a full proof.

Need: the answer stays in the requested language, keeps the meaning,
and does not collapse into mixed or broken output.

## Gates used in the diary

| Gate | Pass rule | What it protects |
|---|---|---|
| CRT / bat-ball | `$23.30 / $0.05 = 466`, and `$0.05` | short arithmetic, thinking on or off |
| CALC | `18*4 = 72` | short exact arithmetic |
| notebooks | `466` | same CRT item in later tables |
| `((347*29)-1843) mod 97` | `72` | integer check |
| long-context needle | `KX-44821` first, closed tickets absent, 5/5 cases | retrieval + code fix at 8k / 32k / 64k / 100k |
| CAR `tau=0` | bit-exact vs upstream | routing change does not alter logits |

## Reject example

Unbounded cache-aware routing reached **36.4 tok/s** and **failed CRT**
(`769` vs `466`). That point was rejected. Later production CAR kept
rank-0 near-ties tight (`TAU_0=0.08`) because a looser rank-0 cut hurt
DSpark acceptance.

## How to use this

1. Run the three task types, not only a warm coding decode.
2. Run the gates above.
3. Keep a speed win only if the gates still pass.
4. If you care about a language that is not in the diary, add that
   check. Do not infer it from `pt_en`.

Diary evidence: [`diary/README.md`](diary/README.md).
