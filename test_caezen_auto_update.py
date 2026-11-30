"""Tests for the automatic update on the bridge (caezen_app_update.UpdateActions) and the auto_update setting: off, smoke
and variant windows make no background git calls; a pull makes update_status see the new HEAD at once; a blocked update
is exposed; closing the window stops the loop."""
import json
import threading

import caezen_app_update
import caezen_settings as cs
from caezen_app_update import UpdateActions
from test_caezen_update_git import HEAD, FakeGit


class Host(UpdateActions):
    """Just the update mixin, with the bits of Api it reads."""
    _alerts = None
    _variant = ""

    def __init__(self, git, settings_file, saved=None, variant=""):
        self._update_git_run = git
        self._update_run = lambda argv, **kw: type("R", (), {"returncode": 0, "stdout": self.head, "stderr": ""})()
        self._update_folder = "/app"
        self._update_clock = lambda: 0.0  # the 30 s cache never expires by itself
        self._variant = variant
        self.head = "1" * 40
        if saved is not None:
            settings_file.write_text(json.dumps(saved), encoding="utf-8")


def make(tmp_path, monkeypatch, git=None, saved=None, variant=""):
    monkeypatch.setattr(caezen_app_update, "SETTINGS_FILE", tmp_path / "settings.json")
    git = git or FakeGit()
    return Host(git, tmp_path / "settings.json", saved, variant), git


def test_the_setting_is_a_machine_only_bool_that_defaults_on():
    e = cs.entry("auto_update")
    assert (e["type"], e["default"], e["variants"], e["section"]) == ("bool", True, False, "General")
    assert e["label"] == "Update automatically from GitHub"
    assert e["help"] == ("Checks every 15 minutes and pulls new versions of Caezen Home when it's safe. "
                         "You still choose when to restart.")
    assert cs.DEFAULT_SETTINGS["auto_update"] is True
    assert cs.check("auto_update", "no") != "" and cs.check("auto_update", False) == ""


def test_off_means_the_background_check_makes_no_git_call_but_the_button_still_works(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch, saved={"auto_update": False})
    assert host._run_update_check()["state"] == "skipped"
    assert git.calls == []
    r = host.update_check_now()  # asked for by the person: checks and applies whatever the setting says
    assert r == {"ok": True, "state": "updated", "message": "Updated — restart to use it"}
    assert any(c[0][0] == "merge" for c in git.calls)


def test_a_missing_settings_file_means_on_and_an_unreadable_one_skips_the_round(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch)
    assert host._auto_update_setting() is True  # no file: a fresh install
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    assert host._auto_update_setting() is None
    assert host._run_update_check()["state"] == "skipped" and git.calls == []  # no git; tried again next round
    (tmp_path / "settings.json").write_text("[]", encoding="utf-8")
    assert host._auto_update_setting() is None
    (tmp_path / "settings.json").unlink()
    (tmp_path / "settings.json").mkdir()  # exists but can't be read as a file (OSError)
    assert host._auto_update_setting() is None and host._run_update_check()["state"] == "skipped" and git.calls == []
    (tmp_path / "settings.json").rmdir()
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")
    assert host._auto_update_setting() is True and host._run_update_check()["state"] == "updated"


def test_switching_it_off_clears_a_stale_cant_apply_banner(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch, git=FakeGit(status=(0, " M x", "")))
    host.update_check_now()
    assert host.update_status()["blocked"] is True
    (tmp_path / "settings.json").write_text(json.dumps({"auto_update": False}), encoding="utf-8")
    host._run_update_check()
    s = host.update_status()
    assert s["blocked"] is False and s["reason"] == "" and s["command"] == ""


def test_saving_the_setting_off_clears_the_banner_at_once():
    import caezen_app_alerts
    calls = []

    class Alerts:
        def save(self, clean):
            return clean

    class Api(caezen_app_alerts.AlertActions):
        _variant = ""
        _alerts = Alerts()

        def _clear_update_blocked(self):
            calls.append(1)

    Api()._save_alert_settings({"auto_update": False})
    assert calls == [1]
    Api()._save_alert_settings({"auto_update": True})
    assert calls == [1]


def test_smoke_and_variant_windows_make_no_git_call_and_start_no_thread(tmp_path, monkeypatch):
    for variant in ("smoke", "second"):
        host, git = make(tmp_path, monkeypatch, variant=variant)
        before = threading.active_count()
        host._start_auto_update()
        assert threading.active_count() == before
        assert host._run_update_check()["state"] == "skipped" and host.update_check_now()["ok"] is False
        assert git.calls == []


def test_a_pull_is_seen_by_update_status_at_once_not_after_the_30_second_cache(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch)
    assert host.update_status()["updated"] is False  # primes the start version and the cache
    host.head = "2" * 40  # what the pull does to the folder
    assert host.update_status()["updated"] is False  # still cached
    r = host.update_check_now()
    assert r == {"ok": True, "state": "updated", "message": "Updated — restart to use it"}
    status = host.update_status()
    assert status["updated"] is True and status["to"] == "2" * 40 and status["blocked"] is False


