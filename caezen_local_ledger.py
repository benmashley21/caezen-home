"""The local AI ledger: one JSON line per tool call in the data folder, and weekly totals for the savings meter.

Lines: {"t": ISO UTC time, "tool", "engine", "model", "in", "out", "bytes", "ms", "ok", "host" (server host name, if known)}. The file is capped: past
MAX_BYTES it moves to ledger.1.jsonl (replacing the older one), so at most about twice that is kept.
"""
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import caezen_data

MAX_BYTES = 1024 * 1024
_lock = threading.Lock()


def ledger_file(data_dir=None) -> Path:
    return Path(data_dir or caezen_data.DATA_DIR) / "local-ai" / "ledger.jsonl"


def record(tool: str, engine: str, model: str, input_tokens: int, output_tokens: int, bytes_read: int,
           duration_ms: int, ok: bool, data_dir=None, now=None, host: str = "") -> None:
    """Appends one line. Never raises: a full disk must not break a tool call. `host` is the server's host name only."""
    line = {"t": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"), "tool": tool, "engine": engine,
            "model": model, "in": int(input_tokens), "out": int(output_tokens), "bytes": int(bytes_read),
            "ms": int(duration_ms), "ok": bool(ok)}
    if host:
        line["host"] = str(host)
    path = ledger_file(data_dir)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_BYTES:
                path.replace(path.with_name("ledger.1.jsonl"))
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, separators=(",", ":")) + "\n")
    except OSError:
        pass


def read_lines(data_dir=None) -> list:
    out = []
    path = ledger_file(data_dir)
    for p in (path.with_name("ledger.1.jsonl"), path):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        for raw in text.splitlines():
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append(row)
    return out


def reading_speed(engine: str, model: str, data_dir=None, recent: int = 20, min_tokens: int = 500, host: str = "") -> float:
    """Tokens read per second: the median over the latest `recent` successful calls for this engine, model and host
    (lines saved before hosts were recorded count for any host) that read at least `min_tokens` tokens. 0.0 when there
    is no such history."""
    speeds = []
    for row in read_lines(data_dir):
        try:
            if not row.get("ok") or row.get("engine") != engine or row.get("model") != model:
                continue
            if host and row.get("host") and row.get("host") != host:
                continue
            tokens, ms = int(row.get("in") or 0), int(row.get("ms") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if tokens >= min_tokens and ms > 0:
            speeds.append(tokens / (ms / 1000))
    speeds = sorted(speeds[-recent:])
    if not speeds:
        return 0.0
    mid = len(speeds) // 2
    return speeds[mid] if len(speeds) % 2 else (speeds[mid - 1] + speeds[mid]) / 2


def totals(days: int = 7, data_dir=None, now=None) -> dict:
    """Calls, tokens and bytes over the last `days` days, overall and per tool."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    result = {"days": days, "calls": 0, "ok": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0, "bytes_read": 0,
              "duration_ms": 0, "by_tool": {}}
    for row in read_lines(data_dir):
        try:
            when = datetime.strptime(row["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError, TypeError):
            continue
        if when < since:
            continue
        for into in (result, result["by_tool"].setdefault(str(row.get("tool", "")), {"calls": 0, "input_tokens": 0, "output_tokens": 0, "bytes_read": 0})):
            into["calls"] += 1
            into["input_tokens"] += int(row.get("in") or 0)
            into["output_tokens"] += int(row.get("out") or 0)
            into["bytes_read"] += int(row.get("bytes") or 0)
        result["ok" if row.get("ok") else "errors"] += 1
        result["duration_ms"] += int(row.get("ms") or 0)
    return result


def weekly_totals(data_dir=None, now=None) -> dict:
    return totals(7, data_dir, now)


def window_totals(start_ms: int, end_ms: int, data_dir=None, rows=None) -> dict:
    """Successful calls and tokens with start_ms <= time <= end_ms (epoch ms), plus `any` (the ledger has a line at
    all). `rows` lets a caller that caches read_lines() pass them in. Old lines without token fields count as zero."""
    rows = read_lines(data_dir) if rows is None else rows
    result = {"any": bool(rows), "calls": 0, "input_tokens": 0, "output_tokens": 0}
    for row in rows:
        try:
            when = datetime.strptime(row["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000
        except (KeyError, ValueError, TypeError):
            continue
        if not start_ms <= when <= end_ms or not row.get("ok"):
            continue
        result["calls"] += 1
        for key, field in (("input_tokens", "in"), ("output_tokens", "out")):
            try:
                result[key] += max(0, int(row.get(field) or 0))
            except (TypeError, ValueError, OverflowError):
                pass
    return result
