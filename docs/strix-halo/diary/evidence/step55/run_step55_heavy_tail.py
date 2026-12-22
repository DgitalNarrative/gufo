#!/usr/bin/env python3
"""Step 55 (Option A) — Heavy-Tail Prompt (exact 16438 tokens) Mirrored Validation
Compares on isolated :8011 ONLY (production :8001 untouched on Step 48 BASE_cap3):
  - BASE_cap3 (DS41_STEAL_CAP_GIB=3)
  - A15_SS    (DS41_STEAL_CAP_GIB=10, DS41_STEAL_CLASS_MAX_PCT=15, DS41_REPLAY_RECLAIM=soft)
  - A20_SS    (DS41_STEAL_CAP_GIB=10, DS41_STEAL_CLASS_MAX_PCT=20, DS41_REPLAY_RECLAIM=soft)

Phases:
  0. Exact-16438-token Mix16K prompt synthesis + verification via /tokenize & chat template,
     plus A15_SS bit-exactness (vs Step 50 reference hashes) and Quality + KX-44821 Needle
     (5/5 @ 8K & 32K) checks.
  1. 2x mirrored 6-arm matrix:
     R1_BASE_cap3 -> R1_A15_SS -> R1_A20_SS -> R2_A20_SS -> R2_A15_SS -> R2_BASE_cap3
     Fresh server + empty cache-disk per arm, identical 64K/100K/Mix8K/Mix16K(16438) prompts,
     NVMe peak anomaly flagging (<3250 MB/s), full per-class telemetry (RpMiss, RpIO,
     stolen_new, rcyc, wide_reclaim_calls).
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

BDIR54 = Path("<work-root>/bench-ds41-step54-20261222")
BDIR55 = Path("<work-root>/bench-ds41-step55-20261222")
common.BDIR = BDIR55  # Keep CAND_BIN pointing to BDIR54/gufo.step54-cand, write all logs to BDIR55

PROMPTS55_FILE = BDIR55 / "heavy_tail_prompts.json"
TARGET_HEAVY_PTOK = 16438


def build_exact_chat_prompt(target_ptok: int, nonce: str) -> tuple[str, int]:
    """Construct a deterministic prompt whose actual chat-completion prompt_tokens == target_ptok."""
    def make_body(n_lines: int, extra_words: int = 0) -> str:
        lines = [
            f"Registo {i:05d} ({nonce}) do caderno tecnico. Lote {i} prateleira {i % 40} "
            f"armazem norte referencia {(i * 37) % 997:03d} sem precos."
            for i in range(n_lines)
        ]
        pad = (" nota" * extra_words) if extra_words > 0 else ""
        return (
            f"Audit {nonce} target={target_ptok}\n"
            + "\n".join(lines)
            + pad
            + "\n\nResume este caderno numa unica frase curta. Responde apenas com a frase."
        )

    # First measure chat-template overhead on a tiny prompt
    probe_txt = make_body(2, 0)
    raw_probe = len(common.post_json("/tokenize", {"content": probe_txt}, 60)["tokens"])
    chat_probe = common.stream_chat(probe_txt, 1, seed=42, thinking=False)["ptok"]
    overhead = chat_probe - raw_probe
    print(f"[prompt16438] chat template overhead = {overhead} tokens", flush=True)

    raw_target = target_ptok - overhead
    lo, hi = 100, target_ptok // 15
    best_n = lo
    for _ in range(16):
        mid = (lo + hi) // 2
        n = len(common.post_json("/tokenize", {"content": make_body(mid, 0)}, 60)["tokens"])
        if n <= raw_target:
            best_n = mid
            lo = mid + 1
        else:
            hi = mid - 1

    # Add single-token words (" nota") until raw_tokens == raw_target
    cur_raw = len(common.post_json("/tokenize", {"content": make_body(best_n, 0)}, 60)["tokens"])
    extra = 0
    while cur_raw < raw_target and extra < 64:
        extra += 1
        cur_raw = len(common.post_json("/tokenize", {"content": make_body(best_n, extra)}, 60)["tokens"])
    txt = make_body(best_n, extra)
    # Fine-tune with 1-token chat check to confirm exact prompt_tokens
    actual_ptok = common.stream_chat(txt, 1, seed=42, thinking=False)["ptok"]
    while actual_ptok != target_ptok and extra < 100:
        if actual_ptok < target_ptok:
            extra += 1
        elif extra > 0:
            extra -= 1
        else:
            best_n -= 1
        txt = make_body(best_n, extra)
        actual_ptok = common.stream_chat(txt, 1, seed=42, thinking=False)["ptok"]
    print(
        f"[prompt16438] built n_lines={best_n} extra={extra} -> exact chat ptok={actual_ptok}",
        flush=True,
    )
    if actual_ptok != target_ptok:
        raise RuntimeError(f"Could not hit exact ptok={target_ptok} (got {actual_ptok})")
    return txt, actual_ptok


def run_phase0_and_prompts() -> tuple[dict[str, str], dict]:
    p54 = json.loads((BDIR54 / "fixed_prompts.json").read_text())
    phase0: dict = {"bit_exact": {}, "quality_needle": {}}

    # 1. Bit-exactness on A15_SS vs Step 50 reference hashes
    exact_env = {
        "DS41_CAR_TAU": "0",
        "DS41_CAR_TAU_0": "0",
        "DS41_CAR_EXACT_K": "6",
        "DS41_STOCH_POLICY": "0",
        "DS41_STOCH_DRAFT_MS_EMA": "0",
        "DS41_AUTO_HISTOGRAM": "0",
        "DS41_STEAL_CAP_GIB": "10",
        "DS41_STEAL_CLASS_MAX_PCT": "15",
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
    proc, _ = common.start_server("E0_A15_SS", exact_env, sub="phase0")
    try:
        rb = common.stream_chat(common.BAT, 128, seed=42, thinking=True)
        rc = common.stream_chat(common.CODE_T0, 140, seed=42, thinking=False)
        r2 = common.stream_chat(p2k_fixed, 64, seed=42, thinking=False)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            fd1 = ex.submit(common.stream_chat, common.DEC_PEER_A, 140, 42, False)
            fd2 = ex.submit(common.stream_chat, common.DEC_PEER_B, 140, 43, False)
            time.sleep(0.4)
            fp = ex.submit(common.stream_chat, p4k_fixed, 48, 44, False)
            rd1, rd2, rp = fd1.result(), fd2.result(), fp.result()
        vals = {
            "bat": rb["sha"],
            "code": rc["sha"],
            "p2k": r2["sha"],
            "mix_p4k": rp["sha"],
            "mix_d1": rd1["sha"],
            "mix_d2": rd2["sha"],
            "bat_ok": ("0.05" in rb["full"] or "5 cents" in rb["full"].lower()),
        }
        phase0["bit_exact"]["E0_A15_SS"] = vals
        print(f"[exact:E0_A15_SS] {vals}", flush=True)
        if not vals["bat_ok"]:
            raise RuntimeError("Quality bat failed in E0_A15_SS")
        for k, ref_sha in common.STEP50_EXACT_REF.items():
            if vals[k] != ref_sha:
                raise RuntimeError(f"BIT-EXACT MISMATCH on E0_A15_SS.{k}: {vals[k]} != {ref_sha}")
        print("[bit_exact] E0_A15_SS 100% BIT-EXACT VS STEP 50 REFERENCE!", flush=True)
    finally:
        common.stop_server(proc)

    # 2. Quality + Needle (KX-44821 5/5 @ 8K & 32K) on A15_SS AND BASE_cap3 + exact 16438 prompt
    for qlabel, qenv in [
        (
            "Q0_A15_SS_quality",
            {
                "DS41_STEAL_CAP_GIB": "10",
                "DS41_STEAL_CLASS_MAX_PCT": "15",
                "DS41_REPLAY_RECLAIM": "soft",
            },
        ),
        (
            "Q1_BASE_cap3_quality",
            {
                "DS41_STEAL_CAP_GIB": "3",
            },
        ),
    ]:
        proc, _ = common.start_server(qlabel, qenv, sub="phase0")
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
                rn = common.stream_chat(pfile.read_text(), 256, seed=42, thinking=False)
                raw_txt = rn["content"] or rn["full"]
                ver = common.verify_needle(raw_txt)
                qn["needles"][f"quality-{sz}"] = {
                    "ptok": rn["ptok"],
                    "ctok": rn["ctok"],
                    "prefill_tps": rn["prefill_tps"],
                    "decode_tps": rn["decode_tps"],
                    "raw_text": raw_txt,
                    **ver,
                }
                print(
                    f"[needle:{qlabel}:quality-{sz}] pass={ver['pass']} tests={ver['tests_pass']}/5 "
                    f"err={ver['error']!r} ctok={rn['ctok']} pref={rn['prefill_tps']} dec={rn['decode_tps']}",
                    flush=True,
                )
                if not ver["pass"]:
                    print(f"  [raw_text]\n{raw_txt}\n  [/raw_text]", flush=True)
            phase0["quality_needle"][qlabel] = qn
            if qlabel == "Q0_A15_SS_quality":
                if PROMPTS55_FILE.exists():
                    prompts = json.loads(PROMPTS55_FILE.read_text())
                else:
                    mix16k_heavy, actual_ptok = build_exact_chat_prompt(
                        TARGET_HEAVY_PTOK, "s55-heavy16438"
                    )
                    prompts = {
                        "c64k": p54["c64k"],
                        "c100k": p54["c100k"],
                        "mix8k": p54["mix8k"],
                        "mix16k": mix16k_heavy,
                        "mix16k_target_ptok": actual_ptok,
                    }
                    PROMPTS55_FILE.write_text(json.dumps(prompts))
        finally:
            common.stop_server(proc)

    (BDIR55 / "step55_phase0.json").write_text(json.dumps(phase0, indent=2))
    return prompts, phase0


def run_fixed_arm(arm: str, config_id: str, env: dict[str, str], prompts: dict[str, str]) -> dict:
    print(f"\n==================== {arm} ({config_id}) ====================", flush=True)
    proc, log = common.start_server(arm, env, sub="heavy_tail")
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
        c6 = next((c for c in classes if c["class"] == 6), None)
        if c6:
            print(
                f"  [{arm}] cls6: hits={c6['hits_pct']}% end_st={c6['stolen']} "
                f"peak_st={c6['peak_stolen']} replay(miss={c6['replay_misses']} "
                f"rec={c6['replay_rec_home']} evS={c6['replay_evict_same']} "
                f"uring={c6['replay_uring_ms']}ms) | total(rep_rcyc={rep_rcyc}, rep_rc={rep_rcalls}, wide_rc={wide_rcalls})",
                flush=True,
            )
    out_dir = BDIR55 / "heavy_tail"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"result_{arm}.json").write_text(json.dumps(res, indent=2))
    return res


def main():
    prompts, phase0 = run_phase0_and_prompts()

    cfgs = {
        "BASE_cap3": {"DS41_STEAL_CAP_GIB": "3"},
        "A15_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "15",
            "DS41_REPLAY_RECLAIM": "soft",
        },
        "A20_SS": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft",
        },
    }
    schedule = [
        ("R1_BASE_cap3", "BASE_cap3"),
        ("R1_A15_SS", "A15_SS"),
        ("R1_A20_SS", "A20_SS"),
        ("R2_A20_SS", "A20_SS"),
        ("R2_A15_SS", "A15_SS"),
        ("R2_BASE_cap3", "BASE_cap3"),
    ]
    matrix = []
    for arm, cid in schedule:
        r = run_fixed_arm(arm, cid, cfgs[cid], prompts)
        matrix.append(r)
        (BDIR55 / "step55_partial.json").write_text(
            json.dumps({"phase0": phase0, "matrix": matrix}, indent=2)
        )
        time.sleep(3.5)

    (BDIR55 / "step55_heavy_tail_summary.json").write_text(
        json.dumps({"phase0": phase0, "matrix": matrix}, indent=2)
    )
    print("\n=== STEP 55 HEAVY-TAIL (16438) VALIDATION COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
