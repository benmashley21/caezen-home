"""Tests for caezen_alerts: needs-you transitions, the Needs board, usage thresholds and the alert settings.

Fake loaders and a fake notifier stand in for `claude agents --json --all`, the usage reading and the toast.
"""
import json

from caezen_alerts import (
    DEFAULT_SETTINGS, NeedsBoard, UsageWatch, Watcher, load_settings, phase, save_settings,
    DAY_SECONDS,
)
from caezen_data import Job


def job(sid, status, state):
    return Job(sid[:8], status, state)


def busy(sid):
    return job(sid, "busy", "working")


def blocked(sid):
    return job(sid, "idle", "blocked")


def done(sid):
    return job(sid, "", "done")


def failed(sid):
    return job(sid, "", "failed")


# ----- phases -----


def test_each_record_maps_to_one_phase():
    assert phase(busy("a")) == "working"
    assert phase(blocked("a")) == "needs_input"
    assert phase(done("a")) == "done"
    assert phase(job("a", "idle", "done")) == "done"
    assert phase(failed("a")) == "failed"
    assert phase(job("a", "", "stopped")) == "stopped"


def test_blocked_without_idle_status_is_not_treated_as_needing_input():
    assert phase(job("a", "busy", "blocked")) == "working"


# ----- transitions -----


def states(sid_to_job):
    return {sid: j for sid, j in sid_to_job.items()}


def test_the_first_look_is_a_baseline_and_raises_nothing():
    w = Watcher()
    assert w.observe({"a": blocked("a"), "b": done("b")}) == []


def test_a_chat_that_starts_needing_input_raises_one_event_not_one_per_poll():
    w = Watcher()
    w.observe({"a": busy("a")})

    assert [(e.kind, e.sid) for e in w.observe({"a": blocked("a")})] == [("needs_input", "a")]
    assert w.observe({"a": blocked("a")}) == []


def test_answering_and_asking_again_raises_a_second_event():
    w = Watcher()
    w.observe({"a": busy("a")})
    w.observe({"a": blocked("a")})
    w.observe({"a": busy("a")})

    assert [e.kind for e in w.observe({"a": blocked("a")})] == ["needs_input"]


def test_working_to_done_is_a_finished_event_once():
    w = Watcher()
    w.observe({"a": busy("a")})

    assert [e.kind for e in w.observe({"a": done("a")})] == ["finished"]
    assert w.observe({"a": done("a")}) == []


def test_needing_input_then_finishing_also_counts_as_finished():
    w = Watcher()
    w.observe({"a": blocked("a")})
    w.observe({"a": busy("a")})  # sorted out, then done
    assert [e.kind for e in w.observe({"a": done("a")})] == ["finished"]


def test_a_new_session_that_is_already_done_raises_nothing_but_a_failure_does():
    w = Watcher()
    w.observe({"a": busy("a")})

    assert w.observe({"a": busy("a"), "b": done("b")}) == []
    assert [e.kind for e in w.observe({"a": busy("a"), "c": failed("c")})] == ["failed"]


def test_a_new_session_that_needs_input_after_the_baseline_raises_an_event():
    w = Watcher()
    w.observe({"a": busy("a")})

    assert [(e.kind, e.sid) for e in w.observe({"a": busy("a"), "n": blocked("n")})] == [("needs_input", "n")]


def test_a_stopped_chat_raises_nothing():
    w = Watcher()
    w.observe({"a": busy("a")})
    assert w.observe({"a": job("a", "", "stopped")}) == []


# ----- the Needs board -----


def test_the_board_lists_chats_that_need_input_now_with_their_titles():
    board = NeedsBoard()
    board.refresh({"a": "needs_input", "b": "working"}, {"a": "Fix the build", "b": "Other"}, [], now=1000)

    assert board.list() == [{"sid": "a", "kind": "needs_input", "title": "Fix the build", "at": 1000}]


def test_a_chat_that_needs_input_drops_off_once_it_is_no_longer_blocked():
    board = NeedsBoard()
    board.refresh({"a": "needs_input"}, {"a": "Fix"}, [], now=1000)
    board.refresh({"a": "working"}, {"a": "Fix"}, [], now=2000)

    assert board.list() == []


