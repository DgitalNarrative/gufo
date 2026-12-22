#!/usr/bin/env python3
"""Step 57 — Mixed Contention Forensic Diagnosis (2 Decode + 1 Prefill)
Zero code changes. Exact production binary (Step 48 BASE_cap3) on isolated :8011 ONLY.

Pass A (Unprofiled + DS41_PREPARE_LOG + 10ms NVMe/GPU timeline):
  - Mix8K (ptok=8212) + Mix16K (ptok=16438) with exact CLOCK_MONOTONIC SSE token timestamps
    for both decode streams and the prefill stream, plus 10ms NVMe/GPU telemetry.
  - Note: DS41_EXPERT_TRACE is intentionally NOT set because d->tracing disables
    predict_next_layer() and side_router in v41_decode.cpp!

Pass B (rocprofv3 --kernel-trace --memory-copy-trace -f csv + DS41_PREPARE_LOG + 10ms NVMe):
  - Exact GPU kernel execution & H2D/D2D/D2H memory-copy timeline on Mix8K (ptok=8212),
    aligned with CLOCK_MONOTONIC SSE windows and NVMe samples.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "<work-root>/bench-ds41-step54-20261222")
import run_step54_common as common  # noqa: E402

BDIR55 = Path("<work-root>/bench-ds41-step55-20261222")
BDIR57 = Path("<work-root>/bench-ds41-step57-20261222")
BDIR57.mkdir(parents=True, exist_ok=True)
common.BDIR = BDIR57
PROD_BIN = "<engine-tree>/build/release/gufo"

PROMPTS = json.loads((BDIR55 / "heavy_tail_prompts.json").read_text())


def mono_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


def read_nvme_stat() -> tuple[int, int, int, int]:
    """Return (reads_completed, sectors_read, io_ticks_ms, in_flight)."""
    parts = Path("/sys/block/nvme0n1/stat").read_text().split()
    return int(parts[0]), int(parts[2]), int(parts[9]), int(parts[8])


def read_gpu_busy() -> int:
    for p in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            return int(p.read_text().strip())
        except Exception:
            pass
    return -1


class FastTimelineSampler:
    """10ms CLOCK_MONOTONIC sampler of NVMe throughput/util/in_flight + GPU busy%."""

    def __init__(self, interval_s: float = 0.010):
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
        t_prev = mono_ns()
        r_prev, s_prev, io_prev, _ = read_nvme_stat()
        while not self._stop.wait(self.interval_s):
            t_now = mono_ns()
            r_now, s_now, io_now, inflight = read_nvme_stat()
            dt_s = (t_now - t_prev) / 1e9
            if dt_s <= 0:
                continue
            read_mb_s = ((s_now - s_prev) * 512.0) / (1024.0 * 1024.0) / dt_s
            util_pct = min(100.0, ((io_now - io_prev) / 1000.0) / dt_s * 100.0)
            self.samples.append(
                {
                    "t_ns": t_now,
                    "dt_ms": round(dt_s * 1000.0, 2),
                    "nvme_mb_s": round(read_mb_s, 1),
                    "nvme_util_pct": round(util_pct, 1),
                    "nvme_inflight": inflight,
                    "nvme_reads": r_now - r_prev,
                    "gpu_busy_pct": read_gpu_busy(),
                }
            )
            t_prev, r_prev, s_prev, io_prev = t_now, r_now, s_now, io_now


def stream_chat_timed(
    prompt: str, max_tokens: int, seed: int = 42, thinking: bool = False
) -> dict:
    body = {
        "model": common.MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if not thinking:
        body["chat_template_kwargs"] = {"thinking": False}
    req = urllib.request.Request(
        f"{common.BASE_URL}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t_req_ns = mono_ns()
    tok_ts_ns: list[int] = []
    usage = {}
    parts: list[str] = []
    with urllib.request.urlopen(req, timeout=480) as r:
        for raw in r:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data: "):
                continue
            payload = line[6:]
            if payload == "[DONE]":
                break
            obj = json.loads(payload)
            if obj.get("usage"):
                usage = obj["usage"]
            choices = obj.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                txt = (delta.get("content") or "") or (delta.get("reasoning_content") or "")
                if txt:
                    tok_ts_ns.append(mono_ns())
                    parts.append(txt)
    t_end_ns = mono_ns()
    itls = [
        round((tok_ts_ns[i] - tok_ts_ns[i - 1]) / 1e6, 2)
        for i in range(1, len(tok_ts_ns))
    ]
    s_itls = sorted(itls)

    def pct(p: float) -> float:
        return s_itls[min(len(s_itls) - 1, int(len(s_itls) * p))] if s_itls else 0.0

    ptok = usage.get("prompt_tokens", 0)
    ctok = usage.get("completion_tokens", 0)
    t_first_ns = tok_ts_ns[0] if tok_ts_ns else t_end_ns
    ttft_ms = (t_first_ns - t_req_ns) / 1e6
    dec_s = (t_end_ns - t_first_ns) / 1e9 if len(tok_ts_ns) > 1 else 0.0
    return {
        "t_req_ns": t_req_ns,
        "t_first_ns": t_first_ns,
        "t_end_ns": t_end_ns,
        "tok_ts_ns": tok_ts_ns,
        "ptok": ptok,
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "prefill_tps": round(ptok / (ttft_ms / 1000.0), 1) if ttft_ms > 0 else 0.0,
        "decode_tps": round((ctok - 1) / dec_s, 2) if dec_s > 0 and ctok > 1 else 0.0,
        "p50_ms": pct(0.50),
        "p95_ms": pct(0.95),
        "p99_ms": pct(0.99),
        "max_ms": max(itls) if itls else 0.0,
        "stalls_ge400": [
            {
                "idx": i,
                "t_start_ns": tok_ts_ns[i - 1],
                "t_end_ns": tok_ts_ns[i],
                "gap_ms": round((tok_ts_ns[i] - tok_ts_ns[i - 1]) / 1e6, 2),
            }
            for i in range(1, len(tok_ts_ns))
            if (tok_ts_ns[i] - tok_ts_ns[i - 1]) / 1e6 >= 400.0
        ],
    }


def start_prod_server(
    label: str,
    prep_log: Path,
    rocprof_dir: Path | None = None,
) -> tuple[subprocess.Popen, Path]:
    subprocess.run(["pkill", "-f", f"--port {common.PORT}"], check=False)
    time.sleep(0.5)
    cdir = BDIR57 / f"cache_{label}"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    if prep_log.exists():
        prep_log.unlink()

    env = os.environ.copy()
    env.update(common.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"
    env["DS41_PREPARE_LOG"] = str(prep_log)
    env["LD_LIBRARY_PATH"] = f"/opt/rocm/lib:{env.get('LD_LIBRARY_PATH', '')}"

    gufo_cmd = [
        PROD_BIN,
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(common.PORT),
        "llm",
        "--model",
        common.MODEL,
        "--mmproj",
        common.MMPROJ,
        "--speculative",
        "dspark",
        "--dspark-model",
        common.DRAFT,
        "--context",
        "131072",
        "--sessions",
        "3",
        "--max-tokens",
        "32768",
        "--reasoning-budget",
        "8192",
        "--expert-cache-bytes",
        "85899345920",
        "--cache-ram-reserve-bytes",
        "10737418240",
        "--cache-disk",
        str(cdir),
        "--cache-disk-bytes",
        "8589934592",
        "--temperature",
        "1.0",
        "--top-p",
        "1.0",
        "--top-k",
        "0",
        "--served-model-name",
        common.MODEL_NAME,
    ]
    if rocprof_dir is not None:
        if rocprof_dir.exists():
            shutil.rmtree(rocprof_dir)
        rocprof_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            "rocprofv3",
            "--kernel-trace",
            "--memory-copy-trace",
            "-f",
            "csv",
            "-d",
            str(rocprof_dir),
            "--",
            *gufo_cmd,
        ]
    else:
        cmd = gufo_cmd

    log_path = BDIR57 / f"server_{label}.log"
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
                        f"[{label}] ready in {time.monotonic()-t0:.1f}s | rocprof={rocprof_dir is not None}",
                        flush=True,
                    )
                    return proc, log_path
        except Exception:
            pass
        time.sleep(1.0)
    common.stop_server(proc)
    raise RuntimeError(f"[{label}] did not become ready within 240s")


def run_mixed_diag(name: str, prompt: str, dec_tokens: int, prefill_out: int) -> dict:
    t_win_start = mono_ns()
    with FastTimelineSampler(0.010) as samp:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            f1 = ex.submit(stream_chat_timed, common.DEC_PEER_A, dec_tokens, 42, False)
            f2 = ex.submit(stream_chat_timed, common.DEC_PEER_B, dec_tokens, 43, False)
            time.sleep(1.2)
            fp = ex.submit(stream_chat_timed, prompt, prefill_out, 44, False)
            d1, d2, pr = f1.result(), f2.result(), fp.result()
    t_win_end = mono_ns()
    print(
        f"  [{name}] ptok={pr['ptok']} ttft={pr['ttft_ms']}ms pref={pr['prefill_tps']} "
        f"| d1={d1['decode_tps']} (max={d1['max_ms']} p99={d1['p99_ms']} p95={d1['p95_ms']} stalls={len(d1['stalls_ge400'])}) "
        f"| d2={d2['decode_tps']} (max={d2['max_ms']} p99={d2['p99_ms']} p95={d2['p95_ms']} stalls={len(d2['stalls_ge400'])}) "
        f"| samples={len(samp.samples)}",
        flush=True,
    )
    return {
        "name": name,
        "t_win_start_ns": t_win_start,
        "t_win_end_ns": t_win_end,
        "d1": d1,
        "d2": d2,
        "prefill": pr,
        "timeline_10ms": samp.samples,
    }


def main():
    # ==================== PASS A: Unprofiled + DS41_PREPARE_LOG + 10ms timeline ====================
    prep_a = BDIR57 / "prepare_passA.log"
    proc, log_a = start_prod_server("passA_unprofiled", prep_a, rocprof_dir=None)
    try:
        # Warm bat/ball check
        rb = stream_chat_timed(common.BAT, 64, seed=42, thinking=False)
        print(f"  [passA] warmup ctok={rb['ctok']} dec={rb['decode_tps']}", flush=True)
        mix8_a = run_mixed_diag("passA_mix8k", PROMPTS["mix8k"], 280, 100)
        mix16_a = run_mixed_diag("passA_mix16k_16438", PROMPTS["mix16k"], 400, 200)
    finally:
        common.stop_server(proc)
    cache_a = common.parse_cache_totals(log_a)
    (BDIR57 / "passA_results.json").write_text(
        json.dumps({"mix8k": mix8_a, "mix16k": mix16_a, "cache_totals": cache_a}, indent=2)
    )
    time.sleep(3.0)

    # ==================== PASS B: rocprofv3 --kernel-trace --memory-copy-trace ====================
    prep_b = BDIR57 / "prepare_passB.log"
    roc_dir = BDIR57 / "rocprof_mix8k"
    proc, log_b = start_prod_server("passB_rocprof", prep_b, rocprof_dir=roc_dir)
    try:
        rb = stream_chat_timed(common.BAT, 32, seed=42, thinking=False)
        print(f"  [passB] warmup ctok={rb['ctok']} dec={rb['decode_tps']}", flush=True)
        mix8_b = run_mixed_diag("passB_mix8k_rocprof", PROMPTS["mix8k"], 240, 64)
    finally:
        common.stop_server(proc)
    cache_b = common.parse_cache_totals(log_b)
    (BDIR57 / "passB_results.json").write_text(
        json.dumps({"mix8k": mix8_b, "cache_totals": cache_b}, indent=2)
    )
    print("\n=== STEP 57 DIAGNOSTIC CAPTURE COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
