"""Finds which programs are holding a folder, so a refused move can say what to close.

Windows only and best effort: find_holders never raises and gives up after a few seconds, returning whatever it
found so far (or []). Two looks are combined. Restart Manager names programs with files open under the folder
(editors, Word, OneDrive uploads). A scan of every handle the current user's programs hold finds the ones Restart
Manager cannot: a program whose working directory is the folder holds a directory handle, not an open file.
"""
import ctypes
import os
import queue
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

TIME_CAP = 4.0
MAX_FILES = 300
PER_HANDLE = 0.15  # seconds before a handle whose path will not resolve is abandoned


@dataclass(frozen=True)
class Holder:
    pid: int
    name: str = ""  # executable name, e.g. bun.exe
    cmdline: str = ""  # only read for bun.exe, to spot the claude-mem worker


def describe(h: Holder) -> str:
    """One holder as a phrase: what it is, and what to do about it where that is known."""
    name = (h.name or "a program").strip()
    low = name.lower()
    who = f"{name}, PID {h.pid}"
    if low.startswith("bun") and "claude-mem" in h.cmdline.lower() and "worker-service" in h.cmdline.lower():
        return f"claude-mem's memory worker ({who}) is using that folder; stop it and it restarts by itself with the next chat"
    if low == "claude.exe":
        return f"a Claude chat ({who}) is using that folder; close it"
    if low == "explorer.exe":
        return f"a File Explorer window ({who}) is using that folder; close it"
    if low in ("pwsh.exe", "powershell.exe", "cmd.exe", "openconsole.exe", "windowsterminal.exe", "conhost.exe"):
        return f"a terminal ({who}) is using that folder; close it or cd elsewhere"
    if low.startswith("onedrive"):
        return f"OneDrive ({who}) is syncing that folder; try again in a minute"
    return f"{name} (PID {h.pid}) is using that folder; close it"


def holders_message(name: str, folder: str, holders: list) -> str:
    """The refusal text for a folder that could not be renamed. Without any known holder it stays generic."""
    if not holders:
        return (f"Can't move {name} ({folder}): files are open in that folder (an editor or terminal?), "
                f"so nothing was moved")
    return f"Can't move {name} ({folder}): " + "; ".join(describe(h) for h in holders) + ". Nothing was moved."


def find_holders(folder, cap: float = TIME_CAP) -> list:
    """Holders of folder (restart manager, then the handle scan), within cap seconds. [] off Windows or on any failure."""
    if sys.platform != "win32":
        return []
    deadline = time.monotonic() + cap
    found: dict = {}
    for look in (_restart_manager, _handle_scan):
        try:
            for h in look(str(folder), deadline):
                found.setdefault(h.pid, h)
        except Exception:  # best effort: a failed look must never block the real message
            pass
    own = os.getpid()
    out = []
    for h in found.values():
        if h.pid == own:
            continue
        try:
            name, cmd = _process_info(h.pid, want_cmd=True)
        except Exception:
            name, cmd = "", ""
        out.append(Holder(h.pid, h.name or name, cmd))
    return out


def _norm(p: str) -> str:
    p = p.replace("/", "\\")
    if p.startswith("\\\\?\\UNC\\"):
        p = "\\\\" + p[8:]
    elif p.startswith("\\\\?\\"):
        p = p[4:]
    return os.path.normcase(p).rstrip("\\")


def _is_under(path: str, folder_norm: str) -> bool:
    p = _norm(path)
    return p == folder_norm or p.startswith(folder_norm + "\\")


# ---------------------------------------------------------------- Restart Manager

class _RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [("dwProcessId", wintypes.DWORD), ("ftLow", wintypes.DWORD), ("ftHigh", wintypes.DWORD),
                ("strAppName", ctypes.c_wchar * 256), ("strServiceShortName", ctypes.c_wchar * 64),
                ("ApplicationType", ctypes.c_int), ("AppStatus", ctypes.c_ulong),
                ("TSSessionId", wintypes.DWORD), ("bRestartable", wintypes.BOOL)]


