# Deep prefetch, 96 rows per stage half — 31 Dec 2026

Candidate only. Production stayed `55655611` with 48 predicted rows per
stage half. Host paths and raw window logs are omitted.

| cell | 48 rows | 96 rows | delta |
|---|---:|---:|---:|
| prefill 32k | 1310.8 | 1176.1 | **−10.3%** |
| prefill 65k | 1398.8 | 1369.4 | −2.1% |
| prefill 120k | 1466.7 | 1445.7 | −1.4% |
| `code_t0_warm` | 43.0 | 41.0 | **−4.7%** |
| GTT peak | 101.19 GiB | 102.56 GiB | **+1.37 GiB** |

Quality 4/4. Bit-exact parity with CAR off passed. Ranks 49–96 of the
trace predictor hit too rarely. The extra reads pollute the dual ring.

**NO-GO.** Keep 48 rows per half.
