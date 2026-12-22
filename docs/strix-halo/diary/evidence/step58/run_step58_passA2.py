#!/usr/bin/env python3
"""Step 58 Pass A2: fully warm isolated code_t0, no profiler, DRAM sampled only after tok/s is stable."""
from __future__ import annotations
import json, sys
from pathlib import Path
sys.path.insert(0, "<work-root>/bench-ds41-step58-20261222")
import run_step58_decode_diag as d

BDIR = d.BDIR

def main():
    proc, log = d.start_server("passA2_warm")
    rows = []
    try:
        d.stream_chat_timed(d.common.BAT, 32)
        cold = d.stream_chat_timed(d.CODE_T0, 220)
        print(f"  [cold] tps={cold['decode_tps']} ms/tok={cold['ms_per_tok']}", flush=True)
        rows.append({"name": "cold", **{k:v for k,v in cold.items() if k!='text'}})
        for i in range(1, 7):
            row = d.stream_chat_timed(d.CODE_T0, 220)
            print(f"  [warm_{i}] tps={row['decode_tps']} ms/tok={row['ms_per_tok']}", flush=True)
            rows.append({"name": f"warm_{i}", **{k:v for k,v in row.items() if k!='text'}})
        with d.DramSampler(0.20) as samp:
            dram_row = d.stream_chat_timed(d.CODE_T0, 220)
        dram_row["dram"] = d.dram_summary(samp.samples, dram_row["t_first_ns"], dram_row["t_end_ns"])
        print(
            f"  [warm_dram] tps={dram_row['decode_tps']} dram_r={dram_row['dram'].get('dram_r_gbs_mean')} "
            f"rw={dram_row['dram'].get('dram_rw_gbs_mean')} gfx={dram_row['dram'].get('gfx_mean')}",
            flush=True,
        )
        rows.append({"name": "warm_dram", **{k:v for k,v in dram_row.items() if k!='text'}})
    finally:
        d.common.stop_server(proc)
    out = {
        "runs": rows,
        "intervals": d.parse_intervals(log),
        "completed": d.parse_completed(log),
        "cache_totals": d.common.parse_cache_totals(log),
    }
    (BDIR / "passA2_results.json").write_text(json.dumps(out, indent=2))
    print("=== PASSA2 DONE ===", flush=True)

if __name__ == "__main__":
    main()
