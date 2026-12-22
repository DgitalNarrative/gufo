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
