#!/usr/bin/env python3
"""Step 54 — Teste 2 (3x Mirrored Head-to-Head, Byte-Identical Fixed Prompts).
Compares:
  - BASE_cap3  (production Step 48: DS41_STEAL_CAP_GIB=3)
  - A20        (DS41_STEAL_CAP_GIB=10, DS41_STEAL_CLASS_MAX_PCT=20)
  - A20_SS     (A20 + DS41_REPLAY_RECLAIM=soft)
  - A15_SS     (cap=10, pct=15 + DS41_REPLAY_RECLAIM=soft)
  - A20_SS_OWN (A20 + DS41_REPLAY_RECLAIM=soft_own)

Uses byte-identical fixed prompts across all 15 arms (eliminating the Step 52/53
per-arm nonce-in-prompt remainder confounder) with 3 mirrored repeats (F-R-F)
on isolated :8011 ONLY. Production :8001 untouched.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from run_step54_test1_fixed import PROMPTS_FILE, run_fixed_arm

BDIR = Path("<work-root>/bench-ds41-step54-20261222")


def main():
    if not PROMPTS_FILE.exists():
        raise RuntimeError(f"Missing fixed prompts file: {PROMPTS_FILE}")
    prompts = json.loads(PROMPTS_FILE.read_text())

    cfgs = {
        "BASE_cap3": {"DS41_STEAL_CAP_GIB": "3"},
        "A20": {"DS41_STEAL_CAP_GIB": "10", "DS41_STEAL_CLASS_MAX_PCT": "20"},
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
        "A20_SS_OWN": {
            "DS41_STEAL_CAP_GIB": "10",
            "DS41_STEAL_CLASS_MAX_PCT": "20",
            "DS41_REPLAY_RECLAIM": "soft_own",
        },
    }

    fwd = ["BASE_cap3", "A20", "A20_SS", "A15_SS", "A20_SS_OWN"]
    rev = list(reversed(fwd))
    # 3 mirrored passes: R1 forward, R2 reverse, R3 forward (15 arms total)
    schedule = (
        [(f"T2_R1_{c}", c) for c in fwd]
        + [(f"T2_R2_{c}", c) for c in rev]
        + [(f"T2_R3_{c}", c) for c in fwd]
    )

    matrix = []
    for arm, cid in schedule:
        r = run_fixed_arm(arm, cid, cfgs[cid], prompts, sub="test2")
        matrix.append(r)
        (BDIR / "step54_test2_partial.json").write_text(
            json.dumps({"matrix": matrix}, indent=2)
        )
        time.sleep(3.5)

    (BDIR / "step54_test2_summary.json").write_text(
        json.dumps({"matrix": matrix}, indent=2)
    )
    print("\n=== STEP 54 TESTE 2 (3x MIRRORED, 15 ARMS) COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
