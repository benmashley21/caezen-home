"""Windows shell glue for Caezen Home: logging setup, the single-instance mutex, the AppUserModelID,
the window icon and colour, and the loaded hook. Split out of caezen_app so the bridge stays small.

Not covered by unit tests: the smoke run checks these (see the report in the session notes).
"""
import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from caezen_data import APP_DIR, DATA_DIR

LOG_PATH = DATA_DIR / "caezen_app.log"
LOG_MAX_BYTES = 1_000_000
WINDOW_TITLE = "Caezen Home"
MUTEX_NAME = "CaezenHomeSingleInstance"
ERROR_ALREADY_EXISTS = 183
DARK_BG, LIGHT_BG = "#1b1b1f", "#f7f7f8"  # the page --bg in ui/styles.css (a test keeps them equal)
ICON_PATH = APP_DIR / "caezen.ico"
APP_USER_MODEL_ID = "Caezen.Home"
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
SM_CXICON, SM_CYICON, SM_CXSMICON, SM_CYSMICON = 11, 12, 49, 50
WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1

log = logging.getLogger("caezen_app")
_mutex_handle = None  # kept alive for the life of the process


# ----- process wiring (not covered by unit tests; checked by the smoke run) -----


def setup_logging(path: Path = LOG_PATH) -> None:
    """File logging only: pythonw has no console. Rotates at about 1 MB."""
    handler = RotatingFileHandler(path, maxBytes=LOG_MAX_BYTES, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    sys.excepthook = lambda kind, value, tb: log.critical("uncaught", exc_info=(kind, value, tb))


def claim_single_instance(mutex_name: str = MUTEX_NAME) -> bool:
    """A named mutex: False when another Caezen Home window (of the same variant) already exists."""
    global _mutex_handle
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex_handle = kernel32.CreateMutexW(None, False, mutex_name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Must run before the window exists: groups the taskbar button with the stamped shortcut."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except OSError as exc:
        log.warning("could not set the AppUserModelID: %s", exc)


def apply_window_icon(title: str = WINDOW_TITLE, icon: Path = ICON_PATH) -> bool:
    """Sets the title-bar and taskbar icon on the Caezen Home window (Windows only)."""
    if sys.platform != "win32" or not icon.exists():
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_uint]
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
    user32.SendMessageW.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return False
    load = lambda cx, cy: user32.LoadImageW(None, str(icon), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
    small = load(user32.GetSystemMetrics(SM_CXSMICON), user32.GetSystemMetrics(SM_CYSMICON))
    big = load(user32.GetSystemMetrics(SM_CXICON), user32.GetSystemMetrics(SM_CYICON))
    if small:
        user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)
    if big:
        user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)
    return bool(small or big)


def tell_move_in_progress() -> None:
    """A native message box: the window is closing, so the page has no time to show a toast."""
    if sys.platform != "win32":
        return
    ctypes.windll.user32.MessageBoxW(
        None, "A project move is still running. Caezen Home stays open until it finishes.", WINDOW_TITLE, 0x30)


def _on_shown(window, title: str = WINDOW_TITLE) -> None:
    try:
        log.info("window icon set: %s", apply_window_icon(title))
    except Exception:
        log.exception("could not set the window icon")


def ui_uri(base: str, theme: str) -> str:
    """The page address, carrying a light or dark choice so ui/theme.js can apply it before the first paint (the
    page can't ask the app yet, and WebView2 keeps no storage between runs)."""
    return f"{base}?theme={theme}" if theme in ("light", "dark") else base


def window_background(theme: str = "system") -> str:
    """Matches the page's own background so the window does not flash the wrong colour. A chosen theme wins over Windows'."""
    if theme == "light":
        return LIGHT_BG
    if theme == "dark":
        return DARK_BG
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            light = winreg.QueryValueEx(k, "AppsUseLightTheme")[0]
        return LIGHT_BG if light else DARK_BG
    except OSError:
        return DARK_BG


def _on_loaded(window) -> None:
    log.info("window loaded")
    try:
        bridge = window.evaluate_js(
            "Object.keys((window.pywebview && window.pywebview.api) || {}).sort().join(',')"
        )
        log.info("bridge methods: %s", bridge)
    except Exception:
        log.exception("could not read the bridge")
