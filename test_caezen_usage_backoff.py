"""Tests for how caezen_usage paces its polls: the 5-minute poll, Retry-After and exponential backoff on 429 or 503,
recovery, manual Refresh inside a Retry-After window, and a last good reading that stays on screen while it is stale.

A fake clock (a list holding ms) and fake fetches stand in for the clock and the network. No token is real.
"""
import email.utils
import urllib.error
from datetime import datetime, timezone

import caezen_usage
from caezen_usage import RateLimited, UsageMonitor, UsageUnavailable, fetch_usage, parse_retry_after

T0 = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
MIN = 60_000
OK_BODY = {"five_hour": {"utilization": 18, "resets_at": "2026-11-17T14:30:00Z"}}


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


def scripted(*replies):
    """A fetch that answers one reply per call (status, body, or an exception to raise), and counts its calls."""
    queue = list(replies)
    calls = []

    def fetch(token):
        calls.append(token)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, BaseException):
            raise reply
        return reply

    fetch.calls = calls
    return fetch


def monitor(clock, fetch):
    return UsageMonitor(read_token=lambda: "tok", fetch=fetch, now_ms=clock)


def test_the_background_poll_is_every_thirty_minutes():
    assert caezen_usage.POLL_SECONDS == 1800


def test_retry_after_takes_seconds_or_an_http_date_and_ignores_anything_else():
    now_s = T0 / 1000
    later = email.utils.formatdate(now_s + 90, usegmt=True)
    assert parse_retry_after("120", now_s) == 120
    assert parse_retry_after(" 45 ", now_s) == 45
    assert parse_retry_after(later, now_s) == 90
    assert parse_retry_after(email.utils.formatdate(now_s - 500, usegmt=True), now_s) == 0
    assert parse_retry_after("soon", now_s) is None
    assert parse_retry_after(None, now_s) is None


def test_failures_without_retry_after_back_off_two_four_eight_then_fifteen_minutes():
    clock = Clock()
    m = monitor(clock, scripted((429, None)))
    waits = []
    for _ in range(5):
        m.refresh()
        waits.append(m.wait_seconds())
    assert waits == [120, 240, 480, 900, 900]


def test_the_wait_between_polls_is_thirty_minutes_while_healthy():
    clock = Clock()
    m = monitor(clock, scripted((200, OK_BODY)))
    m.refresh()
    assert m.wait_seconds() == caezen_usage.POLL_SECONDS


def test_a_429_with_retry_after_waits_exactly_that_long():
    clock = Clock()
    m = monitor(clock, scripted(RateLimited("HTTP 429", retry_after=600)))

    m.refresh()

    assert m.wait_seconds() == 600


def test_a_good_reply_after_failures_resets_the_backoff_and_the_wait():
    clock = Clock()
    m = monitor(clock, scripted((429, None), (429, None), (200, OK_BODY), (429, None)))
    m.refresh()
    m.refresh()
    m.refresh()  # recovered
    assert m.wait_seconds() == caezen_usage.POLL_SECONDS
    m.refresh()  # the next failure starts again at two minutes
    assert m.wait_seconds() == 120


def test_manual_refresh_inside_a_retry_after_window_makes_no_request_and_says_how_long():
    clock = Clock()
    fetch = scripted(RateLimited("HTTP 429", retry_after=600), (200, OK_BODY))
    m = monitor(clock, fetch)
    m.refresh()
    clock.now += 4 * MIN

    notice = m.refresh(manual=True)

    assert notice == "Claude asked to wait 6 min"
    assert len(fetch.calls) == 1


def test_manual_refresh_after_the_retry_after_window_asks_again():
    clock = Clock()
    fetch = scripted(RateLimited("HTTP 429", retry_after=600), (200, OK_BODY))
    m = monitor(clock, fetch)
    m.refresh()
    clock.now += 10 * MIN

    notice = m.refresh(manual=True)

    assert notice == ""
    assert len(fetch.calls) == 2
    assert m.snapshot()["status"] == "ok"


def test_manual_refresh_forces_a_request_during_plain_backoff():
    clock = Clock()
    fetch = scripted((429, None), (200, OK_BODY))
    m = monitor(clock, fetch)
    m.refresh()  # backing off for two minutes, with no Retry-After

    notice = m.refresh(manual=True)

    assert notice == ""
    assert len(fetch.calls) == 2
    assert m.snapshot()["status"] == "ok"


def test_a_last_good_reading_stays_on_screen_through_rate_limiting_and_dims_after_thirty_minutes():
    clock = Clock()
    m = monitor(clock, scripted((200, OK_BODY), (429, None)))
    m.refresh()
    good_at = clock.now

    clock.now += 10 * MIN
    m.refresh()
    snap = m.snapshot()
    assert snap["status"] == "unavailable"
    assert [w["key"] for w in snap["windows"]] == ["five_hour"]
    assert snap["updated_at"] == good_at
    assert snap["stale"] is False

    clock.now += 21 * MIN  # 31 minutes since the good reading
    snap = m.snapshot()
    assert snap["windows"] and snap["stale"] is True


def test_a_monitor_that_never_had_a_good_reading_has_no_windows_and_no_update_time():
    clock = Clock()
    m = monitor(clock, scripted((429, None)))

    m.refresh()
    snap = m.snapshot()

    assert snap["status"] == "unavailable"
    assert snap["windows"] == [] and snap["updated_at"] is None
    assert snap["message"].startswith("Usage unavailable")


def test_fetch_usage_turns_a_429_with_retry_after_into_a_rate_limit_with_seconds(monkeypatch):
    headers = {"Retry-After": "300"}

    class Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", headers, None)

    monkeypatch.setattr(caezen_usage, "_OPENER", Opener())

    try:
        fetch_usage("tok")
    except RateLimited as exc:
        assert exc.retry_after == 300
        assert "429" in str(exc)
    else:
        raise AssertionError("a 429 should raise RateLimited")


def test_fetch_usage_keeps_other_error_statuses_as_plain_replies(monkeypatch):
    class Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 500, "Server Error", {}, None)

    monkeypatch.setattr(caezen_usage, "_OPENER", Opener())

    assert fetch_usage("tok") == (500, None)


def test_a_rate_limit_is_still_an_unavailable_reading_for_anything_that_catches_that():
    assert issubclass(RateLimited, UsageUnavailable)


def test_a_retry_after_window_ends_on_the_clock_so_manual_refresh_works_again_after_it():
    clock = Clock()
    later = email.utils.formatdate(T0 / 1000 + 120, usegmt=True)
    m = monitor(clock, scripted(RateLimited("HTTP 429", retry_after=parse_retry_after(later, T0 / 1000)), (200, OK_BODY)))
    m.refresh()
    clock.now += 3 * MIN
    assert m.manual_wait_minutes() == 0
    assert m.refresh(manual=True) == ""


def test_the_refresh_button_gets_the_notice_inside_a_retry_window_and_a_fresh_reading_outside_it():
    from caezen_app import Api
    clock = Clock()
    fetch = scripted(RateLimited("HTTP 429", retry_after=600), (200, OK_BODY))
    m = monitor(clock, fetch)
    m.refresh()
    api = Api(snapshot_loader=lambda: None, projects_loader=lambda: [], usage_monitor=m, now_ms=clock)

    inside = api.usage_refresh()
    asked_once = len(fetch.calls)
    clock.now += 11 * MIN
    outside = api.usage_refresh()

    assert inside["notice"] == "Claude asked to wait 10 min" and asked_once == 1
    assert outside["notice"] == "" and outside["status"] == "ok" and len(fetch.calls) == 2
