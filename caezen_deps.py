"""Keeps the venv's packages in step with requirements.txt. The self-updater only fast-forwards the code; a new or changed
pin (the MCP server's `mcp`, say) would otherwise never be installed, and Claude Code's local-llm server, which runs the
repo's code with the venv's python.exe, would fail with ModuleNotFoundError while the app itself looked fine.

`ensure` is the whole thing: check the pins, install when something is missing or differs, check again. All outside
calls (installed versions, which, the process runner, the venv test) are injectable so tests never run pip or uv.
It never installs outside a virtual environment, and never raises. Result:
  {"state": ..., "packages": [names], "message": ..., "command": ...}
  ok         everything pinned is installed
  installed  installed or changed packages; nothing already running needs them
  restart    installed or changed a package this process has already imported: a restart picks it up
  failed     the install didn't work (message names the packages and the last error line); command is the one to run by hand
  manual     not running in a virtual environment, so nothing was installed; command is the one to run by hand
Messages are plain words with no final stop; command is shown apart so the page can offer Copy.
"""
import importlib.metadata
import logging
import platform
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import NamedTuple, Optional

from caezen_data import NO_WINDOW
from caezen_local_register import server_python
from caezen_update_git import _last_line, run_killing_tree

log = logging.getLogger("caezen_app")

INSTALL_TIMEOUT = 10 * 60
REQUIREMENTS = Path(__file__).resolve().with_name("requirements.txt")
_LOCK = threading.Lock()  # one install at a time, whoever asks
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
        words = m.group(3).split()
        exact = bool(words) and re.fullmatch(r"==[A-Za-z0-9.+!_-]+", words[0])  # a range or wildcard: presence only
        pins.append(Pin(normalise(m.group(1)), words[0][2:] if exact else None))
    return pins


def check(path, version_of=importlib.metadata.version) -> list:
    """The pins that are missing or installed at another version: [{"name", "pinned", "installed"}] (installed None = missing)."""
    out = []
    for pin in read_pins(path):
        try:
            have = version_of(pin.name)
        except importlib.metadata.PackageNotFoundError:
            out.append({"name": pin.name, "pinned": pin.version, "installed": None})
            continue
        if pin.version is not None and have != pin.version:
            out.append({"name": pin.name, "pinned": pin.version, "installed": have})
    return out


def venv_python() -> str:
    """Where the README puts the venv's python.exe: the path shown in a command the person has to run themselves."""
    return str(Path.home() / ".claude" / "caezen" / "venv" / "Scripts" / "python.exe")


def command_text(python: str) -> str:
    """The uv command to copy, run from the app folder."""
    return f'uv pip install --python "{python}" -r requirements.txt'


def _run_quietly(argv, timeout=None):
    return run_killing_tree(argv, timeout=timeout, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)


def install(python, req_path, which=shutil.which, run=_run_quietly) -> dict:
    """{"ok", "error"}: uv when it is on the PATH (a uv venv often has no pip), else `python -m pip`. Never raises."""
    uv = which("uv")
    argv = ([uv, "pip", "install", "--python", str(python), "-r", str(req_path)] if uv
            else [str(python), "-m", "pip", "install", "-r", str(req_path)])
    try:
        done = run(argv, timeout=INSTALL_TIMEOUT)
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


def ensure(req_path=REQUIREMENTS, python=None, version_of=importlib.metadata.version, which=shutil.which, run=_run_quietly,
           in_venv=lambda: sys.prefix != sys.base_prefix, modules=None, dists=importlib.metadata.packages_distributions) -> dict:
    """Check, install if needed, check again. Never raises."""
    def said(state, packages=(), message="", command=""):
        return {"state": state, "packages": list(packages), "message": message, "command": command}

    try:
        with _LOCK:
            try:
                todo = check(req_path, version_of)
            except FileNotFoundError:  # not a checkout of the repo: nothing to keep in step
                return said("ok")
            if not todo:
                return said("ok")
            names = [p["name"] for p in todo]
            if not in_venv():
                log.warning("deps: %s need installing but this isn't a virtual environment", names)
                return said("manual", names, f"{_names(todo)} must be installed, but Caezen Home isn't running in a virtual "
                            "environment so it left them alone; run this in the app folder", command_text(venv_python()))
            python = server_python(python)
            log.info("deps: installing for %s", ", ".join(names))
            done = install(python, req_path, which, run)
            if not done["ok"]:
                log.warning("deps: install failed: %s", done["error"])
                return said("failed", names, f"Couldn't install {_names(todo)} ({done['error']}); run this in the app folder",
                            command_text(python))
            left = check(req_path, version_of)  # a fresh read: importlib.metadata finds what was just installed
            if left:
                log.warning("deps: still wrong after the install: %s", [p["name"] for p in left])
                return said("failed", [p["name"] for p in left], f"Installed, but {_names(left)} still doesn't match "
                            "requirements.txt; run this in the app folder", command_text(python))
            busy = _in_use([n for n in names], sys.modules if modules is None else modules, dists)
            if busy:
                log.info("deps: restart needed for %s", busy)
                return said("restart", names, f"Installed {_names(todo)}; restart to use the new version")
            log.info("deps: installed %s", names)
            return said("installed", names, f"Installed {_names(todo)}")
    except Exception as exc:
        log.exception("deps: check failed")
        return said("failed", (), f"Couldn't check the installed packages ({exc})", command_text(venv_python()))
