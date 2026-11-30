"""Claude usage limits for the Caezen Home banner: the endpoint Claude Code's /usage reads.

The access token is read from Claude Code's credentials file for each request. It is never kept, logged or
returned, and every message built from a failure is scrubbed of it. The endpoint is undocumented, so the
payload is parsed tolerantly: any key whose value has a utilization number is a window.

UsageMonitor holds the last reading. A poll that fails keeps the last good windows, with their age. The endpoint
rate-limits (429 or 503): the monitor honours Retry-After, else backs off, and polls again only when it may.

The reading comes from the usage feed first (caezen_usage_feed: Claude Code's status line). While that feed is
fresh the endpoint is not asked at all; once it is stale, the endpoint is asked at most every POLL_SECONDS.
"""
import email.utils
import json
import logging
import math
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from caezen_usage_feed import FEED_FRESH_MS

log = logging.getLogger("caezen_usage")

CREDENTIALS = Path.home() / ".claude" / ".credentials.json"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
POLL_SECONDS = 1800  # the usage endpoint is asked at most every thirty minutes, and only while the feed is stale
FEED_CHECK_SECONDS = 30  # the feed file is looked at this often (a stat; a read only when it changed)
SOURCE_FEED, SOURCE_ENDPOINT = "claude code", "usage service"
SOURCE_LABELS = {SOURCE_FEED: "from Claude Code's status line", SOURCE_ENDPOINT: "from Anthropic usage service"}
FEED_NOTICE = "Claude Code's status line is supplying the figures"
BACKOFF_SECONDS = (120, 240, 480, 900)  # after failures with no Retry-After: 2, 4, 8, then 15 minutes
RETRY_STATUSES = (429, 503)  # the endpoint is asking for less traffic
STALE_MS = 30 * 60 * 1000  # a reading older than this is dimmed on the page
TIMEOUT_SECONDS = 15
SIGN_IN_MESSAGE = "Sign in to Claude Code to see usage"
OFF_MESSAGE = "Usage fetching is off"
EXPIRED_MESSAGE = "Claude Code needs to refresh its sign-in — open Claude Code"
LABELS = {
    "five_hour": "Session (5h)",
    "seven_day": "Week (all models)",
    "seven_day_opus": "Week · Opus",
    "seven_day_sonnet": "Week · Sonnet",
}
ORDER = {key: i for i, key in enumerate(LABELS)}  # the known windows lead, in this order
MODEL_SCOPED = "model_scoped"  # per-model weekly limits: a list, or an object keyed by model id
MODEL_PREFIX = "model:"
AUTH_REFUSED = (401, 403)
_KEEP = object()  # _record's "leave the last good reading alone" marker


class SignInNeeded(Exception):
    """No usable Claude Code sign-in. The message is user-facing and never holds a token."""


class SignInExpired(SignInNeeded):
    """The access token's expiry has passed. Claude Code refreshes it when it runs, so the app waits for that."""


class UsageUnavailable(Exception):
    """The endpoint gave no usable answer. The message is user-facing and never holds a token."""


class RateLimited(UsageUnavailable):
    """The endpoint answered 429 or 503. retry_after is the seconds it asked us to wait, or None when it said nothing."""

    def __init__(self, message: str, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def parse_retry_after(value, now_s: float):
    """Seconds to wait for a Retry-After value: a number of seconds, or an HTTP date. None when it is neither."""
    if value is None:
        return None
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, int(when.timestamp() - now_s))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect, so the bearer token is only ever sent to the usage address itself."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UsageUnavailable("unexpected redirect")


_OPENER = urllib.request.build_opener(_NoRedirect)


def read_access_token(path=CREDENTIALS, now_ms=None) -> str:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SignInNeeded(SIGN_IN_MESSAGE) from None  # no chained error: it could quote the file
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    token = oauth.get("accessToken") if isinstance(oauth, dict) else None
    if not isinstance(token, str) or not token:
        raise SignInNeeded(SIGN_IN_MESSAGE)
    expires = oauth.get("expiresAt")  # epoch milliseconds, as Claude Code writes it
    now = now_ms if now_ms is not None else time.time() * 1000
    if _usable(expires) and expires <= now:
        raise SignInExpired(EXPIRED_MESSAGE)
    return token


def fetch_usage(token: str, timeout: float = TIMEOUT_SECONDS) -> tuple:
    """(HTTP status, parsed JSON or None). Raises UsageUnavailable when no HTTP answer comes back at all."""
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "caezen-home",
    })
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            raise UsageUnavailable("unexpected redirect") from None
        if exc.code in RETRY_STATUSES:
            raise RateLimited(f"HTTP {exc.code}", parse_retry_after((exc.headers or {}).get("Retry-After"), time.time())) from None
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


def _rounded(found: list, fraction: bool) -> list:
    """Rounds each utilization to one decimal, as a percentage in 0-100. The scale comes from the source and field.

    Every value is a percentage (0.5 is 0.5%) except the status-line feed's model_scoped utilization, which Claude
    Code passes through as its internal 0-1 fraction (fraction=True). There a value of 1 or below is multiplied by
    100, and one above 1 is no fraction and is taken as it is. Nothing is ever inflated from any other source.
    """
    for w in found:
        value = w["utilization"]
        if fraction and value <= 1.0:
            value = value * 100
        w["utilization"] = round(min(max(value, 0.0), 100.0), 1)
    return found


