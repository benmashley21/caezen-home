"""Update-notice methods for the Caezen Home bridge, mixed into caezen_app.Api: tells the page when the code on disk
is newer than the code this window started with (merge-ready.sh pulls main under a running app), and restarts the
app on request.

The version is the git HEAD of the app folder, or, when it is not a git checkout, the newest modification time of
caezen_*.py and ui/*. Restart: a detached helper waits for this process to exit (the single-instance mutex goes with
it), then starts the same command line again; the window is then closed the normal way.

Automatic update: a daemon thread fetches main from GitHub a minute after start-up and every 15 minutes
(caezen_update_git.check_for_update) and fast-forwards the folder when that is safe. A pull changes HEAD, so the banner
above takes over; when an update can't be applied, update_status carries blocked/reason for a second banner. Never
restarts by itself. Off with the auto_update setting; never in a smoke run or a --variant window.

Packages: the pull only changes code, so right after a successful fast-forward, and once at start-up (main window only),
the same background work runs caezen_deps.ensure, which installs new or changed pins from requirements.txt into the venv.
Its outcome rides on update_status as "deps" (state installed/restart/failed/manual, packages, message, command).
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from caezen_app_alerts import SETTINGS_FILE
from caezen_data import APP_DIR
from caezen_deps import cancel_install
from caezen_deps import ensure as ensure_deps
from caezen_deps_restart import command as deps_restart_command
from caezen_deps_run import LOCK_FILE, RESULT_FILE
from caezen_local_register import server_python
from caezen_win import LOG_PATH
from caezen_git import QUIET
from caezen_update_git import check_for_update

log = logging.getLogger("caezen_app")

CACHE_SECONDS = 30
FIRST_CHECK_SECONDS = 60  # after start-up, so launching isn't slowed
CHECK_EVERY_SECONDS = 15 * 60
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
            self._update_blocked = ""  # why the last check couldn't apply an update ("" = nothing waiting)
            self._update_command = ""  # what the person can run to fix it, when there is one
            self._deps_result = None  # the last package install that needs the person's attention (None = nothing)
            self._deps_installing = False  # an install is running in this process: Restart must wait
            self._update_check_lock = threading.Lock()  # one check at a time
            self._update_stop = threading.Event()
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
        """{updated, from, to, blocked, reason, command}: has the code on disk changed since this window started (cached
        for 30 s), and is an update waiting that can't be applied by itself? Never raises."""
        try:
            with self._update_lock_():
                if self._update_start is None:
                    self._update_start = self._update_version()
                at, seen = self._update_seen
                clock = getattr(self, "_update_clock", None) or time.monotonic
                if not seen or clock() - at >= CACHE_SECONDS:
                    seen = self._update_version()
                    self._update_seen = (clock(), seen)
                return {"updated": seen != self._update_start, "from": self._update_start, "to": seen,
                        "blocked": bool(self._update_blocked), "reason": self._update_blocked,
                        "command": self._update_command, "deps": self._deps_result,
                        "installing": self._deps_installing}
        except Exception:
            log.exception("update check failed")
            return {"updated": False, "from": "", "to": "", "blocked": False, "reason": "", "command": "", "deps": None, "installing": False}

    def _auto_update_setting(self):
        """The saved auto_update setting, read strictly from settings.json: True (also with no file yet: a fresh install),
        False, or None when the file is there but can't be read, in which case the background check skips this round."""
        try:
            text = Path(SETTINGS_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return True
        except OSError:
            return None
        try:
            data = json.loads(text)
        except ValueError:
            return None
        return data.get("auto_update", True) is not False if isinstance(data, dict) else None

    def _clear_update_blocked(self) -> None:
        """Forgets a can't-apply reason (the setting was switched off, or the situation changed)."""
        with self._update_lock_():
            self._update_blocked = self._update_command = ""

    def _start_auto_update(self) -> None:  # underscore: not published to the page
        """Starts the background check. Nothing at all in a smoke run or a --variant window (the main window does it)."""
        if getattr(self, "_variant", ""):
            return
        self._update_lock_()
        threading.Thread(target=self._auto_update_loop, name="caezen-auto-update", daemon=True).start()

    def _stop_auto_update(self) -> None:  # underscore: not published to the page
        """The window is closing: no new checks, and let one that is half-way through a merge finish (up to 5 s)."""
        self._update_lock_()
        self._update_stop.set()
        if self._update_check_lock.acquire(timeout=5):
            self._update_check_lock.release()
        (getattr(self, "_deps_cancel", None) or cancel_install)()  # an install still running dies with the window

    def _start_deps_check(self) -> None:  # underscore: not published to the page
        """Checks the venv's packages against requirements.txt in the background. Main window only (not a variant or a smoke run)."""
        if getattr(self, "_variant", ""):
            return
        self._update_lock_()
        threading.Thread(target=self._run_deps, name="caezen-deps", daemon=True).start()

    def _deps_after_update(self, manual: bool) -> None:
        """A fast-forward may have changed requirements.txt, and the MCP server runs the new code now, so install now. The
        background check is already on its own thread; the Settings button's call gets one so it answers at once."""
        if manual:
            self._deps_thread = threading.Thread(target=self._run_deps, name="caezen-deps", daemon=True)
            self._deps_thread.start()
        else:
            self._run_deps()

    def _run_deps(self) -> dict:
        """caezen_deps.ensure for this app folder, then keeps its outcome for update_status. Never raises."""
        if getattr(self, "_variant", ""):
            return {"state": "skipped"}
        try:
            folder = Path(getattr(self, "_update_folder", None) or APP_DIR)
            with self._update_lock_():
                self._deps_installing = True
            try:
                result = (getattr(self, "_deps_ensure", None) or ensure_deps)(folder / "requirements.txt")
            finally:
                with self._update_lock_():
                    self._deps_installing = False
            log.info("deps: %s %s", result["state"], result.get("packages") or "")
            with self._update_lock_():
                if result["state"] == "busy":
                    pass  # another install is running; nothing to change
                elif result["state"] in ("installed", "restart", "failed", "manual"):
                    self._deps_result = result
                elif not self._deps_result or self._deps_result["state"] != "restart":  # a restart stays owed until it happens
                    self._deps_result = None
            return result
        except Exception:
            log.exception("deps: check crashed")
            return {"state": "failed"}

    def _auto_update_loop(self) -> None:
        wait = getattr(self, "_update_first", FIRST_CHECK_SECONDS)
        while not self._update_stop.wait(wait):
            self._run_update_check()
            wait = getattr(self, "_update_every", CHECK_EVERY_SECONDS)

    def _run_update_check(self, manual: bool = False) -> dict:
        """One check: {state, message, reason, command}. No git at all in a smoke run or a variant. The background check
        also needs the setting on and readable; the Settings button (manual) always checks and applies. Never raises."""
        def said(state, message, reason="", command=""):
            return {"state": state, "message": message, "reason": reason, "command": command}

        try:
            if getattr(self, "_variant", ""):
                return said("skipped", "Only the main window checks for updates.")
            if not manual:
                on = self._auto_update_setting()
                if on is None:
                    log.warning("update check skipped: settings.json couldn't be read; will retry")
                    return said("skipped", "Couldn't read the settings.")
                if not on:
                    self._clear_update_blocked()  # a banner left from before the switch went off
                    return said("skipped", "Automatic updates are off.")
            self._update_lock_()
            if self._update_stop.is_set() or not self._update_check_lock.acquire(blocking=False):
                return said("skipped", "A check is already running.")
            try:
                run = getattr(self, "_update_git_run", None)
                result = check_for_update(getattr(self, "_update_folder", None) or APP_DIR, **({"run": run} if run else {}))
            finally:
                self._update_check_lock.release()
            state, message = result["state"], result["message"]
            with self._update_lock_():
                if state in ("uptodate", "updated", "blocked"):
                    shown = state == "blocked" and result.get("banner", True)  # on another branch is normal: no banner
                    self._update_blocked = message if shown else ""
                    self._update_command = result.get("command", "") if shown else ""
                if state == "updated":
                    self._update_seen = (0.0, "")  # HEAD moved: let update_status see it now, not in 30 s
            if state == "updated":
                self._deps_after_update(manual)
            return said(state, message, message if state == "blocked" else "", result.get("command", ""))
        except Exception as exc:
            log.exception("automatic update check failed")
            return said("failed", f"Couldn't check: {exc}")

    def update_check_now(self) -> dict:
        """The Settings button: one check right away, whatever the setting says. {ok, state, message} with the sentence to show."""
        r = self._run_update_check(manual=True)
        text = r["message"]
        if r["state"] == "blocked":
            text = f"An update is waiting, but it can't be applied automatically: {r['reason']}" + (f": {r['command']}" if r["command"] else ".")
        return {"ok": r["state"] not in ("failed", "skipped"), "state": r["state"], "message": text}

    def _deps_restart_command(self, deps: dict) -> list:
        """The command line of the helper that installs the packages once this process has exited, then relaunches."""
        folder = Path(getattr(self, "_update_folder", None) or APP_DIR)
        return deps_restart_command({
            "pid": os.getpid(), "cwd": os.getcwd(), "argv": [sys.executable, *sys.argv], "timeout": WAIT_SECONDS,
            "python": server_python(), "req": str((folder / "requirements.txt").resolve()), "which": shutil.which("uv") or "",
            "lock": str(LOCK_FILE), "result": str(RESULT_FILE), "log": str(LOG_PATH), "pins": deps.get("pins", []),
        })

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
        with self._update_lock_():
            installing, deps = self._deps_installing, self._deps_result
        if installing:
            return {"ok": False, "message": "Packages are being installed. Restart once that has finished."}
        try:
            popen = getattr(self, "_update_popen", None) or subprocess.Popen
            if deps and deps.get("install_on_restart"):  # a package the app has loaded must change: installed after we exit
                cmd = self._deps_restart_command(deps)
                log.info("restarting Caezen Home to install %s", deps.get("packages"))
            else:
                cmd = helper_command(os.getpid(), os.getcwd(), [sys.executable, *sys.argv])
            popen(cmd,
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log.exception("could not start the restart helper")
            return {"ok": False, "message": f"Couldn't restart: {exc}"}
        log.info("restarting Caezen Home")
        threading.Timer(0.3, close).start()  # after this call has answered the page
        return {"ok": True, "message": ""}
