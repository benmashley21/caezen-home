"""The restart that installs packages first: the helper (caezen_deps_restart) with its wait, install and launch injected, and
the Restart button (caezen_app_update.restart_app) choosing the helper, refusing while an install runs, and the window
closing killing an install."""
import json
import subprocess
import threading

import caezen_deps_restart as helper
import caezen_deps_run as shared
from test_caezen_auto_update import make

PY = r"C:\sample\venv\Scripts\python.exe"


def spec(tmp_path, **over):
    base = {"pid": 4242, "cwd": str(tmp_path), "argv": [r"C:\sample\pythonw.exe", "caezen_app.py"], "timeout": 5, "python": PY,
            "req": str(tmp_path / "requirements.txt"), "which": "uv.exe", "lock": str(tmp_path / "deps.lock"),
            "result": str(tmp_path / "result.json"), "log": "", "pins": ["pywin32==312"]}
    base.update(over)
    return base


class Calls:
    def __init__(self, returncode=0, stderr="", exc=None):
        self.order, self.rc, self.err, self.exc = [], returncode, stderr, exc

    def wait(self, pid, timeout):
        self.order.append(("wait", pid, timeout))
        return True

    def install(self, argv):
        self.order.append(("install", argv))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.rc, "", self.err)

    def launch(self, argv, cwd):
        self.order.append(("launch", argv, cwd))

    def run(self, s):
        return helper.run(s, wait=self.wait, run_install=self.install, launch=self.launch)


def test_helper_waits_then_installs_then_records_then_relaunches(tmp_path):
    c = Calls()
    out = c.run(spec(tmp_path))
    assert [x[0] for x in c.order] == ["wait", "install", "launch"]
    assert c.order[0] == ("wait", 4242, 5)
    assert c.order[1][1] == ["uv.exe", "pip", "install", "--python", PY, "-r", str(tmp_path / "requirements.txt")]
    assert c.order[2] == ("launch", [r"C:\sample\pythonw.exe", "caezen_app.py"], str(tmp_path))
    assert out["ok"] is True
    assert shared.read_result(tmp_path / "result.json")["ok"] is True
    assert not (tmp_path / "deps.lock").exists()  # the lock is released


def test_helper_records_the_last_error_line_and_still_relaunches(tmp_path):
    c = Calls(returncode=1, stderr="noise\nERROR: Access is denied\n")
    out = c.run(spec(tmp_path))
    r = shared.read_result(tmp_path / "result.json")
    assert (out["ok"], r["ok"], r["error"], r["pins"]) == (False, False, "ERROR: Access is denied", ["pywin32==312"])
    assert c.order[-1][0] == "launch"


def test_helper_survives_a_timeout_and_a_missing_installer(tmp_path):
    for exc, why in ((subprocess.TimeoutExpired("x", 600), "timed out after 10 minutes"), (OSError("no uv"), "no uv")):
        c = Calls(exc=exc)
        assert c.run(spec(tmp_path))["error"] == why
        assert c.order[-1][0] == "launch"


def test_helper_does_not_install_when_the_app_never_closed_or_another_install_holds_the_lock(tmp_path):
    c = Calls()
    c.wait = lambda pid, timeout: False
    assert c.run(spec(tmp_path))["skipped"] is True and "install" not in [x[0] for x in c.order] and c.order[-1][0] == "launch"
    c = Calls()
    (tmp_path / "deps.lock").write_text(str(__import__("os").getpid()), encoding="utf-8")  # a live holder: this very process
    assert c.run(spec(tmp_path))["skipped"] is True and "install" not in [x[0] for x in c.order]


def test_helper_pip_form_without_uv(tmp_path):
    c = Calls()
    helper.run(spec(tmp_path, which=""), wait=c.wait, run_install=c.install, launch=c.launch, which=lambda n: None)
    assert c.order[1][1][:3] == [PY, "-m", "pip"]


def test_wait_for_exit_polls_until_the_process_is_gone_or_the_time_is_up():
    alive = iter([True, True, False])
    assert helper.wait_for_exit(1, 10, alive=lambda p: next(alive), sleep=lambda s: None) is True
    t = iter(range(100))
    assert helper.wait_for_exit(1, 3, alive=lambda p: True, sleep=lambda s: None, clock=lambda: next(t)) is False


def test_the_helper_command_is_python_script_and_one_json_argument(tmp_path):
    cmd = helper.command(spec(tmp_path), python="py.exe")
    assert cmd[0] == "py.exe" and cmd[1].endswith("caezen_deps_restart.py") and json.loads(cmd[2])["pid"] == 4242


# ---- the bridge ------------------------------------------------------------------------------------------------------

RESTART = {"state": "restart", "packages": ["pywin32"], "message": "Restart Caezen Home to install pywin32 312", "command": "",
           "install_on_restart": True, "pins": ["pywin32==312"]}


def host_for_restart(tmp_path, monkeypatch, deps):
    host, _ = make(tmp_path, monkeypatch)
    host.popped, host.closed = [], threading.Event()
    host._update_popen = lambda cmd, **kw: host.popped.append(cmd)
    host._close_window = host.closed.set
    host._update_lock_()
    host._deps_result = deps
    return host


def test_restart_runs_the_install_helper_when_a_loaded_package_must_change(tmp_path, monkeypatch):
    host = host_for_restart(tmp_path, monkeypatch, RESTART)
    assert host.restart_app() == {"ok": True, "message": ""}
    cmd = host.popped[0]
    assert cmd[1].endswith("caezen_deps_restart.py")
    s = json.loads(cmd[2])
    assert s["pins"] == ["pywin32==312"] and s["req"].replace("\\", "/").endswith("/app/requirements.txt") and s["lock"] and s["result"]
    assert host.closed.wait(2)


def test_restart_without_the_flag_uses_the_plain_helper(tmp_path, monkeypatch):
    host = host_for_restart(tmp_path, monkeypatch, None)
    assert host.restart_app()["ok"] is True
    assert "caezen_deps_restart" not in " ".join(host.popped[0][:2])
    assert host.closed.wait(2)


def test_no_restart_while_packages_are_being_installed(tmp_path, monkeypatch):
    host = host_for_restart(tmp_path, monkeypatch, None)
    entered, release = threading.Event(), threading.Event()

    def slow(path):
        entered.set()
        release.wait(5)
        return {"state": "installed", "packages": ["mcp"], "message": "Installed mcp", "command": "", "install_on_restart": False, "pins": []}
    host._deps_ensure = slow
    t = threading.Thread(target=host._run_deps)
    t.start()
    assert entered.wait(5)
    assert host.update_status()["installing"] is True
    r = host.restart_app()
    assert r["ok"] is False and "installed" in r["message"] and host.popped == []
    release.set()
    t.join(5)
    assert host.update_status()["installing"] is False
    assert host.restart_app()["ok"] is True


def test_closing_the_window_kills_a_running_install(tmp_path, monkeypatch):
    host, _ = make(tmp_path, monkeypatch)
    killed = []
    host._deps_cancel = lambda: killed.append(1)
    host._stop_auto_update()
    assert killed == [1]
