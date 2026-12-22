#!/usr/bin/env python3
"""Step 54 — Teste 1 (UNCONFOUNDED, BYTE-IDENTICAL FIXED PROMPTS) Soft-Scoring Ablation.
Fixes the cross-arm nonce-in-prompt confounder discovered in the initial Teste 1 run:
all arms use the exact same 4 pre-generated prompts (identical ptok, BPE tokens, chunk
boundaries, and MoE routing) with isolated fresh server + empty cache-disk per arm.

Compares (mirrored 2x3 on isolated :8011; production :8001 untouched):
  - A20        (no replay reclaim)
  - A20_SS     (full soft byte-weighted scoring)
  - A20_SS_OWN (own-class-only soft scoring: !larger)
"""
from __future__ import annotations

import json
import time

from run_step54_common import (
    BAT,
    BDIR,
    PhaseTelemetry,
    gtt_used_gib,
    make_unique_prompt,
    mem_avail_gib,
    nvme_temp_c,
    parse_cache_totals,
    run_mixed,
    start_server,
    stop_server,
    stream_chat,
    NVME_ANOMALY_MB_S,
    CAND_BIN,
)
import threading
from pathlib import Path

PROMPTS_FILE = BDIR / "fixed_prompts.json"


def ensure_fixed_prompts(cfgs: dict) -> dict[str, str]:
    if PROMPTS_FILE.exists():
        return json.loads(PROMPTS_FILE.read_text())
    # Spin up server briefly only to tokenize once with the exact model tokenizer
    proc, _ = start_server("_tokenize_prompts", cfgs["A20"], sub="test1_fixed")
    try:
        prompts = {
            "c64k": make_unique_prompt(65536, "s54-fixed-64k"),
            "c100k": make_unique_prompt(100000, "s54-fixed-100k"),
            "mix8k": make_unique_prompt(8192, "s54-fixed-mix8k"),
            "mix16k": make_unique_prompt(16384, "s54-fixed-mix16k"),
        }
        PROMPTS_FILE.write_text(json.dumps(prompts))
        print(f"[prompts] saved fixed prompts to {PROMPTS_FILE}", flush=True)
        return prompts
    finally:
        stop_server(proc)


def run_fixed_arm(
    arm: str, config_id: str, env: dict[str, str], prompts: dict[str, str], sub: str
) -> dict:
    print(f"\n==================== {arm} ({config_id}) ====================", flush=True)
    proc, log = start_server(arm, env, sub=sub)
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
        with PhaseTelemetry(abort) as t64:
            r64 = stream_chat(prompts["c64k"], 160, seed=42, thinking=False)
        if abort.is_set():
            raise RuntimeError(f"SAFETY ABORT in {arm}/64k")
        res["c64k"] = {
            "ptok": r64["ptok"],
            "ctok": r64["ctok"],
            "ttft_ms": r64["ttft_ms"],
            "prefill_tps": r64["prefill_tps"],
            "decode_tps": r64["decode_tps"],
            "p95_ms": r64["p95"],
            "max_ms": r64["max_ms"],
            "tel": t64.summary(),
        }
        print(
            f"  [{arm}] 64k (pt={r64['ptok']}): pref={r64['prefill_tps']} dec={r64['decode_tps']} | tel={t64.summary()}",
            flush=True,
        )

        # 2. 100K cold wide prefill + post-prefill decode
        with PhaseTelemetry(abort) as t100:
            r100 = stream_chat(prompts["c100k"], 160, seed=42, thinking=False)
        if abort.is_set():
            raise RuntimeError(f"SAFETY ABORT in {arm}/100k")
        res["c100k"] = {
            "ptok": r100["ptok"],
            "ctok": r100["ctok"],
            "ttft_ms": r100["ttft_ms"],
            "prefill_tps": r100["prefill_tps"],
            "decode_tps": r100["decode_tps"],
            "p95_ms": r100["p95"],
            "max_ms": r100["max_ms"],
            "tel": t100.summary(),
        }
        print(
            f"  [{arm}] 100k (pt={r100['ptok']}): pref={r100['prefill_tps']} dec={r100['decode_tps']} | tel={t100.summary()}",
            flush=True,
        )

        # 3. Mix8K
        res["mix8k"] = run_mixed(prompts["mix8k"], 280, 100, abort)
        print(
            f"  [{arm}] mix8k (pt={res['mix8k']['ptok']}): stall={res['mix8k']['max_stall_ms']}ms "
            f"p95={res['mix8k']['p95_ms']}ms p99={res['mix8k']['p99_ms']}ms "
            f"dec={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']} "
            f"tel={res['mix8k']['tel']}",
            flush=True,
        )

        # 4. Mix16K
        res["mix16k"] = run_mixed(prompts["mix16k"], 400, 200, abort)
        print(
            f"  [{arm}] mix16k (pt={res['mix16k']['ptok']}): stall={res['mix16k']['max_stall_ms']}ms "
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
            print(
                f"  [{arm}] WARNING: NVMe peak anomaly (<{NVME_ANOMALY_MB_S} MB/s) in {anomalies}!",
                flush=True,
            )
        res["nvme_end_c"] = nvme_temp_c()
        res["mem_end_gib"] = round(mem_avail_gib(), 2)
        res["gtt_end_gib"] = round(gtt_used_gib(), 2)
    finally:
        stop_server(proc)
        res["cache_totals"] = parse_cache_totals(log)
        classes = res["cache_totals"].get("classes", [])
        wide_rcalls = sum(c["wide_reclaim_calls"] for c in classes)
        rep_rcalls = sum(c["replay_reclaim_calls"] for c in classes)
        rep_rcyc = sum(c["replay_recycle_foreign"] for c in classes)
        c6 = next((c for c in classes if c["class"] == 6), None)
        if c6:
            print(
                f"  [{arm}] cls6: hits={c6['hits_pct']}% end_st={c6['stolen']} "
                f"peak_st={c6['peak_stolen']} replay(miss={c6['replay_misses']} "
                f"rec={c6['replay_rec_home']} evS={c6['replay_evict_same']} "
                f"uring={c6['replay_uring_ms']}ms) | total(rep_rcyc={rep_rcyc}, rep_rc={rep_rcalls}, wide_rc={wide_rcalls})",
                flush=True,
            )
    out_dir = BDIR / sub
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
    return res


def main():
    cfgs = {
        "A20": {"DS41_STEAL_CAP_GIB": "10", "DS41_STEAL_CLASS_MAX_PCT": "20"},
        "A20_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "A20_SS_OWN": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft_own",
        },
    }
    prompts = ensure_fixed_prompts(cfgs)
    schedule = [
        ("T1F_R1_A20", "A20"),
        ("T1F_R1_A20_SS", "A20_SS"),
        ("T1F_R1_A20_SS_OWN", "A20_SS_OWN"),
        ("T1F_R2_A20_SS_OWN", "A20_SS_OWN"),
        ("T1F_R2_A20_SS", "A20_SS"),
        ("T1F_R2_A20", "A20"),
    ]
    matrix = []
    for arm, cid in schedule:
        r = run_fixed_arm(arm, cid, cfgs[cid], prompts, sub="test1_fixed")
        matrix.append(r)
        time.sleep(3.5)

    (BDIR / "step54_test1_fixed_summary.json").write_text(
        json.dumps({"matrix": matrix}, indent=2)
    )
    print("\n=== STEP 54 TESTE 1 (FIXED PROMPTS) COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
