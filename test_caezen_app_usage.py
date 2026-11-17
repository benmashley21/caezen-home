"""Tests for the usage methods on the Caezen Home bridge (caezen_app_usage, mixed into caezen_app.Api).

The usage monitor, the token reader and the transcript folder are all injected; no credentials are read and
no request is sent.
"""
import json
from datetime import datetime, timezone

import pytest

from caezen_app import Api
from caezen_data import Snapshot
from caezen_model_mix import ModelMix
from caezen_usage import SIGN_IN_MESSAGE, SignInNeeded, UsageMonitor

SENTINEL = "test-oauth-token-SENTINEL-bridge"
NOW = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
HOUR = 3_600_000


def _payload():
    return {"five_hour": {"utilization": 18, "resets_at": "2026-11-17T14:30:00Z"},
            "seven_day": {"utilization": 9, "resets_at": "2026-11-22T13:00:00Z"}}


def _monitor(tokens=(SENTINEL,), replies=None):
    queue = list(replies) if replies is not None else [(200, _payload())]
    reads = list(tokens)

    def read():
        if not reads:
            raise SignInNeeded(SIGN_IN_MESSAGE)
        return reads.pop(0)

    def fetch(token):
        return queue.pop(0)

    return UsageMonitor(read_token=read, fetch=fetch, now_ms=lambda: NOW)


def _api(tmp, monitor=None):
    return Api(
        snapshot_loader=lambda: Snapshot(),
        projects_loader=lambda: [],
        assign_path=tmp / "assign.json",
        now_ms=lambda: NOW,
        memory_root=tmp / "projects",
        home_dir=tmp,
        usage_monitor=monitor or _monitor(),
        mix=ModelMix(tmp / "projects", tmp / "mix-cache.json", lambda: NOW),
    )


def _transcript(tmp, at_ms, model="claude-sonnet-5-5", mid="m1"):
    folder = tmp / "projects" / "proj"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(at_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    row = {"type": "assistant", "timestamp": stamp, "requestId": "r", "message": {
        "id": mid, "model": model,
        "usage": {"input_tokens": 60, "output_tokens": 40, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 999}}}
    (folder / f"{mid}.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")


def test_usage_reads_the_last_reading_without_polling(tmp_path):
    monitor = _monitor(tokens=(), replies=())  # would fail if it tried to read or fetch
    snap = _api(tmp_path, monitor).usage()
    assert snap["status"] == "checking" and snap["windows"] == []


def test_usage_refresh_polls_then_returns_the_windows(tmp_path):
    api = _api(tmp_path)
    snap = api.usage_refresh()
    assert snap["ok"] is True
    assert [w["key"] for w in snap["windows"]] == ["five_hour", "seven_day"]
    assert snap["windows"][0]["resets_in"] == "2h 30min"
    assert SENTINEL not in json.dumps(api.usage())


def test_usage_output_never_carries_the_token_even_on_failure(tmp_path):
    monitor = _monitor(tokens=(SENTINEL,), replies=((500, None),))
    api = _api(tmp_path, monitor)
    snap = api.usage_refresh()
    assert snap["status"] == "unavailable" and snap["message"] == "Usage unavailable (HTTP 500)"
    assert SENTINEL not in json.dumps(snap)


def test_model_mix_for_the_session_window_starts_where_the_five_hour_window_began(tmp_path):
    api = _api(tmp_path)
    api.usage_refresh()  # the session resets at 14:30, so the window began at 09:30
    _transcript(tmp_path, NOW - HOUR)  # 11:00: inside the window
    _transcript(tmp_path, NOW - 6 * HOUR, mid="old")  # 06:00: before it, so not counted
    data = api.model_mix("session")
    assert data["ok"] is True
    assert data["window"]["label"] == "This session window"
    assert data["window"]["start"] == int(datetime(2026, 11, 17, 14, 30, tzinfo=timezone.utc).timestamp() * 1000) - 5 * HOUR
    assert data["window"]["end"] == NOW
    assert data["total_tokens"] == 100
    assert data["models"] == [{"name": "Sonnet 5.5", "tokens": 100, "tokens_percent": 100.0, "weighted": pytest.approx(619.9 / 1e6),
                               "weighted_percent": 100.0, "messages": 1, "cache_read": 999, "estimated_price": False}]


def test_model_mix_for_the_30_day_window_uses_the_plain_span(tmp_path):
    api = _api(tmp_path)
    data = api.model_mix("30d")
    assert data["window"] == {"start": NOW - 30 * 24 * HOUR, "end": NOW, "label": "Last 30 days"}
    assert data["models"] == [] and data["total_tokens"] == 0


def test_an_unknown_window_key_is_refused_with_a_message(tmp_path):
    data = _api(tmp_path).model_mix("fortnight")
    assert data["ok"] is False and data["message"] == "Unknown usage window."
