"""Keeps the venv's packages in step with requirements.txt. The self-updater only fast-forwards the code; a new or changed
pin (the MCP server's `mcp`, say) would otherwise never be installed, and Claude Code's local-llm server, which runs the
repo's code with the venv's python.exe, would fail with ModuleNotFoundError while the app itself looked fine.

`ensure` is the whole thing: check the pins, install when something is missing or differs, check again. All outside
calls (installed versions, which, the process runner, the venv test) are injectable so tests never run pip or uv.
It never installs outside a virtual environment, never installs over a package this process has already imported (on
Windows its files are locked: the Restart button runs caezen_deps_restart.py after the app exits instead), takes a lock
file so two processes never install at once, and never raises. Result:
  {"state", "packages", "message", "command", "install_on_restart", "pins"}
  ok         everything pinned is installed
  installed  installed or changed packages (none of them in use by this process)
  restart    a package to install or change is already imported: the Restart button installs it (install_on_restart)
  failed     the install didn't work, or the one on restart didn't; command is the one to run by hand
  manual     not running in a virtual environment, so nothing was installed; command is the one to run by hand
  busy       another install is running (this process or another): nothing to do now
Messages are plain words with no final stop; command is shown apart so the page can offer Copy.
"""
import importlib
import importlib.metadata
import logging
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple, Optional

import caezen_deps_run as run_mod
from caezen_data import NO_WINDOW
from caezen_deps_run import command_text, install_argv, looks_like_permission
from caezen_local_register import server_python
from caezen_update_git import _last_line, run_killing_tree

log = logging.getLogger("caezen_app")

INSTALL_TIMEOUT = 10 * 60
GRACE_SECONDS = 15  # a closing window lets a running install finish this long before killing it
REQUIREMENTS = Path(__file__).resolve().with_name("requirements.txt")
BUSY_MESSAGE = "Installing packages…"
CLOSE_FIRST = "Close Caezen Home (and Claude Code chats, which can hold the local AI's files) first, then run this"
_LOCK = threading.Lock()  # one install at a time inside this process
_CURRENT = {"proc": None}  # the install's process while one runs, so closing the window can kill it
_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")
_CLAUSE = re.compile(r"""^(sys_platform|platform_system)\s*(==|!=)\s*(['"])(.*?)\3$""")


class Pin(NamedTuple):
    name: str                 # PEP 503 normalised
    version: Optional[str]    # None: only has to be installed (a range, an extra-only line, no version)


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _marker_applies(marker: str) -> Optional[bool]:
    """True/False for a marker made only of sys_platform / platform_system comparisons joined by `and`; None when it
    can't be evaluated (the line is then skipped rather than guessed at)."""
    values = {"sys_platform": sys.platform, "platform_system": platform.system()}
    result = True
    for clause in re.split(r"\s+and\s+", marker.strip()):
        m = _CLAUSE.match(clause.strip())
        if not m:
            return None
        same = values[m.group(1)] == m.group(4)
        result = result and (same if m.group(2) == "==" else not same)
    return result


def read_pins(path) -> list:
    """The packages requirements.txt asks for, as Pins. Options, -r/-e lines and URLs are ignored."""
    pins = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line or line.startswith("-") or "://" in line or "@" in line:
            continue
        line, _, marker = line.partition(";")
        if marker.strip() and _marker_applies(marker) is not True:
            continue
        m = _LINE.match(line.strip())
        if not m:
            continue
        spec = "".join(m.group(3).split())  # `mcp == 2.3.0` is the same pin as `mcp==2.3.0`
        exact = re.fullmatch(r"==[A-Za-z0-9.+!_-]+", spec)  # a range or wildcard: presence only
        pins.append(Pin(normalise(m.group(1)), spec[2:] if exact else None))
    return pins


def same_version(a: str, b: str) -> bool:
    try:
        from packaging.version import InvalidVersion, Version
    except ImportError:
        return a == b
    try:
        return Version(a) == Version(b)
    except InvalidVersion:
        return a == b


def check(path, version_of=importlib.metadata.version) -> list:
    """The pins that are missing or installed at another version: [{"name", "pinned", "installed"}] (installed None = missing)."""
    out = []
    for pin in read_pins(path):
        try:
            have = version_of(pin.name)
        except importlib.metadata.PackageNotFoundError:
            out.append({"name": pin.name, "pinned": pin.version, "installed": None})
            continue
        if pin.version is not None and not same_version(have, pin.version):
            out.append({"name": pin.name, "pinned": pin.version, "installed": have})
    return out


def venv_python() -> str:
    """Where the README puts the venv's python.exe: the path shown in a command the person has to run themselves."""
    return str(Path.home() / ".claude" / "caezen" / "venv" / "Scripts" / "python.exe")


def _run_quietly(argv, timeout=None):
    def started(proc):
        _CURRENT["proc"] = proc
    try:
        return run_killing_tree(argv, timeout=timeout, on_start=started, text=True, encoding="utf-8", errors="replace",
                                creationflags=NO_WINDOW)
    finally:
        _CURRENT["proc"] = None


