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
    assert DEFAULT_SETTINGS == {"needs_input": True, "taskbar_badge": True, "finished": True, "usage_alerts": "80-95", "git_fetch_every": "15", "reopen_mode": "auto", "reopen_limit": "8", "ask_chat_name": True, "chat_mode": "claude", "chat_model": "claude", "chat_effort": "claude", "theme": "system", "rail_chats": False, "projects_folder": "", "sync_projects": True, "usage_fetch": True, "auto_update": True, "local_ai_mode": "off", "local_ai_engine": "ollama", "local_ai_url": "", "local_ai_model_summarise": "", "local_ai_model_extract": "", "local_ai_model_classify": "", "local_ai_model_draft": "", "local_ai_model_search": "", "local_ai_share": False}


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


# ----- the taskbar badge -----


def make_badged(tmp_path, live, settings=None, badge=None):
    counts = []
    path = tmp_path / "settings.json"
    if settings is not None:
        save_settings(path, settings)
    alerts = Alerts(load_live=live, usage_windows=lambda: [], titles=lambda: {}, notify=Recorder(), settings_path=path,
                    focused_chat=lambda: None, now_ms=lambda: 1_000_000, badge=badge or counts.append)
    return alerts, counts


def test_the_badge_is_told_how_many_chats_need_you_after_each_tick(tmp_path):
    live = FakeLive({"a": busy("a"), "b": busy("b")}, {"a": blocked("a"), "b": blocked("b")},
                    {"a": blocked("a"), "b": busy("b")}, {"a": busy("a"), "b": busy("b")})
    alerts, counts = make_badged(tmp_path, live)

    for _ in range(4):
        alerts.tick()

    assert counts == [0, 2, 1, 0]


def test_finished_chats_do_not_count_towards_the_badge(tmp_path):
    live = FakeLive({"a": busy("a")}, {"a": done("a")})
    alerts, counts = make_badged(tmp_path, live)

    alerts.tick()
    alerts.tick()

    assert counts == [0, 0] and [r["kind"] for r in alerts.needs()] == ["finished"]


def test_switching_the_setting_off_clears_the_badge_at_once_and_on_restores_it(tmp_path):
    live = FakeLive({"a": blocked("a")})
    alerts, counts = make_badged(tmp_path, live)
    alerts.tick()

    alerts.save({"taskbar_badge": False})
    alerts.tick()
    alerts.save({"taskbar_badge": True})

    assert counts == [1, 0, 0, 1]


def test_dismissing_a_need_updates_the_badge(tmp_path):
    live = FakeLive({"a": blocked("a")})
    alerts, counts = make_badged(tmp_path, live)
    alerts.tick()

    alerts.dismiss("a")

    assert counts == [1, 1]  # a chat still waiting stays counted


def test_a_save_during_a_slow_delivery_waits_so_the_newest_count_is_delivered_last(tmp_path):
    import threading
    entered, release, counts = threading.Event(), threading.Event(), []

    def slow(count):
        if not counts:
            entered.set()
            release.wait(5)
        counts.append(count)

    alerts, _ = make_badged(tmp_path, FakeLive({"a": blocked("a")}), badge=slow)
    ticker = threading.Thread(target=alerts.tick)
    ticker.start()
    assert entered.wait(5)
    saver = threading.Thread(target=alerts.save, args=({"taskbar_badge": False},))
    saver.start()
    release.set()
    ticker.join(5)
    saver.join(5)

    assert counts == [1, 0]


def test_a_badge_that_raises_never_breaks_the_tick(tmp_path):
    def boom(count):
        raise RuntimeError("taskbar gone")

    live = FakeLive({"a": busy("a")}, {"a": blocked("a")})
    alerts, _ = make_badged(tmp_path, live, badge=boom)
    alerts.tick()
    alerts.tick()

    assert [r["sid"] for r in alerts.needs()] == ["a"]


def test_a_failed_listing_leaves_the_badge_as_it_was(tmp_path):
    live = FakeLive({"a": blocked("a")}, None)
    alerts, counts = make_badged(tmp_path, live)

    alerts.tick()
    alerts.tick()

    assert counts == [1, 1]
