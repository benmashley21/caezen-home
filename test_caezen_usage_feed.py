"""Tests for the usage feed: Claude Code's status line writes usage-feed.json, and caezen_usage reads it first.

A fresh feed (received in the last 15 minutes) is used with no request to the usage endpoint. Once it is stale,
the endpoint is asked at most every 30 minutes, with the usual backoff. A fake clock, a fake fetch and a fake
feed file stand in for the clock, the network and Claude Code. No token is real.
"""
import json
import os
from datetime import datetime, timezone

import caezen_usage
import caezen_usage_feed
from caezen_usage import RateLimited, UsageMonitor, parse_windows
from caezen_usage_feed import FEED_FRESH_MS, FeedWatch, endpoint_shape, read_feed
from test_caezen_usage_backoff import MIN, T0, Clock, scripted

ENDPOINT_BODY = {"five_hour": {"utilization": 40, "resets_at": "2026-11-17T16:00:00Z"}}
MTIME = 1_700_000_000  # seconds: each rewrite of the feed in a test gets a later one, so the watch sees a change


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_feed(path, received_ms, mtime_s):
    body = {"received_at": iso(received_ms), "source": "statusline", "session_id": "s",
            "model": {"display_name": "Fable"},
            "rate_limits": {
                "five_hour": {"used_percentage": 18, "resets_at": "2026-11-17T14:30:00Z"},
                "seven_day": {"used_percentage": 9, "resets_at": "2026-11-22T13:00:00Z"},
                "model_scoped": [{"display_name": "Fable", "utilization": 63, "resets_at": "2026-11-22T13:00:00Z"}],
            }}
    path.write_text(json.dumps(body), encoding="utf-8")
    os.utime(path, (mtime_s, mtime_s))


def monitor(clock, fetch, path=None):
    feed = FeedWatch(path) if path is not None else None
    return UsageMonitor(read_token=lambda: "tok", fetch=fetch, now_ms=clock, feed=feed)


def window(snap, key):
    return next(w for w in snap["windows"] if w["key"] == key)


# ----- a fresh feed is used, with no request -----

def test_a_fresh_feed_supplies_the_windows_and_the_endpoint_is_never_called(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 2 * MIN, MTIME)
    fetch = scripted((200, ENDPOINT_BODY))
    m = monitor(Clock(), fetch, path)

    m.tick()
    m.tick()
    snap = m.snapshot()

    assert fetch.calls == []
    assert snap["ok"] is True and snap["status"] == "ok"
    assert snap["source"] == "claude code"
    assert snap["source_label"] == "from Claude Code's status line"
    assert snap["updated_at"] == T0 - 2 * MIN
    assert window(snap, "five_hour")["utilization"] == 18.0
    assert window(snap, "five_hour")["resets_in"] == "2h 30min"
    assert window(snap, "model:fable")["utilization"] == 63.0


def test_a_manual_refresh_with_a_fresh_feed_makes_no_request_and_says_why(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - MIN, MTIME)
    fetch = scripted((200, ENDPOINT_BODY))
    m = monitor(Clock(), fetch, path)

    notice = m.refresh(manual=True)

    assert fetch.calls == [] and "status line" in notice


def test_with_no_feed_file_the_endpoint_is_asked_as_before(tmp_path):
    fetch = scripted((200, ENDPOINT_BODY))
    m = monitor(Clock(), fetch, tmp_path / "usage-feed.json")
    m.tick()

    assert len(fetch.calls) == 1
    assert m.snapshot()["source"] == "usage service"


# ----- a stale feed falls back to the endpoint, at most every 30 minutes -----

def test_a_stale_feed_falls_back_to_the_endpoint_and_is_labelled_so(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 20 * MIN, MTIME)
    fetch = scripted((200, ENDPOINT_BODY))
    m = monitor(Clock(), fetch, path)

    m.tick()
    snap = m.snapshot()

    assert len(fetch.calls) == 1
    assert snap["source"] == "usage service"
    assert snap["source_label"] == "from Anthropic usage service"
    assert window(snap, "five_hour")["utilization"] == 40.0


def test_a_stale_feed_is_asked_about_at_most_every_thirty_minutes(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 20 * MIN, MTIME)
    clock, fetch = Clock(), scripted((200, ENDPOINT_BODY))
    m = monitor(clock, fetch, path)
    m.tick()  # asked once

    clock.now += 10 * MIN
    m.tick()
    assert len(fetch.calls) == 1  # ten minutes later: not yet

    clock.now += 20 * MIN
    m.tick()
    assert len(fetch.calls) == 2  # thirty minutes after the last ask


def test_a_fresh_feed_arriving_again_stops_the_endpoint_until_it_goes_stale(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 20 * MIN, MTIME)
    clock, fetch = Clock(), scripted((200, ENDPOINT_BODY))
    m = monitor(clock, fetch, path)
    m.tick()
    assert m.snapshot()["source"] == "usage service"

    clock.now += 5 * MIN
    write_feed(path, clock.now - MIN, MTIME + 10)  # Claude Code wrote a fresh feed
    m.tick()
    assert m.snapshot()["source"] == "claude code"
    assert len(fetch.calls) == 1  # no request while the feed is fresh

    clock.now += 40 * MIN  # the feed is stale again, and the endpoint is due
    m.tick()
    assert len(fetch.calls) == 2
    assert m.snapshot()["source"] == "usage service"


