"""Model mix for the usage popover: each model's share of Claude Code tokens over a window.

Reads every .jsonl under ~/.claude/projects, subagent folders included. Each file is read from where the last scan
stopped, so a scan reads only new bytes. Counts are kept per minute and per model in a cache file in the data folder,
with the four token types apart (input, output, cache write, cache read) so the price weighting can be worked out.
A message is counted once, however many times its line is written (streaming repeats it). Cache reads are not part of
the token share; they only count in the price weighting.

Minute granularity: a window includes every minute from the one its start falls in, up to but not including its end.
"""
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from caezen_data import DAY_MS, DATA_DIR
from caezen_move_paths import long_path
from caezen_prices import price_for, weighted_value
from caezen_usage import parse_iso_ms

CACHE_FILE = DATA_DIR / "model-usage-cache.json"
CACHE_VERSION = 2  # 2: minute slots hold input, output, cache write, cache read, messages (version 1 held three)
KEEP_MS = 35 * DAY_MS  # the longest window is 30 days; a little more keeps the edge honest
MINUTE_MS = 60_000
HOUR_MS = 60 * MINUTE_MS
# key -> (label, span, the usage window whose reset anchors the start, or None)
WINDOWS = {
    "today": ("Today", None, None),  # local midnight to now; the span is not fixed
    "session": ("This session window", 5 * HOUR_MS, "five_hour"),
    "week": ("This week", 7 * DAY_MS, "seven_day"),
    "30d": ("Last 30 days", 30 * DAY_MS, None),
}
FAMILY = re.compile(r"^claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)(?:-\d{8})?$")
OLD_FAMILY = re.compile(r"^claude-(\d+)-(\d+)-(opus|sonnet|haiku|fable)(?:-\d{8})?$")


def friendly_name(model: str) -> str:
    """'claude-opus-5-5-20260101' reads as 'Opus 5.5'. An id that does not match stays as it is."""
    m = FAMILY.match(model)
    if m:
        return f"{m.group(1).capitalize()} {m.group(2)}.{m.group(3)}"
    m = OLD_FAMILY.match(model)
    if m:
        return f"{m.group(3).capitalize()} {m.group(1)}.{m.group(2)}"
    return model