def _usable(util) -> bool:
    return not isinstance(util, bool) and isinstance(util, (int, float)) and math.isfinite(util)


def _named_windows(payload: dict) -> list:
    found = []
    for key, value in payload.items():
        if key == MODEL_SCOPED:
            continue
        util = value.get("utilization") if isinstance(value, dict) else None
        if not _usable(util):
            continue
        when = value.get("resets_at")
        found.append({"key": str(key), "utilization": float(util),
                      "resets_at": when if parse_iso_ms(when) is not None else None,
                      "label": label_for(str(key))})
    return found


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _model_windows(scoped) -> list:
    """One window per model in model_scoped. Entries without a utilization or a display name are skipped."""
    if isinstance(scoped, dict):
        items = list(scoped.values())
    elif isinstance(scoped, list):
        items = scoped
    else:
        return []
    found, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name, util = item.get("display_name"), item.get("utilization")
        if not isinstance(name, str) or not name.strip() or not _usable(util):
            continue
        slug = _slug(name)
        if not slug or slug in seen:  # a name with no letters or digits, or a repeat: the first one wins
            continue
        seen.add(slug)
        when = item.get("resets_at")
        found.append({"key": MODEL_PREFIX + slug, "label": f"Week · {name.strip()}",
                      "utilization": float(util), "resets_at": when if parse_iso_ms(when) is not None else None})
    return found


def _rank(key: str) -> int:
    if key in ORDER:
        return ORDER[key]
    return len(ORDER) if key.startswith(MODEL_PREFIX) else len(ORDER) + 1  # model bars, then other windows


def parse_windows(payload, from_feed: bool = False) -> list:
    """The windows in a usage reply: [{key, label, utilization (0-100), resets_at (ISO or None)}].

    Scale by source and field. The endpoint (GET /api/oauth/usage) gives every utilization as a percentage, live
    five_hour 24.0 and seven_day 15.0; its model_scoped has not been seen live and is assumed percent as well.
    The feed (from_feed=True, set by the feed path only, never by a payload) carries the status line's
    used_percentage as a percentage, but model_scoped utilization as a 0-1 fraction.
    Named windows come first in a fixed order (any other key the endpoint sends, such as extra_usage, is a
    window labelled from its key), then one window per model in model_scoped.
    """
    if not isinstance(payload, dict):
        return []
    found = _rounded(_named_windows(payload), False) + _rounded(_model_windows(payload.get(MODEL_SCOPED)), from_feed)
    found.sort(key=lambda w: _rank(w["key"]))  # stable: unknown windows keep their order
    return found


def _redact(text: str, tokens: list) -> str:
    for token in tokens:
        text = text.replace(token, "[redacted]")
    return text


