"""Tests for the usage-level choice and the usage pulse in caezen_alerts (split out of test_caezen_alerts.py)."""
import json

from caezen_alerts import load_settings, save_settings
from test_caezen_alerts import FakeLive, make_alerts


def test_usage_toasts_respect_the_usage_setting_and_stamp_the_last_alert(tmp_path):
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 10, "resets_at": "r"}]
    alerts, toasts = make_alerts(tmp_path, FakeLive(None), windows=windows, settings={"usage_alerts": "off"})
    alerts.tick()
    windows[0]["utilization"] = 96

    alerts.tick()

    assert toasts.toasts == []
    assert alerts.usage_alert_at() == 1_000_000


def _usage_toasts(tmp_path, usage_alerts, utils):
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 10, "resets_at": "r"}]
    alerts, toasts = make_alerts(tmp_path, FakeLive(None), windows=windows, settings={"usage_alerts": usage_alerts})
    alerts.tick()
    for util in utils:
        windows[0]["utilization"] = util
        alerts.tick()
    return [t[0].rsplit(" ", 1)[1] for t in toasts.toasts]


def test_each_usage_level_choice_toasts_at_its_own_thresholds(tmp_path):
    ramp = [65, 72, 85, 91, 96]
    assert _usage_toasts(tmp_path, "off", ramp) == []
    assert _usage_toasts(tmp_path, "90", ramp) == ["90%"]
    assert _usage_toasts(tmp_path, "80-95", ramp) == ["80%", "95%"]
    assert _usage_toasts(tmp_path, "70-90", ramp) == ["70%", "90%"]
    assert _usage_toasts(tmp_path, "90", [89, 90]) == ["90%"]  # the line itself counts
    assert _usage_toasts(tmp_path, "70-90", [96]) == ["90%"]  # one jump over both: one toast, the higher line


def test_the_usage_level_is_read_live_and_off_still_stamps_the_pulse(tmp_path):
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 10, "resets_at": "r"}]
    alerts, toasts = make_alerts(tmp_path, FakeLive(None), windows=windows, settings={"usage_alerts": "off"})
    alerts.tick()
    windows[0]["utilization"] = 85
    alerts.tick()
    assert toasts.toasts == [] and alerts.usage_alert_at() == 1_000_000
    alerts.save({"usage_alerts": "90"})  # no restart
    alerts.tick()  # the change is noticed here: 85 is below 90, so nothing to mark
    windows[0]["utilization"] = 91
    alerts.tick()
    assert [t[0] for t in toasts.toasts] == ["Caezen Home · Usage 90%"]


def test_old_usage_and_git_fetch_switches_migrate_to_the_choices(tmp_path):
    path = tmp_path / "settings.json"
    for text, usage, fetch in [('{"usage": false, "git_fetch": false}', "off", "off"), ('{"usage": true, "git_fetch": true}', "80-95", "15"),
                               ('{"usage": false}', "off", "15"), ('{}', "80-95", "15"),
                               ('{"usage": false, "usage_alerts": "90", "git_fetch": false, "git_fetch_every": "60"}', "90", "60"),
                               ('{"usage": "no", "git_fetch": 0, "usage_alerts": "85"}', "80-95", "15")]:
        path.write_text(text, encoding="utf-8")
        got = load_settings(path)
        assert (got["usage_alerts"], got["git_fetch_every"]) == (usage, fetch), text
        assert "usage" not in got and "git_fetch" not in got


def test_a_migrated_choice_survives_a_save_and_unknown_keys_are_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"usage": false, "git_fetch": false, "from_a_newer_build": 7}', encoding="utf-8")
    alerts, _ = make_alerts(tmp_path, FakeLive(None))
    saved = alerts.save({"finished": False})
    assert saved["usage_alerts"] == "off" and saved["git_fetch_every"] == "off"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["usage_alerts"] == "off" and on_disk["git_fetch_every"] == "off" and on_disk["from_a_newer_build"] == 7
    assert load_settings(path)["usage_alerts"] == "off"  # and the old keys left in the file can't undo a later choice
    alerts.save({"usage_alerts": "70-90"})
    assert load_settings(path)["usage_alerts"] == "70-90"


def test_saving_mirrors_the_old_switches_for_older_builds(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(path, {"usage_alerts": "off", "git_fetch_every": "off"})
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["usage"] is False and on_disk["git_fetch"] is False
    save_settings(path, {"usage_alerts": "90", "git_fetch_every": "5"})
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["usage"] is True and on_disk["git_fetch"] is True  # any level is "on" to an older build
    assert (load_settings(path)["usage_alerts"], load_settings(path)["git_fetch_every"]) == ("90", "5")  # new keys are read first
    assert "usage" not in load_settings(path)


def _pulse_and_toasts(tmp_path, steps, start="80-95"):
    """steps: (utilization, new usage_alerts or None). Returns (toast thresholds per step, pulse stamps per step)."""
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 10, "resets_at": "r"}]
    stamp = [0]
    alerts, toasts = make_alerts(tmp_path, FakeLive(None), windows=windows, settings={"usage_alerts": start})
    alerts._now = lambda: stamp[0]
    alerts.tick()
    seen, pulses = [], []
    for util, level in steps:
        if level:
            alerts.save({"usage_alerts": level})
        stamp[0] += 1
        windows[0]["utilization"] = util
        before = len(toasts.toasts)
        at = alerts.usage_alert_at()
        alerts.tick()
        seen.append([t[0].rsplit(" ", 1)[1] for t in toasts.toasts[before:]])
        pulses.append(alerts.usage_alert_at() != at)
    return seen, pulses


def test_the_pulse_always_tracks_80_and_95_whatever_the_usage_level(tmp_path):
    for level in ("off", "90", "70-90", "80-95"):
        _, pulses = _pulse_and_toasts(tmp_path, [(85, None), (96, None), (97, None)], start=level)
        assert pulses == [True, True, False], level


def test_changing_the_usage_level_silently_marks_lines_already_crossed(tmp_path):
    seen, pulses = _pulse_and_toasts(tmp_path, [(96, None), (96, "off"), (97, None)])
    assert seen == [["95%"], [], []] and pulses == [True, False, False]  # 80-95 -> off at 96: no toast, no extra pulse
    assert _pulse_and_toasts(tmp_path, [(96, None), (96, "90"), (97, None)])[0] == [["95%"], [], []]  # lowering the level
    assert _pulse_and_toasts(tmp_path, [(96, "90"), (97, None)], start="off")[0] == [[], []]  # off -> 90 at 96
    assert _pulse_and_toasts(tmp_path, [(96, "80-95"), (97, None)], start="off")[0] == [[], []]  # off -> 80-95 at 96
    assert _pulse_and_toasts(tmp_path, [(65, None), (75, None)], start="70-90")[0] == [[], ["70%"]]  # the next crossing toasts
    assert _pulse_and_toasts(tmp_path, [(85, "90"), (91, None)], start="off")[0] == [[], ["90%"]]  # and so does one after the change


def test_a_usage_reset_clears_the_marked_lines(tmp_path):
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 96, "resets_at": "r1"}]
    alerts, toasts = make_alerts(tmp_path, FakeLive(None), windows=windows, settings={"usage_alerts": "off"})
    alerts.tick()
    alerts.save({"usage_alerts": "90"})
    alerts.tick()  # primed silently at 96
    windows[0].update(resets_at="r2", utilization=20)
    alerts.tick()
    windows[0]["utilization"] = 92
    alerts.tick()
    assert [t[0] for t in toasts.toasts] == ["Caezen Home · Usage 90%"]