def _restart_manager(folder: str, deadline: float) -> list:
    files = []
    for root, _dirs, names in os.walk(folder):
        for n in names:
            files.append(os.path.join(root, n))
            if len(files) >= MAX_FILES:
                break
        if len(files) >= MAX_FILES or time.monotonic() > deadline:
            break
    if not files:
        return []
    rm = ctypes.WinDLL("rstrtmgr")
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(33)
    if rm.RmStartSession(ctypes.byref(session), 0, key):
        return []
    try:
        arr = (wintypes.LPCWSTR * len(files))(*files)
        if rm.RmRegisterResources(session, len(files), arr, 0, None, 0, None):
            return []
        needed, have, reasons = wintypes.UINT(0), wintypes.UINT(0), wintypes.DWORD(0)
        infos = None
        for _ in range(3):
            res = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(have), infos, ctypes.byref(reasons))
            if res == 0:
                break
            if res != 234:  # ERROR_MORE_DATA
                return []
            infos = (_RM_PROCESS_INFO * (needed.value + 4))()
            have = wintypes.UINT(len(infos))
        else:
            return []
        if infos is None:
            return []
        return [Holder(infos[i].dwProcessId, "") for i in range(have.value)]
    finally:
        rm.RmEndSession(session)


# ---------------------------------------------------------------- handle scan

_PROCESS_DUP_HANDLE, _PROCESS_QUERY_LIMITED, _PROCESS_VM_READ, _PROCESS_QUERY = 0x40, 0x1000, 0x10, 0x400
_DUPLICATE_SAME_ACCESS = 2


class _Entry(ctypes.Structure):
    _fields_ = [("Object", ctypes.c_void_p), ("Pid", ctypes.c_size_t), ("Handle", ctypes.c_size_t),
                ("Access", ctypes.c_ulong), ("Trace", ctypes.c_ushort), ("TypeIndex", ctypes.c_ushort),
                ("Attrs", ctypes.c_ulong), ("Reserved", ctypes.c_ulong)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE),
                                  wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetFileType.argtypes = [wintypes.HANDLE]
    k.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                    ctypes.POINTER(ctypes.c_size_t)]
    return k


def _handle_table():
    nt = ctypes.WinDLL("ntdll")
    size = 1 << 20
    for _ in range(12):
        buf = ctypes.create_string_buffer(size)
        got = wintypes.ULONG()
        status = nt.NtQuerySystemInformation(64, buf, size, ctypes.byref(got))
        if status == 0:
            count = ctypes.c_size_t.from_buffer(buf).value
            return buf, count
        if status & 0xFFFFFFFF != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            return None, 0
        size = max(got.value, size) + (1 << 20)
    return None, 0


def _table_and_file_type():
    """(handle table, entry count, type index of 'File' objects). The type index is learned from a file this
    process holds open while the table is taken."""
    import msvcrt  # Windows only, so imported here
    with open(__file__, "rb") as f:
        mine = msvcrt.get_osfhandle(f.fileno())
        buf, count = _handle_table()
        me = os.getpid()
        for i in range(count if buf is not None else 0):
            e = _Entry.from_buffer(buf, 16 + i * ctypes.sizeof(_Entry))
            if e.Pid == me and e.Handle == mine:
                return buf, count, e.TypeIndex
    return None, 0, -1


