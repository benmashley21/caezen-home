"""Stamps System.AppUserModel.ID = Caezen.Home onto existing .lnk shortcuts.

A pinned taskbar button and the running window only group together when both carry the same
AppUserModelID. Only the ID is written; the target, arguments and icon stay as they are.

Usage: %USERPROFILE%\\.claude\\caezen\\venv\\Scripts\\python.exe set_shortcut_appid.py "C:\\path\\to\\shortcut.lnk" [more.lnk ...]
Needs pywin32 (win32comext.propsys), which is pinned in requirements.txt.
"""
import sys
import time
from pathlib import Path

APP_ID = "Caezen.Home"
GPS_READWRITE = 0x00000002  # SHGetPropertyStoreFromParsingName flag
# Antivirus can hold a .lnk for a moment after it was written, and Commit then fails. These HRESULTs are tried
# again after each pause (about 3 s in all): unable to remove the file to be replaced, access denied, sharing violation.
LOCKED = {-2147023721, -2147024891, -2147024864}
RETRY_SECONDS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.5)
_pause = time.sleep


def stamp(path: Path, app_id: str = APP_ID) -> None:
    import pywintypes

    for pause in RETRY_SECONDS:
        try:
            return _write(path, app_id)
        except pywintypes.com_error as exc:
            if exc.hresult not in LOCKED:
                raise
            _pause(pause)
    _write(path, app_id)


def _write(path: Path, app_id: str) -> None:
    from pythoncom import VT_LPWSTR
    from win32com.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreFromParsingName(
        str(path), None, GPS_READWRITE, propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(app_id, VT_LPWSTR))
    store.Commit()


def read_app_id(path: Path) -> str:
    from win32com.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreFromParsingName(str(path), None, 0, propsys.IID_IPropertyStore)
    return store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()


def main(argv: list) -> int:
    if not argv:
        print("usage: set_shortcut_appid.py <shortcut.lnk> [more.lnk ...]", file=sys.stderr)
        return 2
    failed = 0
    for arg in argv:
        path = Path(arg)
        if path.suffix.lower() != ".lnk":
            print(f"not a .lnk shortcut: {arg}", file=sys.stderr)
            failed += 1
        elif not path.is_file():
            print(f"not found: {arg}", file=sys.stderr)
            failed += 1
        else:
            stamp(path)
            print(f"stamped {path} with {APP_ID}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
