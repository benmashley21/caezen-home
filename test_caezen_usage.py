"""Tests for caezen_usage: reading Claude Code's sign-in, calling the usage endpoint, parsing its windows.

No real credentials and no network: the token reader and the HTTP call are injected, or urlopen is replaced.
SENTINEL stands in for a real token and must never reach a snapshot, a log line or an exception message.
"""
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import caezen_usage
from caezen_usage import (
    EXPIRED_MESSAGE, SIGN_IN_MESSAGE, SignInNeeded, UsageMonitor, UsageUnavailable, fetch_usage,
    format_resets_in, label_for, parse_windows, read_access_token,
)

SENTINEL = "test-oauth-token-SENTINEL-do-not-leak"
NOW = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)


def payload() -> dict:
    return {
        "five_hour": {"utilization": 18, "resets_at": "2026-11-17T14:30:00.000Z"},
        "seven_day": {"utilization": 9, "resets_at": "2026-11-22T13:00:00Z"},
        "seven_day_opus": None,
        "seven_day_sonnet": {"utilization": 4.5, "resets_at": "2026-11-22T13:00:00Z"},
        "seven_day_oauth_apps": {"utilization": 0, "resets_at": None},
        "extra_limit": {"note": "no utilization here"},
        "plan": "max",
    }


def sequence(*tokens):
    """A token reader that hands out tokens one call at a time, and records how often it was asked."""
    calls = []
    queue = list(tokens)

    def read():
        calls.append(1)
        if not queue:
            raise SignInNeeded(SIGN_IN_MESSAGE)
        return queue.pop(0)

    read.calls = calls
    return read


def fake_fetch(*replies):
    """A fetch that answers from a list of (status, body) or exceptions, one per call, and records tokens used."""
    used = []
    queue = list(replies)

    def fetch(token):
        used.append(token)
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    fetch.used = used
    return fetch


def monitor(read, fetch) -> UsageMonitor:
    return UsageMonitor(read_token=read, fetch=fetch, now_ms=lambda: NOW)


# ----- parsing the payload -----

def test_every_window_with_a_utilization_is_kept_in_a_fixed_order_and_nulls_and_extras_are_skipped():
    windows = parse_windows(payload())
    assert [w["key"] for w in windows] == ["five_hour", "seven_day", "seven_day_sonnet", "seven_day_oauth_apps"]
    assert windows[0]["utilization"] == 18.0
    assert windows[0]["resets_at"] == "2026-11-17T14:30:00.000Z"
    assert windows[3]["resets_at"] is None


def test_unknown_or_non_numeric_utilization_is_ignored():
    weird = {"a": {"utilization": "lots"}, "b": {"utilization": True}, "c": {"utilization": None},
             "d": {"utilization": float("nan")}, "e": "5", "f": {"utilization": 3, "resets_at": "not a date"}}
    windows = parse_windows(weird)
    assert [w["key"] for w in windows] == ["f"]
    assert windows[0]["resets_at"] is None  # an unreadable reset time is dropped, not passed on


LIVE_ENDPOINT = {"five_hour": {"utilization": 24.0, "resets_at": None}, "seven_day": {"utilization": 15.0, "resets_at": None},
                 "extra_usage": {"utilization": 0.0}}  # the endpoint's reply on the user's machine


def test_the_live_endpoint_shape_reads_as_percentages():
    found = parse_windows(LIVE_ENDPOINT)
    assert [(w["key"], w["utilization"]) for w in found] == [("five_hour", 24.0), ("seven_day", 15.0), ("extra_usage", 0.0)]
    assert found[2]["label"] == "Extra Usage"  # an unknown key is a window labelled from its key, as ever


@pytest.mark.parametrize("raw, shown", [(0.5, 0.5), (1, 1.0), (0.18, 0.2), (0, 0.0), (63, 63.0)])
def test_endpoint_utilization_is_a_percentage_of_any_size(raw, shown):
    assert parse_windows({"five_hour": {"utilization": raw}})[0]["utilization"] == shown
    assert parse_windows({"model_scoped": [{"display_name": "Fable", "utilization": raw}]})[0]["utilization"] == shown


