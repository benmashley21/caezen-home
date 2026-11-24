"""Update-notice methods for the Caezen Home bridge, mixed into caezen_app.Api: tells the page when the code on disk
is newer than the code this window started with (merge-ready.sh pulls main under a running app), and restarts the
app on request.

The version is the git HEAD of the app folder, or, when it is not a git checkout, the newest modification time of
caezen_*.py and ui/*. Restart: a detached helper waits for this process to exit (the single-instance mutex goes with
it), then starts the same command line again; the window is then closed the normal way.
"""
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from caezen_data import APP_DIR
from caezen_git import QUIET

log = logging.getLogger("caezen_app")

CACHE_SECONDS = 30
WAIT_SECONDS = 30  # the helper gives up waiting for the old window to exit after this long

# Runs as `pythonw -c HELPER <pid> <cwd> <json argv> <timeout>`: waits for the pid to end, then starts the app again.
HELPER = r"""
import ctypes, json, subprocess, sys
pid, cwd, argv, timeout = int(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3]), float(sys.argv[4])
k = ctypes.windll.kernel32
h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
if h:
    k.WaitForSingleObject(h, int(timeout * 1000))
    k.CloseHandle(h)
subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                 creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
"""


def fingerprint(folder: Path) -> str:
    """Newest mtime (ns) of the app's own code and UI files; for an install that is not a git checkout."""
    newest = 0
    for pattern in ("caezen_*.py", "ui/*"):
        for p in Path(folder).glob(pattern):
            try:
                newest = max(newest, p.stat().st_mtime_ns)
            except OSError:
                pass
    return f"files-{newest}"


def code_version(folder: Path, run=subprocess.run) -> str:
    """git HEAD of the app folder; the file fingerprint when git or the checkout is missing."""
    try:
        done = run(["git", "-C", str(folder), "rev-parse", "HEAD"], timeout=5, **QUIET)  # QUIET already captures text output
        text = (done.stdout or "").strip()
        if done.returncode == 0 and text:
            return text
    except (OSError, subprocess.SubprocessError):
        pass
    return fingerprint(folder)


def helper_command(pid: int, cwd: str, argv: list, python: str = None, timeout: int = WAIT_SECONDS) -> list:
    """The command line of the detached restart helper."""
    return [python or sys.executable, "-c", HELPER, str(pid), cwd, json.dumps(argv), str(timeout)]


class UpdateActions:
    def _update_lock_(self) -> threading.Lock:
        if getattr(self, "_update_lock", None) is None:
            self._update_lock = threading.Lock()
            self._update_start = None
            self._update_seen = (0.0, "")
        return self._update_lock

    def _update_version(self) -> str:
        run = getattr(self, "_update_run", None) or subprocess.run
        return code_version(getattr(self, "_update_folder", None) or APP_DIR, run)

    def _start_update_watch(self) -> None:  # underscore: not published to the page
        """Records the code version this window started with. Called once at start-up; never stops the app starting."""
        try:
            with self._update_lock_():
                self._update_start = self._update_version()
        except Exception:  # the banner is a nicety: no version means no banner, never a failed start
            log.exception("update watch: could not read the code version")

    def update_status(self) -> dict:
        """{updated, from, to}: has the code on disk changed since this window started? Cached for 30 s; never raises."""
        try:
            with self._update_lock_():
                if self._update_start is None:
                    self._update_start = self._update_version()
                at, seen = self._update_seen
                clock = getattr(self, "_update_clock", None) or time.monotonic
                if not seen or clock() - at >= CACHE_SECONDS:
                    seen = self._update_version()
                    self._update_seen = (clock(), seen)
                return {"updated": seen != self._update_start, "from": self._update_start, "to": seen}
        except Exception:
            log.exception("update check failed")
            return {"updated": False, "from": "", "to": ""}

    def restart_app(self) -> dict:
        """Starts a detached helper that relaunches this command line once this process has exited, then closes the
        window so the usual shutdown runs. Does nothing in a smoke run or when the window can't be closed."""
        if getattr(self, "_variant", "") == "smoke":
            return {"ok": False, "message": "Not restarting a smoke run."}
        close = getattr(self, "_close_window", None)
        if close is None:
            return {"ok": False, "message": "Can't restart from here."}
        # window.destroy skips the closing guard, so check it here: a project move can't stop half-way.
        if getattr(self, "move_in_flight", lambda: False)():
            return {"ok": False, "message": "A project move is running. Restart once it has finished."}
        try:
            popen = getattr(self, "_update_popen", None) or subprocess.Popen
            popen(helper_command(os.getpid(), os.getcwd(), [sys.executable, *sys.argv]),
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log.exception("could not start the restart helper")
            return {"ok": False, "message": f"Couldn't restart: {exc}"}
        log.info("restarting Caezen Home")
        threading.Timer(0.3, close).start()  # after this call has answered the page
        return {"ok": True, "message": ""}
