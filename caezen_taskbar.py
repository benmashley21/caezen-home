"""The Windows taskbar overlay badge for Caezen Home: a small dot over the app's taskbar button while any chat needs
the user. `set_badge(count)` is the whole interface; it never raises, so a taskbar problem can't break an alert tick.

ITaskbarList3::SetOverlayIcon is called through raw ctypes COM (no comtypes needed). Badge holds the last state and
only skips COM when nothing is shown and nothing should be; while a count is showing it re-applies the overlay on
every call, so a restarted Explorer or a taskbar button that did not exist yet cannot leave the badge lost. When the
window is not there yet, or the call fails, the state is left alone so the next tick tries again. Real COM is not
unit tested: the tests inject fakes.
"""
import ctypes
import logging
import sys
import threading
import uuid
from ctypes import wintypes
from pathlib import Path

from caezen_data import APP_DIR
from caezen_win import WINDOW_TITLE

log = logging.getLogger("caezen_app")
BADGE_PATH = APP_DIR / "caezen-badge.ico"
CLSID_TASKBAR_LIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
IID_TASKBAR_LIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"
VTABLE_RELEASE, VTABLE_HR_INIT, VTABLE_SET_OVERLAY_ICON = 2, 3, 18
CLSCTX_INPROC_SERVER = 1
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106: the thread is already in another COM mode; usable, but not ours to undo
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
SM_CXSMICON, SM_CYSMICON = 49, 50


def describe(count: int) -> str:
    """The accessibility text for the badge: what the dot means."""
    return "1 chat needs you" if count == 1 else f"{count} chats need you"


def find_window(title: str = WINDOW_TITLE):
    """The Caezen Home window handle, or None when it is not there (yet)."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    return user32.FindWindowW(None, title) or None


class _Guid(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str) -> "_Guid":
        u = uuid.UUID(text)
        return cls(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


def _vtable_call(ptr, index: int, restype, argtypes, *args):
    """Calls method `index` of the COM object at `ptr` (a c_void_p to the object, whose first word is its vtable)."""
    vtable = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])(ptr, *args)


def com_overlay(hwnd, icon_path, description: str) -> None:
    """Sets (icon_path is a file) or clears (None) the overlay on the window's taskbar button. Raises on failure."""
    ole32 = ctypes.OleDLL("ole32")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_uint]
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.DestroyIcon.argtypes = [ctypes.c_void_p]
    ole32_raw = ctypes.windll.ole32  # returns the HRESULT instead of raising
    hr = ole32_raw.CoInitialize(None)  # S_FALSE when this thread already did: fine, and paired with CoUninitialize
    owns_init = hr != RPC_E_CHANGED_MODE
    if hr < 0 and owns_init:
        raise OSError(f"CoInitialize failed: {hr:#x}")
    try:
        ptr = ctypes.c_void_p()
        ole32.CoCreateInstance(ctypes.byref(_Guid.parse(CLSID_TASKBAR_LIST)), None, CLSCTX_INPROC_SERVER,
                               ctypes.byref(_Guid.parse(IID_TASKBAR_LIST3)), ctypes.byref(ptr))
        icon = None
        try:
            _vtable_call(ptr, VTABLE_HR_INIT, ctypes.HRESULT, [])
            if icon_path is not None:
                icon = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, user32.GetSystemMetrics(SM_CXSMICON),
                                         user32.GetSystemMetrics(SM_CYSMICON), LR_LOADFROMFILE)
                if not icon:
                    raise OSError(f"could not load {icon_path}")
            _vtable_call(ptr, VTABLE_SET_OVERLAY_ICON, ctypes.HRESULT,
                         [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p],
                         ctypes.c_void_p(hwnd), icon, description if icon_path is not None else "")
        finally:
            _vtable_call(ptr, VTABLE_RELEASE, ctypes.c_ulong, [])
            if icon:
                user32.DestroyIcon(icon)  # the shell keeps its own copy
    finally:
        if owns_init:
            ole32_raw.CoUninitialize()


class Badge:
    """Remembers the badge shown and calls `overlay(hwnd, icon_path or None, description)` only when it changes."""

    def __init__(self, hwnd_finder=find_window, overlay=com_overlay, icon_path: Path = None):
        self._find = hwnd_finder
        self._overlay = overlay
        self._icon = BADGE_PATH if icon_path is None else icon_path
        self._shown = 0
        self._logged = False
        self._lock = threading.Lock()  # the tick thread and the page's thread both set the badge

    def set(self, count) -> bool:
        """True when the taskbar now shows `count` (0 means no badge); False when it could not be set. Never raises."""
        try:
            count = max(int(count), 0)
            with self._lock:
                return self._set(count)
        except Exception:
            return self._failed()

    def _failed(self) -> bool:
        if not self._logged:
            self._logged = True
            log.exception("could not set the taskbar badge")
        return False

    def _set(self, count: int) -> bool:
        try:
            if count == 0 and self._shown == 0:
                return True
            hwnd = self._find()
            if not hwnd:
                return False  # no window yet: try again next tick
            if count and not Path(self._icon).exists():
                raise FileNotFoundError(f"badge icon missing: {self._icon}")
            self._overlay(hwnd, self._icon if count else None, describe(count) if count else "")
            self._shown = count
            self._logged = False
            return True
        except Exception:
            return self._failed()


_default = Badge()


def set_badge(count, hwnd_finder=None, overlay=None) -> bool:
    """Shows `count` chats needing you as a taskbar dot (0 clears it). Windows only; never raises."""
    if sys.platform != "win32":
        return False
    badge = _default if hwnd_finder is None and overlay is None else Badge(
        find_window if hwnd_finder is None else hwnd_finder,
        com_overlay if overlay is None else overlay)
    return badge.set(count)
