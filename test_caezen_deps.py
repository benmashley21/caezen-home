"""Tests for caezen_deps: parsing requirements.txt, finding what is missing or at the wrong version, installing with uv or
pip, and the ensure() result states. Everything is injected: no real pip or uv, no network."""
import importlib.metadata
import subprocess
import threading

import pytest

import caezen_deps as d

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
    assert d.install(PY, "r.txt, ", which=lambda n: None, run=Runner(exc=OSError("not found")))["ok"] is False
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
    def __init__(self, have, after=None, ok=True):
        self.have, self.after, self.ok = dict(have), after, ok
        self.run = Runner(done(0 if ok else 1, err="" if ok else "ERROR: boom"), on_run=self.apply)

    def apply(self):
        if self.ok and self.after is not None:
            self.have.clear()
            self.have.update(self.after)

    def ensure(self, path, in_venv=True, modules=(), dists=lambda: {}, which=lambda n: "uv.exe"):
        return d.ensure(path, python=PY, version_of=lambda n: versions(**self.have)(n), which=which, run=self.run,
                        in_venv=lambda: in_venv, modules=set(modules), dists=dists)


def test_ensure_does_nothing_when_all_is_installed(tmp_path):
    w = World({"a": "1"})
    assert w.ensure(req(tmp_path, "a==1\n")) == {"state": "ok", "packages": [], "message": "", "command": ""}
    assert w.run.calls == []


def test_ensure_installs_a_missing_package_and_rechecks(tmp_path):
    w = World({}, after={"mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"))
    assert (r["state"], r["packages"], r["message"], r["command"]) == ("installed", ["mcp"], "Installed mcp", "")
    assert len(w.run.calls) == 1


def test_ensure_says_restart_when_a_changed_package_is_already_imported(tmp_path):
    w = World({"websockets": "16.0", "mcp": "2.3.0"}, after={"websockets": "17.4", "mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "websockets==17.4\nmcp==2.3.0\n"), modules={"websockets", "os"},
                 dists=lambda: {"websockets": ["websockets"], "mcp": ["mcp"]})
    assert (r["state"], r["packages"]) == ("restart", ["websockets"])
    assert r["message"] == "Installed websockets; restart to use the new version"


def test_ensure_does_not_ask_for_a_restart_for_a_package_nobody_imported(tmp_path):
    w = World({}, after={"mcp": "2.3.0"})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"), modules={"os"}, dists=lambda: {"mcp": ["mcp"]})
    assert r["state"] == "installed"


def test_ensure_failure_names_the_packages_and_carries_the_command(tmp_path):
    w = World({}, ok=False)
    r = w.ensure(req(tmp_path, "mcp==2.3.0\nwinotify==1.1.0\n"))
    assert r["state"] == "failed" and r["packages"] == ["mcp", "winotify"]
    assert r["message"] == "Couldn't install mcp and winotify (ERROR: boom); run this in the app folder"
    assert r["command"] == f'uv pip install --python "{PY}" -r requirements.txt'
    assert not r["message"].endswith(".")


def test_ensure_failure_when_still_wrong_after_a_successful_install(tmp_path):
    w = World({}, after={})  # the installer said yes, nothing changed
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"))
    assert r["state"] == "failed" and "still doesn't match" in r["message"] and r["command"]


def test_ensure_never_installs_outside_a_venv(tmp_path):
    w = World({})
    r = w.ensure(req(tmp_path, "mcp==2.3.0\n"), in_venv=False)
    assert w.run.calls == []
    assert r["state"] == "manual" and r["packages"] == ["mcp"]
    assert r["command"].startswith('uv pip install --python "') and r["command"].endswith('python.exe" -r requirements.txt')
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
                                         in_venv=lambda: True, modules=set(), dists=lambda: {}))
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


def test_the_repos_own_requirements_file_parses():
    names = [p.name for p in d.read_pins(d.REQUIREMENTS)]
    assert "mcp" in names and "pywebview" in names


@pytest.mark.parametrize("raw,want", [("Foo_Bar.baz", "foo-bar-baz"), ("a--b", "a-b")])
def test_names_are_normalised_per_pep_503(raw, want):
    assert d.normalise(raw) == want
