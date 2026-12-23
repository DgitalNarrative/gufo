#!/usr/bin/env python3
"""Step 65 — quanto do MoE se repete dentro de uma passagem de decode (trace de rotas).

Corre por dentro de harness/window.sh — a produção :8001 está em baixo quando isto corre.
Sem build: usa o binário de produção Step 48 (84a4f4ab) e liga só o DS41_EXPERT_TRACE.

Mede o que a proposta externa chamava «dedupe de peritos dentro da passagem»:
por camada e por passagem de verificação (n posições × 6 peritos), quantos ids
distintos existem (unique / 6n) e, com isso, quantos bytes de peritos são lidos
por token. O kernel agrupado já lê cada perito uma vez por grupo (expert_plan);
aqui mede-se o tamanho dessa partilha, não se muda o kernel.

Pedidos, por esta ordem (cada um começa com uma passagem de prefill n > 16):
  1. bat (thinking, 128) — porta de sanidade, como nos passos anteriores
  2. code_t0 greedy (T=0, thinking off, 200 tokens) — decode de referência
  3. code_t0 amostrado (T=1.0, thinking off, 200 tokens) — routing com temperatura

Critérios e contas: evidence/windows/window-note-step65.md (escritos antes de correr).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_step54_common as C  # noqa: E402

BDIR = Path("<work-root>/bench-ds41-step65-20261223")
SRC_BIN = Path("<omitted-binary>/gufo.step48-84a4f4ab")
SHA_OK = "84a4f4abba9950e0653c90368076690bbb263f393f9d9e22999055c994f035f5"
TRACE_PY = "<engine-tree>/tools/expert_stream"
EXPERT_LAYER_BYTES = HERE / "expert_layer_bytes.json"  # bytes de gate+up+down por camada (384 peritos)
VFLOOR = 16  # passagem com n > 16 = prefill (início de pedido)


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def chat_temperature(prompt: str, max_tokens: int, temperature: float,
                     seed: int = 7, thinking: bool = False) -> dict:
    """Igual a C.stream_chat mas com temperatura escolhida."""
    body = {
        "model": C.MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if not thinking:
        body["chat_template_kwargs"] = {"thinking": False}
    req = urllib.request.Request(
        f"{C.BASE_URL}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    first = None
    usage = {}
    parts = []
    with urllib.request.urlopen(req, timeout=360) as r:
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
            ch = obj.get("choices") or []
            if ch:
                d = ch[0].get("delta") or {}
                txt = (d.get("content") or "") + (d.get("reasoning_content") or "")
                if txt:
                    if first is None:
                        first = time.perf_counter()
                    parts.append(txt)
    t1 = time.perf_counter()
    ttft_ms = ((first - t0) * 1000.0) if first else (t1 - t0) * 1000.0
    dec_s = (t1 - first) if first and t1 > first else 0.0
    ctok = usage.get("completion_tokens", 0)
    return {
        "ptok": usage.get("prompt_tokens", 0),
        "ctok": ctok,
        "ttft_ms": round(ttft_ms, 1),
        "decode_tps": round((ctok - 1) / dec_s, 2) if dec_s > 0 and ctok > 1 else 0.0,
        "head": "".join(parts)[:160],
    }


def analyze(trace_path: Path, ctoks: list | None = None, splits: list | None = None) -> dict:
    import numpy as np  # noqa: F401
    sys.path.insert(0, TRACE_PY)
    import expert_trace as ET

    snap, prepares = ET.read_trace(str(trace_path))
    nl = snap.n_layer
    ne = snap.n_expert
    used = snap.used
    if EXPERT_LAYER_BYTES.exists():
        per = json.loads(EXPERT_LAYER_BYTES.read_text())
        slice_b = [float(per[str(l)]) / ne for l in range(nl)]
        bytes_src = f"{EXPERT_LAYER_BYTES.name} (gate+up+down do GGUF)"
    else:
        slice_b = [snap.expert_bytes[l] / ne for l in range(nl)]
        bytes_src = "snapshot.expert_bytes (cache adoptada, não o peso)"

    # passagens: nova passagem quando a camada recua (layer <= anterior)
    passes, cur, prev = [], [], -1
    for p in prepares:
        if p.layer <= prev and cur:
            passes.append(cur)
            cur = []
        cur.append(p)
        prev = p.layer
    if cur:
        passes.append(cur)

    # fases: uma passagem com n > VFLOOR marca o início de um pedido. Um pedido
    # que não faz prefill (cache de prompt) não tem marcador: nesse caso as
    # fronteiras vêm de --splits (índices de passagem), alinhadas pelo relógio.
    if splits:
        bounds = sorted({int(s) for s in splits})
        phases = []
        for bi, s in enumerate(bounds):
            e = bounds[bi + 1] if bi + 1 < len(bounds) else len(passes)
            seg = passes[s:e]
            phases.append({"prefill": [ps for ps in seg if ps[0].n > VFLOOR],
                           "decode": [ps for ps in seg if ps[0].n <= VFLOOR]})
    else:
        phases = []
        for ps in passes:
            n0 = ps[0].n
            if n0 > VFLOOR or not phases:
                phases.append({"prefill": [], "decode": []})
            phases[-1]["prefill" if n0 > VFLOOR else "decode"].append(ps)

    out = {
        "trace": str(trace_path),
        "trace_bytes": trace_path.stat().st_size,
        "n_prepares": len(prepares),
        "n_passes": len(passes),
        "n_layer": nl, "n_expert": ne, "used": used,
        "expert_gib_total": round(sum(slice_b) * ne / 2**30, 2),
        "bytes_source": bytes_src,
        "slice_mib_mean": round(sum(slice_b) / nl / 2**20, 2),
        "phases": [],
    }
    for i, ph in enumerate(phases):
        dec = ph["decode"]
        rec = {"phase": i, "prefills": len(ph["prefill"]), "decode_passes": len(dec)}
        if ph["prefill"]:
            rec["prefill_rows"] = [p[0].n for p in ph["prefill"]]
        if not dec:
            out["phases"].append(rec)
            continue
        rec["rows_hist"] = dict(sorted(Counter(p[0].n for p in dec).items()))
        rec["layers_per_pass_med"] = int(np.median([len(p) for p in dec]))
        slots_tot = uniq_tot = drop_tot = 0
        bytes_naive = bytes_unique = 0.0
        ratios, grp_hist = [], Counter()
        per_layer = [[] for _ in range(nl)]
        for ps in dec:
            s_pass = u_pass = d_pass = 0
            for p in ps:
                ids = p.ids.ravel()
                good = ids[ids >= 0]
                d_pass += int(ids.size - good.size)
                s_pass += int(good.size)
                uniq = np.unique(good)
                u_pass += int(uniq.size)
                if p.layer < nl:
                    per_layer[p.layer].append(uniq.size / max(good.size, 1))
                    bytes_unique += float(uniq.size) * slice_b[p.layer]
                    bytes_naive += float(good.size) * slice_b[p.layer]
                cnt = Counter(good.tolist())
                for k, v in Counter(cnt.values()).items():
                    grp_hist[int(k)] += v
            slots_tot += s_pass
            uniq_tot += u_pass
            drop_tot += d_pass
            ratios.append(u_pass / s_pass if s_pass else 0.0)
        rec.update({
            "slots": slots_tot, "unique": uniq_tot, "dropped": drop_tot,
            "dropped_pct": round(100.0 * drop_tot / (slots_tot + drop_tot), 3) if slots_tot else 0,
            "unique_per_slot": round(uniq_tot / slots_tot, 4) if slots_tot else None,
            "dedupe_pct": round(100.0 * (1 - uniq_tot / slots_tot), 2) if slots_tot else None,
            "unique_per_slot_med": round(float(np.median(ratios)), 4) if ratios else None,
            "unique_per_slot_p10_p90": ([round(float(x), 4) for x in np.percentile(ratios, [10, 90])]
                                        if len(ratios) > 2 else None),
            "group_size_hist": dict(sorted(grp_hist.items())[:8]),
            "moe_gib_naive": round(bytes_naive / 2**30, 3),
            "moe_gib_unique": round(bytes_unique / 2**30, 3),
            "moe_gib_saved": round((bytes_naive - bytes_unique) / 2**30, 3),
            "per_layer_unique_per_slot": [round(float(np.mean(v)), 3) if v else None
                                          for v in per_layer],
        })
        if ctoks and i < len(ctoks) and ctoks[i]:
            c = float(ctoks[i])
            rec["ctok"] = int(c)
            rec["unique_experts_per_token"] = round(uniq_tot / c, 1)
            rec["slots_per_token"] = round(slots_tot / c, 1)
            rec["moe_gib_per_token"] = round(bytes_unique / 2**30 / c, 3)
            rec["moe_gib_per_token_naive"] = round(bytes_naive / 2**30 / c, 3)
            rec["tokens_per_pass"] = round(c / len(dec), 2)
        out["phases"].append(rec)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.environ.get("WINDOW_DIR") or str(BDIR / "out"))
    ap.add_argument("--trace-only", metavar="TRACE", help="analisa um trace já gravado")
    ap.add_argument("--ctok", default="", help="tokens por fase, ex. 40,200 (só com --trace-only)")
    ap.add_argument("--splits", default="", help="índices de passagem onde começa cada fase, ex. 0,16,85")
    args = ap.parse_args()
    ctoks_cli = [int(x) for x in args.ctok.split(",") if x.strip()]
    splits_cli = [int(x) for x in args.splits.split(",") if x.strip()]
    if args.trace_only:
        print(json.dumps(analyze(Path(args.trace_only), ctoks_cli, splits_cli), indent=1))
        return 0

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    BDIR.mkdir(parents=True, exist_ok=True)

    dst = BDIR / "gufo.step48"
    if not dst.exists() or sha(dst) != SHA_OK:
        shutil.copy2(SRC_BIN, dst)
        os.chmod(dst, 0o775)
    if sha(dst) != SHA_OK:
        raise SystemExit("binário do bench não é o Step 48 de produção")
    print(f"[bin] {dst} sha={sha(dst)[:16]} ok", flush=True)

    C.BDIR = BDIR
    C.CAND_BIN = str(dst)
    C.PORT = 8011
    C.BASE_URL = f"http://127.0.0.1:{C.PORT}"

    trace = out / "trace.bin"
    if trace.exists():
        trace.unlink()
    env = dict(C.BASE_ENV)
    env["DS41_STEAL_CAP_GIB"] = "3"        # como a produção (launcher)
    env["DS41_EXPERT_TRACE"] = str(trace)
    gdir = out / "gufo-data"
    gdir.mkdir(exist_ok=True)

    t0 = time.perf_counter()
    proc, log = C.start_server("step65-trace", env, sub=gdir.name)
    res: dict = {
        "step": "step65-dedupe-trace",
        "binary": str(dst),
        "binary_sha256": sha(dst)[:16],
        "env": env,
        "out_dir": str(out),
        "server_log": str(log),
        "trace": str(trace),
    }
    try:
        res["ready_s"] = round(time.perf_counter() - t0, 1)
        res["mem_avail_gib_ready"] = round(C.mem_avail_gib(), 2)

        # 1. porta de sanidade (thinking ligado, como nos passos anteriores)
        bat = C.stream_chat(C.BAT, 128, seed=42, thinking=True)
        res["bat_ok"] = ("0.05" in bat["full"]) or ("5 cents" in bat["full"].lower())
        res["bat"] = {k: bat[k] for k in ("ptok", "ctok", "ttft_ms", "decode_tps")}
        print(f"[bat] ok={res['bat_ok']} {res['bat']}", flush=True)
        if not res["bat_ok"]:
            raise RuntimeError(f"porta de sanidade falhou: {bat['head']!r}")

        # 2. decode de referência: greedy, thinking off
        r1 = C.stream_chat(C.CODE_T0, 200, seed=42, thinking=False)
        res["code_t0_greedy"] = {k: r1[k] for k in ("ptok", "ctok", "ttft_ms", "decode_tps")}
        res["code_t0_greedy"]["head"] = r1["head"][:160]
        print(f"[greedy] {res['code_t0_greedy']}", flush=True)

        # 3. decode amostrado: T=1.0, thinking off
        r2 = chat_temperature(C.CODE_T0, 200, 1.0, seed=7, thinking=False)
        res["code_t0_t1"] = r2
        print(f"[t1] {res['code_t0_t1']}", flush=True)

        res["mem_avail_gib_end"] = round(C.mem_avail_gib(), 2)
    finally:
        C.stop_server(proc)
        res["cache_totals"] = C.parse_cache_totals(log)
        ctoks = []
        for key in ("bat", "code_t0_greedy", "code_t0_t1"):
            if isinstance(res.get(key), dict):
                ctoks.append(int(res[key].get("ctok") or 0))
        try:
            res["analysis"] = analyze(trace, ctoks) if trace.exists() else None
        except Exception as exc:  # pragma: no cover
            res["analysis_error"] = repr(exc)
        (out / "step65_dedupe_results.json").write_text(json.dumps(res, indent=1) + "\n")
        try:
            shutil.copy2(out / "step65_dedupe_results.json", BDIR / "step65_dedupe_results.json")
        except Exception as exc:  # pragma: no cover
            print(f"[warn] cópia para {BDIR} falhou: {exc}", flush=True)
        print(f"[done] {out / 'step65_dedupe_results.json'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
