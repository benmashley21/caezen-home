"""Stamps System.AppUserModel.ID = Caezen.Home onto existing .lnk shortcuts.

A pinned taskbar button and the running window only group together when both carry the same
AppUserModelID. Only the ID is written; the target, arguments and icon stay as they are.

Usage: %USERPROFILE%\\.claude\\caezen\\venv\\Scripts\\python.exe set_shortcut_appid.py "C:\\path\\to\\shortcut.lnk" [more.lnk ...]
Needs pywin32 (win32comext.propsys), which is pinned in requirements.txt.
"""
import sys
from pathlib import Path

APP_ID = "Caezen.Home"
GPS_READWRITE = 0x00000002  # SHGetPropertyStoreFromParsingName flag


def stamp(path: Path, app_id: str = APP_ID) -> None:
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
