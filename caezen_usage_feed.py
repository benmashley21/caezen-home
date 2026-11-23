"""The usage feed: the plan limits Claude Code's status line hands to scripts/statusline_feed.py, read by caezen_usage.

The status line writes usage-feed.json in the Caezen Home data folder each time Claude Code refreshes it. This
module reads that file (only again when it changes) and turns its rate_limits into the same shape the usage
endpoint returns, so caezen_usage parses both the same way. It never makes a request and never holds a token.
"""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from caezen_data import DATA_DIR

FEED_NAME = "usage-feed.json"
FEED_FRESH_MS = 15 * 60 * 1000  # a feed received this recently is the reading; older, the endpoint is asked
MODEL_SCOPED = "model_scoped"


def _epoch_ms(text):
    """Epoch milliseconds for an ISO 8601 time, or None. A time with no zone is read as UTC."""
    if not isinstance(text, str) or not text:
        return None
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp() * 1000)


def _iso(value):
    """An ISO 8601 text for a reset time, which may be text or an epoch number (seconds, or milliseconds). None otherwise."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value if _epoch_ms(value) is not None else None
    if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def _percent(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def endpoint_shape(rate_limits: dict) -> dict:
    """The status line's rate_limits in the usage endpoint's shape: each window a {utilization, resets_at} object.

    A window with no usable percentage is dropped; model_scoped keeps its entries, with what each one carries.
    """
    shaped = {}
    for key, value in rate_limits.items():
        if key == MODEL_SCOPED:
            if isinstance(value, list):
                shaped[key] = [{"display_name": e.get("display_name"), "utilization": e.get("utilization"),
                                "resets_at": _iso(e.get("resets_at"))} for e in value if isinstance(e, dict)]
        elif isinstance(value, dict) and _percent(value.get("used_percentage")) is not None:
            # used_percentage is already 0-100, unlike the endpoint's 0-1 utilization: the caller reads a feed
            # with parse_windows(..., from_feed=True): model_scoped there is a 0-1 fraction
            shaped[str(key)] = {"utilization": value["used_percentage"], "resets_at": _iso(value.get("resets_at"))}
    return shaped


def read_feed(path):
    """(endpoint-shaped windows, received_at in epoch ms) from the feed file, or None when it is missing or unusable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    received = _epoch_ms(data.get("received_at"))
    limits = data.get("rate_limits")
    if received is None or not isinstance(limits, dict):
        return None
    return endpoint_shape(limits), received


class FeedWatch:
    """Watches the feed file: a stat every poll, and a read only when the file's size or time has changed."""

    def __init__(self, path):
        self._path = Path(path)
        self._stamp = None
        self._reading = None

    def poll(self):
        """The current reading (see read_feed), or None when there is no feed file."""
        try:
            info = os.stat(self._path)
        except OSError:
            self._stamp, self._reading = None, None
            return None
        stamp = (info.st_mtime_ns, info.st_size)
        if stamp != self._stamp:
            self._stamp = stamp
            self._reading = read_feed(self._path)
        return self._reading


def default_feed() -> FeedWatch:
    """The feed in the Caezen Home data folder, which the app reads with its usage monitor."""
    return FeedWatch(DATA_DIR / FEED_NAME)
