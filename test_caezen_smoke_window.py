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

from caezen_smoke import FLAG, TIMEOUT_FLAG, SmokeError, parse_smoke

APP = Path(__file__).parent / "caezen_app.py"
# The app's own watchdog (--smoke-timeout, 45 s by default); CI sets CAEZEN_SMOKE_TIMEOUT higher for slow cold starts.
APP_TIMEOUT_S = int(os.environ.get("CAEZEN_SMOKE_TIMEOUT", "45"))
TIMEOUT_S = APP_TIMEOUT_S + 45  # this only covers a child that never ends


def test_parse_smoke_needs_the_flag_the_smoke_variant_and_a_throwaway_data_folder():
    env = {"CAEZEN_HOME_DATA": "d"}
    assert parse_smoke([], env, "smoke") is None
    assert parse_smoke([FLAG, "r.json"], env, "smoke") == (Path("r.json"), 45)
    assert parse_smoke([f"{FLAG}=r.json", TIMEOUT_FLAG, "120"], env, "smoke") == (Path("r.json"), 120)
    for argv, e, variant in [([FLAG], env, "smoke"), ([FLAG, "--variant", "smoke"], env, "smoke"),
                             ([FLAG, "r.json"], env, ""), ([FLAG, "r.json"], env, "newlook"),
                             ([FLAG, "r.json"], {}, "smoke"), ([FLAG, "r.json", TIMEOUT_FLAG, "x"], env, "smoke"),
                             ([FLAG, "r.json", TIMEOUT_FLAG, "0"], env, "smoke")]:
        with pytest.raises(SmokeError):
            parse_smoke(argv, e, variant)


def test_the_environment_alone_never_turns_smoke_mode_on():
    assert parse_smoke([], {"CAEZEN_SMOKE_REPORT": "r.json", "CAEZEN_HOME_DATA": "d"}, "smoke") is None


@pytest.mark.parametrize("argv", [[FLAG, "r.json"], ["--variant", "smoke", FLAG]])
def test_a_bad_smoke_command_exits_2_without_opening_a_window(tmp_path, argv):
    env = {**os.environ, "CAEZEN_HOME_DATA": str(tmp_path)}
    proc = subprocess.run([sys.executable, str(APP), *argv], env=env, cwd=str(APP.parent), capture_output=True,
                          text=True, timeout=60)

    assert proc.returncode == 2, proc.stderr


def webview2_runtime():
    """The installed WebView2 Runtime version from the registry (read-only), or None."""
    import winreg
    guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for wow in ("WOW6432Node\\", ""):
            try:
                with winreg.OpenKey(hive, f"SOFTWARE\\{wow}Microsoft\\EdgeUpdate\\Clients\\{guid}") as key:
                    return winreg.QueryValueEx(key, "pv")[0]
            except OSError:
                continue
    return None


def _path_without_claude(path: str) -> str:
    keep = [d for d in path.split(os.pathsep)
            if d and not any((Path(d) / f"claude{ext}").exists() for ext in ("", ".exe", ".cmd", ".bat", ".ps1"))]
    return os.pathsep.join(keep)


def _fixture_home(root: Path) -> dict:
    """A fake user profile: a project folder, ~/.claude.json, a transcript, an agent and settings."""
    home, data, proj = root / "home", root / "data", root / "proj"
    for d in (home / ".claude" / "agents", home / ".claude" / "projects" / "smoke-proj", data, proj,
              root / "appdata", root / "local", root / "tmp"):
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
                    "timestamp": "2026-01-01T00:00:00Z", "sessionId": "0000"}, separators=(",", ":")) + "\n", encoding="utf-8")  # compact JSON: the chat scanner greps for "type":"user"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CAEZEN_", "CLAUDE"))}
    env.update(USERPROFILE=str(home), HOME=str(home), HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):],
               APPDATA=str(root / "appdata"), LOCALAPPDATA=str(root / "local"), TEMP=str(root / "tmp"),
               TMP=str(root / "tmp"), CAEZEN_HOME_DATA=str(data),
               PATH=_path_without_claude(os.environ.get("PATH", "")), PYTHONDONTWRITEBYTECODE="1")
    return env


def run_smoke(tmp_path: Path, extra_env: dict = None, app: Path = APP, extra_args: tuple = ()) -> tuple:
    """Starts the window, returns (report dict or None, return code, output). Kills only its own child on a timeout."""
    env = _fixture_home(tmp_path)
    env.update(extra_env or {})
    report, out_file = tmp_path / "report.json", tmp_path / "child-output.txt"
    with open(out_file, "w", encoding="utf-8") as out:  # a file, not a pipe: a stray WebView2 process could hold a pipe open
        proc = subprocess.Popen([sys.executable, str(app), "--variant", "smoke", FLAG, str(report), "--smoke-timeout", str(APP_TIMEOUT_S), *extra_args],
                                env=env, cwd=str(app.parent), stdout=out, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30)  # its tree only
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
    output = out_file.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        output += f"[no usable report: {exc!r}]"
        data = None
    return data, proc.returncode, output


@pytest.mark.xdist_group("real-processes")  # one worker at a time: it opens a real window
@pytest.mark.skipif(os.environ.get("CAEZEN_SMOKE") != "1" or sys.platform != "win32",
                    reason="opens a real window; set CAEZEN_SMOKE=1 on Windows to run")
def test_real_window_loads_and_the_bridge_answers(tmp_path):
    assert webview2_runtime(), "CAEZEN_SMOKE=1 but the WebView2 Runtime is not installed (EdgeUpdate Clients pv missing)"

    data, code, out = run_smoke(tmp_path)

    assert data is not None, f"no report written (exit {code}); output: {out}"
    failed = [c for c in data["checks"] if not c["ok"]]
    assert data["ok"], f"failed checks: {failed}; errors: {data['errors']}"
    assert len(data["checks"]) >= 10 and not data["errors"]
    assert code == 0, f"exit code {code} (3 means the window had to be force-closed); output: {out}"
