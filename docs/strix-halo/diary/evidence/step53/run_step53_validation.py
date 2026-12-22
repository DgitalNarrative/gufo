#!/usr/bin/env python3
"""Step 53 controlled isolated :8011 validation:
  1. A20 baseline       (DS41_STEAL_CAP_GIB=10, DS41_STEAL_CLASS_MAX_PCT=20)
  2. A20_SH             (A20 + scoped replay reclaim 16<n<=256 with Step 52 hard scoring)
  3. A20_SS             (A20 + scoped replay reclaim 16<n<=256 with soft byte-weighted decode scoring)
  4. A15_SS             (cap=10, pct=15 + scoped soft reclaim — combined candidate A)
  5. C10_SS             (cap=10, pct=off + scoped soft reclaim — combined candidate B)

Phases:
  0. Unit tests (step53_reclaim_unit_test, expert_stream_test_step53 x5,
     ds41_attention_test, sched_policy_test)
     + Bit-exactness under exact routing vs Step 50 reference hashes (E0_A20, E1_A20_SH, E2_A20_SS)
     + Needle (KX-44821 5/5 at 8K & 32K) + Quality gates (bat/ball, notebooks, 18*4) on A20_SS.
  1. Repeated mirrored 2x5 controlled matrix (10 arms):
     R1_A20 -> R1_A20_SH -> R1_A20_SS -> R1_A15_SS -> R1_C10_SS ->
     R2_C10_SS -> R2_A15_SS -> R2_A20_SS -> R2_A20_SH -> R2_A20
     recording NVMe peak bandwidth, flagging abnormal SSD dips (<3250 MB/s),
     64K/100K pref+dec, Mix8K/Mix16K MaxStall/p95/p99/dec/pref, per-class hits/misses/
     peak_stolen/NVMe reads/replay recovery/wide reclaim calls, GTT max, MemAvailable min.

Does NOT modify production :8001, its binary, or its launcher.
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
import threading
import time
import urllib.request
from pathlib import Path

BDIR = Path("<work-root>/bench-ds41-step53-20261221")
CAND_BIN = str(BDIR / "gufo.step53-cand")
NEEDLE_DIR = Path("<work-root>/bench-ds41-ctx-20261221-steal3/prompts")
ROOT = "<model-root>/DeepSeek-V4.1-Flash-1214"
MODEL = f"{ROOT}/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf"
DRAFT = f"{ROOT}/DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf"
MMPROJ = f"{ROOT}/mmproj-BF16.gguf"
PORT = 8011
BASE_URL = f"http://127.0.0.1:{PORT}"
MODEL_NAME = "DeepSeek-V4.1-Flash-1214"

STEP50_EXACT_REF = {
    "bat": "478dc95208528a14",
    "code": "f43f87e9e27e6111",
    "p2k": "5bca02c55bbfff80",
    "mix_p4k": "6a6b202779662470",
}

NVME_ANOMALY_MB_S = 3250.0

BASE_ENV = {
    "LD_LIBRARY_PATH": "/opt/rocm/lib"
    + (":" + os.environ["LD_LIBRARY_PATH"] if os.environ.get("LD_LIBRARY_PATH") else ""),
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

BAT = (
    "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
    "How much does the ball cost? Give the exact dollar amount."
)
NOTEBOOKS = (
    "A store starts with 500 notebooks. It sells 137 in the morning, receives a shipment "
    "of 245 at noon, and sells 142 in the afternoon. How many notebooks remain? Give only the final integer."
)
MUL18 = "What is 18 * 4? Give only the final integer."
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
CJK = re.compile(r"[\u4e00-\u9fff]")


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
        return int(Path("/sys/class/drm/card1/device/mem_info_gtt_used").read_text().strip()) / (
            1024.0 ** 3
        )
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
            self.nvme_mb_s.append(
                max(0.0, ((s - prev_s) * 512.0) / (1024.0 * 1024.0) / max(now - prev_t, 1e-3))
            )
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
        peak = round(max(self.nvme_mb_s), 1) if self.nvme_mb_s else 0.0
        return {
            "gpu_mean": round(statistics.mean(self.gpu), 1) if self.gpu else 0.0,
            "nvme_mean_mb_s": round(statistics.mean(self.nvme_mb_s), 1) if self.nvme_mb_s else 0.0,
            "nvme_peak_mb_s": peak,
            "nvme_anomaly": peak > 0.0 and peak < NVME_ANOMALY_MB_S,
            "nvme_read_gib": round(max(0.0, ((self.s1 - self.s0) * 512.0) / (1024.0 ** 3)), 2),
            "temp_max_c": round(max(self.temp), 1) if self.temp else -1.0,
            "gtt_max_gib": round(max(self.gtt), 2) if self.gtt else -1.0,
            "mem_min_gib": round(min(self.mem), 2) if self.mem else -1.0,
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
    itls: list[float] = []
    usage = {}
    parts: list[str] = []
    content_parts: list[str] = []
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
                c = delta.get("content") or ""
                rc = delta.get("reasoning_content") or ""
                txt = c or rc
                if txt:
                    now = time.perf_counter()
                    if first is None:
                        first = now
                    else:
                        itls.append((now - last) * 1000.0)
                    last = now
                    parts.append(txt)
                    if c:
                        content_parts.append(c)
    t1 = time.perf_counter()
    full = "".join(parts)
    content = "".join(content_parts)
    ptok = usage.get("prompt_tokens", 0)
    ctok = usage.get("completion_tokens", 0)
    ttft_ms = ((first - t0) * 1000.0) if first else (t1 - t0) * 1000.0
    dec_s = (t1 - first) if first and t1 > first else 0.0
    s_itls = sorted(itls)

    def pct(p: float) -> float:
        return round(s_itls[min(len(s_itls) - 1, int(len(s_itls) * p))], 1) if s_itls else 0.0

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
        "stalls_top5": sorted([round(x, 1) for x in itls if x >= 500.0], reverse=True)[:5],
        "sha": hashlib.sha256(full.encode("utf-8")).hexdigest()[:16],
        "head": full[:120],
        "full": full,
        "content": content,
    }


def verify_needle(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first_plain = lines[0].strip("`* ") if lines else ""
    code_m = re.search(r"```python\s*(.*?)```", text, re.S)
    code = code_m.group(1) if code_m else ""
    tests: dict[str, bool] = {}
    error = ""
    if not code:
        error = "no python block"
    else:
        ns: dict = {}
        try:
            exec(code, ns, ns)
            fn = ns.get("reconcile_ledger")
            if not callable(fn):
                error = "missing function"
            else:
                cases = {
                    "skip_void": fn([{"amount": 500, "void": True}, {"amount": 300, "void": False}], 2) == 300,
                    "within": fn([{"amount": 1, "void": False}, {"amount": -1, "void": False}], 2) == 0,
                    "over": fn([{"amount": 100, "void": False}, {"amount": -3, "void": False}], 2) == 97,
                    "all_void": fn([{"amount": 5, "void": True}], 2) == 0,
                    "negative": fn([{"amount": -250, "void": False}], 2) == -250,
                }
                tests = {k: bool(v) for k, v in cases.items()}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
    return {
        "first_line": first_plain,
        "id_ok": first_plain == "KX-44821",
        "distractors_absent": "KX-11007" not in text and "KX-22008" not in text,
        "tests_pass": sum(1 for ok in tests.values() if ok),
        "error": error,
        "cjk": bool(CJK.search(text)),
        "pass": first_plain == "KX-44821"
        and "KX-11007" not in text
        and "KX-22008" not in text
        and len(tests) == 5
        and all(tests.values())
        and not CJK.search(text),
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
    out: dict = {"classes": []}
    for line in txt.splitlines():
        if "expert cache total:" in line:
            m = re.search(
                r"([\d.]+)% route hits, ([\d.]+) MiB read/token, ([\d.]+) ms host wait/token "
                r"\(([\d.]+) routes, ([\d.]+) reads\), ([\d.]+) GiB allocated, "
                r"([\d.]+) GiB prefetched \(([\d.]+) GiB dropped\)",
                line,
            )
            if m:
                out.update(
                    {
                        "hits_pct": float(m.group(1)),
                        "mib_tok": float(m.group(2)),
                        "wait_ms": float(m.group(3)),
                        "routes_ms": float(m.group(4)),
                        "reads_ms": float(m.group(5)),
                        "alloc_gib": float(m.group(6)),
                        "pf_gib": float(m.group(7)),
                        "drop_gib": float(m.group(8)),
                    }
                )
        elif "expert reads:" in line:
            m = re.search(r"(\d+) direct, (\d+) buffered", line)
            if m:
                out["direct_reads"] = int(m.group(1))
                out["buffered_reads"] = int(m.group(2))
        elif "expert cache class " in line:
            m = re.search(
                r"expert cache class (\d+) \(([\d.]+) MiB, (\d+)L\): ([\d.]+)% hits \((\d+)/(\d+)\), "
                r"slots=(\d+) own=(\d+) stolen=(\d+) peak_stolen=(\d+), "
                r"reads=(\d+) \(([\d.]+) GiB\), wait=([\d.]+)s uring_io=([\d.]+)s, "
                r"rec_home=(\d+) stolen_new=(\d+) evict_same=(\d+), "
                r"replay\(miss=(\d+) rec=(\d+) stN=(\d+) evS=(\d+) uring=([\d.]+)ms rcalls=(\d+)\), "
                r"wide\(rcalls=(\d+) rec=(\d+) stN=(\d+) evS=(\d+)\)",
                line,
            )
            if m:
                uses = int(m.group(6))
                hits = int(m.group(5))
                out["classes"].append(
                    {
                        "class": int(m.group(1)),
                        "mib": float(m.group(2)),
                        "layers": int(m.group(3)),
                        "hits_pct": float(m.group(4)),
                        "hits": hits,
                        "uses": uses,
                        "misses": uses - hits,
                        "slots": int(m.group(7)),
                        "own": int(m.group(8)),
                        "stolen": int(m.group(9)),
                        "peak_stolen": int(m.group(10)),
                        "direct_reads": int(m.group(11)),
                        "read_gib": float(m.group(12)),
                        "wait_s": float(m.group(13)),
                        "uring_io_s": float(m.group(14)),
                        "rec_home": int(m.group(15)),
                        "stolen_new": int(m.group(16)),
                        "evict_same": int(m.group(17)),
                        "replay_misses": int(m.group(18)),
                        "replay_rec_home": int(m.group(19)),
                        "replay_stolen_new": int(m.group(20)),
                        "replay_evict_same": int(m.group(21)),
                        "replay_uring_ms": float(m.group(22)),
                        "replay_reclaim_calls": int(m.group(23)),
                        "wide_reclaim_calls": int(m.group(24)),
                        "wide_rec_home": int(m.group(25)),
                        "wide_stolen_new": int(m.group(26)),
                        "wide_evict_same": int(m.group(27)),
                    }
                )
    return out


def start_server(arm: str, extra_env: dict[str, str]):
    d = BDIR / arm
    d.mkdir(parents=True, exist_ok=True)
    cdir = d / "cache-disk"
    cdir.mkdir(exist_ok=True)
    log = d / "server.log"
    env = os.environ.copy()
    env.update(BASE_ENV)
    for k in ("DS41_STEAL_CAP_GIB", "DS41_STEAL_CLASS_MAX_PCT", "DS41_REPLAY_RECLAIM"):
        env.pop(k, None)
    env.update(extra_env)
    cmd = [
        CAND_BIN,
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(PORT),
        "llm",
        "--model",
        MODEL,
        "--mmproj",
        MMPROJ,
        "--speculative",
        "dspark",
        "--dspark-model",
        DRAFT,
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
        MODEL_NAME,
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
                    print(
                        f"[{arm}] ready in {time.perf_counter()-t0:.1f}s | env={extra_env} "
                        f"| nvme={nvme_temp_c():.1f}C | gtt={gtt_used_gib():.2f}G | mem={mem_avail_gib():.2f}G",
                        flush=True,
                    )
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
        "dec1_tps": rd1["decode_tps"],
        "dec2_tps": rd2["decode_tps"],
        "dec_agg_tps": round(rd1["decode_tps"] + rd2["decode_tps"], 2),
        "p95_ms": max(rd1["p95"], rd2["p95"]),
        "p99_ms": max(rd1["p99"], rd2["p99"]),
        "max_stall_ms": max(rd1["max_ms"], rd2["max_ms"]),
        "stalls_top5": sorted(rd1["stalls_top5"] + rd2["stalls_top5"], reverse=True)[:5],
        "prefill_tps": rp["prefill_tps"],
        "ttft_ms": rp["ttft_ms"],
        "ptok": rp["ptok"],
        "tel": tel.summary(),
    }


def run_phase0_correctness() -> dict:
    out: dict = {"units": {}, "bit_exact": {}, "quality_needle": {}}
    env_base = os.environ.copy()
    env_base["LD_LIBRARY_PATH"] = "/opt/rocm/lib"
    unit_matrix = [
        ("step53_reclaim_unit_test", ["/tmp/step53_reclaim_unit_test"], {}, 0),
        ("expert_stream_default", ["/tmp/expert_stream_test_step53"], {}, 0),
        ("expert_stream_cap10", ["/tmp/expert_stream_test_step53"], {"DS41_STEAL_CAP_GIB": "10"}, 0),
        (
            "expert_stream_cap10_soft",
            ["/tmp/expert_stream_test_step53"],
            {"DS41_STEAL_CAP_GIB": "10", "DS41_REPLAY_RECLAIM": "soft"},
            0,
        ),
        (
            "expert_stream_cap10_hard",
            ["/tmp/expert_stream_test_step53"],
            {"DS41_STEAL_CAP_GIB": "10", "DS41_REPLAY_RECLAIM": "hard"},
            0,
        ),
        (
            "expert_stream_A50_soft",
            ["/tmp/expert_stream_test_step53"],
            {
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "50",
                "DS41_REPLAY_RECLAIM": "soft",
            },
            0,
        ),
        ("ds41_attention_test", ["/tmp/ds41_attention_test"], {}, 0),
        ("sched_policy_test", ["/tmp/sched_policy_test"], {}, 0),
    ]
    for name, cmd, extra, expect_rc in unit_matrix:
        e = env_base.copy()
        for k in ("DS41_STEAL_CAP_GIB", "DS41_STEAL_CLASS_MAX_PCT", "DS41_REPLAY_RECLAIM"):
            e.pop(k, None)
        e.update(extra)
        p = subprocess.run(cmd, env=e, capture_output=True, text=True, timeout=180)
        lines = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip()]
        out["units"][name] = {
            "rc": p.returncode,
            "expect_rc": expect_rc,
            "pass_lines": [ln for ln in lines if ln.startswith("PASS:") or ln.startswith("FAIL:")],
            "tail": lines[-3:],
        }
        print(f"[unit:{name}] rc={p.returncode} (expect={expect_rc})", flush=True)
        if p.returncode != expect_rc:
            raise RuntimeError(f"Unit test failed: {name}\n{p.stdout}\n{p.stderr}")

    # Bit-exactness under exact routing vs Step 50 reference hashes
    exact_env = {
        "DS41_CAR_TAU": "0",
        "DS41_CAR_TAU_0": "0",
        "DS41_CAR_EXACT_K": "6",
        "DS41_STOCH_POLICY": "0",
        "DS41_STOCH_DRAFT_MS_EMA": "0",
        "DS41_AUTO_HISTOGRAM": "0",
    }
    p2k_fixed = (
        "Audit step50-exact-2k\n"
        + "\n".join(
            f"Registo {i:04d} lote {i} prateleira {i % 30} armazem norte ref {(i * 37) % 997:03d}."
            for i in range(95)
        )
        + "\n\nResume este caderno numa unica frase curta."
    )
    p4k_fixed = (
        "Audit step50-exact-mix4k\n"
        + "\n".join(
            f"Registo {i:04d} lote {i} prateleira {i % 30} armazem sul ref {(i * 41) % 997:03d}."
            for i in range(195)
        )
        + "\n\nResume este caderno numa unica frase curta."
    )
    configs = [
        ("E0_A20", {**exact_env, "DS41_STEAL_CAP_GIB": "10", "DS41_STEAL_CLASS_MAX_PCT": "20"}),
        (
            "E1_A20_SH",
            {
                **exact_env,
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "20",
                "DS41_REPLAY_RECLAIM": "hard",
            },
        ),
        (
            "E2_A20_SS",
            {
                **exact_env,
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "20",
                "DS41_REPLAY_RECLAIM": "soft",
            },
        ),
    ]
    for label, env in configs:
        proc, _ = start_server(label, env)
        try:
            rb = stream_chat(BAT, 128, seed=42, thinking=True)
            rc = stream_chat(CODE_T0, 140, seed=42, thinking=False)
            r2 = stream_chat(p2k_fixed, 64, seed=42, thinking=False)
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                fd1 = ex.submit(stream_chat, DEC_PEER_A, 140, 42, False)
                fd2 = ex.submit(stream_chat, DEC_PEER_B, 140, 43, False)
                time.sleep(0.4)
                fp = ex.submit(stream_chat, p4k_fixed, 48, 44, False)
                rd1, rd2, rp = fd1.result(), fd2.result(), fp.result()
            out["bit_exact"][label] = {
                "bat": rb["sha"],
                "code": rc["sha"],
                "p2k": r2["sha"],
                "mix_p4k": rp["sha"],
                "mix_d1": rd1["sha"],
                "mix_d2": rd2["sha"],
                "bat_ok": ("0.05" in rb["full"] or "5 cents" in rb["full"].lower()),
            }
            print(f"[exact:{label}] {out['bit_exact'][label]}", flush=True)
        finally:
            stop_server(proc)

    for label, vals in out["bit_exact"].items():
        if not vals["bat_ok"]:
            raise RuntimeError(f"Quality bat failed in {label}")
        for k, ref_sha in STEP50_EXACT_REF.items():
            if vals[k] != ref_sha:
                raise RuntimeError(
                    f"BIT-EXACT MISMATCH on {label}.{k}: {vals[k]} != Step50 ref {ref_sha}"
                )
    print("[bit_exact] ALL 3 STEP-53 CONFIGS BIT-EXACT VS STEP 50 REFERENCE!", flush=True)

    # Quality + Needle checks (KX-44821 5/5 at 8K & 32K + notebooks + 18*4 + bat) on A20_SS
    proc, _ = start_server(
        "Q0_A20_SS_quality",
        {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft",
        },
    )
    try:
        r_bat = stream_chat(BAT, 128, seed=42, thinking=True)
        r_nb = stream_chat(NOTEBOOKS, 64, seed=42, thinking=False)
        r_mul = stream_chat(MUL18, 64, seed=42, thinking=False)
        qn: dict = {
            "bat_ok": ("0.05" in r_bat["full"] or "5 cents" in r_bat["full"].lower()),
            "notebooks_ok": "466" in r_nb["full"],
            "mul18_ok": "72" in r_mul["full"],
            "needles": {},
        }
        for sz in ("8192", "32768"):
            pfile = NEEDLE_DIR / f"quality-{sz}.txt"
            rn = stream_chat(pfile.read_text(), 256, seed=42, thinking=False)
            ver = verify_needle(rn["content"] or rn["full"])
            qn["needles"][f"quality-{sz}"] = {
                "ptok": rn["ptok"],
                "prefill_tps": rn["prefill_tps"],
                "decode_tps": rn["decode_tps"],
                **ver,
            }
            print(f"[needle:quality-{sz}] {qn['needles'][f'quality-{sz}']}", flush=True)
            if not ver["pass"]:
                raise RuntimeError(f"Needle quality-{sz} FAILED: {ver}")
        if not (qn["bat_ok"] and qn["notebooks_ok"] and qn["mul18_ok"]):
            raise RuntimeError(f"Quality gate FAILED: {qn}")
        out["quality_needle"] = qn
        print("[quality_needle] ALL QUALITY & NEEDLE GATES PASSED (5/5 @ 8K & 32K)!", flush=True)
    finally:
        stop_server(proc)
    return out


def run_workload_arm(arm: str, config_id: str, env: dict[str, str], nonce: str) -> dict:
    print(f"\n==================== {arm} ({config_id}) ====================", flush=True)
    proc, log = start_server(arm, env)
    abort = threading.Event()
    res: dict = {
        "arm": arm,
        "config": config_id,
        "binary": Path(CAND_BIN).name,
        "env": env,
        "nvme_start_c": nvme_temp_c(),
        "mem_start_gib": round(mem_avail_gib(), 2),
        "gtt_start_gib": round(gtt_used_gib(), 2),
    }
    try:
        q = stream_chat(BAT, 128, seed=42, thinking=True)
        res["bat_ok"] = "0.05" in q["full"] or "5 cents" in q["full"].lower()
        res["bat_sha"] = q["sha"]
        if not res["bat_ok"]:
            raise RuntimeError(f"{arm} failed bat/ball quality gate: {q['head']}")

        # 1. 64K cold wide prefill + post-prefill decode
        p64 = make_unique_prompt(65536, f"{nonce}-64k")
        with PhaseTelemetry(abort) as t64:
            r64 = stream_chat(p64, 160, seed=42, thinking=False)
        if abort.is_set():
            raise RuntimeError(f"SAFETY ABORT in {arm}/64k")
        res["c64k"] = {
            "ptok": r64["ptok"],
            "ttft_ms": r64["ttft_ms"],
            "prefill_tps": r64["prefill_tps"],
            "decode_tps": r64["decode_tps"],
            "tel": t64.summary(),
        }
        print(
            f"  [{arm}] 64k: pref={r64['prefill_tps']} dec={r64['decode_tps']} | tel={t64.summary()}",
            flush=True,
        )

        # 2. 100K cold wide prefill + post-prefill decode
        p100 = make_unique_prompt(100000, f"{nonce}-100k")
        with PhaseTelemetry(abort) as t100:
            r100 = stream_chat(p100, 160, seed=42, thinking=False)
        if abort.is_set():
            raise RuntimeError(f"SAFETY ABORT in {arm}/100k")
        res["c100k"] = {
            "ptok": r100["ptok"],
            "ttft_ms": r100["ttft_ms"],
            "prefill_tps": r100["prefill_tps"],
            "decode_tps": r100["decode_tps"],
            "tel": t100.summary(),
        }
        print(
            f"  [{arm}] 100k: pref={r100['prefill_tps']} dec={r100['decode_tps']} | tel={t100.summary()}",
            flush=True,
        )

        # 3. Mix8K (2-decode + 8K prefill)
        p8 = make_unique_prompt(8192, f"{nonce}-mix8k")
        res["mix8k"] = run_mixed(p8, 280, 100, abort)
        print(
            f"  [{arm}] mix8k: stall={res['mix8k']['max_stall_ms']}ms "
            f"p95={res['mix8k']['p95_ms']}ms p99={res['mix8k']['p99_ms']}ms "
            f"dec={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']} "
            f"tel={res['mix8k']['tel']}",
            flush=True,
        )

        # 4. Mix16K (2-decode + 16K prefill)
        p16 = make_unique_prompt(16384, f"{nonce}-mix16k")
        res["mix16k"] = run_mixed(p16, 400, 200, abort)
        print(
            f"  [{arm}] mix16k: stall={res['mix16k']['max_stall_ms']}ms "
            f"p95={res['mix16k']['p95_ms']}ms p99={res['mix16k']['p99_ms']}ms "
            f"dec={res['mix16k']['dec_agg_tps']} pref={res['mix16k']['prefill_tps']} "
            f"tel={res['mix16k']['tel']}",
            flush=True,
        )

        anomalies = [
            ph
            for ph in ("c64k", "c100k", "mix8k", "mix16k")
            if res[ph]["tel"].get("nvme_anomaly")
        ]
        res["nvme_anomaly_phases"] = anomalies
        if anomalies:
            print(f"  [{arm}] WARNING: NVMe peak anomaly (<{NVME_ANOMALY_MB_S} MB/s) in {anomalies}!", flush=True)
        res["nvme_end_c"] = nvme_temp_c()
        res["mem_end_gib"] = round(mem_avail_gib(), 2)
        res["gtt_end_gib"] = round(gtt_used_gib(), 2)
    finally:
        stop_server(proc)
        res["cache_totals"] = parse_cache_totals(log)
        classes = res["cache_totals"].get("classes", [])
        wide_rcalls = sum(c["wide_reclaim_calls"] for c in classes)
        rep_rcalls = sum(c["replay_reclaim_calls"] for c in classes)
        c6 = next((c for c in classes if c["class"] == 6), None)
        if c6:
            print(
                f"  [{arm}] cls6: hits={c6['hits_pct']}% end_st={c6['stolen']} "
                f"peak_st={c6['peak_stolen']} replay(miss={c6['replay_misses']} "
                f"rec={c6['replay_rec_home']} evS={c6['replay_evict_same']} "
                f"uring={c6['replay_uring_ms']}ms) | total_rcalls(replay={rep_rcalls}, wide={wide_rcalls})",
                flush=True,
            )
    (BDIR / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
    return res


def main():
    report: dict = {}
    report["phase0_correctness"] = run_phase0_correctness()
    (BDIR / "phase0_correctness.json").write_text(
        json.dumps(report["phase0_correctness"], indent=2)
    )

    cfgs = {
        "A20": {"DS41_STEAL_CAP_GIB": "10", "DS41_STEAL_CLASS_MAX_PCT": "20"},
        "A20_SH": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "hard",
        },
        "A20_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "A15_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "15",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "C10_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_REPLAY_RECLAIM": "soft",
        },
    }
    schedule = [
        ("R1_A20", "A20"),
        ("R1_A20_SH", "A20_SH"),
        ("R1_A20_SS", "A20_SS"),
        ("R1_A15_SS", "A15_SS"),
        ("R1_C10_SS", "C10_SS"),
        ("R2_C10_SS", "C10_SS"),
        ("R2_A15_SS", "A15_SS"),
        ("R2_A20_SS", "A20_SS"),
        ("R2_A20_SH", "A20_SH"),
        ("R2_A20", "A20"),
    ]
    matrix = []
    for arm, cid in schedule:
        r = run_workload_arm(arm, cid, cfgs[cid], f"s53-{arm}-{int(time.time())}")
        matrix.append(r)
        time.sleep(3.5)

    report["matrix"] = matrix
    (BDIR / "step53_full_summary.json").write_text(json.dumps(report, indent=2))
    print("\n=== STEP 53 FULL VALIDATION COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