def test_feed_model_scoped_is_a_fraction_and_named_windows_are_not():
    body = {"five_hour": {"utilization": 0.5}, "seven_day": {"utilization": 7},
            "model_scoped": [{"display_name": "Fable", "utilization": 0.63}, {"display_name": "Opus", "utilization": 0.005}]}
    assert [w["utilization"] for w in parse_windows(body, from_feed=True)] == [0.5, 7.0, 63.0, 0.5]


def test_readings_are_clamped_to_zero_to_one_hundred():
    body = {"five_hour": {"utilization": -0.2}, "seven_day": {"utilization": 250}}
    assert [w["utilization"] for w in parse_windows(body)] == [0.0, 100.0]
    assert [w["utilization"] for w in parse_windows(body, from_feed=True)] == [0.0, 100.0]


def test_labels_map_the_known_windows_and_title_case_the_rest():
    assert label_for("five_hour") == "Session (5h)"
    assert label_for("seven_day") == "Week (all models)"
    assert label_for("seven_day_opus") == "Week · Opus"
    assert label_for("seven_day_sonnet") == "Week · Sonnet"
    assert label_for("seven_day_oauth_apps") == "Seven Day Oauth Apps"
    assert [w["label"] for w in parse_windows(payload())][1] == "Week (all models)"


def test_a_payload_that_is_not_an_object_gives_no_windows():
    assert parse_windows(["not", "an", "object"]) == []
    assert parse_windows(None) == []


# ----- countdown text -----

@pytest.mark.parametrize("seconds, text", [
    (None, ""), (-5, "now"), (30, "<1min"), (42 * 60, "42min"),
    (3 * 3600 + 5 * 60 + 40, "3h 05min"), (5 * 86400 + 3600 + 100, "5d 1h"),
])
def test_resets_in_reads_as_minutes_hours_then_days(seconds, text):
    assert format_resets_in(seconds) == text


# ----- reading the sign-in -----

def test_the_token_comes_from_claude_codes_credentials_file(tmp_path):
    creds = tmp_path / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": SENTINEL, "refreshToken": "r"}}), encoding="utf-8")
    assert read_access_token(creds) == SENTINEL


@pytest.mark.parametrize("contents", [None, "not json " + SENTINEL, '{"other": 1}', '{"claudeAiOauth": {"accessToken": ""}}',
                                      '{"claudeAiOauth": {"accessToken": 7}}'])
def test_a_missing_or_empty_sign_in_says_sign_in_and_never_echoes_the_file(tmp_path, contents):
    creds = tmp_path / ".credentials.json"
    if contents is not None:
        creds.write_text(contents, encoding="utf-8")
    with pytest.raises(SignInNeeded) as info:
        read_access_token(creds)
    assert str(info.value) == SIGN_IN_MESSAGE
    assert SENTINEL not in str(info.value)


# ----- calling the endpoint -----

class _Opener:
    """Stands in for the opener fetch_usage builds: .open(req, timeout=...) calls fn(req, timeout)."""

    def __init__(self, fn):
        self.open = fn


