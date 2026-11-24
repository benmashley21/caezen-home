"""Behaviour tests for the Caezen Home page: ui/index.html is loaded in headless Chromium (preview mode, with the
fixed fake snapshot in uitests/fixture.json) and clicked through, so bugs the static string tests miss are caught:
a module that is undefined, a menu that closes the moment it opens, focus that goes to the wrong button.

The cases live in uitests/cases*.cjs and are run by uitests/run.cjs under Node with Playwright. When node, Playwright
or a browser isn't available the test is skipped, so the suite still passes on a machine without them. Only a
missing node, a playwright that node can't find, or no installed browser skips; a browser that fails to launch, a
failing case or a timeout fails. Set CAEZEN_UI_TESTS_REQUIRED=1 (CI) to fail instead of skipping."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
RUNNER = HERE / "uitests" / "run.cjs"
SKIPPED = 77  # run.cjs exits with this and prints "SKIP: reason" when playwright or a browser is missing


def _node() -> str:
    found = shutil.which("node")
    if not found and sys.platform == "win32":
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe"
        found = str(candidate) if candidate.exists() else None
    return found


def _node_path() -> str:
    """Where node finds the globally installed playwright: NODE_PATH if set, else `npm root -g`, else %APPDATA%\\npm."""
    if os.environ.get("NODE_PATH"):
        return os.environ["NODE_PATH"]
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm:
        try:
            out = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=30).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    appdata = os.environ.get("APPDATA")
    return str(Path(appdata) / "npm" / "node_modules") if appdata else ""


def _text(data) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data or ""


def _skip_or_fail(reason: str):
    if os.environ.get("CAEZEN_UI_TESTS_REQUIRED") == "1":
        pytest.fail(f"CAEZEN_UI_TESTS_REQUIRED=1 but the UI behaviour tests cannot run: {reason}")
    pytest.skip(reason)


def _run(node: str, env: dict, timeout: int = 180):
    """Run the runner; on timeout kill its whole process tree (node and the Chromium it started) and re-raise."""
    kwargs = {} if sys.platform == "win32" else {"start_new_session": True}
    proc = subprocess.Popen([node, str(RUNNER)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=HERE, **kwargs)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            killed = subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            if killed.returncode != 0:
                proc.kill()
        else:
            import signal
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
        out, _ = proc.communicate()
        raise subprocess.TimeoutExpired(proc.args, timeout, output=out)
    return proc.returncode, _text(out)


@pytest.mark.xdist_group("real-processes")  # launches Chromium; run.cjs already runs its cases in parallel
def test_ui_behaviour_in_a_headless_browser():
    node = _node()
    if not node:
        _skip_or_fail("node is not installed")
    env = {**os.environ, "NODE_PATH": _node_path(), "CAEZEN_PYTHON": sys.executable}
    try:
        code, output = _run(node, env)
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"the UI behaviour run took over 180 s\n{_text(exc.output)}")
    if code == SKIPPED and "SKIP:" in output:
        reason = output.strip().split("SKIP:", 1)[1].strip().splitlines()[0]
        _skip_or_fail(reason or "playwright or a browser is not available")
    assert code == 0, f"UI behaviour cases failed (exit {code}):\n{output}"
