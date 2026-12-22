#!/usr/bin/env python3
"""Step 56 — Decoupled Steal Cap + Tight Class Cap + Soft Reclaim Validation
Tests on isolated :8011 ONLY (production :8001 untouched on Step 48 BASE_cap3):
  - BASE_cap3 : DS41_STEAL_CAP_GIB=3
  - C3_P15_SS : DS41_STEAL_CAP_GIB=3, DS41_STEAL_CLASS_MAX_PCT=15, DS41_REPLAY_RECLAIM=soft
  - C3_P12_SS : DS41_STEAL_CAP_GIB=3, DS41_STEAL_CLASS_MAX_PCT=12, DS41_REPLAY_RECLAIM=soft
  - C5_P10_SS : DS41_STEAL_CAP_GIB=5, DS41_STEAL_CLASS_MAX_PCT=10, DS41_REPLAY_RECLAIM=soft
  - C5_P8_SS  : DS41_STEAL_CAP_GIB=5, DS41_STEAL_CLASS_MAX_PCT=8,  DS41_REPLAY_RECLAIM=soft

Reuses byte-identical heavy-tail prompts from Step 55:
  64K=65549, 100K=100031, Mix8K=8212, Mix16K=16438 (+54 tail remainder past 2x8192).
"""
from __future__ import annotations

import concurrent.futures
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, "<work-root>/bench-ds41-step54-20261222")
import run_step54_common as common  # noqa: E402

BDIR55 = Path("<work-root>/bench-ds41-step55-20261222")
BDIR56 = Path("<work-root>/bench-ds41-step56-20261222")
BDIR56.mkdir(parents=True, exist_ok=True)
common.BDIR = BDIR56

PROMPTS55_FILE = BDIR55 / "heavy_tail_prompts.json"
TARGET_HEAVY_PTOK = 16438


