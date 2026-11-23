"""Claude Code status-line command: saves the plan usage limits for Caezen Home, then prints one short status bar.

Claude Code runs it with the session as JSON on stdin each time it refreshes the status line. When the session
carries rate limits, the fields Caezen Home reads are written to usage-feed.json in the Caezen Home data folder,
atomically. Nothing else is written, and the input is never echoed. Stdlib only and always exits 0.
"""
import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

FEED_NAME = "usage-feed.json"
AMBER, RED, RESET = "\x1b[33m", "\x1b[31m", "\x1b[0m"
MODEL_BAR_MIN = 50  # a model bucket joins the bar from this percentage


def data_dir() -> Path:
    return Path(os.environ.get("CAEZEN_HOME_DATA") or Path.home() / ".claude" / "caezen")


def read_payload(text: str):
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def percent(value):
    """A usable percentage from a window, or None. Booleans and non-finite numbers are not percentages."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def window_percent(rate_limits: dict, key: str):
    window = rate_limits.get(key)
    return percent(window.get("used_percentage")) if isinstance(window, dict) else None


def colour(text: str, value: float, no_color: bool) -> str:
    if no_color:
        return text
    if value >= 90:
        return f"{RED}{text}{RESET}"
    if value >= 70:
        return f"{AMBER}{text}{RESET}"
    return text


def status_line(payload: dict, no_color: bool) -> str:
    model = payload.get("model")
    name = model.get("display_name") if isinstance(model, dict) else None
    limits = payload.get("rate_limits")
    if not isinstance(limits, dict):
        return name if isinstance(name, str) else ""
    parts = []
    for label, key in (("Session", "five_hour"), ("Week", "seven_day")):
        value = window_percent(limits, key)
        if value is not None:
            parts.append(f"{label} {colour(f'{round(value)}%', value, no_color)}")
    scoped = limits.get("model_scoped")
    for item in scoped if isinstance(scoped, list) else []:
        if not isinstance(item, dict):
            continue
        value, label = percent(item.get("utilization")), item.get("display_name")
        # Claude Code passes model_scoped utilization straight through as a 0-1 fraction (it only
        # converts the named windows to used_percentage), so a fraction (<= 1) is scaled to a percentage.
        # The scale is the field's, not a guess: a value above 1 is no fraction and is shown as it is.
        # The named windows above use used_percentage, already 0-100, and are never scaled. Same rule as caezen_usage.py.
        if value is not None and value <= 1:
            value = min(value * 100, 100)
        if value is not None and value >= MODEL_BAR_MIN and isinstance(label, str) and label.strip():
            parts.append(f"{label.strip()} {colour(f'{round(value)}%', value, no_color)}")
    if not parts and isinstance(name, str):
        return name
    return " · ".join(parts)


def save_feed(payload: dict, folder: Path) -> None:
    body = {
        "received_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "source": "statusline",
        "session_id": payload.get("session_id") if isinstance(payload.get("session_id"), str) else None,
        "model": payload.get("model") if isinstance(payload.get("model"), dict) else None,
        "rate_limits": payload["rate_limits"],
    }
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".usage-feed-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle)
        os.replace(tmp, folder / FEED_NAME)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    try:
        payload = read_payload(sys.stdin.read())
        if payload is not None:
            if isinstance(payload.get("rate_limits"), dict):
                save_feed(payload, data_dir())
            line = status_line(payload, no_color="NO_COLOR" in os.environ)
            sys.stdout.buffer.write((line + "\n").encode("utf-8"))
    except Exception:  # the status bar must never break Claude Code
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