class _Reply:
    status = 200

    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_fetch_sends_the_bearer_token_beta_header_and_user_agent(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"] = req.full_url
        seen["headers"] = {k.lower(): v for k, v in req.header_items()}
        return _Reply(b'{"five_hour": {"utilization": 1}}')

    monkeypatch.setattr(caezen_usage, "_OPENER", _Opener(fake_urlopen))
    status, body = fetch_usage(SENTINEL)
    assert status == 200 and body == {"five_hour": {"utilization": 1}}
    assert seen["url"] == "https://api.anthropic.com/api/oauth/usage"
    assert seen["headers"]["authorization"] == f"Bearer {SENTINEL}"
    assert seen["headers"]["anthropic-beta"] == "oauth-2025-04-20"
    assert seen["headers"]["user-agent"] == "caezen-home"


def test_fetch_returns_the_status_of_a_refused_request_without_raising(monkeypatch):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(caezen_usage, "_OPENER", _Opener(refuse))
    assert fetch_usage(SENTINEL) == (401, None)


def test_a_network_failure_becomes_unavailable_with_the_reason(monkeypatch):
    def offline(req, timeout):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(caezen_usage, "_OPENER", _Opener(offline))
    with pytest.raises(UsageUnavailable) as info:
        fetch_usage(SENTINEL)
    assert str(info.value) == "timed out"
    assert SENTINEL not in str(info.value)


# ----- the monitor -----

def test_a_good_poll_gives_windows_with_the_countdown_worked_out_at_read_time():
    m = monitor(sequence(SENTINEL), fake_fetch((200, payload())))
    m.refresh()
    snap = m.snapshot()
    assert snap["ok"] is True and snap["status"] == "ok" and snap["message"] == ""
    assert snap["updated_at"] == NOW
    session = snap["windows"][0]
    assert session["label"] == "Session (5h)"
    assert session["resets_in"] == "2h 30min"  # 12:00 UTC to 14:30 UTC


def test_a_401_rereads_the_file_once_and_retries_once_with_the_new_token():
    read = sequence(SENTINEL, SENTINEL + "-refreshed")
    fetch = fake_fetch((401, None), (200, payload()))
    m = monitor(read, fetch)
    m.refresh()
    assert fetch.used == [SENTINEL, SENTINEL + "-refreshed"]
    assert len(read.calls) == 2
    assert m.snapshot()["ok"] is True


def test_a_403_that_still_fails_after_the_retry_asks_for_sign_in_and_stops():
    read = sequence(SENTINEL, SENTINEL)
    fetch = fake_fetch((403, None), (401, None))
    m = monitor(read, fetch)
    m.refresh()
    snap = m.snapshot()
    assert snap["status"] == "signin" and snap["message"] == SIGN_IN_MESSAGE
    assert len(fetch.used) == 2  # one retry only
    assert snap["windows"] == []


def test_a_missing_sign_in_asks_for_sign_in_and_never_calls_the_endpoint():
    fetch = fake_fetch()
    m = monitor(sequence(), fetch)
    m.refresh()
    assert m.snapshot()["message"] == SIGN_IN_MESSAGE
    assert fetch.used == []


def test_a_failed_reread_after_a_401_asks_for_sign_in():
    m = monitor(sequence(SENTINEL), fake_fetch((401, None)))  # the file is gone by the second read
    m.refresh()
    assert m.snapshot()["status"] == "signin"


def test_a_network_error_keeps_the_last_good_values_and_their_age():
    fetch = fake_fetch((200, payload()), caezen_usage.UsageUnavailable("timed out"))
    m = monitor(sequence(SENTINEL, SENTINEL), fetch)
    m.refresh()
    good = m.snapshot()
    m.refresh()
    snap = m.snapshot()
    assert snap["ok"] is False and snap["status"] == "unavailable"
    assert snap["message"] == "Usage unavailable (timed out)"
    assert snap["windows"] == good["windows"]
    assert snap["updated_at"] == good["updated_at"]  # still the time of the last good poll


def test_an_http_error_or_a_non_object_reply_is_unavailable_not_a_sign_in():
    m = monitor(sequence(SENTINEL), fake_fetch((500, None)))
    m.refresh()
    assert m.snapshot()["message"] == "Usage unavailable (HTTP 500)"
    m2 = monitor(sequence(SENTINEL), fake_fetch((200, ["list"])))
    m2.refresh()
    assert m2.snapshot()["message"] == "Usage unavailable (unexpected reply)"


def test_the_token_never_appears_in_the_snapshot_or_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    cases = [
        fake_fetch((200, payload())),
        fake_fetch((401, None), (200, payload())),
        fake_fetch(caezen_usage.UsageUnavailable(f"reset {SENTINEL}")),  # worst case: the reason carries the token
        fake_fetch(RuntimeError(f"boom {SENTINEL}")),
        fake_fetch((401, None), (403, None)),
    ]
    for fetch in cases:
        read = sequence(SENTINEL, SENTINEL)
        m = monitor(read, fetch)
        m.refresh()
        text = json.dumps(m.snapshot()) + caplog.text
        assert SENTINEL not in text


def test_an_unexpected_error_is_reported_by_type_only(caplog):
    m = monitor(sequence(SENTINEL), fake_fetch(RuntimeError(f"boom {SENTINEL}")))
    m.refresh()
    snap = m.snapshot()
    assert snap["message"] == "Usage unavailable (unexpected error)"
    assert SENTINEL not in json.dumps(snap) + caplog.text


def test_a_poll_before_any_reading_says_checking():
    snap = monitor(sequence(), fake_fetch()).snapshot()
    assert snap["status"] == "checking" and snap["ok"] is False and snap["windows"] == []


def test_start_polls_on_a_background_thread_and_stop_ends_it():
    fetch = fake_fetch(*[(200, payload())] * 50)
    m = UsageMonitor(read_token=sequence(*[SENTINEL] * 50), fetch=fetch, now_ms=lambda: int(time.time() * 1000), interval=0.01)
    m.start()
    m.start()  # a second start does not add a thread
    deadline = time.time() + 5
    while len(fetch.used) < 3 and time.time() < deadline:
        time.sleep(0.01)
    m.stop()
    assert len(fetch.used) >= 3


# ----- model-scoped limits (model_scoped in the usage reply) -----

def _named(**windows):
    return {k: {"utilization": v, "resets_at": "2026-11-22T13:00:00Z"} for k, v in windows.items()}


def test_a_model_scoped_list_becomes_a_week_window_per_model():
    found = parse_windows({**_named(seven_day=9), "model_scoped": [
        {"display_name": "Fable", "utilization": 93, "resets_at": "2026-11-22T13:00:00Z"}]})
    fable = next(w for w in found if w["key"] == "model:fable")
    assert fable == {"key": "model:fable", "label": "Week · Fable", "utilization": 93.0,
                     "resets_at": "2026-11-22T13:00:00Z"}


def test_a_model_scoped_object_keyed_by_id_reads_the_same_way():
    found = parse_windows({"model_scoped": {
        "claude-fable-5": {"display_name": "Fable", "utilization": 40},
        "claude-x": {"display_name": "Other", "utilization": 5}}})
    assert [(w["key"], w["utilization"]) for w in found] == [("model:fable", 40.0), ("model:other", 5.0)]


@pytest.mark.parametrize("scoped", [None, "", 7, [], {}])
def test_an_empty_or_odd_model_scoped_adds_nothing(scoped):
    assert parse_windows({**_named(seven_day=9), "model_scoped": scoped}) == parse_windows(_named(seven_day=9))


def test_model_entries_without_a_usable_utilization_or_display_name_are_skipped():
    found = parse_windows({"model_scoped": [
        None,
        "Fable",
        {"display_name": "NoUtil"},
        {"display_name": "Null", "utilization": None},
        {"display_name": "Bool", "utilization": True},
        {"display_name": "Nan", "utilization": float("nan")},
        {"utilization": 50},
        {"display_name": "   ", "utilization": 50},
        {"display_name": "!!!", "utilization": 50},
        {"display_name": "Good", "utilization": 10},
    ]})
    assert [w["key"] for w in found] == ["model:good"]


def test_feed_model_entries_are_fractions_and_scale_on_their_own():
    found = parse_windows({**_named(five_hour=18), "model_scoped": [
        {"display_name": "Fable", "utilization": 0.5}, {"display_name": "Opus", "utilization": 0}]}, from_feed=True)
    values = {w["key"]: w["utilization"] for w in found}
    assert values == {"five_hour": 18.0, "model:fable": 50.0, "model:opus": 0.0}


@pytest.mark.parametrize("raw, shown", [(0.005, 0.5), (0.01, 1.0), (0.63, 63.0), (1, 100.0), (0, 0.0)])
def test_a_lone_feed_model_bucket_is_a_fraction_even_when_tiny(raw, shown):
    found = parse_windows({"model_scoped": [{"display_name": "Fable", "utilization": raw}]}, from_feed=True)
    assert [w["utilization"] for w in found] == [shown]


def test_a_feed_model_value_above_one_is_already_a_percentage():
    # Not a fraction by any reading: show it as it is rather than inflate it past 100.
    found = parse_windows({"model_scoped": [{"display_name": "Fable", "utilization": 63},
                                            {"display_name": "Opus", "utilization": 0.4}]}, from_feed=True)
    assert {w["key"]: w["utilization"] for w in found} == {"model:fable": 63.0, "model:opus": 40.0}


def test_a_duplicate_display_name_keeps_the_first_entry():
    found = parse_windows({"model_scoped": [
        {"display_name": "Fable", "utilization": 10}, {"display_name": "fable", "utilization": 90}]})
    assert [(w["key"], w["utilization"]) for w in found] == [("model:fable", 10.0)]


def test_the_slug_is_lower_case_with_dashes_and_the_label_keeps_the_name():
    found = parse_windows({"model_scoped": [{"display_name": "Fable 5.2 (Max)", "utilization": 12}]})
    assert found[0]["key"] == "model:fable-5-2-max"
    assert found[0]["label"] == "Week · Fable 5.2 (Max)"


def test_order_is_session_week_opus_sonnet_then_model_bars_then_other_windows():
    found = parse_windows({
        "seven_day_oauth_apps": {"utilization": 1},
        "seven_day_sonnet": {"utilization": 4},
        "model_scoped": [{"display_name": "Fable", "utilization": 93}, {"display_name": "Haiku", "utilization": 2}],
        "seven_day": {"utilization": 9},
        "seven_day_opus": {"utilization": 8},
        "five_hour": {"utilization": 18},
    })
    assert [w["key"] for w in found] == [
        "five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet",
        "model:fable", "model:haiku", "seven_day_oauth_apps"]


def test_a_redirect_is_refused_so_the_bearer_token_never_goes_to_the_new_address(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            if self.path == "/usage":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(caezen_usage, "USAGE_URL", f"http://127.0.0.1:{server.server_address[1]}/usage")
        with pytest.raises(UsageUnavailable) as info:
            fetch_usage(SENTINEL)
    finally:
        server.shutdown()
        server.server_close()
    assert str(info.value) == "unexpected redirect"
    assert [path for path, _ in seen] == ["/usage"]  # the redirected address was never asked
    assert seen[0][1] == f"Bearer {SENTINEL}"


def test_a_3xx_without_a_location_is_also_an_unexpected_redirect(monkeypatch):
    def moved(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, None)

    monkeypatch.setattr(caezen_usage, "_OPENER", _Opener(moved))
    with pytest.raises(UsageUnavailable) as info:
        fetch_usage(SENTINEL)
    assert str(info.value) == "unexpected redirect"


# ----- an expired sign-in is not sent to the endpoint -----

def test_an_expired_access_token_says_to_open_claude_code_and_never_calls_the_endpoint(tmp_path):
    creds = tmp_path / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": SENTINEL, "expiresAt": NOW - 1000}}), encoding="utf-8")
    fetch = fake_fetch((200, payload()))
    m = UsageMonitor(read_token=lambda: read_access_token(creds, now_ms=NOW), fetch=fetch, now_ms=lambda: NOW)
    m.refresh()
    snap = m.snapshot()
    assert snap["message"] == EXPIRED_MESSAGE == "Claude Code needs to refresh its sign-in — open Claude Code"
    assert snap["ok"] is False
    assert fetch.used == []  # no request was made


def test_a_token_that_has_not_expired_is_used_as_before(tmp_path):
    creds = tmp_path / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": SENTINEL, "expiresAt": NOW + 60_000}}), encoding="utf-8")
    assert read_access_token(creds, now_ms=NOW) == SENTINEL


def test_a_token_without_an_expiry_time_is_used_as_before(tmp_path):
    creds = tmp_path / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": SENTINEL}}), encoding="utf-8")
    assert read_access_token(creds, now_ms=NOW) == SENTINEL
