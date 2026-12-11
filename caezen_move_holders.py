"""Finds which programs are holding a folder, so a refused move can say what to close.

Windows only and best effort: find_holders never raises and gives up after a few seconds. The looking is done in a
child process (python caezen_move_holders.py <folder>, printing JSON), so a hung handle, a leaked handle or a ctypes
crash cannot touch Caezen Home. Two looks are combined. Restart Manager names programs with files open under the
folder (editors, Word, OneDrive uploads). A scan of every handle the current user's programs hold finds the ones
Restart Manager cannot: a program whose working directory is the folder holds a directory handle, not an open file.
"""
import ctypes
import functools
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

TIME_CAP = 4.0
MAX_FILES = 300
PER_HANDLE = 0.15  # seconds before a handle whose path will not resolve is abandoned
MAX_STUCK = 3  # handles that hang before the scan gives up
MAX_LISTED = 5
HANG_ACCESS = {0x0012019F, 0x001A019F, 0x00120189, 0x00120089, 0x0012008F}  # pipes that can block a query for ever
LIKELY = ("bun", "claude", "explorer", "pwsh", "powershell", "cmd", "openconsole", "windowsterminal", "onedrive",
          "code", "python", "conhost")


@dataclass(frozen=True)
class Holder:
    pid: int
    name: str = ""  # executable name, e.g. bun.exe
    cmdline: str = ""  # only read for bun.exe, to spot the claude-mem worker
    label: str = ""  # the phrase from describe(), when the child process already worked it out


class Found(list):
    """The holders found. partial is True when the time cap cut the look short, so there may be others."""
    partial = False


def describe(h: Holder) -> str:
    """One holder as a phrase: what it is, and what to do about it where that is known."""
    if h.label:
        return h.label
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
    shown = [describe(h) for h in holders[:MAX_LISTED]]
    if len(holders) > MAX_LISTED:
        shown.append(f"and {len(holders) - MAX_LISTED} more")
    more = " (there may be others)" if getattr(holders, "partial", False) else ""
    return f"Can't move {name} ({folder}): " + "; ".join(shown) + f"{more}. Nothing was moved."


# ---------------------------------------------------------------- the caller's side

