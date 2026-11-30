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


def test_a_manual_refresh_while_off_gives_no_notice_the_banner_says_it():
    assert _monitor(lambda: False, []).refresh(manual=True) == ""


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


def test_a_broken_switch_counts_as_off():
    def bad():
        raise OSError("settings unreadable")

    calls = []
    m = _monitor(bad, calls)
    m.refresh()
    assert calls == [] and m.snapshot()["status"] == "off"


def test_a_poll_in_flight_when_the_switch_goes_off_records_nothing():
    on = [True]

    def fetch(token):
        on[0] = False  # switched off while the request is out
        return 200, dict(BODY)

    m = UsageMonitor(read_token=lambda: "tok", fetch=fetch, now_ms=lambda: NOW, switch=lambda: on[0])
    m.refresh()
    assert m.snapshot()["status"] == "off" and m.snapshot()["windows"] == []


def test_no_second_token_read_after_a_refused_one_if_switched_off_meanwhile():
    on, reads = [True], []

    def read():
        reads.append(1)
        return "tok"

    def fetch(token):
        on[0] = False
        return 401, None

    m = UsageMonitor(read_token=read, fetch=fetch, now_ms=lambda: NOW, switch=lambda: on[0])
    m.refresh()
    assert len(reads) == 1 and m.snapshot()["status"] == "off"


def test_off_then_on_starts_clean():
    on = [True]
    m = UsageMonitor(read_token=lambda: "tok", fetch=lambda t: (500, None), now_ms=lambda: NOW, switch=lambda: on[0])
    m.refresh()
    assert m._failures == 1 and m._wait != m._interval
    on[0] = False
    m.tick()
    assert (m._failures, m._retry_until, m._wait, m._feed_at) == (0, 0, m._interval, None)


def _launch_api(tmp_path, monkeypatch, saved_value):
    """An Api before its alerts are up, whose saved settings.json holds usage_fetch=saved_value, with a recording
    token reader and a network that fails the test."""
    import caezen_app_usage
    from caezen_app import Api
    from caezen_data import Snapshot

    saved = tmp_path / "settings.json"
    saved.write_text(json.dumps({"usage_fetch": saved_value}), encoding="utf-8")
    monkeypatch.setattr(caezen_app_usage, "SETTINGS_FILE", saved)  # the name the switch reads, not the one it was copied from

    def no_network(*a, **k):
        raise AssertionError("network touched")

    monkeypatch.setattr(caezen_usage._OPENER, "open", no_network)
    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [], home_dir=tmp_path)
    reads = []
    api._usage._read_token = lambda: reads.append(1) or "tok"
    api._usage._fetch = lambda token: (200, dict(BODY))
    assert api._alerts is None
    return api, reads


def test_with_a_saved_false_and_alerts_not_yet_running_launch_reads_nothing(tmp_path, monkeypatch):
    api, reads = _launch_api(tmp_path, monkeypatch, False)
    assert api._usage_fetch_on() is False
    api._usage.refresh()
    api._usage.tick()
    assert reads == [] and api._usage.snapshot()["status"] == "off"


def test_with_a_saved_true_and_alerts_not_yet_running_launch_fetches(tmp_path, monkeypatch):
    api, reads = _launch_api(tmp_path, monkeypatch, True)
    assert api._usage_fetch_on() is True
    api._usage.refresh()
    assert reads == [1] and api._usage.snapshot()["status"] == "ok"


def test_a_background_refresh_inside_the_wait_asks_nothing_so_a_nudge_and_the_tick_cannot_both_fetch():
    calls = []
    m = _monitor(lambda: True, calls)
    m.refresh()
    m.refresh(if_due=True)  # what a tick that saw the poll due, then lost the lock race, does
    assert calls == ["read", "fetch"]
    m.refresh(manual=True)
    assert calls == ["read", "fetch", "read", "fetch"]


def test_an_empty_gap_makes_the_next_real_reading_a_baseline_and_a_later_crossing_toasts(tmp_path):
    settings = tmp_path / "s.json"
    settings.write_text(json.dumps({"usage_alerts": "90"}), encoding="utf-8")

    def win(util, reset="x"):
        return [{"key": "five_hour", "resets_at": reset, "utilization": util, "label": "Session"}]

    shown, toasts = [win(10.0)], []
    alerts = caezen_alerts.Alerts(load_live=lambda: (None, {}, None), usage_windows=lambda: shown[0], titles=lambda: {},
                                  notify=lambda t, b: toasts.append(t), settings_path=settings,
                                  focused_chat=lambda: None, now_ms=lambda: NOW)
    alerts.tick()
    shown[0] = []
    alerts.tick()
    shown[0] = win(95.0)
    alerts.tick()
    assert toasts == []
    shown[0] = win(96.0, "y")  # the bar reset and crossed again
    alerts.tick()
    assert len(toasts) == 1


def test_saving_the_switch_nudges_the_monitor(tmp_path):
    import threading
    from caezen_app import Api
    from caezen_data import Snapshot

    ticked = threading.Event()

    class Spy(UsageMonitor):
        def tick(self):
            ticked.set()

    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
              home_dir=tmp_path, usage_monitor=Spy())
    api._start_alerts(lambda t, b: None, load_live=lambda: (None, {}, None), settings_path=tmp_path / "s.json", start=False)
    assert api.set_setting("usage_fetch", False)["ok"] is True
    assert ticked.wait(2)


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
    api._alerts = type("A", (), {"settings": staticmethod(lambda: dict(state))})()
    assert api._usage._enabled() is False
    state["usage_fetch"] = True
    assert api._usage._enabled() is True
