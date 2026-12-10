"""Tests for caezen_deps: parsing requirements.txt, finding what is missing or at the wrong version, installing with uv or
pip, and the ensure() result states. Everything is injected: no real pip or uv, no network."""
import importlib.metadata
import subprocess
import sys
import threading

import pytest

import caezen_deps as d
import caezen_deps_run as shared

PY = r"C:\sample\venv\Scripts\python.exe"


def req(tmp_path, text):
    p = tmp_path / "requirements.txt"
    p.write_text(text, encoding="utf-8")
    return p


def versions(**have):
    def version_of(name):
        if name not in have:
            raise importlib.metadata.PackageNotFoundError(name)
        return have[name]
    return version_of


def done(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class Runner:
    def __init__(self, result=None, exc=None, on_run=None):
        self.calls, self.result, self.exc, self.on_run = [], result or done(), exc, on_run

    def __call__(self, argv, timeout=None):
        self.calls.append((argv, timeout))
        if self.on_run:
            self.on_run()
        if self.exc:
            raise self.exc
        return self.result


# ---- read_pins -------------------------------------------------------------------------------------------------------

def test_read_pins_handles_the_usual_shapes(tmp_path):
    p = req(tmp_path, "# a comment\n\nSample_Pkg==1.2.3  # trailing\nother[extra,more]==2.0\nrange>=1.0\nbare\n"
                      "-r more.txt\n-e .\n--index-url https://example.invalid/simple\nurl-pkg @ https://example.invalid/x.whl\n"
                      "https://example.invalid/y.whl\nwild==1.*\nmulti==1.0,<2\n")
    assert d.read_pins(p) == [d.Pin("sample-pkg", "1.2.3"), d.Pin("other", "2.0"), d.Pin("range", None), d.Pin("bare", None),
                              d.Pin("wild", None), d.Pin("multi", None)]


def test_read_pins_evaluates_simple_markers_and_skips_ones_it_cannot(tmp_path, monkeypatch):
    monkeypatch.setattr(d.sys, "platform", "win32")
    monkeypatch.setattr(d.platform, "system", lambda: "Windows")
    p = req(tmp_path, "a==1; sys_platform == 'win32'\nb==1; sys_platform != \"win32\"\nc==1 ; platform_system == 'Windows' and sys_platform == 'win32'\n"
                      "d==1; python_version < '3.9'\ne==1; sys_platform == 'win32' or os_name == 'nt'\nf==1; platform_system == 'Linux'\n")
    assert [x.name for x in d.read_pins(p)] == ["a", "c"]


# ---- check -----------------------------------------------------------------------------------------------------------

def test_check_reports_a_missing_package_and_a_version_mismatch_only(tmp_path):
    p = req(tmp_path, "present==1.0\nmissing==2.0\nold==3.0\nanyver>=1\nrangemissing>=1\n")
    got = d.check(p, versions(present="1.0", old="2.9", anyver="0.1"))
    assert got == [{"name": "missing", "pinned": "2.0", "installed": None},
                   {"name": "old", "pinned": "3.0", "installed": "2.9"},
                   {"name": "rangemissing", "pinned": None, "installed": None}]


def test_check_is_empty_when_everything_matches(tmp_path):
    assert d.check(req(tmp_path, "a==1\nb==2\n"), versions(a="1", b="2")) == []


# ---- install ---------------------------------------------------------------------------------------------------------

def test_install_prefers_uv_with_the_venv_python_and_a_ten_minute_timeout():
    run = Runner()
    assert d.install(PY, "r.txt", which=lambda n: "uv.exe", run=run) == {"ok": True, "error": ""}
    assert run.calls == [(["uv.exe", "pip", "install", "--python", PY, "-r", "r.txt"], 600)]


def test_install_falls_back_to_pip_without_uv():
    run = Runner()
    d.install(PY, "r.txt", which=lambda n: None, run=run)
    assert run.calls[0][0] == [PY, "-m", "pip", "install", "-r", "r.txt"]


def test_install_failure_gives_the_last_error_line_and_never_raises():
    r = d.install(PY, "r.txt", which=lambda n: None, run=Runner(done(1, err="noise\nERROR: no matching distribution\n\n")))
    assert r == {"ok": False, "error": "ERROR: no matching distribution"}
    assert d.install(PY, "r.txt", which=lambda n: None, run=Runner(exc=OSError("not found")))["ok"] is False
    assert d.install(PY, "r.txt", which=lambda n: None, run=Runner(done(3)))["error"] == "exit code 3"


def test_install_timeout_is_a_failure_not_an_exception():
    r = d.install(PY, "r.txt", which=lambda n: None, run=Runner(exc=subprocess.TimeoutExpired("x", 600)))
    assert r == {"ok": False, "error": "timed out after 10 minutes"}


def test_the_default_runner_kills_the_whole_tree_on_a_timeout(monkeypatch):
    seen = {}

    def fake(argv, timeout=None, **kw):
        seen.update(kw, timeout=timeout)
        return done()
    monkeypatch.setattr(d, "run_killing_tree", fake)
    d._run_quietly(["x"], timeout=5)
    assert seen["timeout"] == 5 and seen["creationflags"] == d.NO_WINDOW and seen["text"] is True


# ---- ensure ----------------------------------------------------------------------------------------------------------

class World:
    """A fake machine: the installed versions change when the runner is called."""
    def __init__(self, have, after=None, ok=True, err="ERROR: boom"):
        self.have, self.after, self.ok = dict(have), after, ok
        self.run = Runner(done(0 if ok else 1, err="" if ok else err), on_run=self.apply)

    def apply(self):
        if self.ok and self.after is not None:
            self.have.clear()
            self.have.update(self.after)

    def ensure(self, path, in_venv=True, modules=(), dists=lambda: {}, which=lambda n: "uv.exe"):
        return d.ensure(path, python=PY, version_of=lambda n: versions(**self.have)(n), which=which, run=self.run,
                        in_venv=lambda: in_venv, modules=set(modules), dists=dists,
                        lock_path=path.parent / "deps.lock", result_path=path.parent / "result.json")


def abs_req(p):
    return str(p.resolve())


def test_ensure_does_nothing_when_all_is_installed(tmp_path):
    w = World({"a": "1"})
    assert w.ensure(req(tmp_path, "a==1\n")) == {"state": "ok", "packages": [], "message": "", "command": "",
                                                  "install_on_restart": False, "pins": []}
    assert w.run.calls == []


def test_ensure_installs_a_missing_package_and_rechecks(tmp_path):
    w = World({}, after={"mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"))
    assert (r["state"], r["packages"], r["message"], r["command"]) == ("installed", ["mcp"], "Installed mcp", "")
    assert len(w.run.calls) == 1
    assert not (tmp_path / "deps.lock").exists()  # the lock file is gone again


def test_ensure_invalidates_the_import_caches_before_the_recheck(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(d.importlib, "invalidate_caches", lambda: seen.append(1))
    w = World({}, after={"mcp": "2.3.0"})
    w.ensure(req(tmp_path, "mcp==2.3.0\n"))
    assert seen == [1]


def test_a_package_already_imported_is_not_installed_in_process_but_on_restart(tmp_path):
    w = World({"pywin32": "311", "mcp": "2.3.0"}, after={"pywin32": "312", "mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "pywin32==312\nmcp==2.3.0\n"), modules={"pythoncom", "os"},
                 dists=lambda: {"win32": ["pywin32"], "pythoncom": ["pywin32"], "mcp": ["mcp"]})
    assert w.run.calls == []  # nothing installed over the locked files
    assert (r["state"], r["packages"], r["install_on_restart"]) == ("restart", ["pywin32"], True)
    assert r["message"] == "Restart Caezen Home to install pywin32 312" and r["pins"] == ["pywin32==312"]


def test_brand_new_packages_still_install_in_process_when_nothing_is_locked(tmp_path):
    w = World({}, after={"mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"), modules={"os"}, dists=lambda: {"mcp": ["mcp"]})
    assert r["state"] == "installed" and r["install_on_restart"] is False


def test_in_use_sees_every_top_level_module_of_a_multi_module_distribution():
    owners = {"win32": ["pywin32"], "win32com": ["pywin32"], "pythoncom": ["pywin32"], "websockets": ["websockets"]}
    assert d._in_use(["pywin32", "websockets", "mcp"], {"pythoncom"}, lambda: owners) == ["pywin32"]
    assert d._in_use(["pywin32"], {"os"}, lambda: owners) == []
    assert d._in_use(["pywin32"], {"win32"}, lambda: 1 / 0) == []


def test_a_failed_install_on_restart_shows_failed_instead_of_looping(tmp_path):
    w = World({"pywin32": "311"})
    p = req(tmp_path, "pywin32==312\n")
    kw = dict(modules={"pythoncom"}, dists=lambda: {"pythoncom": ["pywin32"]})
    assert w.ensure(p, **kw)["state"] == "restart"
    shared.write_result(False, "Access is denied", ["pywin32==312"], tmp_path / "result.json")
    r = w.ensure(p, **kw)
    assert r["state"] == "failed" and r["install_on_restart"] is False
    assert r["message"].startswith(d.CLOSE_FIRST + " (the install on restart failed for pywin32: Access is denied")
    assert r["command"] == f'uv pip install --python "{PY}" -r "{abs_req(p)}"'
    # a different set of pins is a new situation: restart is offered again
    shared.write_result(False, "x", ["pywin32==311"], tmp_path / "result.json")
    assert w.ensure(p, **kw)["state"] == "restart"
    # once the packages are right the old result goes away
    w.have["pywin32"] = "312"
    assert w.ensure(p, **kw)["state"] == "ok" and shared.read_result(tmp_path / "result.json") is None


def test_ensure_failure_names_the_packages_and_carries_a_self_contained_command(tmp_path):
    w = World({}, ok=False)
    p = req(tmp_path, "mcp==2.3.0\nwinotify==1.1.0\n")
    r = w.ensure(p)
    assert r["state"] == "failed" and r["packages"] == ["mcp", "winotify"]
    assert r["message"] == "Run this (couldn't install mcp and winotify: ERROR: boom)"
    assert r["command"] == f'uv pip install --python "{PY}" -r "{abs_req(p)}"'
    assert not r["message"].endswith(".")
    assert w.ensure(p, which=lambda n: None)["command"] == f'& "{PY}" -m pip install -r "{abs_req(p)}"'  # no uv: pip form, with the call operator PowerShell needs


def test_a_permission_error_says_to_close_the_app_first(tmp_path):
    for err in ("ERROR: Access is denied: 'x.pyd'", "error: failed (os error 5)", "PermissionError: [WinError 5]"):
        r = World({}, ok=False, err=err).ensure(req(tmp_path, "mcp==2.3.0\n"))
        assert r["message"].startswith(d.CLOSE_FIRST + " (couldn't install mcp"), err


def test_ensure_failure_when_still_wrong_after_a_successful_install(tmp_path):
    w = World({}, after={})  # the installer said yes, nothing changed
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"))
    assert r["state"] == "failed" and "still doesn't match" in r["message"] and r["command"]


def test_ensure_never_installs_outside_a_venv(tmp_path):
    w = World({})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"), in_venv=False)
    assert w.run.calls == []
    assert r["state"] == "manual" and r["packages"] == ["mcp"]
    assert r["command"].startswith('uv pip install --python "') and 'python.exe" -r "' in r["command"]
    assert "virtual environment" in r["message"] and not r["message"].endswith(".")


def test_ensure_without_a_requirements_file_is_fine_and_never_raises(tmp_path):
    assert World({}).ensure(tmp_path / "missing.txt")["state"] == "ok"
    boom = d.ensure(req(tmp_path, "a==1\n"), version_of=lambda n: 1 / 0, in_venv=lambda: True)
    assert boom["state"] == "failed" and boom["command"]


def test_ensure_with_pip_fallback_uses_the_venv_python(tmp_path):
    w = World({}, after={"a": "1"})
    w.ensure(req(tmp_path, "a==1\n"), which=lambda n: None)
    assert w.run.calls[0][0][:3] == [PY, "-m", "pip"]


def test_two_ensures_never_install_at_once(tmp_path):
    p = req(tmp_path, "a==1\n")
    state = {"a": None, "running": 0, "max": 0}
    inside, release = threading.Event(), threading.Event()

    def version_of(name):
        if state["a"] is None:
            raise importlib.metadata.PackageNotFoundError(name)
        return state["a"]

    def run(argv, timeout=None):
        state["running"] += 1
        state["max"] = max(state["max"], state["running"])
        inside.set()
        release.wait(5)
        state["a"] = "1"
        state["running"] -= 1
        return done()

    results = []
    go = lambda: results.append(d.ensure(p, python=PY, version_of=version_of, which=lambda n: None, run=run,
                                         in_venv=lambda: True, modules=set(), dists=lambda: {}, lock_path=tmp_path / "l"))
    t1 = threading.Thread(target=go)
    t1.start()
    assert inside.wait(5)
    t2 = threading.Thread(target=go)
    t2.start()
    t2.join(0.3)
    assert t2.is_alive()  # waiting on the lock, not installing
    release.set()
    t1.join(5)
    t2.join(5)
    assert sorted(r["state"] for r in results) == ["installed", "ok"] and state["max"] == 1


def test_a_lock_file_held_by_a_live_process_skips_quietly(tmp_path):
    (tmp_path / "deps.lock").write_text("4242", encoding="utf-8")
    w = World({}, after={"a": "1"})
    import caezen_deps_run
    r = d.ensure(req(tmp_path, "a==1\n"), python=PY, version_of=lambda n: versions(**w.have)(n), which=lambda n: None, run=w.run,
                 in_venv=lambda: True, modules=set(), dists=lambda: {}, lock_path=tmp_path / "deps.lock", alive=lambda pid: pid == 4242)
    assert (r["state"], r["message"]) == ("busy", "Installing packages…") and w.run.calls == []
    assert (tmp_path / "deps.lock").read_text(encoding="utf-8") == "4242"  # not ours: left alone


class FakeProc:
    def __init__(self, finishes_after=None):
        self.polls, self.finishes_after = 0, finishes_after

    def poll(self):
        self.polls += 1
        return 0 if self.finishes_after is not None and self.polls > self.finishes_after else None


def test_closing_gives_a_running_install_a_grace_period_then_kills_it(monkeypatch):
    killed = []
    monkeypatch.setattr(d.run_mod, "kill_tree", killed.append)
    d.cancel_install()
    assert killed == []  # nothing running
    ticks = iter(range(1000))
    stuck = FakeProc()
    d._CURRENT["proc"] = stuck
    try:
        d.cancel_install(grace=15, sleep=lambda s: None, clock=lambda: next(ticks))
    finally:
        d._CURRENT["proc"] = None
    assert killed == [stuck] and stuck.polls > 10  # waited, then killed


def test_an_install_that_finishes_within_the_grace_period_is_not_killed(monkeypatch):
    killed = []
    monkeypatch.setattr(d.run_mod, "kill_tree", killed.append)
    ticks = iter(range(1000))
    d._CURRENT["proc"] = FakeProc(finishes_after=3)
    try:
        d.cancel_install(grace=15, sleep=lambda s: None, clock=lambda: next(ticks))
    finally:
        d._CURRENT["proc"] = None
    assert killed == []


def test_a_restart_install_that_worked_but_did_not_stick_shows_failed_not_restart_again(tmp_path):
    w = World({"pywin32": "311"})
    p = req(tmp_path, "pywin32==312\n")
    kw = dict(modules={"pythoncom"}, dists=lambda: {"pythoncom": ["pywin32"]})
    shared.write_result(True, "", ["pywin32==312"], tmp_path / "result.json")
    r = w.ensure(p, **kw)
    assert r["state"] == "failed" and r["install_on_restart"] is False
    assert r["message"] == "Run this (installed, but pywin32 still doesn't match requirements.txt)"


def test_the_default_runner_exposes_the_process_while_it_runs(monkeypatch):
    def fake(argv, timeout=None, on_start=None, **kw):
        on_start("proc")
        assert d._CURRENT["proc"] == "proc"
        return done()
    monkeypatch.setattr(d, "run_killing_tree", fake)
    d._run_quietly(["x"])
    assert d._CURRENT["proc"] is None


def test_the_repos_own_requirements_file_parses():
    names = [p.name for p in d.read_pins(d.REQUIREMENTS)]
    assert "mcp" in names and "pywebview" in names


@pytest.mark.parametrize("raw,want", [("Foo_Bar.baz", "foo-bar-baz"), ("a--b", "a-b")])
def test_names_are_normalised_per_pep_503(raw, want):
    assert d.normalise(raw) == want


def test_versions_compare_as_versions_with_a_string_fallback():
    assert d.same_version("2.3", "2.3.0") and not d.same_version("2.3.1", "2.3.0")
    assert d.same_version("weird!", "weird!") and not d.same_version("weird!", "weird?")


def test_spaced_operators_still_count_as_an_exact_pin(tmp_path):
    p = req(tmp_path, "mcp == 2.3.0\nother ==1.0 , <2\n")
    assert d.read_pins(p) == [d.Pin("mcp", "2.3.0"), d.Pin("other", None)]


# ---- the lock file ---------------------------------------------------------------------------------------------------

def test_the_lock_file_is_exclusive_while_its_process_lives_and_taken_over_when_stale(tmp_path):
    lock = tmp_path / "deps.lock"
    assert shared.acquire_lock(lock, alive=lambda p: True, pid=111) and lock.read_text(encoding="utf-8") == "111"
    assert shared.acquire_lock(lock, alive=lambda p: True, pid=222) is False  # 111 is alive
    assert lock.read_text(encoding="utf-8") == "111"
    assert shared.acquire_lock(lock, alive=lambda p: False, pid=222) is True  # 111 is dead: stale
    assert lock.read_text(encoding="utf-8") == "222"
    shared.release_lock(lock, pid=111)  # not ours
    assert lock.exists()
    shared.release_lock(lock, pid=222)
    assert not lock.exists()


def test_an_unreadable_lock_file_counts_as_stale(tmp_path):
    lock = tmp_path / "deps.lock"
    lock.write_text("garbage", encoding="utf-8")
    assert shared.acquire_lock(lock, alive=lambda p: True, pid=5)


def test_pid_alive_knows_this_process_and_not_a_dead_one():
    import os
    assert shared.pid_alive(os.getpid()) is True
    assert shared.pid_alive(0) is False
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert shared.pid_alive(proc.pid) is False


def test_a_taken_over_lock_must_still_be_ours_when_read_back(tmp_path, monkeypatch):
    lock = tmp_path / "deps.lock"
    lock.write_text("1", encoding="utf-8")
    real_read = type(lock).read_text
    calls = {"n": 0}

    def racing(self, *a, **k):  # another process took the lock between our create and the read-back
        calls["n"] += 1
        return "999" if calls["n"] == 2 else real_read(self, *a, **k)
    monkeypatch.setattr(type(lock), "read_text", racing)
    assert shared.acquire_lock(lock, alive=lambda p: False, pid=5) is False


def test_a_lock_older_than_any_install_is_stale_even_if_its_pid_is_alive(tmp_path):
    import os
    import time
    lock = tmp_path / "deps.lock"
    lock.write_text("111", encoding="utf-8")
    assert shared.acquire_lock(lock, alive=lambda p: True, pid=5) is False  # fresh and alive
    old = time.time() - shared.STALE_SECONDS - 60
    os.utime(lock, (old, old))
    assert shared.acquire_lock(lock, alive=lambda p: True, pid=5) is True  # a reused PID: taken over
    assert lock.read_text(encoding="utf-8") == "5"
