#!/usr/bin/env python3
"""Unprofiled isolated :8011 E2E A/B harness for Step 46 (Top 3 experiments).

Separates:
  1. Warm solo decode (code_t0 x2) + quality gate (bat/ball)
  2. Cold solo wide prefill (16k + 64k, cached_tokens=0) + post-prefill decode
  3. Mixed concurrency (2 concurrent decode SSE streams + 1 incoming 16k prefill):
     measures decode p50/p95/p99/max ITL stall, aggregate decode tok/s, prefill TTFT
  4. Multi-session concurrent decode (bw=2 and bw=3 aggregate tok/s)
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BDIR = Path("<work-root>/bench-ds41-opt-20261221")
BIN = "<engine-tree>/build/release/gufo"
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


def mem_avail_gib() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / (1024.0 * 1024.0)
    return -1.0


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
    chunks = 0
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
                    chunks += 1
                    text_parts.append(txt)
    t1 = time.perf_counter()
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
        "text_head": "".join(text_parts)[:120],
    }


def make_unique_prompt(target_tokens: int, nonce: str) -> str:
    # ~35 tokens/line -> binary search exact token count once per length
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


def parse_log_tail(log_path: Path, start_pos: int) -> tuple[int, list[dict], list[str]]:
    data = log_path.read_text(errors="replace")
    sub = data[start_pos:]
    intervals = []
    completed = []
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
        elif "event=completed" in line and "chat/completions" in line:
            completed.append(line.strip())
    return len(data), intervals, completed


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
                    print(f"[{arm}] ready in {time.perf_counter()-t0:.1f}s | nvme={nvme_temp_c():.1f}C | mem={mem_avail_gib():.2f} GiB", flush=True)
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
    time.sleep(2.0)


def run_arm(arm: str, extra_env: dict[str, str], nonce_prefix: str) -> dict:
    proc, log_path = start_server(arm, extra_env)
    res = {"arm": arm, "env": extra_env, "nvme_start_c": nvme_temp_c(), "mem_start_gib": round(mem_avail_gib(), 2)}
    try:
        pos = len(log_path.read_text(errors="replace"))

        # 1. Quality gate + warm solo code_t0
        q_bat = stream_chat(
            "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
            "How much does the ball cost? Give the exact dollar amount.",
            max_tokens=128, temperature=0.0, thinking=True,
        )
        res["quality_bat"] = q_bat["text_head"]

        c_cold = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, thinking=False)
        c_w1 = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, thinking=False)
        c_w2 = stream_chat(CODE_T0, max_tokens=220, temperature=0.0, thinking=False)
        pos, iv_warm, _ = parse_log_tail(log_path, pos)
        res["solo_warm"] = {
            "cold_tps": c_cold["decode_tps"],
            "warm1_tps": c_w1["decode_tps"],
            "warm2_tps": c_w2["decode_tps"],
            "intervals": iv_warm,
        }
        print(f"  [{arm}] warm code_t0: cold={c_cold['decode_tps']} w1={c_w1['decode_tps']} w2={c_w2['decode_tps']} tok/s | bat={q_bat['text_head'][:45]!r}", flush=True)

        # 2. Multi-session concurrent decode (bw=2 and bw=3)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            f1 = ex.submit(stream_chat, DEC_PEER_A, 200, 0.0, 11, False)
            f2 = ex.submit(stream_chat, DEC_PEER_B, 200, 0.0, 12, False)
            r1, r2 = f1.result(), f2.result()
        res["bw2"] = {
            "s1_tps": r1["decode_tps"], "s2_tps": r2["decode_tps"],
            "agg_tps": round(r1["decode_tps"] + r2["decode_tps"], 2),
        }
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            f1 = ex.submit(stream_chat, DEC_PEER_A, 200, 0.0, 21, False)
            f2 = ex.submit(stream_chat, DEC_PEER_B, 200, 0.0, 22, False)
            f3 = ex.submit(stream_chat, DEC_PEER_C, 200, 0.0, 23, False)
            r1, r2, r3 = f1.result(), f2.result(), f3.result()
        res["bw3"] = {
            "s1_tps": r1["decode_tps"], "s2_tps": r2["decode_tps"], "s3_tps": r3["decode_tps"],
            "agg_tps": round(r1["decode_tps"] + r2["decode_tps"] + r3["decode_tps"], 2),
        }
        pos, _, _ = parse_log_tail(log_path, pos)
        print(f"  [{arm}] bw2 agg={res['bw2']['agg_tps']} | bw3 agg={res['bw3']['agg_tps']} tok/s", flush=True)

        # 3. Cold solo wide prefill (16k then 64k, unique nonces) + post-prefill decode
        p16 = make_unique_prompt(16384, f"{nonce_prefix}-16k")
        pos = len(log_path.read_text(errors="replace"))
        r16 = stream_chat(p16, max_tokens=160, temperature=0.0, thinking=False)
        pos, iv16, _ = parse_log_tail(log_path, pos)
        res["prefill_16k"] = {
            "ptok": r16["prompt_tokens"], "ttft_ms": r16["ttft_ms"],
            "prefill_tps": r16["prefill_tps"], "post_decode_tps": r16["decode_tps"],
            "intervals": iv16,
        }
        print(f"  [{arm}] 16k cold: prefill={r16['prefill_tps']} tok/s (ttft={r16['ttft_ms']/1000:.2f}s) | post_dec={r16['decode_tps']} tok/s | iv={iv16}", flush=True)

        p64 = make_unique_prompt(65536, f"{nonce_prefix}-64k")
        pos = len(log_path.read_text(errors="replace"))
        r64 = stream_chat(p64, max_tokens=160, temperature=0.0, thinking=False)
        pos, iv64, _ = parse_log_tail(log_path, pos)
        res["prefill_64k"] = {
            "ptok": r64["prompt_tokens"], "ttft_ms": r64["ttft_ms"],
            "prefill_tps": r64["prefill_tps"], "post_decode_tps": r64["decode_tps"],
            "intervals": iv64,
        }
        print(f"  [{arm}] 64k cold: prefill={r64['prefill_tps']} tok/s (ttft={r64['ttft_ms']/1000:.2f}s) | post_dec={r64['decode_tps']} tok/s | iv={iv64}", flush=True)

        # 4. Mixed concurrency: 2 decode peers start, 0.5s later a unique 8k prefill arrives
        pmix = make_unique_prompt(8192, f"{nonce_prefix}-mix8k")
        pos = len(log_path.read_text(errors="replace"))
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            fd1 = ex.submit(stream_chat, DEC_PEER_A, 320, 0.0, 31, False)
            fd2 = ex.submit(stream_chat, DEC_PEER_B, 320, 0.0, 32, False)
            time.sleep(0.5)
            fp = ex.submit(stream_chat, pmix, 48, 0.0, 33, False)
            rd1, rd2, rp = fd1.result(), fd2.result(), fp.result()
        pos, ivmix, _ = parse_log_tail(log_path, pos)
        res["mixed_2dec_1pref8k"] = {
            "dec1": {"tps": rd1["decode_tps"], "p50": rd1["itl_p50_ms"], "p99": rd1["itl_p99_ms"], "max_stall_ms": rd1["itl_max_ms"]},
            "dec2": {"tps": rd2["decode_tps"], "p50": rd2["itl_p50_ms"], "p99": rd2["itl_p99_ms"], "max_stall_ms": rd2["itl_max_ms"]},
            "prefill": {"ptok": rp["prompt_tokens"], "ttft_ms": rp["ttft_ms"], "prefill_tps": rp["prefill_tps"]},
            "max_stall_ms": max(rd1["itl_max_ms"], rd2["itl_max_ms"]),
            "intervals": ivmix,
        }
        print(
            f"  [{arm}] mixed 2dec+8k: dec1={rd1['decode_tps']} (max_stall={rd1['itl_max_ms']}ms) "
            f"dec2={rd2['decode_tps']} (max_stall={rd2['itl_max_ms']}ms) | "
            f"pref8k={rp['prefill_tps']} tok/s (ttft={rp['ttft_ms']/1000:.2f}s)",
            flush=True,
        )
        res["nvme_end_c"] = nvme_temp_c()
        res["mem_end_gib"] = round(mem_avail_gib(), 2)
    finally:
        stop_server(proc)
    return res


def main() -> None:
    arms = [
        ("A1_base", {}, "a1"),
        (
            "B1_exp1_3",
            {
                "DS41_PREDICT_ALL_WIDE": "1",
                "DS41_PF_SLOTS": "32",
                "DS41_PF_ORDER_FREQ": "1",
                "DS41_YIELD_BOUNDARIES": "9,14,19",
                "DS41_GEMV_WIDE_S4": "1",
            },
            "b1",
        ),
        (
            "B2_exp1_2_3",
            {
                "DS41_PREDICT_ALL_WIDE": "1",
                "DS41_PF_SLOTS": "32",
                "DS41_PF_ORDER_FREQ": "1",
                "DS41_YIELD_BOUNDARIES": "9,14,19",
                "DS41_GEMV_WIDE_S4": "1",
                "DS41_STEAL_CAP_GIB": "3",
            },
            "b2",
        ),
        ("A2_base", {}, "a2"),
    ]
    if len(sys.argv) > 1:
        wanted = set(sys.argv[1:])
        arms = [a for a in arms if a[0] in wanted]

    summary = []
    for name, env, nonce in arms:
        print(f"\n==================== {name} ====================", flush=True)
        r = run_arm(name, env, f"s46-{nonce}-{int(time.time())}")
        summary.append(r)
        (BDIR / f"result_{name}.json").write_text(json.dumps(r, indent=2))
        time.sleep(5.0)

    (BDIR / "e2e_summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== ALL ARMS COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
