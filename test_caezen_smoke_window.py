"""Smoke test: starts the REAL Caezen Home window (pywebview over WebView2) and checks the page against the bridge.

Opt-in: set CAEZEN_SMOKE=1 (CI does); a normal run skips it so no window opens. It runs `caezen_app.py --variant smoke
--smoke-report <file>` as a child process (see caezen_smoke), so it never touches a running Caezen Home:
- the variant gives it its own mutex, AppUserModelID and title, and it skips sync, toasts, the startup shortcut and
  backup pruning;
- USERPROFILE/HOME, APPDATA and CAEZEN_HOME_DATA point at a temp folder, so every ~/.claude read lands on fixtures;
- PATH has no folder holding `claude`, so nothing can start the real CLI;
- on a timeout only the child's own process tree is killed, by PID.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from caezen_smoke import FLAG, report_path

APP = Path(__file__).parent / "caezen_app.py"
TIMEOUT_S = 90  # the app's own watchdog is 45 s; this only covers a child that never ends


def test_report_path_reads_the_flag_then_the_env():
    assert report_path(["--smoke-report", "r.json"], {}) == Path("r.json")
    assert report_path([f"{FLAG}=r.json"], {}) == Path("r.json")
    assert report_path([], {"CAEZEN_SMOKE_REPORT": "e.json"}) == Path("e.json")
    assert report_path([], {}) is None
    assert report_path([FLAG], {}) is None


def _path_without_claude(path: str) -> str:
    keep = [d for d in path.split(os.pathsep)
            if d and not any((Path(d) / f"claude{ext}").exists() for ext in ("", ".exe", ".cmd", ".bat", ".ps1"))]
    return os.pathsep.join(keep)


def _fixture_home(root: Path) -> dict:
    """A fake user profile: a project folder, ~/.claude.json, a transcript, an agent and settings."""
    home, data, proj = root / "home", root / "data", root / "proj"
    for d in (home / ".claude" / "agents", home / ".claude" / "projects" / "smoke-proj", data, proj):
        d.mkdir(parents=True, exist_ok=True)
    (data / "projects.json").write_text(json.dumps([
        {"key": "smoke", "name": "Smoke Project", "path": str(proj), "color": "#5b96ad", "keywords": ["smoke"]},
        {"key": "misc", "name": "Misc", "path": "", "color": "#888888", "keywords": [], "misc": True}]),
        encoding="utf-8")
    (home / ".claude.json").write_text(json.dumps({"projects": {str(proj): {"hasTrustDialogAccepted": True}}}),
                                       encoding="utf-8")
    (home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    (home / ".claude" / "agents" / "smoke-agent.md").write_text(
        "---\nname: smoke-agent\ndescription: A throwaway agent\nmodel: sonnet\n---\nDo nothing.\n", encoding="utf-8")
    (home / ".claude" / "projects" / "smoke-proj" / "0000.jsonl").write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": "hello"}, "cwd": str(proj),
                    "timestamp": "2026-01-01T00:00:00Z", "sessionId": "0000"}) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CAEZEN_", "CLAUDE"))}
    env.update(USERPROFILE=str(home), HOME=str(home), APPDATA=str(root / "appdata"),
               CAEZEN_HOME_DATA=str(data), PATH=_path_without_claude(os.environ.get("PATH", "")),
               PYTHONDONTWRITEBYTECODE="1")
    return env


def run_smoke(tmp_path: Path, extra_env: dict = None, app: Path = APP) -> tuple:
    """Starts the window, returns (report dict or None, process output). Kills only its own child on a timeout."""
    env = _fixture_home(tmp_path)
    env.update(extra_env or {})
    report = tmp_path / "report.json"
    proc = subprocess.Popen([sys.executable, str(app), "--variant", "smoke", FLAG, str(report)], env=env,
                            cwd=str(app.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out, _ = proc.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)  # this PID's tree only
        out, _ = proc.communicate()
    data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else None
    return data, out


@pytest.mark.skipif(os.environ.get("CAEZEN_SMOKE") != "1" or sys.platform != "win32",
                    reason="opens a real window; set CAEZEN_SMOKE=1 on Windows to run")
def test_real_window_loads_and_the_bridge_answers(tmp_path):
    data, out = run_smoke(tmp_path)

    assert data is not None, f"no report written; output: {out}"
    failed = [c for c in data["checks"] if not c["ok"]]
    assert data["ok"], f"failed checks: {failed}; errors: {data['errors']}"
    assert len(data["checks"]) >= 9 and not data["errors"]