def test_finished_chats_stay_for_a_day_and_can_be_dismissed():
    from caezen_alerts import Event

    board = NeedsBoard()
    board.refresh({}, {"a": "Build"}, [Event("finished", "a")], now=1000)
    assert [r["kind"] for r in board.list()] == ["finished"]

    board.refresh({}, {"a": "Build"}, [], now=1000 + DAY_SECONDS * 1000 - 1)
    assert [r["sid"] for r in board.list()] == ["a"]

    board.refresh({}, {"a": "Build"}, [], now=1000 + DAY_SECONDS * 1000 + 1)
    assert board.list() == []


def test_dismissing_a_finished_chat_removes_it_but_not_a_chat_still_waiting():
    from caezen_alerts import Event

    board = NeedsBoard()
    board.refresh({"w": "needs_input"}, {"f": "Done one", "w": "Waiting"}, [Event("finished", "f")], now=1000)
    board.dismiss("f")
    board.dismiss("w")  # a waiting chat is not dismissible; it comes from the live state

    assert [r["sid"] for r in board.list()] == ["w"]


# ----- usage thresholds -----


def window(key, util, resets="2026-11-17T18:00:00Z", label=None):
    return {"key": key, "label": label or key, "utilization": util, "resets_at": resets}


def test_below_eighty_nothing_is_raised():
    uw = UsageWatch()
    uw.observe([window("five_hour", 10)])
    assert uw.observe([window("five_hour", 79)]) == []


def test_crossing_eighty_raises_once_and_crossing_ninety_five_raises_again():
    uw = UsageWatch()
    uw.observe([window("five_hour", 10)])

    assert [(e.label, e.threshold) for e in uw.observe([window("five_hour", 81, label="Session (5h)")])] == [
        ("Session (5h)", 80)]
    assert uw.observe([window("five_hour", 90)]) == []
    assert [e.threshold for e in uw.observe([window("five_hour", 96)])] == [95]


def test_jumping_straight_past_both_thresholds_raises_only_the_higher_one():
    uw = UsageWatch()
    uw.observe([window("seven_day", 10)])
    assert [e.threshold for e in uw.observe([window("seven_day", 99)])] == [95]


def test_a_new_reset_time_re_arms_the_thresholds():
    uw = UsageWatch()
    uw.observe([window("five_hour", 10)])
    uw.observe([window("five_hour", 85)])

    later = uw.observe([window("five_hour", 85, resets="2026-11-18T18:00:00Z")])
    assert [e.threshold for e in later] == [80]


def test_each_bar_is_watched_on_its_own():
    uw = UsageWatch()
    uw.observe([window("five_hour", 10), window("seven_day_opus", 10, label="Week · Opus")])
    events = uw.observe([window("five_hour", 10), window("seven_day_opus", 85, label="Week · Opus")])
    assert [e.label for e in events] == ["Week · Opus"]


def test_a_bar_already_past_eighty_when_the_app_starts_is_not_announced():
    uw = UsageWatch()
    assert uw.observe([window("five_hour", 90)]) == []
    assert uw.observe([window("five_hour", 90)]) == []


def test_a_bar_without_a_number_is_skipped():
    uw = UsageWatch()
    uw.observe([window("five_hour", 10)])
    assert uw.observe([{"key": "five_hour", "label": "x", "utilization": None, "resets_at": None}]) == []


# ----- settings -----


def test_missing_settings_file_gives_the_defaults(tmp_path):
    assert load_settings(tmp_path / "settings.json") == DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS == {"needs_input": True, "finished": True, "usage_alerts": "80-95", "git_fetch_every": "15", "reopen_mode": "auto", "reopen_limit": "8", "ask_chat_name": True, "chat_mode": "claude", "chat_model": "claude", "chat_effort": "claude", "theme": "system"}


