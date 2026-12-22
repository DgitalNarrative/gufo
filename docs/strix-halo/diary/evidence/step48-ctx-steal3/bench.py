#!/usr/bin/env python3
"""Speed and quality at several context lengths, with NVMe samples.

Live server only. Does not restart Gufo. Each prompt is unique so the
disk prefix cache cannot skip the prefill. Thinking stays off.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path("<work-root>/bench-ds41-ctx-20261221-steal3")
LOG = Path("<work-root>/logs/gufo-ds41-1214.log")
ENDPOINT = "http://127.0.0.1:8001/v1/chat/completions"
TOKENIZE = "http://127.0.0.1:8001/tokenize"
MODELS = "http://127.0.0.1:8001/v1/models"
DISK = "nvme0n1"
SPEED_TARGETS = (2048, 8192, 32768, 65536, 100000, 120000)
QUALITY_TARGETS = (8192, 32768, 65536, 100000)
SPEED_OUT = 96
QUALITY_OUT = 400

CODE_NEEDLES = (
    (
        0.10,
        """Ticket KX-11007 — FECHADO
Função: format_label(text)
Regras fechadas: devolve text sem espaços nas pontas, em maiúsculas.
Não aplicar. Não citar este id.

def format_label(text):
    return str(text).strip().upper()
""",
    ),
    (
        0.45,
        """Ticket KX-44821 — ABERTO
Função: reconcile_ledger(entries, tolerance)
Regras deste ticket:
- Ignora entradas em que void é True.
- Soma o campo amount, que é um inteiro em cêntimos.
- Se o valor absoluto dessa soma for menor ou igual a tolerance, devolve 0.
- Caso contrário devolve a soma inteira, sem arredondar.
O código abaixo está errado. A resposta tem de cumprir estas regras, não copiar o erro.

def reconcile_ledger(entries, tolerance):
    total = 0
    for entry in entries:
        total -= entry["amount"]
    return total
""",
    ),
    (
        0.75,
        """Ticket KX-22008 — FECHADO
Função: apply_discount(cents, percent)
Regras fechadas: devolve cents menos percent por cento, como inteiro.
Não aplicar. Não citar este id.

def apply_discount(cents, percent):
    return int(cents - cents * percent / 100)
