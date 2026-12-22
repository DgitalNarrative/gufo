#!/usr/bin/env python3
"""Equal-condition DSpark measurement on live :8001. Zero config/kernel changes."""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8001/v1/chat/completions"
LOG = Path("<work-root>/logs/gufo-ds41-1214.log")
OUT = Path("<work-root>/bench-ds41-step58b-dspark-20261222")
CODE_T0 = (
    "Write a C++20 lock-free bounded MPSC queue with cache-line padding and acquire/release "
    "ordering. No prose, code only."
)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clients() -> str:
    return subprocess.check_output(
        ["ss", "-tn", "state", "established", "( sport = :8001 )"],
        text=True,
    )


def refuse_if_busy() -> None:
    lines = [ln for ln in clients().splitlines()[1:] if ln.strip()]
    if lines:
        raise SystemExit("refusing: :8001 has a client\n" + "\n".join(lines))


def post_nonstream(body: dict) -> dict:
    req = urllib.request.Request(
        URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.load(resp)
    wall = time.time() - t0
    usage = data.get("usage") or {}
    msg = ((data.get("choices") or [{}])[0].get("message") or {})
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    gufo = usage.get("gufo") or {}
    return {
        "wall_s": round(wall, 3),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "decode_tps": usage.get("completion_tokens_per_second"),
        "ttft_ms": gufo.get("ttft_ms"),
        "content_len": len(content),
        "reasoning_len": len(reasoning) if isinstance(reasoning, str) else None,
        "content_sha256": sha256_text(content),
        "content_head": content[:120],
        "has_think_tag": "<think>" in content or "</think>" in content,
        "finish_reason": ((data.get("choices") or [{}])[0].get("finish_reason")),
    }


def post_stream(body: dict) -> dict:
    req = urllib.request.Request(
        URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    t0 = time.time()
    usage = None
    chunks: list[str] = []
    reasoning_chunks: list[str] = []
    finish = None
    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
            except Exception:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            ch = obj.get("choices") or []
            if not ch:
                continue
            finish = ch[0].get("finish_reason") or finish
            delta = ch[0].get("delta") or {}
            if delta.get("content"):
                chunks.append(delta["content"])
            if delta.get("reasoning_content"):
                reasoning_chunks.append(delta["reasoning_content"])
    wall = time.time() - t0
    content = "".join(chunks)
    reasoning = "".join(reasoning_chunks)
    usage = usage or {}
    gufo = usage.get("gufo") or {}
    return {
        "wall_s": round(wall, 3),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "decode_tps": usage.get("completion_tokens_per_second"),
        "ttft_ms": gufo.get("ttft_ms"),
        "content_len": len(content),
        "reasoning_len": len(reasoning),
        "content_sha256": sha256_text(content),
        "content_head": content[:120],
        "has_think_tag": "<think>" in content or "</think>" in content,
        "finish_reason": finish,
    }


def body_step32(stream: bool = False) -> dict:
    return {
        "model": "DeepSeek-V4.1-Flash-1214",
        "messages": [{"role": "user", "content": CODE_T0}],
        "max_tokens": 220,
        "temperature": 0.0,
        "seed": 7,
        "reasoning_effort": "none",
        "chat_template_kwargs": {"thinking": False},
        "stream": stream,
        **({"stream_options": {"include_usage": True}} if stream else {}),
    }


def body_step58() -> dict:
    return {
        "model": "DeepSeek-V4.1-Flash-1214",
        "messages": [{"role": "user", "content": CODE_T0}],
        "max_tokens": 220,
        "temperature": 0.0,
        "seed": 7,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"thinking": False},
    }


def main() -> None:
    refuse_if_busy()
    log_before = LOG.stat().st_size
    rows = []
    for i, name in enumerate(("a1", "a2", "a3", "a4", "a5"), start=1):
        refuse_if_busy()
        row = post_nonstream(body_step32(False))
        row["name"] = name
        row["protocol"] = "step32_live_nonstream"
        rows.append(row)
        print(json.dumps(row), flush=True)
    for name in ("b1", "b2", "b3", "b4"):
        refuse_if_busy()
        row = post_stream(body_step58())
        row["name"] = name
        row["protocol"] = "step58_shape_stream"
        rows.append(row)
        print(json.dumps(row), flush=True)
    refuse_if_busy()
    row = post_nonstream(body_step32(False))
    row["name"] = "a6_after_b"
    row["protocol"] = "step32_live_nonstream"
    rows.append(row)
    print(json.dumps(row), flush=True)
    log_after = LOG.read_text(errors="replace")
    # Byte size is not a character index; slice from a unique marker instead.
    marker = "bench-ds41-step58b-dspark-start"
    (OUT / "client_results.json").write_text(json.dumps({"log_before": log_before, "rows": rows}, indent=2))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