def cancel_install(grace=GRACE_SECONDS, sleep=time.sleep, clock=time.monotonic) -> None:
    """The window is closing: give an install that is still running a short time to finish, then kill it with everything it
    started. Whatever it leaves half-done is repaired by the check at the next start-up."""
    proc = _CURRENT["proc"]
    if proc is None:
        return
    end = clock() + grace
    while proc.poll() is None and clock() < end:
        sleep(0.25)
    if proc.poll() is None:
        log.info("deps: the install was still running %s s after the window closed; stopped it", grace)
        run_mod.kill_tree(proc)
    else:
        log.info("deps: the install finished while the window was closing")


def install(python, req_path, which=shutil.which, run=_run_quietly) -> dict:
    """{"ok", "error"}. Never raises."""
    try:
        done = run(install_argv(python, req_path, which), timeout=INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timed out after 10 minutes"}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": str(exc)[:200]}
    if done.returncode == 0:
        return {"ok": True, "error": ""}
    return {"ok": False, "error": _last_line(done.stderr) or _last_line(done.stdout) or f"exit code {done.returncode}"}


def _in_use(names, modules, dists) -> list:
    """Of these (normalised) distribution names, the ones with a top-level module already imported in this process."""
    try:
        owners = dists()
    except Exception:
        return []
    return [n for n in names
            if any(normalise(d) == n for top, ds in owners.items() if top in modules for d in ds)]


def _names(pins) -> str:
    names = [p["name"] for p in pins]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _pin_keys(pins) -> list:
    return sorted(f"{p['name']}=={p['pinned'] or ''}" for p in pins)


def ensure(req_path=REQUIREMENTS, python=None, version_of=importlib.metadata.version, which=shutil.which, run=_run_quietly,
           in_venv=lambda: sys.prefix != sys.base_prefix, modules=None, dists=importlib.metadata.packages_distributions,
           lock_path=None, result_path=None, alive=run_mod.pid_alive) -> dict:
    """Check, install if needed, check again. Never raises."""
    def said(state, todo=(), message="", command="", restart=False):
        return {"state": state, "packages": [p["name"] for p in todo], "message": message, "command": command,
                "install_on_restart": restart, "pins": _pin_keys(todo)}

    req_path = Path(req_path).resolve()
    py = None
    try:
        py = server_python(python)
        by_hand = lambda: command_text(py, req_path, which)
        try:
            todo = check(req_path, version_of)
        except FileNotFoundError:  # not a checkout of the repo: nothing to keep in step
            return said("ok")
        if not todo:
            run_mod.clear_result(result_path)
            return said("ok")
        if not in_venv():
            log.warning("deps: %s need installing but this isn't a virtual environment", _names(todo))
            return said("manual", todo, f"{_names(todo)} must be installed, but Caezen Home isn't running in a virtual "
                        "environment so it left them alone; run this", command_text(venv_python(), req_path, which))
        busy = _in_use([p["name"] for p in todo], sys.modules if modules is None else modules, dists)
        if busy:
            held = [p for p in todo if p["name"] in busy]
            last = run_mod.read_result(result_path)
            if last and last.get("ok") is True and last.get("pins") == _pin_keys(todo):  # it said yes and nothing changed: don't loop
                log.warning("deps: the install on restart worked but the packages still don't match")
                return said("failed", todo, f"Run this (installed, but {_names(held)} still doesn't match requirements.txt)", by_hand())
            if last and last.get("ok") is False and last.get("pins") == _pin_keys(todo):  # the install on restart failed: don't loop
                log.warning("deps: the install on restart failed before: %s", last.get("error"))
                return said("failed", todo, f"{CLOSE_FIRST} (the install on restart failed for {_names(held)}: "
                            f"{last.get('error') or 'no reason given'})", by_hand())
            what = ", ".join(f"{p['name']} {p['pinned']}" if p["pinned"] else p["name"] for p in held)
            log.info("deps: %s in use, so installing on restart", what)
            return said("restart", todo, f"Restart Caezen Home to install {what}", restart=True)
        with _LOCK:
            todo = check(req_path, version_of)  # a thread ahead of us may have just done it
            if not todo:
                return said("ok")
            if not run_mod.acquire_lock(lock_path, alive):
                log.info("deps: another install is running; skipped")
                return said("busy", message=BUSY_MESSAGE)
            try:
                log.info("deps: installing %s", _names(todo))
                done = install(py, req_path, which, run)
                importlib.invalidate_caches()  # so the re-check sees what was just installed
                left = [] if not done["ok"] else check(req_path, version_of)
            finally:
                run_mod.release_lock(lock_path)
        if not done["ok"]:
            log.warning("deps: install failed: %s", done["error"])
            lead = f"{CLOSE_FIRST} (" if looks_like_permission(done["error"]) else "Run this ("
            return said("failed", todo, f"{lead}couldn't install {_names(todo)}: {done['error']})", by_hand())
        if left:
            log.warning("deps: still wrong after the install: %s", _names(left))
            return said("failed", left, f"Run this (installed, but {_names(left)} still doesn't match "
                        "requirements.txt)", by_hand())
        log.info("deps: installed %s", _names(todo))
        return said("installed", todo, f"Installed {_names(todo)}")
    except Exception as exc:
        log.exception("deps: check failed")
        cmd = command_text(py or venv_python(), req_path, which)
        return said("failed", (), f"Run this (couldn't check the installed packages: {exc})", cmd)
