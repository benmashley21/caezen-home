"""Letting other computers use this one: the bridge methods for the Local AI section's sharing block, mixed into
caezen_app.Api. The gatekeeper itself is caezen_local_share; this file decides when it runs (only in the main window,
when Local AI is "This computer" and the switch is on), and manages the one Windows Firewall rule it needs.

The firewall is changed only by the buttons: an elevated `netsh` with a fixed argument list (Windows asks the user for
permission), run as the current Local AI job so the page polls it like the other slow steps. Nothing here takes a path or
a command from the page.
"""
import ctypes
import logging
import os
import subprocess
import sys
import threading
from ctypes import wintypes

import caezen_data
import caezen_local_config as cfg
import caezen_local_manage as manage
import caezen_local_share as share
from caezen_local_engine import EngineError
from caezen_settings import VARIANT_REASON

log = logging.getLogger("caezen_app")

RULE_NAME = "Caezen Home - Local AI sharing"
OLLAMA_APP = ("Programs", "Ollama", "ollama app.exe")  # under %LOCALAPPDATA%
NETSH_WAIT_MS = 60_000  # the user has to answer the Windows permission prompt
SEE_MASK_NOCLOSEPROCESS = 0x40
ERROR_CANCELLED = 1223  # the user said no to the permission prompt
SW_HIDE = 0


def _fail(message: str, **more) -> dict:
    return {"ok": False, "message": message, **more}


class _ExecInfo(ctypes.Structure):  # SHELLEXECUTEINFOW
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def _shell_execute(info) -> bool:
    return bool(ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)))


def _last_error() -> int:
    return ctypes.GetLastError()


def _wait_and_close(handle, ms: int):
    """Waits for the process; returns its exit code, or None if it did not finish in time."""
    kernel = ctypes.windll.kernel32
    try:
        if kernel.WaitForSingleObject(handle, ms) != 0:
            return None
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value
    finally:
        kernel.CloseHandle(handle)


def _netsh_path() -> str:
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "netsh.exe")


def elevated_netsh(params: str) -> tuple:
    """Runs netsh.exe with `params` after the Windows permission prompt, hidden, and waits. Returns (state, detail):
    ("done", exit code), ("declined", ""), ("timeout", "") or ("error", text)."""
    info = _ExecInfo()
    info.cbSize = ctypes.sizeof(_ExecInfo)
    info.fMask = SEE_MASK_NOCLOSEPROCESS
    info.lpVerb, info.lpFile, info.lpParameters, info.nShow = "runas", _netsh_path(), params, SW_HIDE
    if not _shell_execute(info):
        err = _last_error()
        return ("declined", "") if err == ERROR_CANCELLED else ("error", f"Windows error {err}")
    if not info.hProcess:
        return "error", "Windows did not start it"
    code = _wait_and_close(info.hProcess, NETSH_WAIT_MS)
    return ("timeout", "") if code is None else ("done", code)


def add_rule_params() -> str:
    return (f'advfirewall firewall add rule name="{RULE_NAME}" dir=in action=allow protocol=TCP localport={share.SHARE_PORT} '
            f'remoteip=localsubnet,100.64.0.0/10 profile=any program="{sys.executable}"')


def delete_rule_params() -> str:
    return f'advfirewall firewall delete rule name="{RULE_NAME}"'


