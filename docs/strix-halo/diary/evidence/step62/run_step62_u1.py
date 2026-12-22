#!/usr/bin/env python3
"""Step 62 — U1 Prepare host-plan split. Isolated :8011 only.

Baseline arm: Step 48 binary, no split timers.
Instrumented arm: same sources + env-gated DS41_PREPARE_SPLIT.
No rocprof. No DS41_EXPERT_TRACE. Production :8001 stays down until restore.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "<work-root>/bench-ds41-step54-20261222")
import run_step54_common as common  # noqa: E402
sys.path.insert(0, "<work-root>/bench-ds41-step57-20261222")
import run_step57_diag as step57  # noqa: E402

BDIR = Path("<work-root>/bench-ds41-step62-20261222")
BDIR.mkdir(parents=True, exist_ok=True)
PROMPTS = json.loads(
    Path("<work-root>/bench-ds41-step55-20261222/heavy_tail_prompts.json").read_text()
)
REPEATS = 3


def start_server(label: str, binary: str, split_log: Path | None, prep_log: Path):
    subprocess.run(
        ["pkill", "-f", f"gufo.*--port {common.PORT}"], check=False
    )
    time.sleep(0.5)
    cdir = BDIR / f"cache_{label}"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    if prep_log.exists():
        prep_log.unlink()
    if split_log is not None and split_log.exists():
        split_log.unlink()

    env = os.environ.copy()
    env.update(common.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"
    env["DS41_PREPARE_LOG"] = str(prep_log)
    env.pop("DS41_EXPERT_TRACE", None)
    env.pop("DS41_PREPARE_SPLIT", None)
    env.pop("DS41_HOLD_WIDE", None)
    if split_log is not None:
        env["DS41_PREPARE_SPLIT"] = str(split_log)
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
                    print(
                        f"[{label}] ready in {time.monotonic()-t0:.1f}s binary={binary}",
                        flush=True,
                    )
                    return proc, log_path
        except Exception:
            pass
        time.sleep(1.0)
    common.stop_server(proc)
    raise RuntimeError(f"[{label}] did not become ready within 240s")


def run_arm(arm: str, binary: str, instrumented: bool) -> dict:
    runs = []
    for i in range(1, REPEATS + 1):
        label = f"{arm}_r{i}"
        prep = BDIR / f"prepare_{label}.log"
        split = BDIR / f"split_{label}.log" if instrumented else None
        proc, _ = start_server(label, binary, split, prep)
        try:
            warm = step57.stream_chat_timed(common.BAT, 64, seed=42, thinking=False)
            print(
                f"  [{label}] warmup ctok={warm['ctok']} dec={warm['decode_tps']}",
                flush=True,
            )
            mix = step57.run_mixed_diag(
                f"{label}_mix16k", PROMPTS["mix16k"], 400, 200
            )
        finally:
            common.stop_server(proc)
        rec = {
            "label": label,
            "ptok": mix["prefill"]["ptok"],
            "ttft_ms": mix["prefill"]["ttft_ms"],
            "prefill_tps": mix["prefill"]["prefill_tps"],
            "d1_max_ms": mix["d1"]["max_ms"],
            "d2_max_ms": mix["d2"]["max_ms"],
            "prepare_log": str(prep),
            "split_log": str(split) if split else None,
        }
        print(
            f"  [{label}] ptok={rec['ptok']} ttft={rec['ttft_ms']} "
            f"pref={rec['prefill_tps']}",
            flush=True,
        )
        if rec["ptok"] != 16438:
            raise RuntimeError(f"{label} ptok {rec['ptok']} != 16438")
        runs.append(rec)
        time.sleep(2.0)
    return {"arm": arm, "binary": binary, "instrumented": instrumented, "runs": runs}


def main():
    arm = sys.argv[1] if len(sys.argv) > 1 else ""
    binary = sys.argv[2] if len(sys.argv) > 2 else ""
    if arm not in {"baseline", "split"} or not binary:
        raise SystemExit("usage: run_step62_u1.py baseline|split /path/to/gufo")
    out = run_arm(arm, binary, instrumented=(arm == "split"))
    (BDIR / f"{arm}_results.json").write_text(json.dumps(out, indent=2))
    print(f"=== STEP 62 {arm} COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
