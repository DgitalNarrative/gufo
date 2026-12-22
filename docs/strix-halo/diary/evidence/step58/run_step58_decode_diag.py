#!/usr/bin/env python3
"""Step 58 — Isolated hot-decode measurement (zero kernel changes).

Measure warm `code_t0` on the Step 48 production binary:
  - tokens/s, NVMe MiB/token, host wait
  - DRAM read/write GB/s via amd-smi APU counters
  - rocprofv3 kernel + memory-copy mix
Isolated :8011 ONLY. Production :8001 is stopped for the capture and restored.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, "<work-root>/bench-ds41-step54-20261222")
import run_step54_common as common  # noqa: E402

BDIR = Path("<work-root>/bench-ds41-step58-20261222")
BDIR.mkdir(parents=True, exist_ok=True)
common.BDIR = BDIR
common.PORT = 8011
common.BASE_URL = "http://127.0.0.1:8011"

PROD_BIN = "<engine-tree>/build/release/gufo"
CODE_T0 = common.CODE_T0
INTERVAL_RE = re.compile(
    r"expert cache interval: ([\d.]+)% route hits, ([\d.]+) MiB read/token "
    r"\(([\d.]+)% prefetched\), ([\d.]+) ms host wait/token "
    r"\(([\d.]+) routes, ([\d.]+) reads\), ([\d.]+) GiB allocated, (\d+) tokens"
)
DONE_RE = re.compile(
    r"generated_tokens=(\d+) .* decode_tps=([\d.]+) .* "
    r"draft_accepted=(\d+) draft_proposed=(\d+) draft_rounds=(\d+)"
)


def mono_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


def dram_sample() -> dict:
    try:
        raw = subprocess.check_output(
            ["amd-smi", "metric", "--json"], text=True, timeout=2
        )
        u = json.loads(raw)["gpu_data"][0]["usage"]
        return {
            "t_ns": mono_ns(),
            "gfx": (u.get("apu_average_gfx_activity") or {}).get("value"),
            "dram_r_mbs": (u.get("apu_average_dram_reads") or {}).get("value"),
            "dram_w_mbs": (u.get("apu_average_dram_writes") or {}).get("value"),
        }
    except Exception as exc:
        return {"t_ns": mono_ns(), "error": str(exc)}


class DramSampler:
    def __init__(self, interval_s: float = 0.10):
        self.interval_s = interval_s
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thr: threading.Thread | None = None

    def __enter__(self):
        self._thr = threading.Thread(target=self._run, daemon=True)
        self._thr.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thr:
            self._thr.join(timeout=2.0)

    def _run(self):
        while not self._stop.is_set():
            self.samples.append(dram_sample())
            self._stop.wait(self.interval_s)


def dram_summary(samples: list[dict], t0: int, t1: int) -> dict:
    win = [
        s
        for s in samples
        if t0 <= s.get("t_ns", 0) <= t1 and s.get("dram_r_mbs") is not None
    ]
    if not win:
        return {"n": 0}
    reads = [float(s["dram_r_mbs"]) / 1024.0 for s in win]
    writes = [float(s["dram_w_mbs"]) / 1024.0 for s in win]
    gfx = [float(s["gfx"]) for s in win if s.get("gfx") is not None]
    reads_s = sorted(reads)
    return {
        "n": len(win),
        "dram_r_gbs_mean": round(sum(reads) / len(reads), 2),
        "dram_r_gbs_p50": round(reads_s[len(reads_s) // 2], 2),
        "dram_r_gbs_max": round(max(reads), 2),
        "dram_w_gbs_mean": round(sum(writes) / len(writes), 2),
        "dram_rw_gbs_mean": round((sum(reads) + sum(writes)) / len(reads), 2),
        "gfx_mean": round(sum(gfx) / len(gfx), 1) if gfx else None,
    }


def stream_chat_timed(prompt: str, max_tokens: int, seed: int = 7) -> dict:
    payload = {
        "model": common.MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"thinking": False},
    }
    req = urllib.request.Request(
        f"{common.BASE_URL}/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    t_req = mono_ns()
    tok_ts: list[int] = []
    chunks: list[str] = []
    usage = None
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if body == "[DONE]":
                break
            try:
                obj = json.loads(body)
            except Exception:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            ch = obj.get("choices") or []
            if ch:
                delta = ch[0].get("delta") or {}
                txt = (delta.get("content") or "") + (
                    delta.get("reasoning_content") or ""
                )
                if txt:
                    tok_ts.append(mono_ns())
                    chunks.append(txt)
    t_end = mono_ns()
    ctok = (usage or {}).get("completion_tokens", len(tok_ts))
    ttft_ms = (tok_ts[0] - t_req) / 1e6 if tok_ts else (t_end - t_req) / 1e6
    gen_s = (t_end - tok_ts[0]) / 1e9 if tok_ts else 0.0
    dec_tps = (ctok - 1) / gen_s if (ctok > 1 and gen_s > 0) else 0.0
    return {
        "ptok": (usage or {}).get("prompt_tokens", 0),
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "decode_tps": round(dec_tps, 2),
        "ms_per_tok": round(1000.0 / dec_tps, 3) if dec_tps else None,
        "t_req_ns": t_req,
        "t_first_ns": tok_ts[0] if tok_ts else t_end,
        "t_end_ns": t_end,
        "text": "".join(chunks),
    }


def start_server(label: str, rocprof_dir: Path | None = None):
    subprocess.run(["pkill", "-f", "--port 8011"], check=False)
    time.sleep(0.4)
    cdir = BDIR / f"cache_{label}"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(common.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"
    env["DS41_AUTO_HISTOGRAM"] = "0"
    env.pop("DS41_HOLD_WIDE", None)
    env.pop("DS41_EXPERT_TRACE", None)
    env["LD_LIBRARY_PATH"] = f"/opt/rocm/lib:{env.get('LD_LIBRARY_PATH', '')}"
    gufo_cmd = [
        PROD_BIN, "serve", "--host", "127.0.0.1", "--port", "8011", "llm",
        "--model", common.MODEL, "--mmproj", common.MMPROJ,
        "--speculative", "dspark", "--dspark-model", common.DRAFT,
        "--context", "131072", "--sessions", "3", "--max-tokens", "32768",
        "--reasoning-budget", "8192", "--expert-cache-bytes", "85899345920",
        "--cache-ram-reserve-bytes", "10737418240", "--cache-disk", str(cdir),
        "--cache-disk-bytes", "8589934592", "--temperature", "1.0",
        "--top-p", "1.0", "--top-k", "0", "--served-model-name", common.MODEL_NAME,
    ]
    if rocprof_dir is not None:
        if rocprof_dir.exists():
            shutil.rmtree(rocprof_dir)
        rocprof_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            "rocprofv3", "--kernel-trace", "--memory-copy-trace", "-f", "csv",
            "-d", str(rocprof_dir), "--", *gufo_cmd,
        ]
    else:
        cmd = gufo_cmd
    log_path = BDIR / f"server_{label}.log"
    lf = open(log_path, "wb")
    proc = subprocess.Popen(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 240:
        if proc.poll() is not None:
            raise RuntimeError(f"[{label}] exited early rc={proc.returncode}")
        try:
            with urllib.request.urlopen(f"{common.BASE_URL}/ready", timeout=2) as r:
                if r.status == 200:
                    print(
                        f"[{label}] ready in {time.monotonic()-t0:.1f}s rocprof={rocprof_dir is not None}",
                        flush=True,
                    )
                    return proc, log_path
        except Exception:
            pass
        time.sleep(1.0)
    common.stop_server(proc)
    raise RuntimeError(f"[{label}] did not become ready within 240s")


def parse_intervals(log_path: Path) -> list[dict]:
    rows = []
    for line in log_path.read_text(errors="replace").splitlines():
        m = INTERVAL_RE.search(line)
        if not m:
            continue
        rows.append({
            "hits_pct": float(m.group(1)),
            "mib_tok": float(m.group(2)),
            "prefetched_pct": float(m.group(3)),
            "wait_ms": float(m.group(4)),
            "routes_ms": float(m.group(5)),
            "reads_ms": float(m.group(6)),
            "tokens": int(m.group(8)),
        })
    return rows


def parse_completed(log_path: Path) -> list[dict]:
    rows = []
    for line in log_path.read_text(errors="replace").splitlines():
        if "event=completed" not in line or "path=/v1/chat/completions" not in line:
            continue
        m = DONE_RE.search(line)
        if not m:
            continue
        acc, prop, rounds = int(m.group(3)), int(m.group(4)), int(m.group(5))
        rows.append({
            "ctok": int(m.group(1)),
            "decode_tps": float(m.group(2)),
            "draft_accepted": acc,
            "draft_proposed": prop,
            "draft_rounds": rounds,
            "accept_pct": round(100.0 * acc / prop, 1) if prop else 0.0,
        })
    return rows


def family(name: str) -> str:
    n = name.lower()
    if "copybuffer" in n or "copy_buffer" in n:
        return "copyBuffer"
    if "expert_group_fused" in n or "fused_gu_down" in n:
        return "moe_fused_grouped"
    if "fused_n1" in n or "expert_n1" in n:
        return "moe_fused_n1"
    if "expert_group_task" in n or "expert_group_lane" in n:
        return "moe_unfused"
    if "split_gemv" in n or "gemv" in n:
        return "dense_gemv"
    if "routed_f16" in n or "routed" in n:
        return "routed_prefill"
    if "attention" in n or "attn" in n:
        return "attention"
    if "hc_" in n or "hyper" in n:
        return "hyperconnection"
    if "route" in n:
        return "route"
    if "rms" in n or "norm" in n:
        return "norm"
    return "other"


def analyze_rocprof(roc_dir: Path, t0: int, t1: int, ctok: int) -> dict:
    kfiles = list(roc_dir.rglob("*kernel_trace.csv"))
    cfiles = list(roc_dir.rglob("*memory_copy_trace.csv"))
    if not kfiles:
        return {"error": "no kernel csv"}
    fam_ns = defaultdict(int)
    fam_n = defaultdict(int)
    name_ns = defaultdict(int)
    name_n = defaultdict(int)
    kernel_busy = 0
    with kfiles[0].open() as f:
        header = f.readline()
        cols = [c.strip().strip('"') for c in header.split(",")]
        i_name = cols.index("Kernel_Name")
        i_s = cols.index("Start_Timestamp")
        i_e = cols.index("End_Timestamp")
        for line in f:
            parts = line.split(",")
            if len(parts) <= i_e:
                continue
            start = int(parts[i_s])
            end = int(parts[i_e])
            if end < t0 or start > t1:
                continue
            name = parts[i_name].strip('"')
            dur = max(0, end - start)
            fam = family(name)
            fam_ns[fam] += dur
            fam_n[fam] += 1
            name_ns[name] += dur
            name_n[name] += 1
            kernel_busy += dur
    copy_ns = 0
    copy_n = 0
    copy_bytes = 0
    if cfiles:
        with cfiles[0].open() as f:
            header = f.readline()
            cols = [c.strip().strip('"') for c in header.split(",")]
            i_s = cols.index("Start_Timestamp")
            i_e = cols.index("End_Timestamp")
            i_sz = cols.index("Size") if "Size" in cols else None
            for line in f:
                parts = line.split(",")
                start = int(parts[i_s])
                end = int(parts[i_e])
                if end < t0 or start > t1:
                    continue
                copy_ns += max(0, end - start)
                copy_n += 1
                if i_sz is not None:
                    copy_bytes += int(parts[i_sz])
    wall_ns = max(1, t1 - t0)
    toks = max(1, ctok - 1)
    top = sorted(name_ns.items(), key=lambda kv: kv[1], reverse=True)[:12]
    return {
        "window_ms": round(wall_ns / 1e6, 2),
        "kernel_busy_ms": round(kernel_busy / 1e6, 2),
        "kernel_busy_pct": round(100.0 * kernel_busy / wall_ns, 1),
        "kernel_ms_per_tok": round(kernel_busy / 1e6 / toks, 3),
        "copy_ms": round(copy_ns / 1e6, 2),
        "copy_n": copy_n,
        "copy_mib": round(copy_bytes / (1024 * 1024), 2),
        "n_kernels": sum(fam_n.values()),
        "families": {
            k: {
                "ms": round(v / 1e6, 2),
                "n": fam_n[k],
                "ms_per_tok": round(v / 1e6 / toks, 3),
                "share_pct": round(100.0 * v / kernel_busy, 1) if kernel_busy else 0.0,
            }
            for k, v in sorted(fam_ns.items(), key=lambda kv: kv[1], reverse=True)
        },
        "top_kernels": [
            {
                "name": n,
                "ms": round(ns / 1e6, 2),
                "n": name_n[n],
                "avg_us": round(ns / max(1, name_n[n]) / 1e3, 2),
            }
            for n, ns in top
        ],
    }


def last_kernel_end(roc_dir: Path) -> int:
    kfiles = list(roc_dir.rglob("*kernel_trace.csv"))
    last_end = 0
    if not kfiles:
        return 0
    with kfiles[0].open() as f:
        header = f.readline()
        cols = [c.strip().strip('"') for c in header.split(",")]
        i_e = cols.index("End_Timestamp")
        for line in f:
            parts = line.split(",")
            last_end = max(last_end, int(parts[i_e]))
    return last_end


def main() -> None:
    results: dict = {"binary": PROD_BIN, "passA": {}, "passB": {}}

    proc, log_a = start_server("passA_unprofiled")
    try:
        warm = stream_chat_timed(common.BAT, 32)
        print(f"  [passA] warmup ctok={warm['ctok']}", flush=True)
        cold = stream_chat_timed(CODE_T0, 220)
        print(
            f"  [code_t0_cold] tps={cold['decode_tps']} ms/tok={cold['ms_per_tok']} ctok={cold['ctok']}",
            flush=True,
        )
        warms = []
        for i in range(1, 4):
            with DramSampler(0.10) as samp:
                row = stream_chat_timed(CODE_T0, 220)
            row["dram"] = dram_summary(samp.samples, row["t_first_ns"], row["t_end_ns"])
            warms.append(row)
            print(
                f"  [code_t0_warm_{i}] tps={row['decode_tps']} ms/tok={row['ms_per_tok']} "
                f"dram_r={row['dram'].get('dram_r_gbs_mean')} GB/s "
                f"rw={row['dram'].get('dram_rw_gbs_mean')} GB/s gfx={row['dram'].get('gfx_mean')}%",
                flush=True,
            )
        results["passA"] = {
            "cold": {k: v for k, v in cold.items() if k != "text"},
            "warm": [{k: v for k, v in w.items() if k != "text"} for w in warms],
        }
    finally:
        common.stop_server(proc)
    results["passA"]["intervals"] = parse_intervals(log_a)
    results["passA"]["completed"] = parse_completed(log_a)
    results["passA"]["cache_totals"] = common.parse_cache_totals(log_a)
    (BDIR / "passA_results.json").write_text(json.dumps(results["passA"], indent=2))

    time.sleep(2.0)
    roc_dir = BDIR / "rocprof_code_t0"
    proc, log_b = start_server("passB_rocprof", rocprof_dir=roc_dir)
    try:
        stream_chat_timed(CODE_T0, 64)
        stream_chat_timed(CODE_T0, 64)
        with DramSampler(0.10) as samp:
            timed = stream_chat_timed(CODE_T0, 220)
        timed["dram"] = dram_summary(samp.samples, timed["t_first_ns"], timed["t_end_ns"])
        print(
            f"  [passB timed] tps={timed['decode_tps']} ms/tok={timed['ms_per_tok']} "
            f"dram_r={timed['dram'].get('dram_r_gbs_mean')}",
            flush=True,
        )
        results["passB"]["timed"] = {k: v for k, v in timed.items() if k != "text"}
    finally:
        common.stop_server(proc)
    roc = analyze_rocprof(roc_dir, timed["t_first_ns"], timed["t_end_ns"], timed["ctok"])
    if not roc.get("n_kernels"):
        last_end = last_kernel_end(roc_dir)
        roc = analyze_rocprof(roc_dir, last_end - 8_000_000_000, last_end, timed["ctok"])
        roc["window"] = "fallback_last_8s"
    else:
        roc["window"] = "clock_monotonic"
    results["passB"]["rocprof"] = roc
    results["passB"]["intervals"] = parse_intervals(log_b)
    results["passB"]["completed"] = parse_completed(log_b)
    (BDIR / "passB_results.json").write_text(json.dumps(results["passB"], indent=2))
    (BDIR / "step58_results.json").write_text(json.dumps(results, indent=2))
    print("\n=== STEP 58 DECODE MEASUREMENT COMPLETE ===", flush=True)
    print(json.dumps(results["passA"]["warm"][-1], indent=2), flush=True)
    print(json.dumps(results["passB"].get("rocprof"), indent=2)[:2500], flush=True)


if __name__ == "__main__":
    main()
