"""Start with Windows: a shortcut in the Startup folder that copies the Start-menu shortcut for Caezen Home.

The Start-menu shortcut is the source. Its target, arguments, working folder, icon and description are copied, and the
AppUserModelID is stamped with set_shortcut_appid, so the launch at sign-in is the same app as the Start-menu one.
The state is whether the Startup shortcut exists. A Startup() with no paths is a session where nothing can change.
"""
import os
from pathlib import Path

from set_shortcut_appid import stamp

LNK_NAME = "Caezen Home.lnk"


class StartupError(Exception):
    """The Startup shortcut could not be changed; the message is user-facing."""


def default_paths() -> tuple:
    """(Startup folder, Start-menu shortcut) for the signed-in user."""
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    programs = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return programs / "Startup", programs / LNK_NAME


class Startup:
    def __init__(self, startup_dir: Path = None, menu_lnk: Path = None):
        self._dir = Path(startup_dir) if startup_dir is not None else None
        self._menu = Path(menu_lnk) if menu_lnk is not None else None

    @property
    def path(self):
        return self._dir / LNK_NAME if self._dir is not None else None

    def enabled(self) -> bool:
        return self.path is not None and self.path.is_file()

    def enable(self) -> None:
        if self.path is None or self._menu is None:
            raise StartupError("Start with Windows can't be changed in this session.")
        if not self._menu.is_file():
            raise StartupError("Caezen Home's Start menu shortcut wasn't found, so there was nothing to copy. "
                               "Open Caezen Home from the Start menu once, then try again.")
        source = _read_lnk(self._menu)
        self._dir.mkdir(parents=True, exist_ok=True)
        _write_lnk(self.path, source)
        stamp(self.path)

    def disable(self) -> None:
        if self.path is not None and self.path.is_file():
            self.path.unlink()


def _read_lnk(path: Path) -> dict:
    import win32com.client

    s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    return {"target": s.TargetPath, "args": s.Arguments, "workdir": s.WorkingDirectory,
            "icon": s.IconLocation, "description": s.Description}


def _write_lnk(path: Path, fields: dict) -> None:
    import win32com.client

    s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    s.TargetPath = fields["target"]
    s.Arguments = fields["args"]
    s.WorkingDirectory = fields["workdir"]
    s.IconLocation = fields["icon"]
    s.Description = fields["description"]
    s.Save()
