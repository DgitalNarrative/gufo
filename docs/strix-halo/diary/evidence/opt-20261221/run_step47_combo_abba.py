#!/usr/bin/env python3
"""Step 47 isolated :8011 ABBA verification:
  STEAL3_ONLY (DS41_STEAL_CAP_GIB=3) vs
  COMBO (DS41_STEAL_CAP_GIB=3 + DS41_PREDICT_ALL_WIDE=1 + DS41_PF_SLOTS=32
         + DS41_PF_ORDER_FREQ=1 + DS41_GEMV_WIDE_S4=1; NO DS41_YIELD_BOUNDARIES).

Uses archived experimental binary <work-root>/bench-ds41-opt-20261221/gufo.step46-exp
so production binary & repo remain 100% untouched.
Records per-phase GPU busy %, NVMe MB/s & temp, GTT GiB, MemAvailable min GiB (with <3 GiB safety abort),
expert cache waits/prefetch totals, and greedy output SHA-256 equivalence.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

BDIR = Path("<work-root>/bench-ds41-opt-20261221")
BIN = "<work-root>/bench-ds41-opt-20261221/gufo.step46-exp"
ROOT = "<model-root>/DeepSeek-V4.1-Flash-1214"
MODEL = f"{ROOT}/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf"
DRAFT = f"{ROOT}/DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf"
MMPROJ = f"{ROOT}/mmproj-BF16.gguf"
PORT = 8011
BASE_URL = f"http://127.0.0.1:{PORT}"
MODEL_NAME = "DeepSeek-V4.1-Flash-1214"

BASE_ENV = {
    "LD_LIBRARY_PATH": "/opt/rocm/lib" + (
        ":" + os.environ["LD_LIBRARY_PATH"] if os.environ.get("LD_LIBRARY_PATH") else ""
    ),
    "DS41_CAR_EXACT_K": "0",
    "DS41_CAR_TAU_0": "0.08",
    "DS41_CAR_TAU": "0.42",
    "DS41_CAR_MAX_TOKENS": "16",
    "DS41_STOCH_POLICY": "4",
    "DS41_STOCH_DRAFT_MS_EMA": "1",
    "DS41_VERIFY_STEP_FLOOR_MS": "5.0",
    "DS41_IO_URING": "1",
    "DS41_FUSED_MOE": "1",
    "DS41_AUTO_HISTOGRAM": "0",
    "GUFO_EARLY_CACHE_ANCHORS": "1",
    "GUFO_WIDE_PREFILL_WHEN_OPEN": "1",
    "DS41_WIDE_PREFILL_BATCH": "8192",
    "DS41_WIDE_PREFILL_MIN_MIB": "4",
    "DS41_WIDE_PREFILL_MIN_ROWS": "0",
}

CODE_T0 = (
    "Write a C++20 lock-free bounded MPSC queue with cache-line padding and acquire/release "
    "ordering. No prose, code only."
)
DEC_PEER_A = (
    "Write a detailed, production-ready C++20 lock-free work-stealing Chase-Lev deque "
    "implementation with memory_order annotations, resize support, and unit tests."
)
DEC_PEER_B = (
    "Write a detailed Rust implementation of an arena-allocated B+ tree with split/merge, "
    "range iteration, and inline comments explaining cache locality trade-offs."
)
DEC_PEER_C = (
    "Design a PostgreSQL 17 partitioned time-series event ledger with BRIN indexes, "
    "idempotent upserts, and a Python asyncio batch ingester using asyncpg COPY."
)


def nvme_temp_c() -> float:
    for p in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if "nvme" in (p / "name").read_text().strip().lower():
                return int((p / "temp1_input").read_text().strip()) / 1000.0
        except Exception:
            pass
    return -1.0


def nvme_read_sectors() -> int:
    try:
        fields = Path("/sys/block/nvme0n1/stat").read_text().split()
        return int(fields[2])  # sectors read (512 B each)
    except Exception:
        return 0


def gpu_busy_pct() -> int:
    try:
        return int(Path("/sys/class/drm/card1/device/gpu_busy_percent").read_text().strip())
    except Exception:
        return -1


def gtt_used_gib() -> float:
    try:
        return int(Path("/sys/class/drm/card1/device/mem_info_gtt_used").read_text().strip()) / (1024.0 ** 3)
    except Exception:
        return -1.0


def mem_avail_gib() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / (1024.0 * 1024.0)
    return -1.0


class PhaseTelemetry:
    """1 Hz system telemetry sampler with low-memory safety abort."""

    def __init__(self, abort_event: threading.Event, min_mem_gib: float = 3.0):
        self.abort_event = abort_event
        self.min_mem_gib = min_mem_gib
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.gpu_samples: list[int] = []
        self.nvme_mb_s: list[float] = []
        self.gtt_samples: list[float] = []
        self.mem_samples: list[float] = []
        self.temp_samples: list[float] = []
        self.start_sectors = 0
        self.end_sectors = 0
        self._low_mem_streak = 0

    def __enter__(self) -> "PhaseTelemetry":
        self.start_sectors = nvme_read_sectors()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        self.end_sectors = nvme_read_sectors()

    def _run(self) -> None:
        prev_sec = nvme_read_sectors()
        prev_t = time.perf_counter()
        while not self._stop.wait(1.0):
            now = time.perf_counter()
            sec = nvme_read_sectors()
            dt = max(now - prev_t, 1e-3)
            mb_s = ((sec - prev_sec) * 512.0) / (1024.0 * 1024.0) / dt
            prev_sec, prev_t = sec, now

            gb = gpu_busy_pct()
            gtt = gtt_used_gib()
            mem = mem_avail_gib()
            tmp = nvme_temp_c()

            if gb >= 0:
                self.gpu_samples.append(gb)
            self.nvme_mb_s.append(max(0.0, mb_s))
            if gtt >= 0:
                self.gtt_samples.append(gtt)
            if mem >= 0:
                self.mem_samples.append(mem)
                if mem < self.min_mem_gib:
                    self._low_mem_streak += 1
                    if self._low_mem_streak >= 3:
                        self.abort_event.set()
                else:
                    self._low_mem_streak = 0
            if tmp >= 0:
                self.temp_samples.append(tmp)

    def summary(self) -> dict:
        def p95(xs: list[float] | list[int]) -> float:
            if not xs:
                return 0.0
            s = sorted(xs)
            return round(float(s[min(len(s) - 1, int(len(s) * 0.95))]), 1)

        total_gib = ((self.end_sectors - self.start_sectors) * 512.0) / (1024.0 ** 3)
        return {
            "gpu_busy_mean_pct": round(statistics.mean(self.gpu_samples), 1) if self.gpu_samples else 0.0,
            "gpu_busy_p95_pct": p95(self.gpu_samples),
            "nvme_mb_s_mean": round(statistics.mean(self.nvme_mb_s), 1) if self.nvme_mb_s else 0.0,
            "nvme_mb_s_peak": round(max(self.nvme_mb_s), 1) if self.nvme_mb_s else 0.0,
            "nvme_read_gib": round(max(0.0, total_gib), 2),
            "nvme_temp_max_c": round(max(self.temp_samples), 1) if self.temp_samples else -1.0,
            "gtt_max_gib": round(max(self.gtt_samples), 2) if self.gtt_samples else -1.0,
            "mem_avail_min_gib": round(min(self.mem_samples), 2) if self.mem_samples else -1.0,
        }


def post_json(path: str, body: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def stream_chat(prompt: str, max_tokens: int, temperature: float = 0.0,
                seed: int = 42, thinking: bool = False) -> dict:
    body = {
        "model": MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if not thinking:
        body["chat_template_kwargs"] = {"thinking": False}
    req = urllib.request.Request(
        f"{BASE_URL}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    first_tok_t = None
    last_t = None
    itls_ms = []
    usage = {}
    text_parts = []
    with urllib.request.urlopen(req, timeout=300) as r:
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
                txt = delta.get("content") or delta.get("reasoning_content") or ""
                if txt:
                    now = time.perf_counter()
                    if first_tok_t is None:
                        first_tok_t = now
                    else:
                        itls_ms.append((now - last_t) * 1000.0)
                    last_t = now
                    text_parts.append(txt)
    t1 = time.perf_counter()
    full_text = "".join(text_parts)
    ptok = usage.get("prompt_tokens", 0)
    ctok = usage.get("completion_tokens", 0)
    ttft_ms = ((first_tok_t - t0) * 1000.0) if first_tok_t else (t1 - t0) * 1000.0
    dec_s = (t1 - first_tok_t) if first_tok_t and t1 > first_tok_t else 0.0
    itls_sorted = sorted(itls_ms)

    def pct(p: float) -> float:
        if not itls_sorted:
            return 0.0
        idx = min(len(itls_sorted) - 1, int(len(itls_sorted) * p))
        return round(itls_sorted[idx], 1)

    return {
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "wall_s": round(t1 - t0, 3),
        "ttft_ms": round(ttft_ms, 1),
        "prefill_tps": round(ptok / (ttft_ms / 1000.0), 1) if ttft_ms > 0 else 0.0,
        "decode_tps": round((ctok - 1) / dec_s, 2) if dec_s > 0 and ctok > 1 else 0.0,
        "itl_p50_ms": pct(0.50),
        "itl_p95_ms": pct(0.95),
        "itl_p99_ms": pct(0.99),
        "itl_max_ms": round(max(itls_ms), 1) if itls_ms else 0.0,
        "text_head": full_text[:140],
        "text_sha256": hashlib.sha256(full_text.encode("utf-8")).hexdigest()[:16],
        "text_len": len(full_text),
    }


def make_unique_prompt(target_tokens: int, nonce: str) -> str:
    def build(n_lines: int) -> str:
        lines = [
            f"Registo {i:05d} ({nonce}) do caderno tecnico. Lote {i} prateleira {i % 40} "
            f"armazem norte referencia {(i * 37) % 997:03d} sem precos."
            for i in range(n_lines)
        ]
        return (
            f"Audit {nonce} target={target_tokens}\n"
            + "\n".join(lines)
            + "\n\nResume este caderno numa unica frase curta. Responde apenas com a frase."
        )
    lo, hi = 10, max(100, target_tokens // 15)
    best_n, best_err = lo, 10**9
    for _ in range(12):
        mid = (lo + hi) // 2
        n = len(post_json("/tokenize", {"content": build(mid)}, 60)["tokens"])
        err = abs(n - target_tokens)
        if err < best_err:
            best_err, best_n = err, mid
        if n < target_tokens:
            lo = mid + 1
        else:
            hi = mid - 1
    return build(best_n)


def parse_log_tail(log_path: Path, start_pos: int) -> tuple[int, list[dict]]:
    data = log_path.read_text(errors="replace")
    sub = data[start_pos:]
    intervals = []
    for line in sub.splitlines():
        if "expert cache interval:" in line:
            m = re.search(
                r"([\d.]+)% route hits, ([\d.]+) MiB read/token \(([\d.]+)% prefetched\), "
                r"([\d.]+) ms host wait/token \(([\d.]+) routes, ([\d.]+) reads",
                line,
            )
            if m:
                intervals.append({
                    "hits_pct": float(m.group(1)),
                    "mib_tok": float(m.group(2)),
                    "pf_pct": float(m.group(3)),
                    "wait_ms": float(m.group(4)),
                    "routes_ms": float(m.group(5)),
                    "reads_ms": float(m.group(6)),
                })
    return len(data), intervals


def parse_cache_totals(log_path: Path) -> dict:
    txt = log_path.read_text(errors="replace")
    out = {}
    for line in txt.splitlines():
        if "expert cache total:" in line:
            m = re.search(
                r"([\d.]+)% route hits, ([\d.]+) MiB read/token, ([\d.]+) ms host wait/token "
                r"\(([\d.]+) routes, ([\d.]+) reads\), ([\d.]+) GiB allocated, "
                r"([\d.]+) GiB prefetched \(([\d.]+) GiB dropped\)",
                line,
            )
            if m:
                out.update({
                    "route_hits_pct": float(m.group(1)),
                    "mib_read_tok": float(m.group(2)),
                    "wait_ms_tok": float(m.group(3)),
                    "routes_ms_tok": float(m.group(4)),
                    "reads_ms_tok": float(m.group(5)),
                    "alloc_gib": float(m.group(6)),
                    "prefetched_gib": float(m.group(7)),
                    "dropped_gib": float(m.group(8)),
                })
        elif "expert reads:" in line:
            m = re.search(r"(\d+) direct, (\d+) buffered", line)
            if m:
                out["direct_reads"] = int(m.group(1))
                out["buffered_reads"] = int(m.group(2))
    return out


def start_server(arm: str, extra_env: dict[str, str]) -> tuple[subprocess.Popen, Path]:
    arm_dir = BDIR / arm
    arm_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = arm_dir / "cache-disk"
    cache_dir.mkdir(exist_ok=True)
    log_path = arm_dir / "server.log"
    env = os.environ.copy()
    env.update(BASE_ENV)
    env.update(extra_env)
    cmd = [
        BIN, "serve", "--host", "127.0.0.1", "--port", str(PORT), "llm",
        "--model", MODEL,
        "--mmproj", MMPROJ,
        "--speculative", "dspark",
        "--dspark-model", DRAFT,
        "--context", "131072",
        "--sessions", "3",
        "--max-tokens", "32768",
        "--reasoning-budget", "8192",
        "--expert-cache-bytes", "85899345920",
        "--cache-ram-reserve-bytes", "10737418240",
        "--cache-disk", str(cache_dir),
        "--cache-disk-bytes", "8589934592",
        "--temperature", "1.0",
        "--top-p", "1.0",
        "--top-k", "0",
        "--served-model-name", MODEL_NAME,
    ]
    fh = log_path.open("w")
    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 240:
        if proc.poll() is not None:
            raise RuntimeError(f"Server exited early ({proc.returncode}); check {log_path}")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/ready", timeout=2) as r:
                if r.status == 200:
                    print(
                        f"[{arm}] ready in {time.perf_counter()-t0:.1f}s | nvme={nvme_temp_c():.1f}C "
                        f"| gtt={gtt_used_gib():.2f} GiB | mem_avail={mem_avail_gib():.2f} GiB",
                        flush=True,
                    )
                    return proc, log_path
        except Exception:
            time.sleep(1.0)
    proc.terminate()
    raise RuntimeError(f"Server timed out waiting for /ready ({arm})")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    time.sleep(2.5)


def check_abort(abort_event: threading.Event, arm: str, phase: str) -> None:
    if abort_event.is_set():
        raise RuntimeError(f"SAFETY ABORT in {arm}/{phase}: MemAvailable < 3.0 GiB")


def run_arm(arm: str, extra_env: dict[str, str], nonce_prefix: str) -> dict:
    proc, log_path = start_server(arm, extra_env)
    abort_event = threading.Event()
    res: dict = {
        "arm": arm,
        "env": extra_env,
        "nvme_start_c": nvme_temp_c(),
        "gtt_start_gib": round(gtt_used_gib(), 2),
        "mem_start_gib": round(mem_avail_gib(), 2),
    }
    try:
        pos = len(log_path.read_text(errors="replace"))

        # 1. Quality gate + warm solo code_t0
        with PhaseTelemetry(abort_event) as tel:
            q_bat = stream_chat(
                "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
                "How much does the ball cost? Give the exact dollar amount.",
                max_tokens=128, temperature=0.0, seed=42, thinking=True,
            )
            c_cold = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, seed=42, thinking=False)
            c_w1 = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, seed=42, thinking=False)
            c_w2 = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, seed=42, thinking=False)
        check_abort(abort_event, arm, "solo_warm")
        pos, iv_warm = parse_log_tail(log_path, pos)
        res["quality_bat"] = {
            "pass_005": ("0.05" in q_bat["text_head"] or "5 cents" in q_bat["text_head"].lower()),
            "sha256": q_bat["text_sha256"],
            "head": q_bat["text_head"],
        }
        res["solo_warm"] = {
            "cold_tps": c_cold["decode_tps"],
            "warm1_tps": c_w1["decode_tps"],
            "warm2_tps": c_w2["decode_tps"],
            "cold_sha256": c_cold["text_sha256"],
            "warm1_sha256": c_w1["text_sha256"],
            "warm2_sha256": c_w2["text_sha256"],
            "intervals": iv_warm,
            "telemetry": tel.summary(),
        }
        print(
            f"  [{arm}] warm code_t0: cold={c_cold['decode_tps']} w1={c_w1['decode_tps']} "
            f"w2={c_w2['decode_tps']} tok/s | sha={c_w2['text_sha256']} | bat_ok={res['quality_bat']['pass_005']} "
            f"| tel={tel.summary()}",
            flush=True,
        )

        # 2. Multi-session concurrent decode (bw=2 and bw=3)
        with PhaseTelemetry(abort_event) as tel2:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                f1 = ex.submit(stream_chat, DEC_PEER_A, 200, 0.0, 11, False)
                f2 = ex.submit(stream_chat, DEC_PEER_B, 200, 0.0, 12, False)
                r1, r2 = f1.result(), f2.result()
        check_abort(abort_event, arm, "bw2")
        res["bw2"] = {
            "s1_tps": r1["decode_tps"], "s2_tps": r2["decode_tps"],
            "agg_tps": round(r1["decode_tps"] + r2["decode_tps"], 2),
            "s1_sha256": r1["text_sha256"], "s2_sha256": r2["text_sha256"],
            "telemetry": tel2.summary(),
        }

        with PhaseTelemetry(abort_event) as tel3:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                f1 = ex.submit(stream_chat, DEC_PEER_A, 200, 0.0, 21, False)
                f2 = ex.submit(stream_chat, DEC_PEER_B, 200, 0.0, 22, False)
                f3 = ex.submit(stream_chat, DEC_PEER_C, 200, 0.0, 23, False)
                r1, r2, r3 = f1.result(), f2.result(), f3.result()
        check_abort(abort_event, arm, "bw3")
        pos, _ = parse_log_tail(log_path, pos)
        res["bw3"] = {
            "s1_tps": r1["decode_tps"], "s2_tps": r2["decode_tps"], "s3_tps": r3["decode_tps"],
            "agg_tps": round(r1["decode_tps"] + r2["decode_tps"] + r3["decode_tps"], 2),
            "s1_sha256": r1["text_sha256"], "s2_sha256": r2["text_sha256"], "s3_sha256": r3["text_sha256"],
            "telemetry": tel3.summary(),
        }
        print(
            f"  [{arm}] bw2 agg={res['bw2']['agg_tps']} | bw3 agg={res['bw3']['agg_tps']} tok/s "
            f"| bw3_gpu={tel3.summary()['gpu_busy_mean_pct']}% nvme={tel3.summary()['nvme_mb_s_mean']}MB/s",
            flush=True,
        )

        # 3. Cold solo wide prefill (16k then 64k) + post-prefill decode
        p16 = make_unique_prompt(16384, f"{nonce_prefix}-16k")
        pos = len(log_path.read_text(errors="replace"))
        with PhaseTelemetry(abort_event) as tel16:
            r16 = stream_chat(p16, max_tokens=160, temperature=0.0, seed=42, thinking=False)
        check_abort(abort_event, arm, "prefill_16k")
        pos, iv16 = parse_log_tail(log_path, pos)
        res["prefill_16k"] = {
            "ptok": r16["prompt_tokens"], "ttft_ms": r16["ttft_ms"],
            "prefill_tps": r16["prefill_tps"], "post_decode_tps": r16["decode_tps"],
            "intervals": iv16, "telemetry": tel16.summary(),
        }
        print(
            f"  [{arm}] 16k cold: prefill={r16['prefill_tps']} tok/s | post_dec={r16['decode_tps']} tok/s "
            f"| tel={tel16.summary()} | tail={iv16[-1] if iv16 else {}}",
            flush=True,
        )

        p64 = make_unique_prompt(65536, f"{nonce_prefix}-64k")
        pos = len(log_path.read_text(errors="replace"))
        with PhaseTelemetry(abort_event) as tel64:
            r64 = stream_chat(p64, max_tokens=160, temperature=0.0, seed=42, thinking=False)
        check_abort(abort_event, arm, "prefill_64k")
        pos, iv64 = parse_log_tail(log_path, pos)
        res["prefill_64k"] = {
            "ptok": r64["prompt_tokens"], "ttft_ms": r64["ttft_ms"],
            "prefill_tps": r64["prefill_tps"], "post_decode_tps": r64["decode_tps"],
            "intervals": iv64, "telemetry": tel64.summary(),
        }
        print(
            f"  [{arm}] 64k cold: prefill={r64['prefill_tps']} tok/s | post_dec={r64['decode_tps']} tok/s "
            f"| tel={tel64.summary()} | tail={iv64[-1] if iv64 else {}}",
            flush=True,
        )

        # 4. Mixed concurrency: 2 decode peers start, 0.5s later a unique 8k prefill arrives
        pmix = make_unique_prompt(8192, f"{nonce_prefix}-mix8k")
        pos = len(log_path.read_text(errors="replace"))
        with PhaseTelemetry(abort_event) as telm:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                fd1 = ex.submit(stream_chat, DEC_PEER_A, 320, 0.0, 31, False)
                fd2 = ex.submit(stream_chat, DEC_PEER_B, 320, 0.0, 32, False)
                time.sleep(0.5)
                fp = ex.submit(stream_chat, pmix, 48, 0.0, 33, False)
                rd1, rd2, rp = fd1.result(), fd2.result(), fp.result()
        check_abort(abort_event, arm, "mixed")
        pos, ivmix = parse_log_tail(log_path, pos)
        res["mixed_2dec_1pref8k"] = {
            "dec1": {"tps": rd1["decode_tps"], "p50": rd1["itl_p50_ms"], "p99": rd1["itl_p99_ms"], "max_stall_ms": rd1["itl_max_ms"]},
            "dec2": {"tps": rd2["decode_tps"], "p50": rd2["itl_p50_ms"], "p99": rd2["itl_p99_ms"], "max_stall_ms": rd2["itl_max_ms"]},
            "prefill": {"ptok": rp["prompt_tokens"], "ttft_ms": rp["ttft_ms"], "prefill_tps": rp["prefill_tps"]},
            "max_stall_ms": max(rd1["itl_max_ms"], rd2["itl_max_ms"]),
            "intervals": ivmix,
            "telemetry": telm.summary(),
        }
        print(
            f"  [{arm}] mixed 2dec+8k: dec1={rd1['decode_tps']} ({rd1['itl_max_ms']}ms) "
            f"dec2={rd2['decode_tps']} ({rd2['itl_max_ms']}ms) | pref8k={rp['prefill_tps']} tok/s "
            f"| tel={telm.summary()}",
            flush=True,
        )
        res["nvme_end_c"] = nvme_temp_c()
        res["gtt_end_gib"] = round(gtt_used_gib(), 2)
        res["mem_end_gib"] = round(mem_avail_gib(), 2)
    finally:
        stop_server(proc)
        res["cache_totals"] = parse_cache_totals(log_path)
    return res


def main() -> None:
    steal_env = {"DS41_STEAL_CAP_GIB": "3"}
    combo_env = {
        "DS41_STEAL_CAP_GIB": "3",
        "DS41_PREDICT_ALL_WIDE": "1",
        "DS41_PF_SLOTS": "32",
        "DS41_PF_ORDER_FREQ": "1",
        "DS41_GEMV_WIDE_S4": "1",
    }
    arms = [
        ("D1_steal3", steal_env, "d1"),
        ("D2_combo", combo_env, "d2"),
        ("D3_combo", combo_env, "d3"),
        ("D4_steal3", steal_env, "d4"),
    ]
    summary = []
    for name, env, nonce in arms:
        print(f"\n==================== {name} ====================", flush=True)
        r = run_arm(name, env, f"s47-{nonce}-{int(time.time())}")
        summary.append(r)
        (BDIR / f"result_{name}.json").write_text(json.dumps(r, indent=2))
        time.sleep(5.0)

    (BDIR / "e2e_step47_abba.json").write_text(json.dumps(summary, indent=2))
    print("\n=== STEP 47 ABBA COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