def test_settings_round_trip_through_the_file(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(path, {"needs_input": False, "finished": True, "usage_alerts": "off"})

    assert load_settings(path) == {**DEFAULT_SETTINGS, "needs_input": False, "usage_alerts": "off"}
    assert json.loads(path.read_text(encoding="utf-8"))["usage_alerts"] == "off"


def test_a_broken_settings_file_falls_back_to_the_defaults_and_unknown_keys_are_dropped(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_settings(path) == DEFAULT_SETTINGS

    path.write_text(json.dumps({"usage_alerts": "90", "rm -rf": True, "finished": "yes"}), encoding="utf-8")
    assert load_settings(path) == {**DEFAULT_SETTINGS, "usage_alerts": "90"}


# ----- the poller: loaders in, toasts out -----

from caezen_alerts import Alerts  # noqa: E402


class Recorder:
    def __init__(self):
        self.toasts = []

    def __call__(self, title, body):
        self.toasts.append((title, body))


class FakeLive:
    """Each call returns the next listing; a None listing is a failed `claude agents` call."""

    def __init__(self, *listings):
        self.listings = list(listings)

    def __call__(self):
        jobs = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
        if jobs is None:
            return {}, {}, "claude agents --json failed"
        return {}, jobs, None


def make_alerts(tmp_path, live, windows=(), titles=None, focused=None, settings=None):
    recorder = Recorder()
    path = tmp_path / "settings.json"
    if settings is not None:
        save_settings(path, settings)
    alerts = Alerts(
        load_live=live,
        usage_windows=lambda: list(windows),
        titles=lambda: dict(titles or {}),
        notify=recorder,
        settings_path=path,
        focused_chat=lambda: focused,
        now_ms=lambda: 1_000_000,
    )
    return alerts, recorder


def test_a_chat_that_needs_input_is_toasted_once_with_its_title(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": blocked("a")}, {"a": blocked("a")})
    alerts, toasts = make_alerts(tmp_path, live, titles={"a": "Fix the build"})

    alerts.tick()  # baseline
    alerts.tick()
    alerts.tick()

    assert toasts.toasts == [("Caezen Home · Fix the build needs you", "")]
    assert [r["sid"] for r in alerts.needs()] == ["a"]


def test_a_finished_chat_is_toasted_as_finished(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": done("a")})
    alerts, toasts = make_alerts(tmp_path, live, titles={"a": "Deploy"})

    alerts.tick()
    alerts.tick()

    assert toasts.toasts == [("Caezen Home · Deploy finished", "")]


def test_a_switched_off_kind_is_not_toasted_but_still_shows_on_the_board(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": blocked("a")})
    alerts, toasts = make_alerts(tmp_path, live, titles={"a": "Fix"}, settings={"needs_input": False})

    alerts.tick()
    alerts.tick()

    assert toasts.toasts == []
    assert [r["kind"] for r in alerts.needs()] == ["needs_input"]


def test_the_chat_in_the_focused_tab_is_not_toasted(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": blocked("a")})
    alerts, toasts = make_alerts(tmp_path, live, titles={"a": "Fix"}, focused="a")

    alerts.tick()
    alerts.tick()

    assert toasts.toasts == []


def test_a_failed_claude_listing_changes_nothing_and_usage_is_still_checked(tmp_path):
    windows = [{"key": "five_hour", "label": "Session (5h)", "utilization": 10, "resets_at": "r"}]
    live = FakeLive(None)
    alerts, toasts = make_alerts(tmp_path, live, windows=windows)
    alerts.tick()
    windows[0]["utilization"] = 82

    alerts.tick()

    assert toasts.toasts == [("Caezen Home · Usage 80%", "Session (5h) is at 82%")]
    assert alerts.needs() == []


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


def test_settings_saved_through_the_poller_are_read_back(tmp_path):
    alerts, _ = make_alerts(tmp_path, FakeLive(None))

    assert alerts.save({"finished": False})["finished"] is False
    assert alerts.settings() == {**DEFAULT_SETTINGS, "finished": False}


def test_dismissing_a_finished_chat_removes_it_from_the_board(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": done("a")})
    alerts, _ = make_alerts(tmp_path, live, titles={"a": "Deploy"})
    alerts.tick()
    alerts.tick()

    alerts.dismiss("a")

    assert alerts.needs() == []


def test_reopen_mode_defaults_to_auto_and_old_toggle_migrates(tmp_path):
    path = tmp_path / "settings.json"
    assert load_settings(path)["reopen_mode"] == "auto"
    path.write_text('{"reopen_offer": false}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "off"      # the old checkbox said no
    path.write_text('{"reopen_offer": true}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "auto"
    path.write_text('{"reopen_offer": false, "reopen_mode": "ask"}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "ask"      # a real choice beats the old toggle
    path.write_text('{"reopen_mode": "sometimes"}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "auto"     # an unknown value falls back


def test_reopen_mode_saves_only_known_values(tmp_path):
    path = tmp_path / "settings.json"
    assert save_settings(path, {"reopen_mode": "ask"})["reopen_mode"] == "ask"
    assert load_settings(path)["reopen_mode"] == "ask"
    assert save_settings(path, {"reopen_mode": "bogus"})["reopen_mode"] == "auto"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "reopen_offer" not in saved and saved["needs_input"] is True
