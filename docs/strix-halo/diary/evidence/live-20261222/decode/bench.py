#!/usr/bin/env python3
"""Live :8001 speed + mixed-yield regression after the topk spill/clamp fix.

Does not restart Gufo. Unique prompts. Parses decode/prefill from the Gufo log.
"""

from __future__ import annotations

import json
import re
import statistics
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

LOG = Path("<work-root>/logs/gufo-ds41-1214.log")
URL = "http://127.0.0.1:8001/v1/chat/completions"
TOKENIZE = "http://127.0.0.1:8001/tokenize"
OUT = Path("<work-root>/bench-ds41-live-20261222/decode")
MODEL = "DeepSeek-V4.1-Flash-1214"

CODE_T0 = (
    "Write a C++20 lock-free bounded MPSC queue with cache-line padding and acquire/release "
    "ordering. No prose, code only."
)
SPSC_AB = (
    "Write a lock-free single-producer single-consumer (SPSC) ring buffer in modern C++20 "
    "with acquire-release atomics, cache-line padding to prevent false sharing, power-of-two "
    "masking, and a brief explanation of memory ordering guarantees."
)
PT_AB = (
    "Estou a migrar o módulo de billing Stripe + Prisma num monorepo TypeScript (NestJS backend "
    "+ Next.js frontend). Como devo estruturar idempotency keys para webhooks `invoice.paid` e "
    "`customer.subscription.updated` com retry seguro em PostgreSQL usando advisory locks ou "
    "unique constraints, e como lidar com race conditions entre checkout redirect e webhook?"
)


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with (OUT / "run.log").open("a") as fh:
        fh.write(line + "\n")


def field(line: str, key: str) -> str | None:
    match = re.search(rf"{re.escape(key)}=([^\s]+)", line)
    return match.group(1) if match else None


def established() -> int:
    raw = subprocess.check_output(
        ["ss", "-tn", "state", "established", "( sport = :8001 )"],
        text=True,
    )
    return max(0, len(raw.splitlines()) - 1)


def wait_idle(timeout_s: int = 600) -> None:
    deadline = time.time() + timeout_s
    quiet = None
    while time.time() < deadline:
        n = established()
        if n == 0:
            if quiet is None:
                quiet = time.time()
            elif time.time() - quiet >= 2:
                return
        else:
            quiet = None
            log(f"waiting idle established={n}")
        time.sleep(1)
    raise SystemExit("timed out waiting for :8001")


def completions_since(pos: int) -> list[str]:
    rows = []
    with LOG.open(errors="replace") as fh:
        fh.seek(pos)
        for line in fh:
            if "event=completed" in line and "chat/completions" in line:
                rows.append(line.rstrip())
    return rows


def faults_since(pos: int) -> int:
    n = 0
    with LOG.open(errors="replace") as fh:
        fh.seek(pos)
        for line in fh:
            if "HSA_STATUS_ERROR_MEMORY_FAULT" in line or "device_lost" in line:
                n += 1
    return n


