"""Every process the app starts to capture output gets stdin=DEVNULL.

Under pythonw the app has no console, and a ConPTY terminal session (pywinpty) allocates one and frees it again. When the
first tab ends, the process's standard handles are closed handles that are still registered. subprocess.run(capture_output=True)
with no stdin then duplicates the app's own stdin and fails with [WinError 6] The handle is invalid, so every scan (chat list,
`claude agents`, git, gh) failed. Not sharing the app's handles at all is the fix: stdin=DEVNULL on each call.
"""
import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

import caezen_git
import caezen_health
import caezen_move_roots
import caezen_projects
import caezen_settings
from caezen_chats import run_claude
from caezen_data import CLAUDE_MISSING, Snapshot, load_chats, load_live
from caezen_format import FormatCheck
from test_caezen_app import Harness
from test_caezen_scan_failure import failed_chats, failed_live, good

HERE = Path(__file__).resolve().parent
DEVNULL = subprocess.DEVNULL
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the app has no console: a console program would flash one up


class Recorder:
    def __init__(self, stdout="[]", rc=0):
        self.calls, self.stdout, self.rc = [], stdout, rc

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, self.rc, self.stdout, "")

    def assert_all_devnull(self, n=1):
        assert len(self.calls) >= n, "the code under test started nothing"
        for argv, kw in self.calls:
            assert kw.get("stdin") is DEVNULL, f"{argv[:3]} was started without stdin=DEVNULL: {sorted(kw)}"
            assert kw.get("creationflags") == NO_WINDOW, f"{argv[:3]} was started without CREATE_NO_WINDOW: {sorted(kw)}"


def test_chat_list_and_live_scans_do_not_share_the_apps_stdin():
    rec = Recorder()
    load_chats(run=rec)
    load_live(run=rec)
    rec.assert_all_devnull(2)


def test_claude_commands_do_not_share_the_apps_stdin():
    rec = Recorder()
    run_claude(rec, ["claude", "stop", "abcd1234"])
    run_claude(rec, ["claude", "rm", "abcd1234"], cwd=str(HERE))
    rec.assert_all_devnull(2)


def test_the_claude_version_check_does_not_share_the_apps_stdin(tmp_path):
    rec = Recorder(stdout="2.1.330 (Claude Code)")
    FormatCheck(tmp_path, tmp_path / "state.json", run=rec, claude="claude").installed_version(force=True)
    rec.assert_all_devnull()


def test_git_and_gh_checks_do_not_share_the_apps_stdin(tmp_path):
    rec = Recorder(stdout="main\n")
    which = lambda name: name  # noqa: E731
    caezen_git.inspect(str(tmp_path), which=which, run=rec)
    caezen_git.visibility("o", "r", which=which, run=rec)
    caezen_health.status_facts(str(tmp_path), which=which, run=rec)
    caezen_health.fetch(str(tmp_path), which=which, run=rec)
    caezen_health.open_prs("o", "r", which=which, run=rec)
    caezen_projects.is_git_repo(str(tmp_path), which=which, run=rec)
    caezen_projects._git_init("git", str(tmp_path), rec)
    caezen_settings.app_version(tmp_path, run=rec)
    rec.assert_all_devnull(8)


