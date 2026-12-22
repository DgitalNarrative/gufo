#!/usr/bin/env python3
"""Step 49 isolated :8011 experiments (zero extra NVMe):
  Mode 'yield': Cost-weighted yield splits WITH L29 preserved (all STEAL_CAP_GIB=3):
    Y0_def  (default 9,19,29)
    Y1_5grp (9,14,19,29)
    Y2_6grp (9,14,17,19,29)
    Y3_7grp (9,14,16,18,19,29)
    Y4_def  (default 9,19,29 — ABBA closing bracket)
  Workload per arm: bat/ball quality + warm seed + mixed 2dec+8k + mixed 2dec+16k.

  Mode 'cap': DS41_STEAL_CAP_GIB Pareto knee (0, 3, 6, 10 GiB) with winning yield split:
    Tests 64k cold prefill+dec + 100k cold prefill+dec + mixed 2dec+8k.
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

BDIR = Path("<work-root>/bench-ds41-opt-20261221/step49")
BDIR.mkdir(parents=True, exist_ok=True)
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

DEC_PEER_A = (
    "Write a detailed, production-ready C++20 lock-free work-stealing Chase-Lev deque "
    "implementation with memory_order annotations, resize support, and unit tests."
)
DEC_PEER_B = (
    "Write a detailed Rust implementation of an arena-allocated B+ tree with split/merge, "
    "range iteration, and inline comments explaining cache locality trade-offs."
)
BAT = (
    "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
    "How much does the ball cost? Give the exact dollar amount."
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
        return int(Path("/sys/block/nvme0n1/stat").read_text().split()[2])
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
    def __init__(self, abort_event: threading.Event, min_mem_gib: float = 3.0):
        self.abort_event = abort_event
        self.min_mem_gib = min_mem_gib
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.gpu: list[int] = []
        self.nvme_mb_s: list[float] = []
        self.gtt: list[float] = []
        self.mem: list[float] = []
        self.temp: list[float] = []
        self.s0 = 0
        self.s1 = 0
        self._streak = 0

    def __enter__(self):
        self.s0 = nvme_read_sectors()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        self.s1 = nvme_read_sectors()

    def _run(self):
        prev_s = nvme_read_sectors()
        prev_t = time.perf_counter()
        while not self._stop.wait(1.0):
            now = time.perf_counter()
            s = nvme_read_sectors()
            self.nvme_mb_s.append(max(0.0, ((s - prev_s) * 512.0) / (1024.0 * 1024.0) / max(now - prev_t, 1e-3)))
            prev_s, prev_t = s, now
            gb = gpu_busy_pct()
            if gb >= 0:
                self.gpu.append(gb)
            g = gtt_used_gib()
            if g >= 0:
                self.gtt.append(g)
            m = mem_avail_gib()
            if m >= 0:
                self.mem.append(m)
                if m < self.min_mem_gib:
                    self._streak += 1
                    if self._streak >= 3:
                        self.abort_event.set()
                else:
                    self._streak = 0
            t = nvme_temp_c()
            if t >= 0:
                self.temp.append(t)

    def summary(self) -> dict:
        return {
            "gpu_mean": round(statistics.mean(self.gpu), 1) if self.gpu else 0.0,
            "nvme_mean": round(statistics.mean(self.nvme_mb_s), 1) if self.nvme_mb_s else 0.0,
            "nvme_read_gib": round(max(0.0, ((self.s1 - self.s0) * 512.0) / (1024.0 ** 3)), 2),
            "temp_max": round(max(self.temp), 1) if self.temp else -1.0,
            "gtt_max": round(max(self.gtt), 2) if self.gtt else -1.0,
            "mem_min": round(min(self.mem), 2) if self.mem else -1.0,
        }


def post_json(path: str, body: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def stream_chat(prompt: str, max_tokens: int, seed: int = 42, thinking: bool = False) -> dict:
    body = {
        "model": MODEL_NAME,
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
        f"{BASE_URL}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    first = None
    last = None
    itls = []
    usage = {}
    parts = []
    with urllib.request.urlopen(req, timeout=360) as r:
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
                    if first is None:
                        first = now
                    else:
                        itls.append((now - last) * 1000.0)
                    last = now
                    parts.append(txt)
    t1 = time.perf_counter()
    full = "".join(parts)
    ptok = usage.get("prompt_tokens", 0)
    ctok = usage.get("completion_tokens", 0)
    ttft_ms = ((first - t0) * 1000.0) if first else (t1 - t0) * 1000.0
    dec_s = (t1 - first) if first and t1 > first else 0.0
    s_itls = sorted(itls)

    def pct(p: float) -> float:
        return round(s_itls[min(len(s_itls) - 1, int(len(s_itls) * p))], 1) if s_itls else 0.0

    stalls_gt_500 = [round(x, 1) for x in itls if x >= 500.0]
    return {
        "ptok": ptok,
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "prefill_tps": round(ptok / (ttft_ms / 1000.0), 1) if ttft_ms > 0 else 0.0,
        "decode_tps": round((ctok - 1) / dec_s, 2) if dec_s > 0 and ctok > 1 else 0.0,
        "p50": pct(0.50),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "max_ms": round(max(itls), 1) if itls else 0.0,
        "stalls_gt_500": stalls_gt_500,
        "sha": hashlib.sha256(full.encode("utf-8")).hexdigest()[:16],
        "head": full[:120],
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
                    "hits_pct": float(m.group(1)),
                    "mib_tok": float(m.group(2)),
                    "wait_ms": float(m.group(3)),
                    "routes_ms": float(m.group(4)),
                    "reads_ms": float(m.group(5)),
                    "pf_gib": float(m.group(7)),
                    "drop_gib": float(m.group(8)),
                })
    return out


def start_server(arm: str, extra_env: dict[str, str]):
    d = BDIR / arm
    d.mkdir(parents=True, exist_ok=True)
    cdir = d / "cache-disk"
    cdir.mkdir(exist_ok=True)
    log = d / "server.log"
    env = os.environ.copy()
    env.update(BASE_ENV)
    env.update(extra_env)
    cmd = [
        BIN, "serve", "--host", "127.0.0.1", "--port", str(PORT), "llm",
        "--model", MODEL, "--mmproj", MMPROJ,
        "--speculative", "dspark", "--dspark-model", DRAFT,
        "--context", "131072", "--sessions", "3",
        "--max-tokens", "32768", "--reasoning-budget", "8192",
        "--expert-cache-bytes", "85899345920",
        "--cache-ram-reserve-bytes", "10737418240",
        "--cache-disk", str(cdir), "--cache-disk-bytes", "8589934592",
        "--temperature", "1.0", "--top-p", "1.0", "--top-k", "0",
        "--served-model-name", MODEL_NAME,
    ]
    fh = log.open("w")
    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 240:
        if proc.poll() is not None:
            raise RuntimeError(f"{arm} exited early ({proc.returncode})")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/ready", timeout=2) as r:
                if r.status == 200:
                    print(f"[{arm}] ready in {time.perf_counter()-t0:.1f}s | nvme={nvme_temp_c():.1f}C | mem={mem_avail_gib():.2f} GiB", flush=True)
                    return proc, log
        except Exception:
            time.sleep(1.0)
    proc.terminate()
    raise RuntimeError(f"{arm} ready timeout")


def stop_server(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    time.sleep(2.5)


def run_mixed(prompt: str, dec_tokens: int, seed_base: int, abort_event: threading.Event) -> dict:
    with PhaseTelemetry(abort_event) as tel:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            fd1 = ex.submit(stream_chat, DEC_PEER_A, dec_tokens, seed_base + 1, False)
            fd2 = ex.submit(stream_chat, DEC_PEER_B, dec_tokens, seed_base + 2, False)
            time.sleep(0.5)
            fp = ex.submit(stream_chat, prompt, 48, seed_base + 3, False)
            rd1, rd2, rp = fd1.result(), fd2.result(), fp.result()
    if abort_event.is_set():
        raise RuntimeError("SAFETY ABORT: MemAvailable < 3 GiB")
    return {
        "dec1_tps": rd1["decode_tps"], "dec2_tps": rd2["decode_tps"],
        "dec_agg_tps": round(rd1["decode_tps"] + rd2["decode_tps"], 2),
        "p95_ms": max(rd1["p95"], rd2["p95"]),
        "p99_ms": max(rd1["p99"], rd2["p99"]),
        "max_stall_ms": max(rd1["max_ms"], rd2["max_ms"]),
        "stalls_gt_500_cnt": max(len(rd1["stalls_gt_500"]), len(rd2["stalls_gt_500"])),
        "stalls_top3": sorted(rd1["stalls_gt_500"], reverse=True)[:5],
        "prefill_tps": rp["prefill_tps"], "ttft_ms": rp["ttft_ms"], "ptok": rp["ptok"],
        "tel": tel.summary(),
    }


def run_yield_suite():
    arms = [
        ("Y0_def", {"DS41_STEAL_CAP_GIB": "3"}),
        ("Y1_5grp", {"DS41_STEAL_CAP_GIB": "3", "DS41_YIELD_BOUNDARIES": "9,14,19,29"}),
        ("Y2_6grp", {"DS41_STEAL_CAP_GIB": "3", "DS41_YIELD_BOUNDARIES": "9,14,17,19,29"}),
        ("Y3_7grp", {"DS41_STEAL_CAP_GIB": "3", "DS41_YIELD_BOUNDARIES": "9,14,16,18,19,29"}),
        ("Y4_def", {"DS41_STEAL_CAP_GIB": "3"}),
    ]
    results = []
    for arm, env in arms:
        print(f"\n==================== {arm} ====================", flush=True)
        proc, log = start_server(arm, env)
        abort = threading.Event()
        res = {"arm": arm, "env": env}
        try:
            nonce = f"s49y-{arm}-{int(time.time())}"
            q = stream_chat(BAT, 128, seed=42, thinking=True)
            res["bat_ok"] = ("0.05" in q["head"] or "5 cents" in q["head"].lower())
            res["bat_sha"] = q["sha"]
            # Warm cache slightly with 16k prefill (same starting state as Step 46/47 mixed phase)
            p_seed = make_unique_prompt(16384, f"{nonce}-seed16k")
            r_seed = stream_chat(p_seed, 96, seed=42, thinking=False)
            res["seed16k"] = {"prefill_tps": r_seed["prefill_tps"], "decode_tps": r_seed["decode_tps"]}

            p8 = make_unique_prompt(8192, f"{nonce}-mix8k")
            res["mix8k"] = run_mixed(p8, 320, 100, abort)
            print(f"  [{arm}] mix8k: stall={res['mix8k']['max_stall_ms']}ms p99={res['mix8k']['p99_ms']}ms dec_agg={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']} top={res['mix8k']['stalls_top3']} tel={res['mix8k']['tel']}", flush=True)

            p16 = make_unique_prompt(16384, f"{nonce}-mix16k")
            res["mix16k"] = run_mixed(p16, 480, 200, abort)
            print(f"  [{arm}] mix16k: stall={res['mix16k']['max_stall_ms']}ms p99={res['mix16k']['p99_ms']}ms dec_agg={res['mix16k']['dec_agg_tps']} pref={res['mix16k']['prefill_tps']} top={res['mix16k']['stalls_top3']} tel={res['mix16k']['tel']}", flush=True)
        finally:
            stop_server(proc)
            res["cache_totals"] = parse_cache_totals(log)
        results.append(res)
        (BDIR / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
        time.sleep(4.0)
    (BDIR / "yield_summary.json").write_text(json.dumps(results, indent=2))
    print("\n=== YIELD SUITE COMPLETE ===", flush=True)


def run_cap_suite(yield_env: str = ""):
    arms = [
        ("K0_cap0", {}),
        ("K1_cap3", {"DS41_STEAL_CAP_GIB": "3"}),
        ("K2_cap6", {"DS41_STEAL_CAP_GIB": "6"}),
        ("K3_cap10", {"DS41_STEAL_CAP_GIB": "10"}),
    ]
    if yield_env:
        for _, e in arms:
            e["DS41_YIELD_BOUNDARIES"] = yield_env
    results = []
    for arm, env in arms:
        print(f"\n==================== {arm} ====================", flush=True)
        proc, log = start_server(arm, env)
        abort = threading.Event()
        res = {"arm": arm, "env": env}
        try:
            nonce = f"s49k-{arm}-{int(time.time())}"
            q = stream_chat(BAT, 128, seed=42, thinking=True)
            res["bat_ok"] = ("0.05" in q["head"] or "5 cents" in q["head"].lower())
            p64 = make_unique_prompt(65536, f"{nonce}-64k")
            with PhaseTelemetry(abort) as t64:
                r64 = stream_chat(p64, 160, seed=42, thinking=False)
            res["c64k"] = {"prefill_tps": r64["prefill_tps"], "decode_tps": r64["decode_tps"], "tel": t64.summary()}
            print(f"  [{arm}] 64k: pref={r64['prefill_tps']} dec={r64['decode_tps']} tel={t64.summary()}", flush=True)

            p100 = make_unique_prompt(100000, f"{nonce}-100k")
            with PhaseTelemetry(abort) as t100:
                r100 = stream_chat(p100, 160, seed=42, thinking=False)
            res["c100k"] = {"prefill_tps": r100["prefill_tps"], "decode_tps": r100["decode_tps"], "tel": t100.summary()}
            print(f"  [{arm}] 100k: pref={r100['prefill_tps']} dec={r100['decode_tps']} tel={t100.summary()}", flush=True)

            p8 = make_unique_prompt(8192, f"{nonce}-mix8k")
            res["mix8k"] = run_mixed(p8, 320, 300, abort)
            print(f"  [{arm}] mix8k: stall={res['mix8k']['max_stall_ms']}ms dec_agg={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']}", flush=True)
        finally:
            stop_server(proc)
            res["cache_totals"] = parse_cache_totals(log)
        results.append(res)
        (BDIR / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
        time.sleep(4.0)
    (BDIR / "cap_summary.json").write_text(json.dumps(results, indent=2))
    print("\n=== CAP SUITE COMPLETE ===", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "yield"
    if mode == "yield":
        run_yield_suite()
    elif mode == "cap":
        run_cap_suite(sys.argv[2] if len(sys.argv) > 2 else "")
    elif mode == "y5_and_cap":
        # 1. Test balanced 7-group split (9,14,19,24,29,34) on same mix8k+mix16k suite
        arm = "Y5_bal7"
        env = {"DS41_STEAL_CAP_GIB": "3", "DS41_YIELD_BOUNDARIES": "9,14,19,24,29,34"}
        print(f"\n==================== {arm} ====================", flush=True)
        proc, log = start_server(arm, env)
        abort = threading.Event()
        res = {"arm": arm, "env": env}
        try:
            nonce = f"s49y-{arm}-{int(time.time())}"
            q = stream_chat(BAT, 128, seed=42, thinking=True)
            res["bat_ok"] = ("0.05" in q["head"] or "5 cents" in q["head"].lower())
            res["bat_sha"] = q["sha"]
            p_seed = make_unique_prompt(16384, f"{nonce}-seed16k")
            r_seed = stream_chat(p_seed, 96, seed=42, thinking=False)
            res["seed16k"] = {"prefill_tps": r_seed["prefill_tps"], "decode_tps": r_seed["decode_tps"]}
            p8 = make_unique_prompt(8192, f"{nonce}-mix8k")
            res["mix8k"] = run_mixed(p8, 320, 100, abort)
            print(f"  [{arm}] mix8k: stall={res['mix8k']['max_stall_ms']}ms p99={res['mix8k']['p99_ms']}ms dec_agg={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']} top={res['mix8k']['stalls_top3']} tel={res['mix8k']['tel']}", flush=True)
            p16 = make_unique_prompt(16384, f"{nonce}-mix16k")
            res["mix16k"] = run_mixed(p16, 480, 200, abort)
            print(f"  [{arm}] mix16k: stall={res['mix16k']['max_stall_ms']}ms p99={res['mix16k']['p99_ms']}ms dec_agg={res['mix16k']['dec_agg_tps']} pref={res['mix16k']['prefill_tps']} top={res['mix16k']['stalls_top3']} tel={res['mix16k']['tel']}", flush=True)
        finally:
            stop_server(proc)
            res["cache_totals"] = parse_cache_totals(log)
        (BDIR / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
        time.sleep(4.0)
        # 2. Pure 1-variable DS41_STEAL_CAP_GIB Pareto sweep (0, 3, 6, 10 GiB)
        run_cap_suite("")
    else:
        raise SystemExit(f"unknown mode: {mode}")
