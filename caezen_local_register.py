"""Registers the local AI server (caezen_local_server.py) with Claude Code at user scope, through the claude CLI.

Idempotent: registering when it is already registered for this Python and script does nothing, registering over a
different path replaces it, unregistering when it is not there does nothing. `run` is injectable so tests never touch
the real Claude configuration.
"""
import re
import subprocess
import sys
from pathlib import Path

import caezen_data

SERVER_NAME = "local-llm"
SERVER_SCRIPT = Path(__file__).resolve().with_name("caezen_local_server.py")
TIMEOUT = 60  # `claude mcp get` starts the server to check it, which can take a few seconds


def server_python(python=None) -> str:
    """The Python that runs the server. The app itself runs under pythonw.exe, which has no stdio to speak MCP over."""
    exe = Path(python or sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")
    return str(exe)


def _claude(args: list, run, claude=None) -> subprocess.CompletedProcess:
    return run([claude or caezen_data.claude_command(), "mcp", *args], capture_output=True, text=True, encoding="utf-8",
               errors="replace", timeout=TIMEOUT, creationflags=caezen_data.NO_WINDOW)


def status(run=subprocess.run, python=None, script=None, claude=None) -> dict:
    """{"registered", "current" (registered for this python and script), "error"}. error is set when claude could not run."""
    python, script = server_python(python), str(script or SERVER_SCRIPT)
    try:
        done = _claude(["get", SERVER_NAME], run, claude)
    except (OSError, subprocess.SubprocessError) as err:
        return {"registered": False, "current": False, "error": f"Claude Code could not be run ({err})."}
    if done.returncode != 0:
        return {"registered": False, "current": False, "error": ""}
    out = done.stdout or ""
    return {"registered": True, "current": python in out and script in out, "error": "", "output": out}


def _command_of(output: str) -> list:
    """[python, script] from `claude mcp get` (its "Command:" and "Args:" lines), or [] when not found. This server is
    always registered as one program with one argument, so the whole Args line is that argument: splitting it on
    spaces would break a path with spaces in it."""
    command = re.search(r"^\s*Command:\s*(.+)$", output, re.M)
    args = re.search(r"^\s*Args:\s*(.*)$", output, re.M)
    if not command:
        return []
    arg = args.group(1).strip().strip('"') if args else ""
    return [command.group(1).strip().strip('"'), *([arg] if arg else [])]


def register(run=subprocess.run, python=None, script=None, claude=None) -> dict:
    """Registers the server for every Claude Code chat of this user. {"ok", "changed", "error"}."""
    python, script = server_python(python), str(script or SERVER_SCRIPT)
    now = status(run, python, script, claude)
    if now["error"]:
        return {"ok": False, "changed": False, "error": now["error"]}
    if now["current"]:
        return {"ok": True, "changed": False, "error": ""}
    old = _command_of(now.get("output", "")) if now["registered"] else []
    try:
        if now["registered"]:
            _claude(["remove", "--scope", "user", SERVER_NAME], run, claude)
        done = _claude(["add", "--scope", "user", SERVER_NAME, "--", python, script], run, claude)
    except (OSError, subprocess.SubprocessError) as err:
        return {"ok": False, "changed": False, "error": f"Claude Code could not be run ({err})."}
    if done.returncode != 0:
        error = (done.stderr or done.stdout or "claude mcp add failed").strip()[:200]
        if now["registered"]:  # the old registration was removed first: put it back
            try:
                back = bool(old) and _claude(["add", "--scope", "user", SERVER_NAME, "--", *old], run, claude).returncode == 0
                if back:  # say so only when claude confirms the registration is there again
                    check = _claude(["get", SERVER_NAME], run, claude)
                    back = check.returncode == 0 and all(part in (check.stdout or "") for part in old)
            except (OSError, subprocess.SubprocessError):
                back = False
            error += " The earlier registration was restored." if back else " Could not restore the previous registration; run --register again."
        return {"ok": False, "changed": False, "error": error}
    return {"ok": True, "changed": True, "error": ""}


def unregister(run=subprocess.run, claude=None) -> dict:
    """Removes the user-scope registration. {"ok", "changed", "error"}."""
    now = status(run, claude=claude)
    if now["error"]:
        return {"ok": False, "changed": False, "error": now["error"]}
    if not now["registered"]:
        return {"ok": True, "changed": False, "error": ""}
    try:
        done = _claude(["remove", "--scope", "user", SERVER_NAME], run, claude)
    except (OSError, subprocess.SubprocessError) as err:
        return {"ok": False, "changed": False, "error": f"Claude Code could not be run ({err})."}
    if done.returncode != 0:
        return {"ok": False, "changed": False, "error": (done.stderr or done.stdout or "claude mcp remove failed").strip()[:200]}
    return {"ok": True, "changed": True, "error": ""}
