"""Process-tree lookup for the in-app terminals (Windows): which processes started under a tab's pty process.

A tab's pty pid is the process pywinpty launched. When `claude` is a native exe that is Claude Code itself; when it is
a shim (claude.cmd, a launcher) Claude Code is a descendant. caezen_term matches either against `claude agents --json`.
"""
import ctypes
import logging
import sys
from ctypes import wintypes

log = logging.getLogger("caezen_procs")
TH32CS_SNAPPROCESS = 0x2
INVALID_HANDLE = ctypes.c_void_p(-1).value


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


_k32 = None
if sys.platform == "win32":  # the library and its signatures are set up once, not on every poll
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry)]
    _k32.CloseHandle.argtypes = [ctypes.c_void_p]
_warned = False


def parent_map() -> dict:
    """{pid: parent pid} for every running process; {} off Windows or when the snapshot fails (logged once: a poll must
    never fail over this)."""
    global _warned
    if _k32 is None:
        return {}
    try:
        return _parents()
    except Exception:
        if not _warned:
            _warned = True
            log.exception("could not read the process list; tabs will not follow /clear and /resume through a shim")
        return {}


def _parents() -> dict:
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap is None or snap == INVALID_HANDLE:
        return {}
    parents = {}
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(_ProcessEntry)
        more = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            more = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return parents


def descendants(pid: int, parents: dict = None) -> set:
    """Every process below pid in the tree (children, their children...). `parents` is parent_map(), looked up when omitted."""
    parents = parent_map() if parents is None else parents
    found, frontier = set(), {pid}
    while frontier:
        frontier = {p for p, parent in parents.items() if parent in frontier and p not in found and p != pid}
        found |= frontier
    return found
