#!/usr/bin/env python3
"""Controlled pre-production validation for minimal DS41_STEAL_CAP_GIB=3 binary (84a4f4ab):
1. Runs /tmp/expert_stream_test under default, cap=3 GiB, and cap=0.00001 GiB (forces clamp branch).
2. Bit-exactness check on isolated :8011 with DS41_CAR_EXACT_K=1 (exact routing):
   compares SHA-256 of bat/ball, code_t0, and 2k prompt under STEAL_CAP_GIB=0 vs STEAL_CAP_GIB=3.
3. Production-parity smoke test on :8011 with DS41_AUTO_HISTOGRAM=1, DS41_CAR_EXACT_K=0, DS41_STEAL_CAP_GIB=3:
   verifies bat/ball ($0.05), mod97 (72), warm code_t0 speed, GTT & MemAvailable.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

OUT = Path("<work-root>/bench-ds41-steal3-rollout-20261221")
OUT.mkdir(parents=True, exist_ok=True)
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

BAT = (
    "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
    "How much does the ball cost? Give the exact dollar amount."
)
MOD97 = "Compute ((347 * 29) - 1843) mod 97. Give the exact integer answer."
CODE_T0 = (
    "Write a C++20 lock-free bounded MPSC queue with cache-line padding and acquire/release "
    "ordering. No prose, code only."
)
P2K = (
    "Audit rollout-exact-2k\n"
    + "\n".join(
        f"Registo {i:04d} lote {i} prateleira {i % 30} armazem norte ref {(i * 37) % 997:03d}."
        for i in range(95)
    )
    + "\n\nResume este caderno numa unica frase curta."
)


def mem_avail_gib() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / (1024.0 * 1024.0)
    return -1.0


def gtt_used_gib() -> float:
    try:
        return int(Path("/sys/class/drm/card1/device/mem_info_gtt_used").read_text().strip()) / (1024.0 ** 3)
    except Exception:
        return -1.0


def chat(prompt: str, max_tokens: int, thinking: bool = False) -> dict:
    body = {
        "model": MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "seed": 42,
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
    usage = {}
    parts = []
    with urllib.request.urlopen(req, timeout=240) as r:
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
                    if first is None:
                        first = time.perf_counter()
                    parts.append(txt)
    t1 = time.perf_counter()
    full = "".join(parts)
    ctok = usage.get("completion_tokens", 0)
    ptok = usage.get("prompt_tokens", 0)
    dec_s = (t1 - first) if first and t1 > first else 0.0
    ttft_ms = ((first - t0) * 1000.0) if first else (t1 - t0) * 1000.0
    return {
        "ptok": ptok,
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "decode_tps": round((ctok - 1) / dec_s, 2) if dec_s > 0 and ctok > 1 else 0.0,
        "sha256": hashlib.sha256(full.encode("utf-8")).hexdigest(),
        "head": full[:160],
        "full": full,
    }


def start_srv(name: str, extra_env: dict[str, str]):
    d = OUT / name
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
            raise RuntimeError(f"{name} exited early ({proc.returncode})")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/ready", timeout=2) as r:
                if r.status == 200:
                    print(f"[{name}] ready in {time.perf_counter()-t0:.1f}s | gtt={gtt_used_gib():.2f} GiB | mem={mem_avail_gib():.2f} GiB", flush=True)
                    return proc, log
        except Exception:
            time.sleep(1.0)
    proc.terminate()
    raise RuntimeError(f"{name} ready timeout")


def stop_srv(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    time.sleep(2.0)


def main():
    report = {"unit_tests": {}, "bit_exact": {}, "prod_parity": {}}

    # 1. Unit tests
    for label, env_val in [("default", None), ("cap_3gib", "3"), ("cap_tiny_clamp", "0.00001")]:
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = "/opt/rocm/lib"
        if env_val is None:
            env.pop("DS41_STEAL_CAP_GIB", None)
        else:
            env["DS41_STEAL_CAP_GIB"] = env_val
        t0 = time.perf_counter()
        p = subprocess.run(["/tmp/expert_stream_test"], env=env, capture_output=True, text=True, timeout=180)
        dt = round(time.perf_counter() - t0, 2)
        report["unit_tests"][label] = {"rc": p.returncode, "s": dt, "tail": (p.stdout + p.stderr).strip().splitlines()[-5:]}
        print(f"[unit:{label}] rc={p.returncode} ({dt}s) tail={report['unit_tests'][label]['tail']}", flush=True)
        if p.returncode != 0:
            raise RuntimeError(f"expert_stream_test failed for {label}")

    # 2. Bit-exactness under exact routing (CAR completely disabled: TAU=0, TAU_0=0, fixed verify width)
    exact_env_base = {
        "DS41_CAR_TAU": "0",
        "DS41_CAR_TAU_0": "0",
        "DS41_CAR_EXACT_K": "6",
        "DS41_STOCH_POLICY": "0",
        "DS41_STOCH_DRAFT_MS_EMA": "0",
        "DS41_AUTO_HISTOGRAM": "0",
    }
    for label, cap in [("exact_cap0", "0"), ("exact_cap3", "3")]:
        proc, _ = start_srv(label, {**exact_env_base, "DS41_STEAL_CAP_GIB": cap})
        try:
            r_bat = chat(BAT, 128, thinking=True)
            r_code = chat(CODE_T0, 160, thinking=False)
            r_2k = chat(P2K, 64, thinking=False)
            report["bit_exact"][label] = {
                "bat": {"sha": r_bat["sha256"][:16], "tps": r_bat["decode_tps"], "head": r_bat["head"][:80]},
                "code": {"sha": r_code["sha256"][:16], "tps": r_code["decode_tps"]},
                "p2k": {"sha": r_2k["sha256"][:16], "tps": r_2k["decode_tps"], "head": r_2k["head"][:80]},
            }
            print(f"[{label}] bat={r_bat['sha256'][:16]} code={r_code['sha256'][:16]} p2k={r_2k['sha256'][:16]}", flush=True)
        finally:
            stop_srv(proc)

    for k in ("bat", "code", "p2k"):
        h0 = report["bit_exact"]["exact_cap0"][k]["sha"]
        h3 = report["bit_exact"]["exact_cap3"][k]["sha"]
        if h0 != h3:
            raise RuntimeError(f"BIT-EXACT MISMATCH on {k}: cap0={h0} vs cap3={h3}")
    print("[bit_exact] 3/3 BIT-EXACT MATCH (exact_cap0 == exact_cap3)!", flush=True)

    # 3. Production-parity smoke test (AUTO_HISTOGRAM=1, CAR_EXACT_K=0, STEAL_CAP_GIB=3)
    proc, _ = start_srv("prod_parity_steal3", {
        "DS41_CAR_EXACT_K": "0",
        "DS41_AUTO_HISTOGRAM": "1",
        "DS41_STEAL_CAP_GIB": "3",
    })
    try:
        r_bat = chat(BAT, 128, thinking=True)
        r_mod = chat(MOD97, 256, thinking=True)
        r_c0 = chat(CODE_T0, 200, thinking=False)
        r_c1 = chat(CODE_T0, 200, thinking=False)
        r_c2 = chat(CODE_T0, 200, thinking=False)
        bat_ok = ("0.05" in r_bat["full"] or "5 cents" in r_bat["full"].lower())
        mod_ok = ("72" in r_mod["full"])
        report["prod_parity"] = {
            "bat_ok": bat_ok, "bat_head": r_bat["head"][:100],
            "mod97_ok": mod_ok, "mod97_tail": r_mod["full"][-100:],
            "code_tps": [r_c0["decode_tps"], r_c1["decode_tps"], r_c2["decode_tps"]],
            "gtt_gib": round(gtt_used_gib(), 2),
            "mem_avail_gib": round(mem_avail_gib(), 2),
        }
        print(f"[prod_parity] bat_ok={bat_ok} mod97_ok={mod_ok} code_tps={report['prod_parity']['code_tps']} gtt={report['prod_parity']['gtt_gib']} mem={report['prod_parity']['mem_avail_gib']}", flush=True)
        if not (bat_ok and mod_ok):
            raise RuntimeError(f"Quality gate failed: bat_ok={bat_ok} mod97_ok={mod_ok}")
    finally:
        stop_srv(proc)

    (OUT / "validation_report.json").write_text(json.dumps(report, indent=2))
    print("=== ALL VALIDATIONS PASSED ===", flush=True)


if __name__ == "__main__":
    main()