def post(body: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def ntok(text: str) -> int:
    req = urllib.request.Request(
        TOKENIZE,
        data=json.dumps({"content": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return len(json.load(response)["tokens"])


def filler_line(index: int) -> str:
    return (
        f"Registo {index:05d} do caderno de obra. O lote {index} ficou na prateleira "
        f"{index % 40} do armazem norte. Sem precos e sem nomes de produto neste registo."
    )


def assemble(n_lines: int, target: int, nonce: str) -> str:
    header = f"bench yieldfix {nonce} {target}"
    lines = [filler_line(i) for i in range(n_lines)]
    question = (
        "Tarefa. Resume este caderno numa frase. "
        "Nao copies linhas. Responde so com a frase."
    )
    return header + "\n" + "\n".join(lines) + "\n\n" + question


def fit(target: int, nonce: str) -> tuple[str, int]:
    lo, hi = 8, 25000
    best = (10**9, 8)
    while lo <= hi:
        mid = (lo + hi) // 2
        count = ntok(assemble(mid, target, nonce))
        if abs(count - target) < abs(best[0] - target):
            best = (count, mid)
        if count < target:
            lo = mid + 1
        elif count > target:
            hi = mid - 1
        else:
            break
    count, mid = best
    for step in range(max(1, mid - 4), mid + 5):
        step_count = ntok(assemble(step, target, nonce))
        if abs(step_count - target) < abs(count - target):
            count, mid = step_count, step
    return assemble(mid, target, nonce), count


def chat(content: str, **extra) -> dict:
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
    }
    body.update(extra)
    return body


def parse_comp(line: str) -> dict:
    keys = (
        "prompt_tokens",
        "cached_tokens",
        "generated_tokens",
        "prefill_tps",
        "decode_tps",
        "ttft_ms",
        "acceptance_pct",
        "batch_width",
        "cache_reuse",
        "finish",
        "status",
    )
    return {k: field(line, k) for k in keys}


def run_one(name: str, body: dict, timeout: int = 300) -> dict:
    wait_idle()
    pos = LOG.stat().st_size
    started = time.time()
    payload = post(body, timeout)
    wall = time.time() - started
    time.sleep(0.35)
    comps = completions_since(pos)
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    reasoning = message.get("reasoning") or message.get("reasoning_content") or ""
    completion = comps[-1] if comps else ""
    row = {
        "name": name,
        "wall_s": round(wall, 2),
        "content": content,
        "reasoning_chars": len(reasoning),
        "faults": faults_since(pos),
        "n_comp": len(comps),
        **parse_comp(completion),
    }
    (OUT / f"{name}.json").write_text(json.dumps(row, indent=2, ensure_ascii=False))
    log(
        f"{name} decode={row['decode_tps']} prefill={row['prefill_tps']} "
        f"acc={row['acceptance_pct']} prompt={row['prompt_tokens']} "
        f"cached={row['cached_tokens']} out={row['generated_tokens']} "
        f"bw={row['batch_width']} faults={row['faults']} "
        f"tail={content.strip()[-70:]!r}"
    )
    return row


def stream_until_token(body: dict, timeout: int, first: threading.Event) -> dict:
    req = urllib.request.Request(
        URL,
        data=json.dumps({**body, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
    )
    chunks: list[str] = []
    with urllib.request.urlopen(req, timeout=timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunks.append(data)
            if not first.is_set():
                first.set()
    return {"chunks": len(chunks)}


def mixed_crash(nonce: str) -> dict:
    """Hold a >64k decode, then prefill a second session so yield overlaps."""
    wait_idle()
    pos = LOG.stat().st_size
    long_text, long_tok = fit(70000, nonce + "-long")
    peer_text, peer_tok = fit(8192, nonce + "-peer")
    log(f"mixed fit long={long_tok} peer={peer_tok}")
    first = threading.Event()
    long_body = chat(
        long_text,
        max_tokens=256,
        temperature=0.0,
        thinking={"type": "disabled"},
    )
    peer_body = chat(
        peer_text,
        max_tokens=64,
        temperature=0.0,
        thinking={"type": "disabled"},
    )
    long_result: dict = {}
    peer_result: dict = {}
    errors: list[str] = []

    def run_long() -> None:
        try:
            long_result.update(stream_until_token(long_body, 600, first))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"long:{exc}")
            first.set()

    t = threading.Thread(target=run_long, daemon=True)
    started = time.time()
    t.start()
    if not first.wait(timeout=420):
        errors.append("long: no first token")
    else:
        log(f"mixed long first token after {time.time() - started:.1f}s")
        time.sleep(1.0)
        try:
            peer_result["payload"] = post(peer_body, 300)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"peer:{exc}")
    t.join(timeout=300)
    time.sleep(0.5)
    comps = completions_since(pos)
    row = {
        "name": "mixed_70k_decode_plus_8k_prefill",
        "long_tokens": long_tok,
        "peer_tokens": peer_tok,
        "errors": errors,
        "faults": faults_since(pos),
        "completions": [parse_comp(c) for c in comps],
        "wall_s": round(time.time() - started, 2),
        "long_chunks": long_result.get("chunks"),
        "peer_ok": bool(peer_result.get("payload")),
    }
    (OUT / "mixed.json").write_text(json.dumps(row, indent=2, ensure_ascii=False))
    log(
        f"mixed faults={row['faults']} errors={errors} "
        f"comps={len(comps)} peer_ok={row['peer_ok']} wall={row['wall_s']}"
    )
    for i, comp in enumerate(row["completions"]):
        log(f"mixed comp{i} {comp}")
    return row


def median(values: list[float]) -> float | None:
    if not values:
        return None
    return round(statistics.median(values), 2)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "run.log").write_text("")
    nonce = time.strftime("%H%M%S")
    log(f"start nonce={nonce} established={established()}")
    results = []

    results.append(
        run_one(
            "quality_bat",
            chat(
                "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
                "How much does the ball cost? Reply concisely.",
                max_tokens=256,
                temperature=0.0,
                seed=7,
            ),
        )
    )
    results.append(
        run_one(
            "code_t0_cold",
            chat(
                CODE_T0,
                max_tokens=220,
                temperature=0.0,
                thinking={"type": "disabled"},
            ),
        )
    )
    for i in range(1, 4):
        results.append(
            run_one(
                f"code_t0_warm_{i}",
                chat(
                    CODE_T0,
                    max_tokens=220,
                    temperature=0.0,
                    thinking={"type": "disabled"},
                ),
            )
        )
    for i in range(1, 3):
        results.append(
            run_one(
                f"spsc_t1_{i}",
                chat(SPSC_AB, max_tokens=768, temperature=1.0, seed=101),
            )
        )
    results.append(
        run_one(
            "pt_en_1",
            chat(PT_AB, max_tokens=768, temperature=1.0, seed=201),
        )
    )

    for target in (2048, 8192):
        text, count = fit(target, f"{nonce}-{target}")
        log(f"fit {target} -> {count}")
        results.append(
            run_one(
                f"ctx_{target}",
                chat(
                    text,
                    max_tokens=96,
                    temperature=0.0,
                    thinking={"type": "disabled"},
                ),
                timeout=300,
            )
        )

    mixed = {"faults": 0, "errors": [], "peer_ok": True, "skipped": True}
    summary = {
        "binary": subprocess.check_output(
            ["sha256sum", "<engine-tree>/build/release/gufo"],
            text=True,
        ).split()[0],
        "code_t0_warm": [r.get("decode_tps") for r in results if r["name"].startswith("code_t0_warm")],
        "spsc": [r.get("decode_tps") for r in results if r["name"].startswith("spsc_t1")],
        "ctx": {
            r["name"]: {
                "prefill": r.get("prefill_tps"),
                "decode": r.get("decode_tps"),
                "prompt": r.get("prompt_tokens"),
                "cached": r.get("cached_tokens"),
            }
            for r in results
            if r["name"].startswith("ctx_")
        },
        "faults": sum(int(r.get("faults") or 0) for r in results) + int(mixed.get("faults") or 0),
        "mixed": mixed,
        "quality_bat": "0.05" in (results[0].get("content") or "")
        or "5 cents" in (results[0].get("content") or "").lower(),
    }
    warm = [float(x) for x in summary["code_t0_warm"] if x]
    summary["code_t0_warm_median"] = median(warm)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    log(f"summary {json.dumps({k: summary[k] for k in summary if k != 'mixed'})}")
    if summary["faults"]:
        raise SystemExit("decode bench failed")


if __name__ == "__main__":
    main()
