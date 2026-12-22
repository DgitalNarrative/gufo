#!/usr/bin/env python3
"""Step 57B Triage — Active-Streaming HoldWide (DS41_HOLD_WIDE=2)
1 main hypothesis, 2 variants vs Step 48 BASE_cap3 control.
Isolated :8011 ONLY; production :8001 binary untouched.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "<work-root>/bench-ds41-step54-20261222")
import run_step54_common as common  # noqa: E402

BDIR55 = Path("<work-root>/bench-ds41-step55-20261222")
BDIR = Path("<work-root>/bench-ds41-step57b-20261222")
BDIR.mkdir(parents=True, exist_ok=True)
common.BDIR = BDIR

PROD_BIN = "<engine-tree>/build/release/gufo.step48-prod.bak"
CAND_BIN = str(BDIR / "gufo-step57b")
PROMPTS = json.loads((BDIR55 / "heavy_tail_prompts.json").read_text())


def mono_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


def read_nvme_sectors() -> int:
    return int(Path("/sys/block/nvme0n1/stat").read_text().split()[2])


def stream_chat_timed(prompt: str, max_tokens: int, seed: int = 42, thinking: bool = False) -> dict:
    payload = {
        "model": common.MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "top_p": 1.0,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": thinking},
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
    with urllib.request.urlopen(req, timeout=600) as resp:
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
                txt = (delta.get("content") or "") + (delta.get("reasoning_content") or "")
                if txt:
                    tok_ts.append(mono_ns())
                    chunks.append(txt)
    t_end = mono_ns()
    full_text = "".join(chunks)
    gaps_ms = [(tok_ts[i] - tok_ts[i - 1]) / 1e6 for i in range(1, len(tok_ts))]
    ptok = (usage or {}).get("prompt_tokens", 0)
    ctok = (usage or {}).get("completion_tokens", len(tok_ts))
    ttft_ms = (tok_ts[0] - t_req) / 1e6 if tok_ts else (t_end - t_req) / 1e6
    gen_s = (t_end - tok_ts[0]) / 1e9 if tok_ts else 0.0
    dec_tps = (ctok - 1) / gen_s if (ctok > 1 and gen_s > 0) else 0.0
    pref_tps = ptok / (ttft_ms / 1e3) if (ptok and ttft_ms > 0) else 0.0

    def pct(arr: list[float], p: float) -> float:
        if not arr:
            return 0.0
        s = sorted(arr)
        return s[min(len(s) - 1, int(len(s) * p))]

    return {
        "ptok": ptok,
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "wall_ms": round((t_end - t_req) / 1e6, 1),
        "prefill_tps": round(pref_tps, 1),
        "decode_tps": round(dec_tps, 2),
        "p50_ms": round(pct(gaps_ms, 0.50), 1),
        "p95_ms": round(pct(gaps_ms, 0.95), 1),
        "p99_ms": round(pct(gaps_ms, 0.99), 1),
        "max_ms": round(max(gaps_ms) if gaps_ms else 0.0, 1),
        "stalls_ge400": sum(1 for g in gaps_ms if g >= 400.0),
        "tok_ts_ns": tok_ts,
        "t_req_ns": t_req,
        "t_first_ns": tok_ts[0] if tok_ts else t_end,
        "t_end_ns": t_end,
        "sha": hashlib.sha256(full_text.encode("utf-8")).hexdigest()[:16],
        "text": full_text,
        "cjk": bool(common.CJK.search(full_text)),
    }


def start_server(label: str, binary: str, extra_env: dict[str, str], prep_log: Path) -> tuple[subprocess.Popen, Path]:
    subprocess.run(["pkill", "-f", f"--port {common.PORT}"], check=False)
    time.sleep(0.5)
    cdir = BDIR / f"cache_{label}"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    if prep_log.exists():
        prep_log.unlink()

    env = os.environ.copy()
    env.update(common.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"
    env["DS41_PREPARE_LOG"] = str(prep_log)
    env.update(extra_env)
    env["LD_LIBRARY_PATH"] = f"/opt/rocm/lib:{env.get('LD_LIBRARY_PATH', '')}"

    cmd = [
        binary,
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
                    print(f"[{label}] ready in {time.monotonic()-t0:.1f}s", flush=True)
                    return proc, log_path
        except Exception:
            pass
        time.sleep(1.0)
    common.stop_server(proc)
    raise RuntimeError(f"[{label}] did not become ready within 240s")


def parse_prep_log(prep_log: Path) -> dict:
    if not prep_log.exists():
        return {}
    lines = prep_log.read_text().splitlines()
    tot_rw = 0.0
    tot_dem = 0.0
    tot_adp = 0.0
    adp_tasks = 0
    adp_taken = 0
    by_layer: dict[int, dict] = {}
    pat = re.compile(
        r"layer=(\d+) tokens=(\d+) misses=(\d+) demands=(\d+) "
        r"adopted_tasks=(\d+) adopted_taken=(\d+) read_wait_ms=([\d.]+) "
        r"demand_mib=([\d.]+) adopted_mib=([\d.]+)"
    )
    for ln in lines:
        m = pat.search(ln)
        if not m:
            continue
        ly = int(m.group(1))
        tok = int(m.group(2))
        if tok < 2000:
            continue
        at = int(m.group(5))
        ak = int(m.group(6))
        rw = float(m.group(7))
        dm = float(m.group(8))
        am = float(m.group(9))
        tot_rw += rw
        tot_dem += dm
        tot_adp += am
        adp_tasks += at
        adp_taken += ak
        d = by_layer.setdefault(ly, {"n": 0, "rw": 0.0, "at": 0, "ak": 0, "dm": 0.0, "am": 0.0})
        d["n"] += 1
        d["rw"] += rw
        d["at"] += at
        d["ak"] += ak
        d["dm"] += dm
        d["am"] += am
    return {
        "n_2k_layers": sum(v["n"] for v in by_layer.values()),
        "total_read_wait_ms": round(tot_rw, 1),
        "total_demand_gib": round(tot_dem / 1024.0, 2),
        "total_adopted_gib": round(tot_adp / 1024.0, 2),
        "prefetch_done_pct": round(100.0 * adp_taken / adp_tasks, 1) if adp_tasks else 0.0,
        "l10_rw_avg_ms": round(by_layer[10]["rw"] / by_layer[10]["n"], 1) if 10 in by_layer else 0.0,
        "l10_done_pct": round(100.0 * by_layer[10]["ak"] / by_layer[10]["at"], 1)
        if (10 in by_layer and by_layer[10]["at"])
        else 0.0,
        "yield_layers_done_pct": {
            str(ly): round(100.0 * by_layer[ly]["ak"] / by_layer[ly]["at"], 1)
            for ly in (4, 8, 10, 12, 16)
            if ly in by_layer and by_layer[ly]["at"] > 0
        },
    }


def overlap_agg_decode_tps(d1: dict, d2: dict, pr: dict) -> dict:
    w0 = pr["t_req_ns"]
    w1 = pr["t_first_ns"]
    dur_s = max(1e-6, (w1 - w0) / 1e9)
    n1 = sum(1 for t in d1["tok_ts_ns"] if w0 <= t <= w1)
    n2 = sum(1 for t in d2["tok_ts_ns"] if w0 <= t <= w1)
    return {
        "overlap_s": round(dur_s, 2),
        "d1_toks": n1,
        "d2_toks": n2,
        "agg_tps": round((n1 + n2) / dur_s, 2),
    }


def run_mix(name: str, prompt: str, dec_tokens: int, prefill_out: int) -> dict:
    s0 = read_nvme_sectors()
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        f1 = ex.submit(stream_chat_timed, common.DEC_PEER_A, dec_tokens, 42, False)
        f2 = ex.submit(stream_chat_timed, common.DEC_PEER_B, dec_tokens, 43, False)
        time.sleep(1.2)
        fp = ex.submit(stream_chat_timed, prompt, prefill_out, 44, False)
        d1, d2, pr = f1.result(), f2.result(), fp.result()
    dt = time.monotonic() - t0
    s1 = read_nvme_sectors()
    nvme_gib = (s1 - s0) * 512.0 / (1024.0 ** 3)
    ov = overlap_agg_decode_tps(d1, d2, pr)
    p99_max = max(d1["p99_ms"], d2["p99_ms"])
    max_stall = max(d1["max_ms"], d2["max_ms"])
    print(
        f"  [{name}] TTFT={pr['ttft_ms']/1000:.2f}s ({pr['prefill_tps']} tok/s) "
        f"| AggDec={ov['agg_tps']} tok/s ({ov['d1_toks']}+{ov['d2_toks']} tok in {ov['overlap_s']}s) "
        f"| p99={p99_max:.0f}ms MaxStall={max_stall:.0f}ms "
        f"| NVMe={nvme_gib:.2f}GiB ({nvme_gib*1024/dt:.0f}MB/s)",
        flush=True,
    )
    # Strip huge timestamp arrays before saving summary
    for x in (d1, d2, pr):
        x.pop("tok_ts_ns", None)
        x.pop("text", None)
    return {
        "prefill": pr,
        "d1": d1,
        "d2": d2,
        "overlap": ov,
        "p99_max_ms": round(p99_max, 1),
        "max_stall_ms": round(max_stall, 1),
        "nvme_gib": round(nvme_gib, 2),
        "wall_s": round(dt, 2),
    }


def run_quality() -> dict:
    bat = stream_chat_timed(common.BAT, 128, seed=42, thinking=False)
    code = stream_chat_timed(common.CODE_T0, 192, seed=42, thinking=False)
    nb = stream_chat_timed(common.NOTEBOOKS, 32, seed=42, thinking=False)
    m18 = stream_chat_timed(common.MUL18, 32, seed=42, thinking=False)
    ok = (
        bat["sha"] == common.STEP50_EXACT_REF["bat"]
        and code["sha"] == common.STEP50_EXACT_REF["code"]
        and "466" in nb["text"]
        and "72" in m18["text"]
        and not any(x["cjk"] for x in (bat, code, nb, m18))
    )
    print(
        f"  [quality] ok={ok} | bat_sha={bat['sha']} (ref={common.STEP50_EXACT_REF['bat']}) "
        f"| code_sha={code['sha']} (ref={common.STEP50_EXACT_REF['code']}) code_tps={code['decode_tps']} "
        f"| nb={nb['text'].strip()!r} mul18={m18['text'].strip()!r}",
        flush=True,
    )
    return {
        "ok": ok,
        "bat_sha": bat["sha"],
        "code_sha": code["sha"],
        "code_tps": code["decode_tps"],
        "nb": nb["text"].strip(),
        "mul18": m18["text"].strip(),
    }


def run_variant(label: str, binary: str, extra_env: dict[str, str]) -> dict:
    print(f"\n==================== {label} ====================", flush=True)
    prep_log = BDIR / f"prepare_{label}.log"
    proc, log_path = start_server(label, binary, extra_env, prep_log)
    try:
        qual = run_quality()
        if prep_log.exists():
            prep_log.unlink()
        mix8 = run_mix(f"{label}_Mix8K", PROMPTS["mix8k"], 320, 100)
        prep8 = parse_prep_log(prep_log)
        if prep_log.exists():
            prep_log.unlink()
        mix16 = run_mix(f"{label}_Mix16K", PROMPTS["mix16k"], 550, 160)
        prep16 = parse_prep_log(prep_log)
    finally:
        common.stop_server(proc)
    cache = common.parse_cache_totals(log_path)
    print(
        f"  [prep8]  rw={prep8.get('total_read_wait_ms')}ms pf_done={prep8.get('prefetch_done_pct')}% "
        f"L10={prep8.get('l10_rw_avg_ms')}ms ({prep8.get('l10_done_pct')}%) yield_done={prep8.get('yield_layers_done_pct')}",
        flush=True,
    )
    print(
        f"  [prep16] rw={prep16.get('total_read_wait_ms')}ms pf_done={prep16.get('prefetch_done_pct')}% "
        f"L10={prep16.get('l10_rw_avg_ms')}ms ({prep16.get('l10_done_pct')}%) yield_done={prep16.get('yield_layers_done_pct')}",
        flush=True,
    )
    return {
        "label": label,
        "extra_env": extra_env,
        "quality": qual,
        "mix8k": mix8,
        "prep8": prep8,
        "mix16k": mix16,
        "prep16": prep16,
        "cache_totals": cache,
    }


def main():
    variants = [
        ("BASE_cap3", PROD_BIN, {}),
        ("V1_HOLD_STREAM_g4", CAND_BIN, {"DS41_HOLD_WIDE": "2"}),
        ("V2_HOLD_STREAM_g10", CAND_BIN, {"DS41_HOLD_WIDE": "2", "DS41_YIELD_GROUPS": "10"}),
    ]
    results = []
    for label, binary, extra_env in variants:
        results.append(run_variant(label, binary, extra_env))
        time.sleep(3.0)

    out = BDIR / "triage_results.json"
    out.write_text(json.dumps(results, indent=2))
    print("\n=== STEP 57B TRIAGE SUMMARY ===", flush=True)
    for r in results:
        m8, m16 = r["mix8k"], r["mix16k"]
        print(
            f"{r['label']:20s} | qual={r['quality']['ok']} code={r['quality']['code_tps']:4.1f} "
            f"| M8: TTFT={m8['prefill']['ttft_ms']/1000:5.2f}s AggDec={m8['overlap']['agg_tps']:5.2f} p99={m8['p99_max_ms']:6.0f} MaxSt={m8['max_stall_ms']:6.0f} NVMe={m8['nvme_gib']:5.2f}G "
            f"| M16: TTFT={m16['prefill']['ttft_ms']/1000:5.2f}s AggDec={m16['overlap']['agg_tps']:5.2f} p99={m16['p99_max_ms']:6.0f} MaxSt={m16['max_stall_ms']:6.0f} NVMe={m16['nvme_gib']:5.2f}G",
            flush=True,
        )


if __name__ == "__main__":
    main()