def test_the_move_helpers_do_not_share_the_apps_stdin(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(caezen_move_roots.subprocess, "run", rec)
    caezen_move_roots.claude_agent_rows()
    caezen_move_roots.run_git(["status"], cwd=str(HERE))
    rec.assert_all_devnull(2)


# ----- nothing slips past the list above -----

RUNNERS = {"run", "check_output", "check_call", "call"}


def _source_files():
    return [p for p in sorted(HERE.glob("*.py")) + sorted((HERE / "scripts").glob("*.py")) if not p.name.startswith("test_")]


def test_every_direct_subprocess_call_in_the_app_hides_stdin():
    """run/check_output/call need stdin= and creationflags= (or **QUIET / **GIT_QUIET, which carry both). Popen with no handles at all is safe
    (the child just gets none), but one that sets stdin must set stdout and stderr too: a half-set Popen still duplicates the
    app's own stdout or stderr."""
    bad = []
    for path in _source_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"):
                continue
            keys = {k.arg for k in node.keywords if k.arg}
            spread = {k.value.id for k in node.keywords if k.arg is None and isinstance(k.value, ast.Name)}
            where = f"{path.name}:{node.lineno} subprocess.{node.func.attr}"
            if node.func.attr in RUNNERS and not {"stdin", "creationflags"} <= keys and not spread & {"QUIET", "GIT_QUIET"}:
                bad.append(where)
            if node.func.attr == "Popen" and keys & {"stdin", "stdout", "stderr"} and not {"stdin", "stdout", "stderr"} <= keys:
                bad.append(where + " sets only some of stdin/stdout/stderr")
    assert not bad, bad


def test_the_shared_option_dicts_carry_stdin():
    assert caezen_git.QUIET["stdin"] is DEVNULL and caezen_projects.GIT_QUIET["stdin"] is DEVNULL


# ----- the real thing: a process whose standard handles are closed handles -----

CHILD = r'''
import ctypes, json, msvcrt, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
k = ctypes.windll.kernel32
# What an ended ConPTY session leaves in a pythonw app: handles that were once valid, are closed, and are still the std handles.
for std in (-10, -11, -12):
    fd = os.open(os.devnull, os.O_RDWR)
    k.SetStdHandle(std, ctypes.c_void_p(msvcrt.get_osfhandle(fd)))
    os.close(fd)
out = {}
try:
    subprocess.run([sys.executable, "-c", "pass"], capture_output=True)
    out["control"] = "ran"
except OSError as e:
    out["control"] = f"winerror {e.winerror}"
import caezen_data
tmp = Path(tempfile.mkdtemp())
caezen_data.CLAUDE_PROJECTS = tmp / "projects"
(tmp / "projects").mkdir()
caezen_data.CHAT_CACHE = tmp / "cache.json"
os.environ["PATH"] = str(tmp)  # no claude anywhere: the honest answer is "not found", not WinError 6
out["chats"] = [caezen_data.load_chats()[1]]
out["live"] = caezen_data.load_live()[2]
print(json.dumps(out))
'''


@pytest.mark.skipif(sys.platform != "win32", reason="the closed standard handles are a Windows state")
def test_the_scans_run_in_a_process_whose_standard_handles_are_closed():
    done = subprocess.run([sys.executable, "-I", "-c", CHILD, str(HERE)], capture_output=True, text=True, timeout=120,
                          stdin=DEVNULL)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["control"] == "winerror 6", "the child no longer reproduces the failing state"
    assert out["chats"] == [None], out
    assert out["live"] == CLAUDE_MISSING, out


# ----- a failed scan is told to the page, so it asks again soon -----


def test_the_data_says_when_the_scan_failed(tmp_path):
    h = Harness(tmp_path)
    h.api._snapshot_loader = lambda: failed_chats()
    assert h.api.get_data()["scan_failed"] is True
    h.api._snapshot_loader = lambda: good([])
    assert h.api.poll_data()["scan_failed"] is False


def test_the_data_keeps_saying_so_while_old_chats_are_kept(tmp_path):
    """keeping() puts the old chats back, but the scan still failed: the page must go on asking."""
    h = Harness(tmp_path)
    assert h.api.get_data()["scan_failed"] is False
    h.api._snapshot_loader = lambda: failed_live()
    data = h.api.poll_data()
    assert data["scan_failed"] is True and data["chats"]


def test_a_missing_claude_is_not_a_failed_scan():
    assert Snapshot(errors=[CLAUDE_MISSING]).scan_failed is False
    assert Snapshot(errors=[CLAUDE_MISSING, "Chat list failed: x"]).scan_failed is True


def test_a_failed_first_load_is_replaced_by_the_next_good_scan(tmp_path):
    h = Harness(tmp_path)
    good_loader = h.api._snapshot_loader
    h.api._snapshot_loader = lambda: failed_chats()
    assert h.api.get_data()["chats"] == []
    h.api._snapshot_loader = good_loader
    data = h.api.poll_data()
    assert data["chats"] and data["scan_failed"] is False