def _python_exe() -> str:
    """python.exe beside a pythonw.exe (the app runs under pythonw), so a child has working standard streams."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.with_name("python.exe")).is_file():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _child_command(folder: str, cap: float) -> list:
    return [_python_exe(), "-I", os.path.abspath(__file__), str(folder), str(cap), str(os.getpid())]


def find_holders(folder, cap: float = TIME_CAP) -> list:
    """Holders of folder, from a child process that is killed after cap + 1 seconds. [] off Windows or on any failure."""
    found = Found()
    if sys.platform != "win32":
        return found
    try:
        proc = subprocess.Popen(_child_command(str(folder), cap), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=tempfile.gettempdir(),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            out, _ = proc.communicate(timeout=cap + 1)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                pass  # even a killed child will not let go: leave it, the app must not wait
            return Found()
        data = json.loads(out)
        found.extend(Holder(int(i["pid"]), str(i.get("name", "")), "", str(i.get("label", ""))) for i in data["holders"])
        found.partial = bool(data.get("partial"))
    except Exception:  # timeout, crash or unreadable output: the generic message will do
        return Found()
    return found


# ---------------------------------------------------------------- the child's side

def main(argv: list) -> int:
    folder = argv[1]
    cap = float(argv[2]) if len(argv) > 2 else TIME_CAP
    app = int(argv[3]) if len(argv) > 3 else 0
    holders, partial = _look(folder, time.monotonic() + cap, {app})
    out = json.dumps({"holders": [{"pid": h.pid, "name": h.name, "label": describe(h)} for h in holders],
                      "partial": partial})
    if sys.stdout is not None:
        sys.stdout.write(out)
        sys.stdout.flush()
    return 0


def _in_thread(fn, deadline: float):
    """fn() on a daemon thread, abandoned at the deadline. (result, finished)."""
    box: list = []

    def run():
        try:
            box.append(fn())
        except Exception:
            box.append([])

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(0.0, deadline - time.monotonic()))
    return (box[0], True) if box else ([], False)


def _look(folder: str, deadline: float, exclude: set = frozenset()) -> tuple:
    """(holders, partial): Restart Manager first, then the handle scan, which tries its pids first."""
    rm, rm_done = _in_thread(lambda: _restart_manager(folder), deadline)
    first = {h.pid for h in rm}
    scanned, partial = [], not rm_done
    try:
        scanned, scan_partial = _handle_scan(folder, deadline, first)
        partial = partial or scan_partial
    except Exception:
        partial = True
    found: dict = {}
    for h in [*rm, *scanned]:
        if h.pid != os.getpid() and h.pid not in exclude:  # not this look itself, nor the app that asked
            found.setdefault(h.pid, h)
    out = []
    for h in found.values():
        try:
            name, cmd = _process_info(h.pid, want_cmd=True)
        except Exception:
            name, cmd = "", ""
        out.append(Holder(h.pid, h.name or name, cmd))
    listed = {h.pid for h in out}  # a venv launcher and its interpreter both hold the folder: list the launcher once
    return [h for h in out if _parent_pid(h.pid) not in listed], partial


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


def _restart_manager(folder: str) -> list:
    files = []
    for root, _dirs, names in os.walk(folder):
        for n in names:
            files.append(os.path.join(root, n))
            if len(files) >= MAX_FILES:
                break
        if len(files) >= MAX_FILES:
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


@functools.lru_cache(maxsize=None)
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


@functools.lru_cache(maxsize=None)
def _ntdll():
    nt = ctypes.WinDLL("ntdll")
    nt.NtQuerySystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    nt.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                             ctypes.POINTER(wintypes.ULONG)]
    return nt


def _handle_table():
    nt = _ntdll()
    size = 1 << 20
    for _ in range(12):
        buf = ctypes.create_string_buffer(size)
        got = wintypes.ULONG()
        status = nt.NtQuerySystemInformation(64, buf, size, ctypes.byref(got))
        if status == 0:
            return buf, ctypes.c_size_t.from_buffer(buf).value
        if status & 0xFFFFFFFF != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            return None, 0
        size = max(got.value, size) + (1 << 20)
    return None, 0


def _table_and_file_type():
    """(handle table, entry count, type index of 'File' objects). The type index is learned from a file this
    process holds open while the table is taken."""
    import msvcrt  # Windows only, so imported here
    with open(sys.executable, "rb") as f:
        mine = msvcrt.get_osfhandle(f.fileno())
        buf, count = _handle_table()
        me = os.getpid()
        for i in range(count if buf is not None else 0):
            e = _Entry.from_buffer(buf, 16 + i * ctypes.sizeof(_Entry))
            if e.Pid == me and e.Handle == mine:
                return buf, count, e.TypeIndex
    return None, 0, -1


class _PathWorker:
    """Resolves handle paths on a daemon thread, because GetFileType and GetFinalPathNameByHandleW can hang."""

    def __init__(self):
        self.stuck = 0
        self._start()

    def _start(self):
        self.jobs, self.results = queue.Queue(), queue.Queue()
        threading.Thread(target=self._run, args=(self.jobs, self.results), daemon=True).start()

    def _run(self, jobs, results):
        k = _kernel32()
        out = ctypes.create_unicode_buffer(1024)
        while True:
            h = jobs.get()
            if h is None:
                return
            if k.GetFileType(h) != 1:  # FILE_TYPE_DISK
                results.put("")
                continue
            n = k.GetFinalPathNameByHandleW(h, out, 1024, 0)
            results.put(out.value if 0 < n < 1024 else "")

    def resolve(self, handle, timeout):
        """The path ("" for anything that is not a disk file), or None when the handle hung."""
        self.jobs.put(handle)
        try:
            return self.results.get(timeout=timeout)
        except queue.Empty:
            self.stuck += 1
            self._start()  # the old thread is stuck on this handle; leave it and carry on with a new one
            return None

    def close(self):
        self.jobs.put(None)


def _rank(name: str) -> int:
    low = name.lower()
    return 0 if any(low.startswith(n) for n in LIKELY) else 1


def _handle_scan(folder: str, deadline: float, first: set) -> tuple:
    """(holders, partial). Processes in first, then likely names, then the rest; partial when the time or the
    stuck-handle limit ended the scan before every process was looked at."""
    k = _kernel32()
    buf, count, ftype = _table_and_file_type()
    if buf is None:
        return [], True
    target, me, here = _norm(folder), os.getpid(), k.GetCurrentProcess()
    by_pid: dict = {}
    size = ctypes.sizeof(_Entry)
    for i in range(count):
        e = _Entry.from_buffer(buf, 16 + i * size)
        if e.TypeIndex == ftype and e.Pid != me and e.Access not in HANG_ACCESS:
            by_pid.setdefault(e.Pid, []).append(e.Handle)
    procs: dict = {}
    for pid in by_pid:
        proc = k.OpenProcess(_PROCESS_DUP_HANDLE | _PROCESS_QUERY_LIMITED, False, pid)
        if proc:
            procs[pid] = proc
    order = sorted(procs, key=lambda p: (p not in first, _rank(_process_info(p, False)[0]), p))
    worker, found, partial = _PathWorker(), [], False
    try:
        for pid in order:
            hit = False
            for handle in by_pid[pid]:
                if time.monotonic() > deadline or worker.stuck >= MAX_STUCK:
                    return found, True
                dup = wintypes.HANDLE()
                if not k.DuplicateHandle(procs[pid], handle, here, ctypes.byref(dup), 0, False, _DUPLICATE_SAME_ACCESS):
                    continue
                path = None
                try:
                    path = worker.resolve(dup, PER_HANDLE)
                finally:
                    if path is not None:  # a handle that hung stays open: its thread may still be using it
                        k.CloseHandle(dup)
                if path and _is_under(path, target):
                    hit = True
                    break
            if hit:
                found.append(Holder(pid))
    finally:
        worker.close()
        for p in procs.values():
            k.CloseHandle(p)
    return found, partial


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


def _parent_pid(pid: int) -> int:
    k = _kernel32()
    proc = k.OpenProcess(_PROCESS_QUERY_LIMITED, False, pid)
    if not proc:
        return 0
    try:
        pbi = (ctypes.c_size_t * 6)()
        if _ntdll().NtQueryInformationProcess(proc, 0, pbi, ctypes.sizeof(pbi), None) != 0:
            return 0
        return pbi[5]  # InheritedFromUniqueProcessId
    finally:
        k.CloseHandle(proc)


def _command_line(k, pid: int) -> str:
    proc = k.OpenProcess(_PROCESS_QUERY | _PROCESS_VM_READ, False, pid)
    if not proc:
        return ""
    try:
        pbi = (ctypes.c_size_t * 6)()  # PROCESS_BASIC_INFORMATION; PebBaseAddress is the second field
        if _ntdll().NtQueryInformationProcess(proc, 0, pbi, ctypes.sizeof(pbi), None) != 0:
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


if __name__ == "__main__":
    code = 1
    try:
        code = main(sys.argv)
    except Exception:
        pass
    sys.stdout and sys.stdout.flush()
    os._exit(code)  # never wait on a daemon thread stuck in a handle call
