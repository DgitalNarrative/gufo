# Redaction and omitted files

Local hostnames, usernames, home paths, machine layout, local agent names,
exact CPU and NVMe SKUs, process IDs, and live service state were replaced
or removed. The public machine name is Ryzen AI Strix Halo.
Binaries, the ELF ceiling helper, and rocprof CSV traces over 10 MiB were omitted.
Rebuild and retest on your own machine if you need those artefacts.

## Omitted

- `production/gufo.step48-84a4f4ab`
- `production/gufo.step62-split`
- `evidence/opt-20261221/bench_hw_ceilings`
- `evidence/step57/rocprof_mix8k/Ryzen-AI-Strix-Halo/memory_copy_trace.csv`
- `evidence/step57/rocprof_mix8k/Ryzen-AI-Strix-Halo/kernel_trace.csv`
- `evidence/step58/rocprof_code_t0/Ryzen-AI-Strix-Halo/kernel_trace.csv`
- `evidence/step58/rocprof_code_t0/Ryzen-AI-Strix-Halo/memory_copy_trace.csv`
- `production/gufo.cand-k1024`
- `evidence/windows/*/window.log`
- `evidence/windows/*/experiment.log`
- `evidence/windows/*/summary.json`
- `evidence/windows/watchdog-*.log`
- `evidence/windows/20261223T025149Z-step65/trace.bin`
- `harness/window.sh`
- `harness/window-lib.sh`
- `harness/window-watchdog.sh`
- `WINDOWS.md`
- `harness/build_cand_k1024.sh`
- `harness/build_cand_k1024b.sh`
