"""The parts of the package install that the app (caezen_deps) and the restart helper (caezen_deps_restart) share, using
only the standard library: the install command line, the lock file that keeps two processes from installing at once, and
the small JSON file in which the helper leaves its outcome for the next start-up."""
import json
import os
import subprocess
import time
from pathlib import Path

from caezen_data import DATA_DIR

LOCK_FILE = DATA_DIR / "deps.lock"
RESULT_FILE = DATA_DIR / "deps-install.json"
STILL_ACTIVE = 259
STALE_SECONDS = 12 * 60  # an install is limited to 10 minutes: an older lock is dead, whatever its PID says (PIDs get reused)


def install_argv(python, req_path, which) -> list:
    """uv when it is on the PATH (a uv venv often has no pip), else `python -m pip`."""
    uv = which("uv")
    if uv:
        return [uv, "pip", "install", "--python", str(python), "-r", str(req_path)]
    return [str(python), "-m", "pip", "install", "-r", str(req_path)]


def command_text(python, req_path, which) -> str:
    """The same install as one line to copy, run from anywhere: every path absolute and quoted."""
    if which("uv"):
        return f'uv pip install --python "{python}" -r "{req_path}"'
    return f'& "{python}" -m pip install -r "{req_path}"'  # PowerShell needs the call operator before a quoted program


def looks_like_permission(error: str) -> bool:
    low = (error or "").lower()
    return any(x in low for x in ("access is denied", "os error 5", "permissionerror", "permission denied"))


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _too_old(path: Path) -> bool:
    try:
        return time.time() - path.stat().st_mtime > STALE_SECONDS
    except OSError:
        return False


def acquire_lock(path=None, alive=pid_alive, pid=None) -> bool:
    """Creates the lock file (O_EXCL) holding our PID. False when another live process holds it. A lock whose PID is
    dead, or that is older than any install can run, is stale: it is removed and taken over. After taking it the file is
    read back, so that two processes taking over the same stale lock can't both go ahead."""
    path = Path(path or LOCK_FILE)
    me = pid or os.getpid()
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                holder = int(path.read_text(encoding="utf-8").strip() or 0)
            except (OSError, ValueError):
                holder = 0
            if holder and alive(holder) and not _too_old(path):
                return False
            try:
                path.unlink()
            except OSError:
                return False
            continue
        except OSError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(me))
        try:
            return int(path.read_text(encoding="utf-8").strip() or 0) == me
        except (OSError, ValueError):
            return False
    return False


def release_lock(path=None, pid=None) -> None:
    """Removes the lock file if it is ours."""
    path = Path(path or LOCK_FILE)
    try:
        if int(path.read_text(encoding="utf-8").strip() or 0) == (pid or os.getpid()):
            path.unlink()
    except (OSError, ValueError):
        pass


def write_result(ok: bool, error: str, pins: list, path=None) -> None:
    try:
        Path(path or RESULT_FILE).write_text(json.dumps({"ok": ok, "error": error, "pins": sorted(pins), "at": time.time()}),
                                             encoding="utf-8")
    except OSError:
        pass


def read_result(path=None):
    """The helper's last outcome, or None when there is none or it can't be read."""
    try:
        data = json.loads(Path(path or RESULT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def clear_result(path=None) -> None:
    try:
        Path(path or RESULT_FILE).unlink()
    except OSError:
        pass


def kill_tree(proc) -> None:
    """Kills a process and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdin=subprocess.DEVNULL, check=False)
    try:
        proc.kill()
    except OSError:
        pass