class _PathWorker:
    """Resolves handle paths on a daemon thread, because GetFinalPathNameByHandleW can hang on some handles."""

    def __init__(self, k):
        self.k = k
        self._start()

    def _start(self):
        self.jobs, self.results = queue.Queue(), queue.Queue()
        threading.Thread(target=self._run, args=(self.jobs, self.results), daemon=True).start()

    def _run(self, jobs, results):
        k = self.k
        out = ctypes.create_unicode_buffer(1024)
        while True:
            h = jobs.get()
            n = k.GetFinalPathNameByHandleW(h, out, 1024, 0)
            results.put(out.value if 0 < n < 1024 else "")

    def resolve(self, handle, timeout):
        self.jobs.put(handle)
        try:
            return self.results.get(timeout=timeout)
        except queue.Empty:
            self._start()  # the old thread is stuck on this handle; leave it and carry on with a new one
            return None  # None: stuck, so the handle must not be closed from under it


def _handle_scan(folder: str, deadline: float) -> list:
    k = _kernel32()
    buf, count, ftype = _table_and_file_type()
    if buf is None:
        return []
    target = _norm(folder)
    me, here = os.getpid(), k.GetCurrentProcess()
    procs: dict = {}
    worker = _PathWorker(k)
    found: dict = {}
    size = ctypes.sizeof(_Entry)
    for i in range(count):
        if time.monotonic() > deadline:
            break
        e = _Entry.from_buffer(buf, 16 + i * size)
        if e.TypeIndex != ftype or e.Pid == me or e.Pid in found or e.Access == 0x0012019F:
            continue  # 0x0012019f is the access of the pipes that hang
        proc = procs.get(e.Pid)
        if proc is None:
            proc = procs[e.Pid] = k.OpenProcess(_PROCESS_DUP_HANDLE, False, e.Pid) or 0
        if not proc:
            continue
        dup = wintypes.HANDLE()
        if not k.DuplicateHandle(proc, e.Handle, here, ctypes.byref(dup), 0, False, _DUPLICATE_SAME_ACCESS):
            continue
        try:
            if k.GetFileType(dup) != 1:  # FILE_TYPE_DISK
                continue
        except Exception:
            continue
        path = worker.resolve(dup, PER_HANDLE)
        if path is not None:
            k.CloseHandle(dup)
            if path and _is_under(path, target):
                found[e.Pid] = Holder(e.Pid)
    for p in procs.values():
        if p:
            k.CloseHandle(p)
    return list(found.values())


# ---------------------------------------------------------------- process names

def _process_info(pid: int, want_cmd: bool) -> tuple:
    """(executable name, command line) of pid. The command line is only read for bun.exe."""
    k = _kernel32()
    proc = k.OpenProcess(_PROCESS_QUERY_LIMITED, False, pid)
    if not proc:
        return "", ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(n)):
            return "", ""
        name = Path(buf.value).name
    finally:
        k.CloseHandle(proc)
    return name, (_command_line(k, pid) if want_cmd and name.lower().startswith("bun") else "")


def _command_line(k, pid: int) -> str:
    proc = k.OpenProcess(_PROCESS_QUERY | _PROCESS_VM_READ, False, pid)
    if not proc:
        return ""
    try:
        nt = ctypes.WinDLL("ntdll")
        pbi = (ctypes.c_size_t * 6)()  # PROCESS_BASIC_INFORMATION; PebBaseAddress is the second field
        if nt.NtQueryInformationProcess(proc, 0, pbi, ctypes.sizeof(pbi), None) != 0:
            return ""

        def read(addr, nbytes):
            data = ctypes.create_string_buffer(nbytes)
            if not k.ReadProcessMemory(proc, addr, data, nbytes, None):
                raise OSError
            return data

        params = ctypes.c_size_t.from_buffer(read(pbi[1] + 0x20, 8)).value  # PEB.ProcessParameters
        us = read(params + 0x70, 16)  # RTL_USER_PROCESS_PARAMETERS.CommandLine (UNICODE_STRING)
        length = ctypes.c_ushort.from_buffer(us).value
        ptr = ctypes.c_size_t.from_buffer(us, 8).value
        return read(ptr, min(length, 4096)).raw.decode("utf-16-le", "ignore") if length else ""
    except Exception:
        return ""
    finally:
        k.CloseHandle(proc)