def test_a_blocked_update_is_exposed_and_clears_when_resolved(tmp_path, monkeypatch):
    git = FakeGit(status=(0, " M caezen_app.py", ""))
    host, _ = make(tmp_path, monkeypatch, git=git)
    r = host.update_check_now()
    assert r["state"] == "blocked" and r["ok"] is True
    assert r["message"] == ("An update is waiting, but it can't be applied automatically: "
                            "there are local changes to the app's files.")
    status = host.update_status()
    assert status["blocked"] is True and status["reason"] == "there are local changes to the app's files"
    assert status["updated"] is False
    git.base[("status",)] = (0, "", "")
    assert host.update_check_now()["state"] == "updated"
    assert host.update_status()["blocked"] is False


def test_not_on_main_is_shown_by_the_button_but_raises_no_banner(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch, git=FakeGit(**{"symbolic-ref": (0, "feature/x", "")}))
    r = host.update_check_now()
    assert r["state"] == "blocked" and "this copy is on the feature/x branch, not main" in r["message"]
    assert host.update_status()["blocked"] is False


def test_the_re_point_command_travels_apart_from_the_reason(tmp_path, monkeypatch):
    git = FakeGit(**{"merge-base|--is-ancestor|HEAD": (1, "", ""), "merge-base|HEAD": (1, "", "")})
    host, _ = make(tmp_path, monkeypatch, git=git)
    r = host.update_check_now()
    assert r["message"].endswith(": git fetch origin && git checkout main && git reset --hard origin/main")
    s = host.update_status()
    assert s["blocked"] and s["command"] == "git fetch origin && git checkout main && git reset --hard origin/main"
    assert "reset" not in s["reason"]


def test_a_failed_check_keeps_the_last_reason_and_reports_could_not_check(tmp_path, monkeypatch):
    git = FakeGit(status=(0, " M x", ""))
    host, _ = make(tmp_path, monkeypatch, git=git)
    host.update_check_now()
    git.base[("fetch",)] = (128, "", "fatal: Authentication failed")
    r = host.update_check_now()
    assert r == {"ok": False, "state": "failed", "message": "Couldn't check: fatal: Authentication failed"}
    assert host.update_status()["blocked"] is True


def test_up_to_date_reports_up_to_date(tmp_path, monkeypatch):
    git = FakeGit(**{"rev-parse|--verify": (0, HEAD, "")})
    host, _ = make(tmp_path, monkeypatch, git=git)
    assert host.update_check_now() == {"ok": True, "state": "uptodate", "message": "Up to date"}


def test_the_background_loop_checks_after_the_first_delay_then_every_interval_and_stops(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch, git=FakeGit(**{"rev-parse|--verify": (0, HEAD, "")}))
    host._update_first = host._update_every = 0.01
    host._start_auto_update()
    for _ in range(300):
        if sum(c[0][0] == "fetch" for c in git.calls) >= 2:
            break
        threading.Event().wait(0.01)
    host._update_stop.set()
    assert sum(c[0][0] == "fetch" for c in git.calls) >= 2


def test_the_real_delays_are_a_minute_then_fifteen_minutes():
    assert caezen_app_update.FIRST_CHECK_SECONDS == 60 and caezen_app_update.CHECK_EVERY_SECONDS == 900


def test_a_crash_inside_a_check_is_logged_not_raised(tmp_path, monkeypatch, caplog):
    def boom(argv, **kw):
        raise RuntimeError("odd")

    host, _ = make(tmp_path, monkeypatch, git=boom)
    with caplog.at_level("ERROR", logger="caezen_app"):
        r = host._run_update_check()
    assert r["state"] == "failed" and r["message"] == "Couldn't check: odd"
    assert any(rec.levelname == "ERROR" and rec.exc_info and "odd" in str(rec.exc_info[1]) for rec in caplog.records)


def test_closing_the_window_stops_the_loop_and_waits_for_a_check_that_is_running(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch, git=FakeGit(**{"rev-parse|--verify": (0, HEAD, "")}))
    host._update_first = host._update_every = 0.01
    host._start_auto_update()
    thread = next(t for t in threading.enumerate() if t.name == "caezen-auto-update")
    host._stop_auto_update()
    thread.join(timeout=5)
    assert not thread.is_alive()
    seen = len(git.calls)
    threading.Event().wait(0.1)
    assert len(git.calls) == seen  # nothing runs after the stop
    host._update_check_lock.acquire()  # a check "in flight": stop waits for it to finish
    releaser = threading.Timer(0.2, host._update_check_lock.release)
    releaser.start()
    host._stop_auto_update()
    assert not host._update_check_lock.locked()
    releaser.join()
