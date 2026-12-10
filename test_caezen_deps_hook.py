"""The package install's hook-up to the background update (caezen_app_update.UpdateActions): it runs after a successful
fast-forward and once at start-up, never after uptodate/blocked, never in a variant, and its outcome rides on update_status."""
import threading

from test_caezen_auto_update import make
from test_caezen_update_git import FakeGit

OK = {"state": "ok", "packages": [], "message": "", "command": ""}
FAILED = {"state": "failed", "packages": ["mcp"], "message": "Couldn't install mcp (ERROR: boom); run this in the app folder",
          "command": 'uv pip install --python "C:\\sample\\python.exe" -r requirements.txt'}


def with_deps(host, *results):
    host.deps_calls = []
    answers = list(results)

    def ensure(path):
        host.deps_calls.append(str(path))
        return answers.pop(0) if answers else OK
    host._deps_ensure = ensure
    return host


def test_deps_run_after_updated_in_the_background_check_with_this_folders_requirements(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    with_deps(host)
    assert host._run_update_check()["state"] == "updated"
    assert [p.replace("\\", "/") for p in host.deps_calls] == ["/app/requirements.txt"]


def test_deps_do_not_run_after_uptodate_or_blocked(tmp_path, monkeypatch):
    for git in (FakeGit(**{"rev-parse|--verify": (0, "a" * 40, "")}), FakeGit(status=(0, " M caezen_app.py", ""))):
        host, _ = make(tmp_path, monkeypatch, git=git)
        with_deps(host)
        assert host._run_update_check()["state"] in ("uptodate", "blocked")
        assert host.deps_calls == []


def test_deps_do_not_run_in_a_variant_or_a_smoke_run(tmp_path, monkeypatch):
    for variant in ("smoke", "second"):
        host, _ = make(tmp_path, monkeypatch, variant=variant)
        with_deps(host)
        before = threading.active_count()
        host._start_deps_check()
        host._run_update_check()
        assert host._run_deps()["state"] == "skipped"
        assert host.deps_calls == [] and threading.active_count() == before


def test_the_settings_button_runs_deps_on_its_own_thread_so_it_answers_at_once(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    with_deps(host)
    assert host.update_check_now()["state"] == "updated"
    host._deps_thread.join(5)
    assert len(host.deps_calls) == 1


def test_the_start_up_check_runs_on_a_thread_and_a_failure_is_shown_in_update_status(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    with_deps(host, FAILED)
    assert host.update_status()["deps"] is None
    host._start_deps_check()
    for t in threading.enumerate():
        if t.name == "caezen-deps":
            t.join(5)
    assert host.update_status()["deps"] == FAILED


def test_ok_clears_an_old_failure_but_never_a_restart_that_is_still_owed(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    with_deps(host, FAILED, OK)
    host._run_deps()
    host._run_deps()
    assert host.update_status()["deps"] is None
    restart = {"state": "restart", "packages": ["websockets"], "message": "Installed websockets; restart to use the new version", "command": ""}
    with_deps(host, restart, OK)
    host._run_deps()
    host._run_deps()
    assert host.update_status()["deps"] == restart


def test_a_crash_in_the_install_never_escapes(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    host._deps_ensure = lambda path: 1 / 0
    assert host._run_deps()["state"] == "failed"