def test_a_failed_endpoint_keeps_the_feed_reading_with_its_age(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 3 * MIN, MTIME)
    clock = Clock()
    m = monitor(clock, scripted(RateLimited("HTTP 429")), path)
    m.tick()  # fresh: no request
    clock.now += 35 * MIN  # the feed is stale now, so the endpoint is asked, and says no
    m.tick()
    snap = m.snapshot()

    assert snap["status"] == "unavailable" and snap["message"].startswith("Usage unavailable")
    assert window(snap, "five_hour")["utilization"] == 18.0  # the last good reading, from the feed
    assert snap["updated_at"] == T0 - 3 * MIN and snap["stale"] is True
    assert snap["source"] == "claude code"


def test_with_no_feed_and_no_reply_the_banner_still_says_unavailable():
    m = UsageMonitor(read_token=lambda: "tok", fetch=scripted(RateLimited("HTTP 429")), now_ms=Clock())
    m.refresh()
    snap = m.snapshot()

    assert snap["status"] == "unavailable" and snap["windows"] == [] and snap["updated_at"] is None
    assert snap["source"] is None and snap["source_label"] is None


def test_an_endpoint_reading_is_labelled_with_its_source():
    m = UsageMonitor(read_token=lambda: "tok", fetch=scripted((200, ENDPOINT_BODY)), now_ms=Clock())
    m.refresh()

    assert m.snapshot()["source_label"] == "from Anthropic usage service"


def test_an_older_feed_does_not_replace_a_newer_endpoint_reading(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0 - 25 * MIN, MTIME)
    m = monitor(Clock(), scripted((200, ENDPOINT_BODY)), path)
    m.tick()  # stale feed: the endpoint answers at T0
    m.tick()  # the same old feed file is still there: it must not take over

    assert m.snapshot()["source"] == "usage service"


# ----- the feed file: parsing and the watch -----

def test_read_feed_takes_the_shape_the_status_line_writes(tmp_path):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0, MTIME)
    shaped, received = read_feed(path)

    assert received == T0
    assert shaped["five_hour"] == {"utilization": 18, "resets_at": "2026-11-17T14:30:00Z"}
    assert shaped["model_scoped"][0]["display_name"] == "Fable"


def test_endpoint_shape_turns_epoch_resets_into_iso_and_drops_unusable_windows():
    shaped = endpoint_shape({
        "five_hour": {"used_percentage": 50, "resets_at": 1_795_000_000},
        "seven_day": {"used_percentage": None, "resets_at": "2026-11-22T13:00:00Z"},
        "seven_day_sonnet": "junk",
        "seven_day_opus": {"used_percentage": True},
        "model_scoped": [{"display_name": "Fable", "utilization": 63, "resets_at": None}, "junk"],
    })

    assert shaped["five_hour"]["resets_at"] == "2026-11-18T11:06:40Z"
    assert "seven_day" not in shaped and "seven_day_sonnet" not in shaped and "seven_day_opus" not in shaped
    assert [(w["key"], w["utilization"]) for w in parse_windows(shaped, named_percent=True)] == [("five_hour", 50.0), ("model:fable", 63.0)]


def test_feed_used_percentage_is_a_percentage_and_model_scoped_a_fraction():
    shaped = endpoint_shape({"five_hour": {"used_percentage": 0.5, "resets_at": None},
                             "seven_day": {"used_percentage": 7, "resets_at": None},
                             "seven_day_sonnet": {"used_percentage": 1, "resets_at": None},
                             "model_scoped": [{"display_name": "Fable", "utilization": 0.63}]})

    assert [w["utilization"] for w in parse_windows(shaped, named_percent=True)] == [0.5, 7.0, 1.0, 63.0]


def test_garbage_feed_files_are_ignored(tmp_path):
    cases = {
        "broken": "{not json",
        "list": "[1, 2]",
        "no-time": json.dumps({"rate_limits": {"five_hour": {"used_percentage": 1}}}),
        "bad-time": json.dumps({"received_at": "soon", "rate_limits": {}}),
        "no-limits": json.dumps({"received_at": iso(T0), "rate_limits": "x"}),
    }
    for name, text in cases.items():
        path = tmp_path / f"{name}.json"
        path.write_text(text, encoding="utf-8")
        assert read_feed(path) is None, name
    assert read_feed(tmp_path / "missing.json") is None


def test_the_feed_is_read_only_when_its_file_changes(tmp_path, monkeypatch):
    path = tmp_path / "usage-feed.json"
    write_feed(path, T0, MTIME)
    reads = []
    real = caezen_usage_feed.read_feed

    def counting(p):
        reads.append(p)
        return real(p)

    monkeypatch.setattr(caezen_usage_feed, "read_feed", counting)
    watch = FeedWatch(path)
    assert watch.poll() is not None and watch.poll() is not None
    assert len(reads) == 1  # an unchanged file is not read again

    write_feed(path, T0 + MIN, MTIME + 10)
    assert watch.poll() is not None
    assert len(reads) == 2


def test_the_feed_watch_survives_a_missing_file(tmp_path):
    assert FeedWatch(tmp_path / "usage-feed.json").poll() is None


def test_the_cadences_are_thirty_minutes_for_the_endpoint_and_thirty_seconds_for_the_feed():
    assert caezen_usage.POLL_SECONDS == 1800
    assert caezen_usage.FEED_CHECK_SECONDS == 30
    assert FEED_FRESH_MS == 15 * MIN