def run_phase0() -> dict:
    phase0: dict = {"bit_exact": {}, "quality_needle": {}}

    # 1. Bit-exactness on C5_P8_SS vs Step 50 reference hashes
    exact_env = {
        "DS41_CAR_TAU": "0",
        "DS41_CAR_TAU_0": "0",
        "DS41_CAR_EXACT_K": "6",
        "DS41_STOCH_POLICY": "0",
        "DS41_STOCH_DRAFT_MS_EMA": "0",
        "DS41_AUTO_HISTOGRAM": "0",
        "DS41_STEAL_CAP_GIB": "5",
        "DS41_STEAL_CLASS_MAX_PCT": "8",
        "DS41_REPLAY_RECLAIM": "soft",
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
    proc, _ = common.start_server("E0_C5_P8_SS", exact_env, sub="phase0")
    try:
        r_bat = common.stream_chat(common.BAT, 128, seed=42, thinking=True)
        r_code = common.stream_chat(common.CODE_T0, 140, seed=42, thinking=False)
        r_p2k = common.stream_chat(p2k_fixed, 64, seed=42, thinking=False)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            f_d1 = ex.submit(common.stream_chat, common.DEC_PEER_A, 140, 42, False)
            f_d2 = ex.submit(common.stream_chat, common.DEC_PEER_B, 140, 43, False)
            time.sleep(0.4)
            f_p = ex.submit(common.stream_chat, p4k_fixed, 48, 44, False)
            rd1, rd2, rp = f_d1.result(), f_d2.result(), f_p.result()
        vals = {
            "bat": r_bat["sha"],
            "code": r_code["sha"],
            "p2k": r_p2k["sha"],
            "mix_p4k": rp["sha"],
            "mix_d1": rd1["sha"],
            "mix_d2": rd2["sha"],
            "bat_ok": ("0.05" in r_bat["full"] or "5 cents" in r_bat["full"].lower()),
        }
        phase0["bit_exact"]["E0_C5_P8_SS"] = vals
        print(f"[exact:E0_C5_P8_SS] {vals}", flush=True)
        if not vals["bat_ok"]:
            raise RuntimeError("Quality bat failed in E0_C5_P8_SS")
        for k, ref_sha in common.STEP50_EXACT_REF.items():
            if vals[k] != ref_sha:
                raise RuntimeError(
                    f"BIT-EXACT MISMATCH on E0_C5_P8_SS.{k}: {vals[k]} != {ref_sha}"
                )
        print("[bit_exact] E0_C5_P8_SS 100% BIT-EXACT VS STEP 50 REFERENCE!", flush=True)
    finally:
        common.stop_server(proc)

    # 2. Quality + Needle (KX-44821 5/5 @ 8K & 32K, max_tokens=512 so 8K never truncates)
    qenv = {
        "DS41_STEAL_CAP_GIB": "5",
        "DS41_STEAL_CLASS_MAX_PCT": "8",
        "DS41_REPLAY_RECLAIM": "soft",
    }
    proc, _ = common.start_server("Q0_C5_P8_SS_quality", qenv, sub="phase0")
    try:
        r_bat = common.stream_chat(common.BAT, 128, seed=42, thinking=True)
        r_nb = common.stream_chat(common.NOTEBOOKS, 64, seed=42, thinking=False)
        r_mul = common.stream_chat(common.MUL18, 64, seed=42, thinking=False)
        qn: dict = {
            "bat_ok": ("0.05" in r_bat["full"] or "5 cents" in r_bat["full"].lower()),
            "notebooks_ok": "466" in r_nb["full"],
            "mul18_ok": "72" in r_mul["full"],
            "needles": {},
        }
        for sz in ("8192", "32768"):
            pfile = common.NEEDLE_DIR / f"quality-{sz}.txt"
            rn = common.stream_chat(pfile.read_text(), 512, seed=42, thinking=False)
            raw_txt = rn["content"] or rn["full"]
            ver = common.verify_needle(raw_txt)
            qn["needles"][f"quality-{sz}"] = {
                "ptok": rn["ptok"],
                "ctok": rn["ctok"],
                "prefill_tps": rn["prefill_tps"],
                "decode_tps": rn["decode_tps"],
                **ver,
            }
            print(
                f"[needle:Q0_C5_P8_SS_quality:quality-{sz}] pass={ver['pass']} "
                f"tests={ver['tests_pass']}/5 err={ver['error']!r} ctok={rn['ctok']} "
                f"pref={rn['prefill_tps']} dec={rn['decode_tps']}",
                flush=True,
            )
            if not ver["pass"]:
                print(f"  [raw_text]\n{raw_txt}\n  [/raw_text]", flush=True)
        phase0["quality_needle"]["Q0_C5_P8_SS_quality"] = qn
    finally:
        common.stop_server(proc)

    (BDIR56 / "step56_phase0.json").write_text(json.dumps(phase0, indent=2))
    return phase0


def run_fixed_arm(arm: str, config_id: str, env: dict[str, str], prompts: dict[str, str]) -> dict:
    print(f"\n==================== {arm} ({config_id}) ====================", flush=True)
    proc, log = common.start_server(arm, env, sub="arms")
    abort = threading.Event()
    res: dict = {
        "arm": arm,
        "config": config_id,
        "binary": Path(common.CAND_BIN).name,
        "env": env,
        "nvme_start_c": common.nvme_temp_c(),
        "mem_start_gib": round(common.mem_avail_gib(), 2),
        "gtt_start_gib": round(common.gtt_used_gib(), 2),
    }
    try:
        q = common.stream_chat(common.BAT, 128, seed=42, thinking=True)
        res["bat_ok"] = "0.05" in q["full"] or "5 cents" in q["full"].lower()
        res["bat_sha"] = q["sha"]
        if not res["bat_ok"]:
            raise RuntimeError(f"{arm} failed bat/ball quality gate: {q['head']}")

        # 1. 64K cold wide prefill + post-prefill decode
        with common.PhaseTelemetry(abort) as t64:
            r64 = common.stream_chat(prompts["c64k"], 160, seed=42, thinking=False)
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
        with common.PhaseTelemetry(abort) as t100:
            r100 = common.stream_chat(prompts["c100k"], 160, seed=42, thinking=False)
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
        res["mix8k"] = common.run_mixed(prompts["mix8k"], 280, 100, abort)
        print(
            f"  [{arm}] mix8k (pt={res['mix8k']['ptok']}): stall={res['mix8k']['max_stall_ms']}ms "
            f"p95={res['mix8k']['p95_ms']}ms p99={res['mix8k']['p99_ms']}ms "
            f"dec={res['mix8k']['dec_agg_tps']} pref={res['mix8k']['prefill_tps']} "
            f"tel={res['mix8k']['tel']}",
            flush=True,
        )

        # 4. Mix16K HEAVY TAIL (exact 16438 tokens)
        res["mix16k"] = common.run_mixed(prompts["mix16k"], 400, 200, abort)
        if res["mix16k"]["ptok"] != TARGET_HEAVY_PTOK:
            raise RuntimeError(
                f"{arm} mix16k ptok mismatch: got {res['mix16k']['ptok']}, expected {TARGET_HEAVY_PTOK}"
            )
        print(
            f"  [{arm}] mix16k_16438 (pt={res['mix16k']['ptok']}): stall={res['mix16k']['max_stall_ms']}ms "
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
                f"  [{arm}] WARNING: NVMe peak anomaly (<{common.NVME_ANOMALY_MB_S} MB/s) in {anomalies}!",
                flush=True,
            )
        res["nvme_end_c"] = common.nvme_temp_c()
        res["mem_end_gib"] = round(common.mem_avail_gib(), 2)
        res["gtt_end_gib"] = round(common.gtt_used_gib(), 2)
    finally:
        common.stop_server(proc)
        res["cache_totals"] = common.parse_cache_totals(log)
        classes = res["cache_totals"].get("classes", [])
        wide_rcalls = sum(c["wide_reclaim_calls"] for c in classes)
        rep_rcalls = sum(c["replay_reclaim_calls"] for c in classes)
        rep_rcyc = sum(c["replay_recycle_foreign"] for c in classes)
        tot_rpm = sum(c["replay_misses"] for c in classes)
        tot_rpio = sum(c["replay_uring_ms"] for c in classes)
        by_c = {c["class"]: c for c in classes}
        parts = []
        for idx in (2, 4, 6):
            c = by_c.get(idx)
            if c:
                parts.append(
                    f"cls{idx}(h={c['hits_pct']}% pk={c['peak_stolen']} rm={c['replay_misses']} io={c['replay_uring_ms']:.0f}ms)"
                )
        print(
            f"  [{arm}] {' | '.join(parts)} | tot(rm={tot_rpm} io={tot_rpio:.0f}ms rcyc={rep_rcyc} rc={rep_rcalls} wrc={wide_rcalls})",
            flush=True,
        )
    out_dir = BDIR56 / "arms"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
    return res


def main():
    prompts = json.loads(PROMPTS55_FILE.read_text())
    phase0 = run_phase0()

    cfgs = {
        "BASE_cap3": {"DS41_STEAL_CAP_GIB": "3"},
        "C3_P15_SS": {
            "DS41_STEAL_CAP_GIB": "3",
            "DS41_STEAL_CLASS_MAX_PCT": "15",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "C3_P12_SS": {
            "DS41_STEAL_CAP_GIB": "3",
            "DS41_STEAL_CLASS_MAX_PCT": "12",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "C5_P10_SS": {
            "DS41_STEAL_CAP_GIB": "5",
            "DS41_STEAL_CLASS_MAX_PCT": "10",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "C5_P8_SS": {
            "DS41_STEAL_CAP_GIB": "5",
            "DS41_STEAL_CLASS_MAX_PCT": "8",
            "DS41_REPLAY_RECLAIM": "soft",
        },
    }
    schedule = [
        ("R1_BASE_cap3", "BASE_cap3"),
        ("R1_C3_P15_SS", "C3_P15_SS"),
        ("R1_C3_P12_SS", "C3_P12_SS"),
        ("R1_C5_P10_SS", "C5_P10_SS"),
        ("R1_C5_P8_SS", "C5_P8_SS"),
        ("R2_C5_P8_SS", "C5_P8_SS"),
        ("R2_C5_P10_SS", "C5_P10_SS"),
        ("R2_C3_P12_SS", "C3_P12_SS"),
        ("R2_C3_P15_SS", "C3_P15_SS"),
        ("R2_BASE_cap3", "BASE_cap3"),
    ]
    matrix = []
    for arm, cid in schedule:
        r = run_fixed_arm(arm, cid, cfgs[cid], prompts)
        matrix.append(r)
        (BDIR56 / "step56_partial.json").write_text(
            json.dumps({"phase0": phase0, "matrix": matrix}, indent=2)
        )
        time.sleep(3.5)

    (BDIR56 / "step56_summary.json").write_text(
        json.dumps({"phase0": phase0, "matrix": matrix}, indent=2)
    )
    print("\n=== STEP 56 DECOUPLED CAPS VALIDATION COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
