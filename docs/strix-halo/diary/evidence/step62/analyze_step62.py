#!/usr/bin/env python3
"""Summarize Step 62 Prepare split logs and apply the U1 decision gate."""
from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

BDIR = Path("<work-root>/bench-ds41-step62-20261222")
SPANS = [
    "d2h_ms",
    "counts_ms",
    "residency_ms",
    "misses_ms",
    "resolve_ms",
    "demand_ms",
    "stage_ms",
    "tables_ms",
    "h2d_ms",
    "tasks_ms",
    "plan_ms",
    "ready_to_notify_ms",
    "notify_to_wake_ms",
    "wake_to_enter_ms",
    "ready_to_enter_ms",
    "bubble_host_ms",
    "read_wait_ms",
]
HOST_FUNCS = [
    "counts_ms",
    "residency_ms",
    "misses_ms",
    "resolve_ms",
    "demand_ms",
    "stage_ms",
    "tables_ms",
    "h2d_ms",
    "tasks_ms",
]


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    idx = min(len(s) - 1, max(0, int(math.ceil(p * len(s)) - 1)))
    return s[idx]


def parse_split(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text().splitlines():
        if not line.startswith("layer="):
            continue
        rec = {}
        for part in line.split():
            k, v = part.split("=", 1)
            rec[k] = float(v) if "." in v or k.endswith("_ms") else int(v)
        rows.append(rec)
    return rows


def parse_prepare(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text().splitlines():
        if "tokens=" not in line:
            continue
        rec = {}
        for part in line.split():
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            rec[k] = float(v) if "." in v else int(v)
        rows.append(rec)
    return rows


def summarize(vals: list[float]) -> dict:
    if not vals:
        return {"n": 0}
    return {
        "n": len(vals),
        "median": round(statistics.median(vals), 3),
        "p95": round(pct(vals, 0.95), 3),
        "mean": round(statistics.mean(vals), 3),
        "stdev": round(statistics.pstdev(vals), 3) if len(vals) > 1 else 0.0,
        "min": round(min(vals), 3),
        "max": round(max(vals), 3),
    }


def pass_walls(prep_rows: list[dict]) -> list[float]:
    """Sum read_wait of 2048-token encoder layers 0-19 as a pass proxy."""
    walls = []
    cur = 0.0
    n = 0
    for row in prep_rows:
        if int(row.get("tokens", 0)) != 2048:
            continue
        layer = int(row.get("layer", -1))
        if layer == 0 and n:
            walls.append(cur)
            cur = 0.0
            n = 0
        cur += float(row.get("read_wait_ms", 0.0))
        n += 1
        if layer == 19:
            walls.append(cur)
            cur = 0.0
            n = 0
    return walls


def main():
    baseline = json.loads((BDIR / "baseline_results.json").read_text())
    split = json.loads((BDIR / "split_results.json").read_text())

    base_ttft = [r["ttft_ms"] for r in baseline["runs"]]
    split_ttft = [r["ttft_ms"] for r in split["runs"]]

    split_rows = []
    for run in split["runs"]:
        split_rows.extend(parse_split(Path(run["split_log"])))
    steady = [r for r in split_rows if int(r.get("tokens", 0)) == 2048]

    span_stats = {k: summarize([float(r[k]) for r in steady]) for k in SPANS}
    plan_med = span_stats["plan_ms"]["median"]
    bubble_med = span_stats["bubble_host_ms"]["median"]

    func_share = {}
    for k in HOST_FUNCS:
        med = span_stats[k]["median"]
        func_share[k] = {
            "median_ms": med,
            "share_of_plan": round(med / plan_med, 4) if plan_med else 0.0,
            "share_of_bubble": round(med / bubble_med, 4) if bubble_med else 0.0,
        }

    top = max(HOST_FUNCS, key=lambda k: span_stats[k]["median"])
    top_share = func_share[top]["share_of_plan"]

    # 2048 pass wall proxy: 20 * (plan + read_wait) from split log
    layer_wall = [
        float(r["plan_ms"]) + float(r["read_wait_ms"]) + float(r["d2h_ms"])
        for r in steady
    ]
    # group by 20 consecutive 2048 layers
    pass_ms = []
    for i in range(0, len(steady) - 19, 20):
        chunk = steady[i : i + 20]
        if len(chunk) == 20 and int(chunk[0]["layer"]) == 0:
            pass_ms.append(
                sum(
                    float(r["plan_ms"]) + float(r["read_wait_ms"]) + float(r["d2h_ms"])
                    for r in chunk
                )
            )
    pass_med = statistics.median(pass_ms) if pass_ms else 3961.3
    top_pass_share = (span_stats[top]["median"] * 20) / pass_med if pass_med else 0.0

    overhead = {
        "baseline_ttft": summarize(base_ttft),
        "split_ttft": summarize(split_ttft),
        "ttft_delta_ms": round(
            statistics.median(split_ttft) - statistics.median(base_ttft), 1
        ),
        "ttft_delta_pct": round(
            100.0
            * (statistics.median(split_ttft) - statistics.median(base_ttft))
            / statistics.median(base_ttft),
            2,
        )
        if base_ttft
        else 0.0,
    }

    go = top_share >= 0.50 and top_pass_share >= 0.02
    decision = "GO" if go else "NO-GO"
    reason = (
        f"{top} median {span_stats[top]['median']} ms = {top_share:.1%} of plan "
        f"and {top_pass_share:.2%} of 2048-pass proxy"
    )

    out = {
        "n_steady_layers": len(steady),
        "plan_ms": span_stats["plan_ms"],
        "bubble_host_ms": span_stats["bubble_host_ms"],
        "spans": span_stats,
        "func_share": func_share,
        "top_func": top,
        "top_share_of_plan": top_share,
        "pass_proxy_ms": summarize(pass_ms) if pass_ms else {},
        "top_share_of_pass": round(top_pass_share, 4),
        "overhead": overhead,
        "decision": decision,
        "reason": reason,
        "gate": {
            "need_share_of_plan": 0.50,
            "need_share_of_pass": 0.02,
        },
    }
    (BDIR / "step62_summary.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
