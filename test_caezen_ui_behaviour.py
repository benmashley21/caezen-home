"""Behaviour tests for the Caezen Home page: ui/index.html is loaded in headless Chromium (preview mode, with the
fixed fake snapshot in uitests/fixture.json) and clicked through, so bugs the static string tests miss are caught:
a module that is undefined, a menu that closes the moment it opens, focus that goes to the wrong button.

The cases live in uitests/cases.cjs and are run by uitests/run.cjs under Node with Playwright. When node, Playwright
or a browser isn't available the test is skipped, so the suite still passes on a machine without them."""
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


def test_ui_behaviour_in_a_headless_browser():
    node = _node()
    if not node:
        pytest.skip("node is not installed")
    env = {**os.environ, "NODE_PATH": _node_path()}
    try:
        done = subprocess.run([node, str(RUNNER)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, cwd=HERE, timeout=180)
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"the UI behaviour run took over 180 s\n{exc.stdout or ''}")
    output = (done.stdout or "") + (done.stderr or "")
    if done.returncode == SKIPPED:
        pytest.skip(output.strip().removeprefix("SKIP:").strip() or "playwright or a browser is not available")
    assert done.returncode == 0, f"UI behaviour cases failed:\n{output}"
