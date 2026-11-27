"""Tests for the usage_fetch setting: off means no credentials read and no request to Anthropic, and a clear state.

Nothing real is touched: the credentials file and urlopen are replaced by functions that fail the test if called.
"""
import json
from datetime import datetime, timezone

import caezen_alerts
import caezen_settings as cs
import caezen_usage
from caezen_usage import UsageMonitor

NOW = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
BODY = {"five_hour": {"utilization": 95, "resets_at": "2026-11-17T14:30:00Z"}}


def _monitor(switch, calls):
    def read():
        calls.append("read")
        return "tok"

    def fetch(token):
        calls.append("fetch")
        return 200, dict(BODY)

    return UsageMonitor(read_token=read, fetch=fetch, now_ms=lambda: NOW, switch=switch)


def test_the_setting_is_a_machine_only_bool_that_defaults_on_next_to_the_usage_alerts():
    e = cs.entry("usage_fetch")
    assert (e["type"], e["default"], e["variants"], e["section"]) == ("bool", True, False, "Notifications")
    assert e["label"] == "Fetch usage from Anthropic"
    assert e["help"] == "Reads your Claude sign-in to show plan usage. Uses an unofficial endpoint."
    assert cs.DEFAULT_SETTINGS["usage_fetch"] is True
    assert cs.check("usage_fetch", "no") != "" and cs.check("usage_fetch", False) == ""
    keys = [x["key"] for x in cs.SETTINGS]
    assert keys.index("usage_fetch") == keys.index("usage_alerts") + 1


def test_on_is_unchanged():
    calls = []
    m = _monitor(lambda: True, calls)
    assert m.refresh() == ""
    snap = m.snapshot()
    assert calls == ["read", "fetch"] and snap["status"] == "ok" and snap["windows"][0]["utilization"] == 95.0


def test_off_reads_no_credentials_and_sends_no_request(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must not be touched while usage fetching is off")

    monkeypatch.setattr(caezen_usage.Path, "read_text", boom)
    monkeypatch.setattr(caezen_usage.Path, "open", boom, raising=False)
    monkeypatch.setattr(caezen_usage._OPENER, "open", boom)
    monkeypatch.setattr(caezen_usage.urllib.request, "urlopen", boom)
    m = UsageMonitor(now_ms=lambda: NOW, switch=lambda: False)  # the real reader and fetcher
    m.refresh()
    m.refresh(manual=True)
    m.tick()
    snap = m.snapshot()
    assert snap["status"] == "off" and snap["ok"] is False and snap["windows"] == []
    assert snap["message"] == "Usage fetching is off"


def test_a_manual_refresh_while_off_says_so():
    assert _monitor(lambda: False, []).refresh(manual=True) == "Usage fetching is off"


def test_off_drops_an_earlier_reading_and_on_again_fetches_at_once_without_a_restart():
    calls, on = [], [True]
    m = _monitor(lambda: on[0], calls)
    m.refresh()
    assert m.snapshot()["windows"]
    on[0] = False
    m.tick()
    assert m.snapshot()["windows"] == [] and m.snapshot()["status"] == "off"
    n = len(calls)
    m.tick()
    assert len(calls) == n
    on[0] = True
    m.tick()  # due straight away: no waiting out the old poll interval
    assert calls[n:] == ["read", "fetch"] and m.snapshot()["status"] == "ok"


def test_a_broken_switch_counts_as_on():
    def bad():
        raise OSError("settings unreadable")

    calls = []
    _monitor(bad, calls).refresh()
    assert calls == ["read", "fetch"]


def test_alerts_do_not_fire_from_old_data_when_fetching_comes_back_on(tmp_path):
    settings = tmp_path / "s.json"
    settings.write_text(json.dumps({"usage_alerts": "90"}), encoding="utf-8")
    shown, toasts = [[{"key": "five_hour", "resets_at": "x", "utilization": 50.0, "label": "Session"}]], []
    alerts = caezen_alerts.Alerts(load_live=lambda: (None, {}, None), usage_windows=lambda: shown[0], titles=lambda: {},
                                  notify=lambda t, b: toasts.append(t), settings_path=settings,
                                  focused_chat=lambda: None, now_ms=lambda: NOW)
    alerts.tick()
    shown[0] = []  # fetching switched off
    alerts.tick()
    shown[0] = [{"key": "five_hour", "resets_at": "x", "utilization": 95.0, "label": "Session"}]  # on again, already high
    alerts.tick()
    assert toasts == []
    shown[0] = [{"key": "five_hour", "resets_at": "y", "utilization": 96.0, "label": "Session"}]  # a later crossing still toasts
    alerts.tick()
    assert len(toasts) == 1


def test_the_app_hands_the_monitor_the_saved_setting(tmp_path):
    from caezen_app import Api
    from caezen_data import Snapshot

    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [], home_dir=tmp_path)
    state = {"usage_fetch": False}
    api._alert_settings = lambda: dict(state)
    assert api._usage._enabled() is False
    state["usage_fetch"] = True
    assert api._usage._enabled() is True
