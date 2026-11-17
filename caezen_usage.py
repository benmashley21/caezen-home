"""Claude usage limits for the Caezen Home banner: the endpoint Claude Code's /usage reads.

The access token is read from Claude Code's credentials file for each request. It is never kept, logged or
returned, and every message built from a failure is scrubbed of it. The endpoint is undocumented, so the
payload is parsed tolerantly: any key whose value has a utilization number is a window.

UsageMonitor holds the last reading. A poll that fails keeps the last good windows, with their age.
"""
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("caezen_usage")

CREDENTIALS = Path.home() / ".claude" / ".credentials.json"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
POLL_SECONDS = 60
TIMEOUT_SECONDS = 15
SIGN_IN_MESSAGE = "Sign in to Claude Code to see usage"
LABELS = {
    "five_hour": "Session (5h)",
    "seven_day": "Week (all models)",
    "seven_day_opus": "Week · Opus",
    "seven_day_sonnet": "Week · Sonnet",
}
ORDER = {key: i for i, key in enumerate(LABELS)}  # the known windows lead, in this order; others follow as sent
AUTH_REFUSED = (401, 403)
_KEEP = object()  # _record's "leave the last good reading alone" marker


class SignInNeeded(Exception):
    """No usable Claude Code sign-in. The message is user-facing and never holds a token."""


class UsageUnavailable(Exception):
    """The endpoint gave no usable answer. The message is user-facing and never holds a token."""


def read_access_token(path=CREDENTIALS) -> str:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SignInNeeded(SIGN_IN_MESSAGE) from None  # no chained error: it could quote the file
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    token = oauth.get("accessToken") if isinstance(oauth, dict) else None
    if not isinstance(token, str) or not token:
        raise SignInNeeded(SIGN_IN_MESSAGE)
    return token


def fetch_usage(token: str, timeout: float = TIMEOUT_SECONDS) -> tuple:
    """(HTTP status, parsed JSON or None). Raises UsageUnavailable when no HTTP answer comes back at all."""
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "caezen-home",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, OSError) as exc:  # URLError and socket timeouts are both OSErrors
        reason = getattr(exc, "reason", None) or exc
        raise UsageUnavailable(str(reason) or type(exc).__name__) from None
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def label_for(key: str) -> str:
    return LABELS.get(key) or key.replace("_", " ").title()


def parse_iso_ms(text):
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


def format_resets_in(seconds) -> str:
    """'3h 05min', '5d 1h', '42min'. Empty when there is no reset time."""
    if seconds is None:
        return ""
    if seconds <= 0:
        return "now"
    minutes = int(seconds // 60)
    if minutes < 1:
        return "<1min"
    if minutes < 60:
        return f"{minutes}min"
    hours, mins = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {mins:02d}min"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h"


def parse_windows(payload) -> list:
    """The windows in a usage reply: [{key, label, utilization (0-100), resets_at (ISO or None)}]."""
    if not isinstance(payload, dict):
        return []
    found = []
    for key, value in payload.items():
        util = value.get("utilization") if isinstance(value, dict) else None
        if isinstance(util, bool) or not isinstance(util, (int, float)) or not math.isfinite(util):
            continue
        when = value.get("resets_at")
        found.append({"key": str(key), "utilization": float(util),
                      "resets_at": when if parse_iso_ms(when) is not None else None})
    if found and all(w["utilization"] <= 1.0 for w in found) and any(w["utilization"] > 0 for w in found):
        for w in found:  # a fraction, not a percentage
            w["utilization"] = w["utilization"] * 100
    for w in found:
        w["utilization"] = round(w["utilization"], 1)
        w["label"] = label_for(w["key"])
    found.sort(key=lambda w: ORDER.get(w["key"], len(ORDER)))  # stable: unknown windows keep their order
    return found


def _redact(text: str, tokens: list) -> str:
    for token in tokens:
        text = text.replace(token, "[redacted]")
    return text


class UsageMonitor:
    """Holds the last usage reading and refreshes it. Refreshes never overlap; reads never wait on the network."""

    def __init__(self, *, read_token=read_access_token, fetch=fetch_usage, now_ms=None, interval=POLL_SECONDS):
        self._read_token = read_token
        self._fetch = fetch
        self._now = now_ms or (lambda: int(time.time() * 1000))
        self._interval = interval
        self._poll_lock = threading.Lock()   # one poll at a time
        self._state_lock = threading.Lock()  # guards the fields below, so a read never waits for a poll
        self._status, self._message = "checking", "Checking usage…"
        self._good = None  # (windows, updated_at in ms) from the last successful poll
        self._thread = None
        self._stop = threading.Event()

    def refresh(self) -> None:
        with self._poll_lock:
            tokens = []  # every token read this time, so a message can be scrubbed of them
            try:
                windows = self._poll(tokens)
            except SignInNeeded:
                self._record("signin", SIGN_IN_MESSAGE, good=None)
            except UsageUnavailable as exc:
                message = _redact(str(exc), tokens) or "unexpected reply"
                log.warning("usage unavailable: %s", message)
                self._record("unavailable", f"Usage unavailable ({message})")
            except Exception as exc:  # the type only: the text of an unexpected error could hold anything
                log.error("usage poll failed: %s", type(exc).__name__)
                self._record("unavailable", "Usage unavailable (unexpected error)")
            else:
                self._record("ok", "", good=(windows, self._now()))

    def _poll(self, tokens: list) -> list:
        token = self._read_token()
        tokens.append(token)
        status, body = self._fetch(token)
        if status in AUTH_REFUSED:
            token = self._read_token()  # Claude Code refreshes the file; take the new token, once
            tokens.append(token)
            status, body = self._fetch(token)
            if status in AUTH_REFUSED:
                raise SignInNeeded(SIGN_IN_MESSAGE)
        if status != 200:
            raise UsageUnavailable(f"HTTP {status}")
        if not isinstance(body, dict):
            raise UsageUnavailable("unexpected reply")
        return parse_windows(body)

    def _record(self, status: str, message: str, *, good=_KEEP) -> None:
        with self._state_lock:
            self._status, self._message = status, message
            if good is not _KEEP:
                self._good = good

    def snapshot(self) -> dict:
        with self._state_lock:
            status, message, good = self._status, self._message, self._good
        now = self._now()
        windows = []
        for w in good[0] if good else []:
            seconds = None if w["resets_at"] is None else (parse_iso_ms(w["resets_at"]) - now) / 1000
            windows.append({**w, "resets_in": format_resets_in(seconds)})
        return {"ok": status == "ok", "status": status, "message": message,
                "updated_at": good[1] if good else None, "windows": windows}

    def start(self) -> None:
        """Polls now, then every interval seconds, on a daemon thread. A second call does nothing."""
        with self._state_lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="caezen-usage", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.refresh()
            self._stop.wait(self._interval)
