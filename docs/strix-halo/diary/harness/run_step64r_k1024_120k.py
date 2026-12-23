#!/usr/bin/env python3
"""Step 64r (repeticao): prefill solo de 120k no MESMO candidato k1024, bench dir novo (cache frio).

Corre por dentro de harness/window.sh — a produção :8001 está em baixo quando isto corre,
por isso o resultado vai para WINDOW_DIR (evidence/windows/<stamp>-u5/) e não para o chat.

Critérios e contas: evidence/windows/window-note-k1024.md (escritos antes de correr).
Repetição do Step 64 (mesmo binário, bench dir novo, cache frio). Comparar com step64_k1024_results.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_step54_common as C  # noqa: E402

BDIR = Path("<work-root>/bench-ds41-step64r-20261223")
SRC_BIN = Path("<omitted-binary>/gufo.cand-k1024")
SHA_OK = "91af2089b052b0fadabdd5d4513feed39f179c63cca499ca20f07b2e05e846bd"

PAT = re.compile(
    r"layer=(\d+) tokens=(\d+) misses=(\d+) demands=(\d+) "
    r"adopted_tasks=(\d+) adopted_taken=(\d+) read_wait_ms=([\d.]+) "
    r"demand_mib=([\d.]+) adopted_mib=([\d.]+) hold=(\d+)"
)
PAT_INT = re.compile(r"interval: ([\d.]+)% route hits, ([\d.]+) MiB read/token "
                     r"\(([\d.]+)% prefetched\)")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def count_lines(p: Path) -> int:
    return len(p.read_text(errors="replace").splitlines()) if p.exists() else 0


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(len(s) * p))], 3)


def prep_summary(lines: list[str], ttft_ms: float = 0.0) -> dict:
    rows = []
    for ln in lines:
        m = PAT.search(ln)
        if m:
            rows.append(
                {
                    "layer": int(m.group(1)),
                    "tokens": int(m.group(2)),
                    "misses": int(m.group(3)),
                    "demands": int(m.group(4)),
                    "adopted_tasks": int(m.group(5)),
                    "adopted_taken": int(m.group(6)),
                    "read_wait_ms": float(m.group(7)),
                    "demand_mib": float(m.group(8)),
                    "adopted_mib": float(m.group(9)),
                    "hold": int(m.group(10)),
                }
            )
    if not rows:
        return {"n": 0}
    layers = sorted({r["layer"] for r in rows})
    nl = len(layers)
    thr = Counter(r["tokens"] for r in rows)
    waits = [r["read_wait_ms"] for r in rows]
    wsum = sum(waits)
    dsum = sum(r["demand_mib"] for r in rows)
    asum = sum(r["adopted_mib"] for r in rows)
    passes = []
    for i in range(0, len(rows), nl):
        chunk = rows[i:i + nl]
        passes.append(
            {
                "pass": i // nl,
                "tokens": chunk[0]["tokens"],
                "layers": len(chunk),
                "read_wait_ms": round(sum(r["read_wait_ms"] for r in chunk), 1),
                "demand_mib": round(sum(r["demand_mib"] for r in chunk), 1),
                "adopted_mib": round(sum(r["adopted_mib"] for r in chunk), 1),
                "misses": sum(r["misses"] for r in chunk),
                "demands": sum(r["demands"] for r in chunk),
                "hold": sum(r["hold"] for r in chunk),
            }
        )
    out = {
        "n_prepares": len(rows),
        "n_layers": nl,
        "layers": layers,
        "pass_rows_histogram": dict(thr),
        "n_passes": len(passes),
        "read_wait_ms_sum": round(wsum, 1),
        "read_wait_ms_med": round(statistics.median(waits), 3),
        "read_wait_ms_p95": pct(waits, 0.95),
        "read_wait_ms_max": round(max(waits), 3),
        "demand_gib": round(dsum / 1024.0, 2),
        "adopted_gib": round(asum / 1024.0, 2),
        "total_gib": round((dsum + asum) / 1024.0, 2),
        "prefetch_pct": round(100.0 * asum / (dsum + asum), 1) if (dsum + asum) else 0.0,
        "misses_sum": sum(r["misses"] for r in rows),
        "demands_sum": sum(r["demands"] for r in rows),
        "adopted_tasks_sum": sum(r["adopted_tasks"] for r in rows),
        "adopted_taken_sum": sum(r["adopted_taken"] for r in rows),
        "hold_rows": sum(r["hold"] for r in rows),
        "passes": passes,
    }
    if ttft_ms > 0:
        out["read_wait_share_pct"] = round(100.0 * wsum / ttft_ms, 1)
        busy_s = max(ttft_ms - wsum, 1.0) / 1000.0
        out["demand_bw_gibs"] = round(dsum / 1024.0 / busy_s, 2)
    return out


def interval_summary(text: str) -> dict:
    hits, pf = [], []
    for ln in text.splitlines():
        m = PAT_INT.search(ln)
        if m:
            hits.append(float(m.group(1)))
            pf.append(float(m.group(3)))
    if not hits:
        return {"n": 0}
    return {
        "n": len(hits),
        "hits_pct_med": round(statistics.median(hits), 1),
        "hits_pct_min": min(hits),
        "hits_pct_max": max(hits),
        "prefetched_pct_med": round(statistics.median(pf), 1),
    }


def selftest(path: str) -> int:
    lines = Path(path).read_text(errors="replace").splitlines()
    s = prep_summary(lines, ttft_ms=41907.0)
    s.pop("passes", None)
    print(json.dumps(s, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.environ.get("WINDOW_DIR") or str(BDIR / "out"))
    ap.add_argument("--selftest", metavar="PREPARE_LOG")
    args = ap.parse_args()
    if args.selftest:
        return selftest(args.selftest)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    BDIR.mkdir(parents=True, exist_ok=True)

    dst = BDIR / "gufo.cand-k1024"
    if not dst.exists() or sha(dst) != SHA_OK:
        print(f"[bin] copiado de {SRC_BIN}", flush=True)
        shutil.copy2(SRC_BIN, dst)
        os.chmod(dst, 0o775)
    if sha(dst) != SHA_OK:
        raise SystemExit("binário do bench não é o candidato k1024")
    print(f"[bin] {dst} sha={sha(dst)[:16]} ok", flush=True)

    C.BDIR = BDIR
    C.CAND_BIN = str(dst)
    C.PORT = 8011
    C.BASE_URL = f"http://127.0.0.1:{C.PORT}"

    prep_log = out / "prepare.log"
    prep_log.write_text("")
    env = dict(C.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"
    env["DS41_PREPARE_LOG"] = str(prep_log)
    gdir = out / "gufo-data"
    gdir.mkdir(exist_ok=True)

    t0 = time.perf_counter()
    proc, log = C.start_server("k1024-120k", env, sub=gdir.name)
    res: dict = {
        "step": "step64-k1024",
        "binary": str(dst),
        "binary_sha256": sha(dst)[:16],
        "env": env,
        "prompt": "solo",
        "out_dir": str(out),
        "server_log": str(log),
        "prepare_log": str(prep_log),
    }
    abort = threading.Event()
    try:
        m = re.search(r"load_completed elapsed_ms=(\d+)", log.read_text(errors="replace"))
        res["load_ms"] = int(m.group(1)) if m else None
        res["ready_s"] = round(time.perf_counter() - t0, 1)
        res["mem_avail_gib_ready"] = round(C.mem_avail_gib(), 2)
        res["nvme_c_ready"] = C.nvme_temp_c()

        # 1. porta de qualidade (thinking ligado, como nos passos anteriores)
        bat = C.stream_chat(C.BAT, 128, seed=42, thinking=True)
        res["bat_ok"] = ("0.05" in bat["full"]) or ("5 cents" in bat["full"].lower())
        res["bat_ptok"] = bat["ptok"]
        res["bat_ttft_ms"] = bat["ttft_ms"]
        print(f"[bat] ok={res['bat_ok']} ptok={bat['ptok']} ttft={bat['ttft_ms']}ms", flush=True)
        if not res["bat_ok"]:
            raise RuntimeError(f"porta de qualidade falhou: {bat['head']!r}")

        # 2. aquecimento: prefill unico de 64k (enche a cache; ponto da curva)
        p64 = C.make_unique_prompt(65536, f"k1024-64k-{int(time.time())}")
        with C.PhaseTelemetry(abort) as t64:
            r64 = C.stream_chat(p64, 160, seed=42, thinking=False)
        res["c64k"] = {k: r64[k] for k in ("ptok", "ctok", "ttft_ms", "prefill_tps",
                                            "decode_tps", "p95", "max_ms")}
        res["c64k"]["tel"] = t64.summary()
        res["prepare_64k"] = prep_summary(prep_log.read_text(errors="replace").splitlines(),
                                         r64["ttft_ms"])
        print(f"[64k] ptok={r64['ptok']} ttft={r64['ttft_ms']}ms pref={r64['prefill_tps']} tok/s "
              f"| wait={res['prepare_64k'].get('read_wait_ms_sum')}ms "
              f"pf={res['prepare_64k'].get('prefetch_pct')}% | tel={t64.summary()}", flush=True)

        # 3. marcador: linhas do PREPARE_LOG e do log antes do pedido de 120k
        mark_prep = count_lines(prep_log)
        mark_int = interval_summary(log.read_text(errors="replace"))["n"]

        # 4. o pedido medido: prefill solo de 120k
        p120 = C.make_unique_prompt(120000, f"k1024-120k-{int(time.time())}")
        with C.PhaseTelemetry(abort) as t120:
            r120 = C.stream_chat(p120, 160, seed=42, thinking=False)
        if abort.is_set():
            raise RuntimeError("ABORT: MemAvailable < 3 GiB")
        res["c120k"] = {k: r120[k] for k in ("ptok", "ctok", "ttft_ms", "prefill_tps",
                                              "decode_tps", "p95", "max_ms", "stalls_top5",
                                              "head")}
        res["c120k"]["tel"] = t120.summary()

        lines120 = prep_log.read_text(errors="replace").splitlines()[mark_prep:]
        prep120 = prep_summary(lines120, r120["ttft_ms"])
        # cortar as linhas por passagem para o JSON nao ficar enorme mas guardar todas
        res["prepare_120k"] = prep120
        int_lines = [ln for ln in log.read_text(errors="replace").splitlines()
                     if "expert cache interval" in ln]
        res["intervals_120k"] = interval_summary("\n".join(int_lines[mark_int:]))
        print(f"[120k] ptok={r120['ptok']} ttft={r120['ttft_ms']}ms "
              f"pref={r120['prefill_tps']} tok/s dec={r120['decode_tps']} tok/s", flush=True)
        print(f"[120k] prepare: n={prep120['n_prepares']} passes={prep120['n_passes']} "
              f"wait={prep120['read_wait_ms_sum']}ms ({prep120.get('read_wait_share_pct')}% TTFT) "
              f"demand={prep120['demand_gib']}GiB adopted={prep120['adopted_gib']}GiB "
              f"pf={prep120['prefetch_pct']}% misses={prep120['misses_sum']} "
              f"demands={prep120['demands_sum']} bw={prep120.get('demand_bw_gibs')}GiB/s",
              flush=True)
        print(f"[120k] intervals: {res['intervals_120k']}", flush=True)
        print(f"[120k] tel={t120.summary()}", flush=True)
        res["mem_avail_gib_end"] = round(C.mem_avail_gib(), 2)
        res["nvme_c_end"] = C.nvme_temp_c()
    finally:
        C.stop_server(proc)
        res["cache_totals"] = C.parse_cache_totals(log)
        text = log.read_text(errors="replace")
        res["intervals_all"] = interval_summary(text)
        (out / "step64r_k1024_results.json").write_text(json.dumps(res, indent=1) + "\n")
        try:
            shutil.copy2(out / "step64r_k1024_results.json", BDIR / "step64r_k1024_results.json")
        except Exception as exc:  # pragma: no cover
            print(f"[warn] cópia para {BDIR} falhou: {exc}", flush=True)
        print(f"[done] {out / 'step64r_k1024_results.json'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
