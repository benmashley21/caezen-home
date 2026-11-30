"""Tests for the automatic update on the bridge (caezen_app_update.UpdateActions) and the auto_update setting: off, smoke
and variant windows make no git calls; a pull makes update_status see the new HEAD at once; a blocked update is exposed."""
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


def test_off_means_no_git_call_at_all_not_even_for_the_button(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch, saved={"auto_update": False})
    assert host._run_update_check()["state"] == "skipped"
    r = host.update_check_now()
    assert r["ok"] is False and "turned off" in r["message"]
    assert git.calls == []


def test_a_missing_or_unreadable_settings_file_leaves_it_on(tmp_path, monkeypatch):
    host, git = make(tmp_path, monkeypatch)
    assert host._auto_update_on() is True  # no file: the default
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    assert host._auto_update_on() is True  # unreadable: fail open, as usage_fetch does
    assert host._run_update_check()["state"] == "updated"  # and it really checks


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


def test_a_crash_inside_a_check_is_logged_not_raised(tmp_path, monkeypatch):
    def boom(argv, **kw):
        raise RuntimeError("odd")

    host, _ = make(tmp_path, monkeypatch, git=boom)
    assert host._run_update_check()["state"] in ("skipped", "failed")