def local_midnight(now: int, tz=None) -> int:
    """Epoch ms of the most recent midnight at or before now, in tz (the machine's zone when None)."""
    when = datetime.fromtimestamp(now / 1000, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(when.timestamp() * 1000)


def window_bounds(key: str, now: int, usage_windows: list, tz=None) -> tuple:
    """(start ms, end ms, label). The session and week windows start where Claude's own limit window began."""
    label, span, anchor = WINDOWS[key]
    if key == "today":
        return local_midnight(now, tz), now, label
    start = now - span
    for w in usage_windows:
        if anchor and w.get("key") == anchor:
            resets = parse_iso_ms(w.get("resets_at"))
            if resets is not None:
                start = resets - span
    return start, now, label


def _num(value) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _take_line(raw: bytes, db: dict) -> None:
    """Adds one transcript line to the cache, if it is an assistant message with usage from a real model."""
    if b'"assistant"' not in raw or b'"usage"' not in raw:
        return
    try:
        row = json.loads(raw)
    except ValueError:
        return
    msg = row.get("message") if isinstance(row, dict) else None
    if not isinstance(row, dict) or row.get("type") != "assistant" or not isinstance(msg, dict):
        return
    model, usage = msg.get("model"), msg.get("usage")
    if not isinstance(model, str) or model.startswith("<") or not isinstance(usage, dict):
        return  # <synthetic> and other non-model entries
    when = parse_iso_ms(row.get("timestamp"))
    if when is None:
        return
    mid = msg.get("id")
    if isinstance(mid, str) and mid:
        key = f"{mid}|{row.get('requestId') or ''}"
        if key in db["seen"]:
            return
        db["seen"][key] = when
    slot = db["minutes"].setdefault(str(when // MINUTE_MS * MINUTE_MS), {}).setdefault(model, [0, 0, 0, 0, 0])
    slot[0] += _num(usage.get("input_tokens"))
    slot[1] += _num(usage.get("output_tokens"))
    slot[2] += _num(usage.get("cache_creation_input_tokens"))
    slot[3] += _num(usage.get("cache_read_input_tokens"))
    slot[4] += 1  # messages


def _read_new(path: str, offset: int, db: dict) -> int:
    """Reads the complete lines after offset. Returns the offset after the last one; a line still being written waits."""
    end = offset
    with open(long_path(path), "rb") as fh:
        fh.seek(offset)
        for raw in fh:
            if not raw.endswith(b"\n"):
                break
            end += len(raw)
            _take_line(raw, db)
    return end


def _transcripts(root: Path) -> list:
    """Plain paths of every .jsonl under root, subagent folders included. Walks through the long-path form."""
    base = long_path(root)
    if not os.path.isdir(base):
        return []
    plain_root = os.path.normpath(str(root))
    found = []
    for dirpath, _dirs, names in os.walk(base):
        here = plain_root + dirpath[len(base):]
        found.extend(os.path.join(here, name) for name in names if name.endswith(".jsonl"))
    return found


def _prune(db: dict, horizon: int) -> None:
    for minute in [m for m in db["minutes"] if int(m) < horizon]:
        del db["minutes"][minute]
    for key in [k for k, when in db["seen"].items() if when < horizon]:
        del db["seen"][key]


def _share(part: float, total: float) -> float:
    return round(part * 100 / total, 1) if total else 0.0


def _aggregate(minutes: dict, start: int, end: int) -> dict:
    lo = start // MINUTE_MS * MINUTE_MS
    totals = {}  # friendly name -> [tokens, cache reads, messages, weight, estimated price]
    for minute, models in minutes.items():
        if not lo <= int(minute) < end:
            continue
        for model, (inp, out, cache_write, cache_read, messages) in models.items():
            slot = totals.setdefault(friendly_name(model), [0, 0, 0, 0.0, False])
            slot[0] += inp + out + cache_write
            slot[1] += cache_read
            slot[2] += messages
            slot[3] += weighted_value(model, inp, out, cache_write, cache_read)
            slot[4] = slot[4] or price_for(model)[1]
    total = sum(t[0] for t in totals.values())
    total_weight = sum(t[3] for t in totals.values())
    rows = [{"name": name, "tokens": t[0], "tokens_percent": _share(t[0], total),
             "weighted": t[3], "weighted_percent": _share(t[3], total_weight),
             "messages": t[2], "cache_read": t[1], "estimated_price": t[4]}
            for name, t in sorted(totals.items(), key=lambda kv: -kv[1][0])]
    return {"models": rows, "total_tokens": total, "total_weighted": total_weight}


class ModelMix:
    """Scans the transcripts incrementally and totals them by model. One scan at a time."""

    def __init__(self, root, cache_path=CACHE_FILE, now_ms=None):
        self._root = Path(root)
        self._cache = Path(cache_path)
        self._now = now_ms or (lambda: int(time.time() * 1000))
        self._lock = threading.Lock()
        self._db = None

    def summary(self, start: int, end: int) -> dict:
        with self._lock:
            db = self._load()
            self._scan(db)
            return _aggregate(db["minutes"], start, end)

    def _load(self) -> dict:
        if self._db is None:
            try:
                data = json.loads(self._cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if not (isinstance(data, dict) and data.get("version") == CACHE_VERSION
                    and all(isinstance(data.get(k), dict) for k in ("files", "minutes", "seen"))):
                data = {"version": CACHE_VERSION, "files": {}, "minutes": {}, "seen": {}}
            self._db = data
        return self._db

    def _scan(self, db: dict) -> None:
        changed = False
        found = set()
        for path in _transcripts(self._root):
            key = path.lower()
            try:
                size = os.stat(long_path(path)).st_size
            except OSError:
                continue  # gone between the walk and the read
            found.add(key)
            offset = db["files"].get(key, {}).get("offset", 0)
            if size < offset:
                offset = 0  # the file was replaced or cut short; seen-message keys keep the recount honest
            if size > offset:
                offset = _read_new(path, offset, db)
                changed = True
            db["files"][key] = {"size": size, "offset": offset}
        for key in [k for k in db["files"] if k not in found]:
            del db["files"][key]
            changed = True
        before = len(db["minutes"]) + len(db["seen"])
        _prune(db, self._now() - KEEP_MS)
        changed = changed or before != len(db["minutes"]) + len(db["seen"])
        if changed:
            self._save(db)

    def _save(self, db: dict) -> None:
        self._cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._cache.with_name(self._cache.name + ".tmp")
        tmp.write_text(json.dumps(db, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, self._cache)
