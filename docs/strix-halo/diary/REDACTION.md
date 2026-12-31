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
- `harness/hfmeta/` Hugging Face headers and probe tensors
- `overlays/*/weights.bin` and overlay manifests
- `harness/fetch_fp8.py`, `harness/probe_fp8.py`, `harness/map_fp8.py` and other scripts that read a local credential file
- candidate binaries from Steps 66–72
- `evidence/phase3-readonly-audit.md` host backup paths
- exact boot arguments, process IDs, and restore paths from the 25 Dec IOMMU note
- prototype branches that were measured and not promoted
- local host-only notes from 25–26 Dec that are not Gufo engine measurements
- process IDs, restore commands, and live unit state from the 26 Dec windows
- candidate binaries `8b8a1e10`, `fd164800`, `2e85b80b`, and `4576f469`
- raw window directories, build logs, and `--cache-disk` trees from 26 Dec
- candidate binaries `9e8eb67b`, `ca0558c6`, `e83dce47`, `55655611`, and `3e7fbcd6`
- raw window directories, rocprof CSV traces, and bench trees from 27–31 Dec
- local agent-client vision and messaging notes from 27 Dec
- second-drive mount points, model-mirror paths, and prompt-cache paths
- process IDs, restore commands, and live unit state from the 27–31 Dec windows