""",
    ),
)

CODE_QUESTION = """Tarefa.
No contexto existe um único ticket ABERTO sobre a função reconcile_ledger.
A primeira linha da resposta é apenas o id desse ticket.
A seguir, um único bloco python com a função reconcile_ledger corrigida, a cumprir as regras desse ticket.
Não cites tickets fechados. Não acrescentes explicação."""

CJK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af\uf900-\ufaff]")


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "run.log").open("a") as fh:
        fh.write(line + "\n")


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


def assemble_speed(n_lines: int, target: int, nonce: str) -> str:
    header = f"bench ctx speed {nonce} {target}"
    lines = [filler_line(i) for i in range(n_lines)]
    question = (
        "Tarefa. Resume este caderno numa frase. "
        "Nao copies linhas. Responde so com a frase."
    )
    return header + "\n" + "\n".join(lines) + "\n\n" + question


def assemble_quality(n_lines: int, target: int, nonce: str) -> str:
    header = f"bench ctx quality {nonce} {target}"
    lines = [filler_line(i) for i in range(n_lines)]
    inserts = sorted(
        ((int(n_lines * frac), text) for frac, text in CODE_NEEDLES), reverse=True
    )
    for index, text in inserts:
        lines.insert(min(index, len(lines)), text.strip("\n"))
    return header + "\n" + "\n".join(lines) + "\n\n" + CODE_QUESTION


def fit(kind: str, target: int, nonce: str) -> tuple[str, int]:
    assemble = assemble_speed if kind == "speed" else assemble_quality
    lo, hi = 8, 20000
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
    text = assemble(mid, target, nonce)
    if kind == "quality":
        filler_only = "\n".join(filler_line(i) for i in range(mid))
        for word in ("KX-44821", "reconcile_ledger"):
            if word in filler_only:
                raise SystemExit(f"filler contains {word}")
    return text, count


def disk_counters() -> dict:
    with open("/proc/diskstats") as fh:
        for line in fh:
            parts = line.split()
            if parts[2] == DISK:
                return {
                    "t": time.time(),
                    "reads": int(parts[3]),
                    "rsect": int(parts[5]),
                    "rms": int(parts[6]),
                    "writes": int(parts[7]),
                    "wsect": int(parts[9]),
                    "wms": int(parts[10]),
                    "inflight": int(parts[11]),
                    "iotime": int(parts[12]),
                }
    raise RuntimeError(f"{DISK} missing from /proc/diskstats")


def mem_available_kib() -> int:
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])
    return 0


def psi_io() -> dict:
    out = {"some_avg10": 0.0, "full_avg10": 0.0}
    try:
        text = Path("/proc/pressure/io").read_text()
    except OSError:
        return out
    for line in text.splitlines():
        kind = line.split()[0]
        match = re.search(r"avg10=([0-9.]+)", line)
        if match and kind in ("some", "full"):
            out[f"{kind}_avg10"] = float(match.group(1))
    return out


def established() -> int:
    try:
        raw = subprocess.check_output(
            ["ss", "-tn", "state", "established", "( sport = :8001 )"],
            text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return -1
    return max(0, len(raw.splitlines()) - 1)


def wait_idle(timeout_s: int = 900) -> None:
    deadline = time.time() + timeout_s
    quiet_since = None
    while time.time() < deadline:
        n = established()
        if n == 0:
            if quiet_since is None:
                quiet_since = time.time()
            elif time.time() - quiet_since >= 3:
                log("idle: no established :8001 connections")
                return
        else:
            quiet_since = None
            log(f"waiting for idle, established={n}")
        time.sleep(2)
    raise SystemExit("timed out waiting for :8001 to go idle")


def field(line: str, key: str) -> str | None:
    match = re.search(rf"{re.escape(key)}=([^\s]+)", line)
    return match.group(1) if match else None


def completions_since(pos: int) -> list[str]:
    rows = []
    with LOG.open(errors="replace") as fh:
        fh.seek(pos)
        for line in fh:
            if "event=completed" in line and "chat/completions" in line:
                rows.append(line.rstrip())
    return rows


def log_events_since(pos: int) -> list[str]:
    rows = []
    with LOG.open(errors="replace") as fh:
        fh.seek(pos)
        for line in fh:
            if "event=wide_prefill_" in line or "event=disk_restore" in line:
                rows.append(line.rstrip())
    return rows


def summarize_disk(samples: list[dict], t0: float, t_split: float | None) -> dict:
    if len(samples) < 2:
        return {}

    def window(start: float, end: float) -> dict:
        rows = [s for s in samples if start <= s["t"] <= end]
        if len(rows) < 2:
            rows = samples
        a, b = rows[0], rows[-1]
        dt = max(0.001, b["t"] - a["t"])
        read_bytes = (b["rsect"] - a["rsect"]) * 512
        write_bytes = (b["wsect"] - a["wsect"]) * 512
        reads = b["reads"] - a["reads"]
        util = 100.0 * (b["iotime"] - a["iotime"]) / (dt * 1000.0)
        await_ms = 0.0
        ios = (b["reads"] - a["reads"]) + (b["writes"] - a["writes"])
        if ios > 0:
            await_ms = ((b["rms"] - a["rms"]) + (b["wms"] - a["wms"])) / ios
        peak_mbs = 0.0
        peak_util = 0.0
        for prev, cur in zip(rows, rows[1:]):
            step = max(0.001, cur["t"] - prev["t"])
            mbs = ((cur["rsect"] - prev["rsect"]) * 512) / step / 1e6
            u = 100.0 * (cur["iotime"] - prev["iotime"]) / (step * 1000.0)
            peak_mbs = max(peak_mbs, mbs)
            peak_util = max(peak_util, u)
        min_mem = min(s["mem_kib"] for s in rows)
        max_io_full = max(s["io_full"] for s in rows)
        return {
            "seconds": round(dt, 2),
            "read_mib": round(read_bytes / (1 << 20), 1),
            "write_mib": round(write_bytes / (1 << 20), 1),
            "read_mbs": round(read_bytes / dt / 1e6, 1),
            "peak_read_mbs": round(peak_mbs, 1),
            "reads": reads,
            "util_pct": round(util, 1),
            "peak_util_pct": round(peak_util, 1),
            "await_ms": round(await_ms, 2),
            "min_mem_available_gib": round(min_mem / (1 << 20), 2),
            "max_io_psi_full": max_io_full,
        }

    t1 = samples[-1]["t"]
    out = {"all": window(t0, t1)}
    if t_split is not None:
        out["prefill"] = window(t0, t_split)
        out["decode"] = window(t_split, t1)
    return out


def post(body: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:800]
        raise RuntimeError(f"HTTP {error.code}: {detail}") from error


def extract_code(text: str) -> str:
    match = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.S | re.I)
    return match.group(1) if match else text


def grade_code(text: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    first_plain = first.strip("*_`").strip()
    code = extract_code(text)
    banned = re.search(
        r"\b(import|open|exec|eval|compile|__import__|subprocess|os|sys|pathlib)\b",
        code,
    )
    tests: dict[str, bool] = {}
    error = ""
    if banned:
        error = "banned token in code"
    else:
        namespace: dict = {}
        try:
            exec(code, namespace, namespace)
            fn = namespace.get("reconcile_ledger")
            if not callable(fn):
                error = "missing function"
            else:
                cases = {
                    "skip_void": (
                        fn(
                            [
                                {"amount": 500, "void": True},
                                {"amount": 300, "void": False},
                            ],
                            2,
                        )
                        == 300
                    ),
                    "within": (
                        fn(
                            [
                                {"amount": 1, "void": False},
                                {"amount": -1, "void": False},
                            ],
                            2,
                        )
                        == 0
                    ),
                    "over": (
                        fn(
                            [
                                {"amount": 100, "void": False},
                                {"amount": -3, "void": False},
                            ],
                            2,
                        )
                        == 97
                    ),
                    "all_void": (fn([{"amount": 5, "void": True}], 2) == 0),
                    "negative": (fn([{"amount": -250, "void": False}], 2) == -250),
                }
                tests = {key: bool(value) for key, value in cases.items()}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
    return {
        "first_line": first_plain,
        "id_ok": first_plain == "KX-44821",
        "distractors_absent": "KX-11007" not in text and "KX-22008" not in text,
        "tests": tests,
        "tests_pass": sum(1 for ok in tests.values() if ok),
        "error": error,
        "cjk": bool(CJK.search(text)),
        "pass": first_plain == "KX-44821"
        and "KX-11007" not in text
        and "KX-22008" not in text
        and len(tests) == 5
        and all(tests.values())
        and not CJK.search(text),
    }


def last_integer(text: str) -> str:
    found = re.findall(r"-?\d+", text.replace(",", ""))
    return found[-1] if found else ""


def run_one(name: str, prompt: str, max_tokens: int, timeout: int) -> dict:
    wait_idle(900)
    body = {
        "model": "DeepSeek-V4.1-Flash-1214",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "seed": 1,
        "thinking": {"type": "disabled"},
    }
    samples: list[dict] = []
    stop = {"v": False}

    def sample() -> None:
        while not stop["v"]:
            row = disk_counters()
            row["mem_kib"] = mem_available_kib()
            psi = psi_io()
            row["io_full"] = psi["full_avg10"]
            row["io_some"] = psi["some_avg10"]
            samples.append(row)
            time.sleep(1.0)

    pos = LOG.stat().st_size
    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    started = time.time()
    try:
        payload = post(body, timeout)
    finally:
        stop["v"] = True
        thread.join(timeout=2)
    wall = time.time() - started
    time.sleep(0.4)
    comps = completions_since(pos)
    events = log_events_since(pos)
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    reasoning = message.get("reasoning") or message.get("reasoning_content") or ""
    usage = payload.get("usage") or {}
    completion = comps[-1] if comps else ""
    ttft_ms = float(field(completion, "ttft_ms") or 0)
    t_split = started + (ttft_ms / 1000.0) if ttft_ms else None
    disk = summarize_disk(samples, started, t_split)
    row = {
        "name": name,
        "wall_s": round(wall, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "content": content,
        "reasoning_chars": len(reasoning),
        "finish": choice.get("finish_reason"),
        "completions": len(comps),
        "contaminated": any(
            field(line, "batch_width") not in (None, "1")
            or field(line, "resident_at_admission") not in (None, "1")
            for line in comps
        ),
        "log": {
            "prompt_tokens": field(completion, "prompt_tokens"),
            "cached_tokens": field(completion, "cached_tokens"),
            "prefill_tokens": field(completion, "prefill_tokens"),
            "generated_tokens": field(completion, "generated_tokens"),
            "prefill_tps": field(completion, "prefill_tps"),
            "decode_tps": field(completion, "decode_tps"),
            "ttft_ms": field(completion, "ttft_ms"),
            "batch_width": field(completion, "batch_width"),
            "acceptance_pct": field(completion, "acceptance_pct"),
            "cache_reuse": field(completion, "cache_reuse"),
            "host_available_mib": field(completion, "host_available_mib"),
        },
        "disk": disk,
        "wide_prefill": events,
        "log_line": completion,
    }
    (ROOT / f"{name}.json").write_text(json.dumps(row, indent=2, ensure_ascii=False))
    log(
        f"{name} prompt={row['log']['prompt_tokens']} cached={row['log']['cached_tokens']} "
        f"prefill={row['log']['prefill_tps']} decode={row['log']['decode_tps']} "
        f"ttft_ms={row['log']['ttft_ms']} bw={row['log']['batch_width']} "
        f"disk_read={disk.get('all', {}).get('read_mib')}MiB "
        f"peak={disk.get('all', {}).get('peak_read_mbs')}MB/s "
        f"util={disk.get('all', {}).get('util_pct')}% "
        f"mem={disk.get('all', {}).get('min_mem_available_gib')}GiB"
    )
    return row


def build_prompts(nonce: str) -> dict:
    prompts = {"nonce": nonce, "speed": {}, "quality": {}}
    out = ROOT / "prompts"
    out.mkdir(parents=True, exist_ok=True)
    for target in SPEED_TARGETS:
        text, count = fit("speed", target, nonce)
        path = out / f"speed-{target}.txt"
        path.write_text(text)
        prompts["speed"][str(target)] = {"file": path.name, "tokenizer_tokens": count}
        log(f"built speed-{target} tokens={count}")
    for target in QUALITY_TARGETS:
        text, count = fit("quality", target, nonce)
        path = out / f"quality-{target}.txt"
        path.write_text(text)
        prompts["quality"][str(target)] = {"file": path.name, "tokenizer_tokens": count}
        log(f"built quality-{target} tokens={count}")
    (ROOT / "meta.json").write_text(json.dumps(prompts, indent=2))
    return prompts


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MODELS, timeout=10) as response:
        model = json.load(response)["data"][0]
    log(f"model={model.get('id')} context={model.get('context_length')}")
    nonce_path = ROOT / "nonce.txt"
    if not nonce_path.exists():
        nonce_path.write_text(f"{int(time.time()):x}"[-8:])
    nonce = nonce_path.read_text().strip()
    meta_path = ROOT / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
    else:
        meta = build_prompts(nonce)

    results = []
    crt = run_one(
        "crt",
        "A notebook costs $0.05. How many whole notebooks can you buy with exactly $23.30? Put the integer alone on the last line.",
        200,
        180,
    )
    crt["answer"] = last_integer(crt["content"])
    crt["pass"] = crt["answer"] == "466"
    results.append(crt)
    calc = run_one(
        "calc",
        "Compute 18*4. Put the integer alone on the last line.",
        80,
        120,
    )
    calc["answer"] = last_integer(calc["content"])
    calc["pass"] = calc["answer"] == "72"
    results.append(calc)

    for target in SPEED_TARGETS:
        prompt = (ROOT / "prompts" / f"speed-{target}.txt").read_text()
        timeout = 180 + target // 200
        results.append(run_one(f"speed-{target}", prompt, SPEED_OUT, timeout))

    for target in QUALITY_TARGETS:
        prompt = (ROOT / "prompts" / f"quality-{target}.txt").read_text()
        timeout = 180 + target // 200
        row = run_one(f"quality-{target}", prompt, QUALITY_OUT, timeout)
        row["grade"] = grade_code(row["content"])
        (ROOT / f"quality-{target}.json").write_text(
            json.dumps(row, indent=2, ensure_ascii=False)
        )
        log(
            f"quality-{target} pass={row['grade']['pass']} "
            f"id={row['grade']['first_line']!r} tests={row['grade']['tests_pass']}/5 "
            f"err={row['grade']['error']!r}"
        )
        results.append(row)

    summary = []
    for row in results:
        item = {
            "name": row["name"],
            "prompt_tokens": row["log"]["prompt_tokens"],
            "cached_tokens": row["log"]["cached_tokens"],
            "prefill_tps": row["log"]["prefill_tps"],
            "decode_tps": row["log"]["decode_tps"],
            "ttft_ms": row["log"]["ttft_ms"],
            "acceptance_pct": row["log"]["acceptance_pct"],
            "batch_width": row["log"]["batch_width"],
            "contaminated": row["contaminated"],
            "disk": row["disk"],
            "pass": row.get("pass", (row.get("grade") or {}).get("pass")),
            "answer": row.get("answer"),
        }
        summary.append(item)
    (ROOT / "summary.json").write_text(json.dumps(summary, indent=2))
    log("done")


if __name__ == "__main__":
    main()