class UsageMonitor:
    """Holds the last usage reading and refreshes it. Refreshes never overlap; reads never wait on the network."""

    def __init__(self, *, read_token=read_access_token, fetch=fetch_usage, now_ms=None, interval=POLL_SECONDS,
                 feed=None, switch=lambda: True):
        self._switch = switch  # the usage_fetch setting, read live: False means nothing is read or asked
        self._read_token = read_token
        self._fetch = fetch
        self._now = now_ms or (lambda: int(time.time() * 1000))
        self._interval = interval
        self._feed = feed  # anything with poll() -> (windows, received ms) or None: a caezen_usage_feed.FeedWatch
        self._feed_at = None  # ms: when the feed's latest reading was received
        self._next_poll = 0  # ms: the endpoint may be asked again from then
        self._poll_lock = threading.Lock()   # one poll at a time
        self._state_lock = threading.Lock()  # guards the fields below, so a read never waits for a poll
        self._status, self._message = "checking", "Checking usage…"
        self._good = None  # (windows, updated_at in ms, source) from the last reading
        self._failures = 0  # failed polls in a row, for the backoff
        self._retry_until = 0  # ms: a Retry-After the endpoint gave; a manual refresh waits until then
        self._wait = interval  # seconds the endpoint waits after a poll, before the next one may be asked
        self._thread = None
        self._stop = threading.Event()

    def _enabled(self) -> bool:
        try:
            return bool(self._switch())
        except Exception:
            return False  # a privacy switch fails closed: an unreadable setting means off

    def _go_quiet(self) -> None:
        """Usage fetching is off: forget the reading, so nothing stale shows or alerts, and start clean when it is on."""
        with self._state_lock:
            self._status, self._message, self._good = "off", OFF_MESSAGE, None
            self._next_poll, self._feed_at = 0, None
            self._failures, self._retry_until, self._wait = 0, 0, self._interval

    def refresh(self, manual: bool = False, if_due: bool = False) -> str:
        """Asks the endpoint once. A manual refresh inside a Retry-After window asks nothing and returns the notice
        "Claude asked to wait N min"; otherwise the notice is "" and a request was made. While the feed is fresh
        nothing is asked: the notice says the status line is supplying the figures. With usage_fetch off, nothing is
        read or asked, and there is no notice. if_due (the background tick) asks nothing when another thread has polled
        since the tick saw the poll was due."""
        if not self._enabled():
            self._go_quiet()
            return ""  # the banner already says it is off
        self._adopt_feed()
        if self._feed_fresh():
            return FEED_NOTICE if manual else ""
        if manual:
            minutes = self.manual_wait_minutes()
            if minutes:
                return f"Claude asked to wait {minutes} min"
        with self._poll_lock:
            with self._state_lock:
                if if_due and self._now() < self._next_poll:
                    return ""  # another thread polled while this one waited for the lock
            tokens = []  # every token read this time, so a message can be scrubbed of them
            now = self._now()
            try:
                windows = self._poll(tokens)
            except SignInNeeded as exc:
                self._record("signin", str(exc), good=None)
            except RateLimited as exc:
                message = _redact(str(exc), tokens) or "unexpected reply"
                log.warning("usage unavailable: %s", message)
                self._back_off(now, exc.retry_after)
                self._record("unavailable", f"Usage unavailable ({message})")
            except UsageUnavailable as exc:
                message = _redact(str(exc), tokens) or "unexpected reply"
                log.warning("usage unavailable: %s", message)
                self._back_off(now, None)
                self._record("unavailable", f"Usage unavailable ({message})")
            except Exception as exc:  # the type only: the text of an unexpected error could hold anything
                log.error("usage poll failed: %s", type(exc).__name__)
                self._back_off(now, None)
                self._record("unavailable", "Usage unavailable (unexpected error)")
            else:
                self._succeeded()
                self._record("ok", "", good=(windows, self._now(), SOURCE_ENDPOINT))
            with self._state_lock:
                self._next_poll = self._now() + max(self._interval, self._wait) * 1000
            if not self._enabled():  # switched off while the request was out: keep nothing from it
                self._go_quiet()
        return ""

    def tick(self) -> None:
        """One step of the background loop: adopt a changed feed, and ask the endpoint only when the feed is not fresh
        and the endpoint may be asked again."""
        if not self._enabled():
            self._go_quiet()
            return
        self._adopt_feed()
        with self._state_lock:
            due = self._now() >= self._next_poll
        if due and not self._feed_fresh():
            self.refresh(if_due=True)

    def _adopt_feed(self) -> None:
        """Takes a feed reading that is newer than the reading held. An older feed never replaces a newer reading."""
        reading = self._feed.poll() if self._feed is not None else None
        if reading is None:
            return
        rate_limits, received = reading
        with self._state_lock:
            if self._feed_at is None or received > self._feed_at:
                self._feed_at = received
            good = self._good
        if good is None or received > good[1]:
            self._record("ok", "", good=(parse_windows(rate_limits, from_feed=True), received, SOURCE_FEED))

    def _feed_fresh(self) -> bool:
        with self._state_lock:
            at = self._feed_at
        return at is not None and self._now() - at <= FEED_FRESH_MS

    def _back_off(self, now: int, retry_after) -> None:
        """A Retry-After sets the wait and the manual window; otherwise the wait doubles from two minutes, to fifteen."""
        with self._state_lock:
            self._failures += 1
            if retry_after:
                self._wait = retry_after
                self._retry_until = now + retry_after * 1000
            else:
                self._wait = BACKOFF_SECONDS[min(self._failures, len(BACKOFF_SECONDS)) - 1]

    def _succeeded(self) -> None:
        with self._state_lock:
            self._failures = 0
            self._retry_until = 0
            self._wait = self._interval

    def wait_seconds(self) -> float:
        """How long the background thread sleeps before its next poll."""
        with self._state_lock:
            return self._wait

    def manual_wait_minutes(self) -> int:
        """Minutes left in a Retry-After window (rounded up), or 0 when a manual refresh may ask now."""
        with self._state_lock:
            until = self._retry_until
        left = until - self._now()
        return math.ceil(left / 60_000) if left > 0 else 0

    def _poll(self, tokens: list) -> list:
        token = self._read_token()
        tokens.append(token)
        status, body = self._fetch(token)
        if status in AUTH_REFUSED:
            if not self._enabled():
                raise UsageUnavailable("usage fetching is off")
            token = self._read_token()  # Claude Code refreshes the file; take the new token, once
            tokens.append(token)
            status, body = self._fetch(token)
            if status in AUTH_REFUSED:
                raise SignInNeeded(SIGN_IN_MESSAGE)
        if status in RETRY_STATUSES:
            raise RateLimited(f"HTTP {status}")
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
        updated = good[1] if good else None
        source = good[2] if good else None
        return {"ok": status == "ok", "status": status, "message": message, "updated_at": updated, "windows": windows,
                "stale": updated is not None and now - updated > STALE_MS,  # a reading over 30 minutes old is dimmed
                "source": source, "source_label": SOURCE_LABELS.get(source)}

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
        check = min(FEED_CHECK_SECONDS, self._interval)
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(check)
