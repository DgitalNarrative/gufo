#!/usr/bin/env python3
"""Step 54 — Stage 1 (Phase 0 Correctness + Teste 1 Soft-Scoring Ablation).
Compares:
  - A20        (no replay reclaim)
  - A20_SS     (full soft byte-weighted scoring)
  - A20_SS_OWN (own-class-only soft scoring: !larger)
Mirrored 2x3 matrix on isolated :8011 ONLY. Production :8001 untouched.
"""
from __future__ import annotations

import concurrent.futures
import json
import time

from run_step54_common import (
    BAT,
    BDIR,
    CODE_T0,
    DEC_PEER_A,
    DEC_PEER_B,
    MUL18,
    NEEDLE_DIR,
    NOTEBOOKS,
    STEP50_EXACT_REF,
    run_workload_arm,
    start_server,
    stop_server,
    stream_chat,
    verify_needle,
)


def run_phase0() -> dict:
    out: dict = {"bit_exact": {}, "quality_needle": {}}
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
            "E1_A20_SS",
            {
                **exact_env,
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "20",
                "DS41_REPLAY_RECLAIM": "soft",
            },
        ),
        (
            "E2_A20_SS_OWN",
            {
                **exact_env,
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "20",
                "DS41_REPLAY_RECLAIM": "soft_own",
            },
        ),
    ]
    for label, env in configs:
        proc, _ = start_server(label, env, sub="phase0")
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
                raise RuntimeError(f"BIT-EXACT MISMATCH on {label}.{k}: {vals[k]} != {ref_sha}")
    print("[bit_exact] ALL 3 STEP-54 CONFIGS BIT-EXACT VS STEP 50 REFERENCE!", flush=True)

    # Quality + Needle (KX-44821 5/5 at 8K & 32K) on A20_SS_OWN
    proc, _ = start_server(
        "Q0_A20_SS_OWN_quality",
        {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft_own",
        },
        sub="phase0",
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


def main():
    report: dict = {}
    report["phase0"] = run_phase0()
    (BDIR / "step54_phase0.json").write_text(json.dumps(report["phase0"], indent=2))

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
    schedule = [
        ("T1_R1_A20", "A20"),
        ("T1_R1_A20_SS", "A20_SS"),
        ("T1_R1_A20_SS_OWN", "A20_SS_OWN"),
        ("T1_R2_A20_SS_OWN", "A20_SS_OWN"),
        ("T1_R2_A20_SS", "A20_SS"),
        ("T1_R2_A20", "A20"),
    ]
    matrix = []
    for arm, cid in schedule:
        r = run_workload_arm(arm, cid, cfgs[cid], f"s54t1-{arm}-{int(time.time())}", sub="test1")
        matrix.append(r)
        time.sleep(3.5)

    report["matrix"] = matrix
    (BDIR / "step54_test1_summary.json").write_text(json.dumps(report, indent=2))
    print("\n=== STEP 54 TESTE 1 COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