class LocalShareActions:
    _lshare = None  # the share.Sharer, made when first needed (tests put one on a spare port)
    _lshare_lock = threading.Lock()
    _lshare_apply = threading.Lock()
    _lshare_thread = None
    _lshare_run = staticmethod(subprocess.run)  # tests replace these: no real netsh, no real prompt, no real Ollama
    _lshare_elevate = staticmethod(elevated_netsh)
    _lshare_popen = staticmethod(subprocess.Popen)
    _lshare_windows = sys.platform == "win32"

    def _sharer(self) -> share.Sharer:
        with self._lshare_lock:
            if self._lshare is None:
                self._lshare = share.Sharer()
            return self._lshare

    # ----- running the gatekeeper -----

    def _share_wanted(self) -> bool:
        return bool(self._alert_settings().get("local_ai_share")) and self._lai_config().mode == "this"

    def _share_apply(self) -> None:
        """Starts, restarts or stops the gatekeeper to match the settings. Never in a --variant window."""
        if self._variant:
            return
        try:
            with self._lshare_apply:  # two quick saves: the later one reads the settings last and wins
                sharer = self._sharer()
                if self._share_wanted():
                    status = sharer.start(self._lai_config())
                    if status["error"]:
                        log.warning("local AI sharing did not start: %s", status["error"])
                else:
                    sharer.stop()
        except Exception:
            log.exception("local AI sharing could not be updated")

    def _share_apply_later(self) -> None:
        """The same, off the calling thread (a save comes from the UI thread)."""
        if self._variant:
            return
        self._lshare_thread = threading.Thread(target=self._share_apply, name="caezen-share-apply", daemon=True)
        self._lshare_thread.start()

    def _start_local_share(self) -> None:  # underscore: not published to the page
        """At startup in the main window: share if it is switched on, starting Ollama first when it isn't running."""
        if self._variant:
            return

        def work():
            if self._share_wanted():
                self._start_ollama_if_down()
            self._share_apply()
        self._lshare_thread = threading.Thread(target=work, name="caezen-share-start", daemon=True)
        self._lshare_thread.start()

    def _start_ollama_if_down(self) -> bool:
        """Launches the Ollama tray app, detached, when the engine is Ollama, it isn't answering and it is installed."""
        config = self._lai_config()
        if config.engine != "ollama" or not self._lshare_windows:
            return False
        try:
            manage.client_for(config).version()
            return False
        except EngineError:
            pass
        exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), *OLLAMA_APP)
        if not os.environ.get("LOCALAPPDATA") or not os.path.isfile(exe):
            return False
        try:
            self._lshare_popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=caezen_data.NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
        except OSError:
            log.exception("could not start Ollama")
            return False
        return True

    def _stop_local_share(self) -> None:  # underscore: not published to the page
        if self._lshare is not None:
            self._lshare.stop()

    # ----- reading -----

    def local_ai_share_state(self) -> dict:
        """{"ok", "on", "running", "error", "port", "addresses", "firewall"}. firewall is "allowed", "missing", "unknown" or
        "not_managed" (not Windows). Runs one quick `netsh` read; the page asks only while sharing is on."""
        return self._run(self._share_state)

    def _share_state(self) -> dict:
        if self._variant:
            return _fail(VARIANT_REASON)
        on = self._share_wanted()
        status = self._sharer().status() if on else {"running": False, "error": "", "port": share.SHARE_PORT}
        return {"ok": True, "message": "", "on": on, **status, "addresses": share.addresses(status["port"]) if on else [],
                "firewall": self._firewall_state()}

    def _firewall_state(self) -> str:
        if not self._lshare_windows:
            return "not_managed"
        try:
            done = self._lshare_run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=10, stdin=subprocess.DEVNULL,
                                    creationflags=caezen_data.NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        found = RULE_NAME in (done.stdout or "")
        if done.returncode == 0 and found:
            return "allowed"
        return "missing" if done.returncode != 0 and not found else "unknown"

    # ----- the firewall rule: one background job each -----

    def local_ai_share_allow_firewall(self) -> dict:
        """Adds the inbound rule for port 11435 (Windows asks for permission). A job: poll local_ai_job; its result is
        {"ok", "error", "firewall"}."""
        return self._share_firewall("firewall_allow", add_rule_params(), "allowed")

    def local_ai_share_remove_firewall(self) -> dict:
        """Deletes that rule, the same way."""
        return self._share_firewall("firewall_remove", delete_rule_params(), "missing")

    def _share_firewall(self, kind: str, params: str, wanted: str) -> dict:
        if self._variant:
            return _fail(VARIANT_REASON)
        if not self._lshare_windows:
            return _fail("The Windows Firewall isn't managed from here on this system.")

        def work(job):
            state, detail = self._lshare_elevate(params)
            now = self._firewall_state()
            if state == "declined":
                return {"ok": False, "error": "Windows permission wasn't given, so nothing was changed.", "firewall": now}
            if state == "timeout":
                return {"ok": False, "error": "Windows didn't finish in time. Press the button again.", "firewall": now}
            if state == "error":
                log.warning("firewall change could not start: %s", detail)
                return {"ok": False, "error": "Couldn't ask Windows to make the change.", "firewall": now}
            if now != wanted:
                return {"ok": False, "error": "Windows didn't make the change.", "firewall": now}
            return {"ok": True, "error": "", "firewall": now}
        return self._lai_start(kind, work, True)
