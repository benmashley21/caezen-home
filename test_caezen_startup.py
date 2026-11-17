"""Start with Windows: the Startup-folder shortcut copies the Start-menu shortcut's target, arguments, folder, icon,
description and AppUserModelID. Real .lnk files are written, but only inside a temp folder.
"""
import sys

import pytest

from caezen_app import Api
from caezen_data import Snapshot
from caezen_startup import LNK_NAME, Startup, StartupError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="shortcuts are Windows .lnk files")


def _make_lnk(path, target, args="", workdir="", icon="", description=""):
    import win32com.client

    shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    shortcut.TargetPath = str(target)
    shortcut.Arguments = args
    shortcut.WorkingDirectory = str(workdir)
    shortcut.IconLocation = icon
    shortcut.Description = description
    shortcut.Save()
    return path


def _fields(path):
    import win32com.client

    s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    return {"target": s.TargetPath, "args": s.Arguments, "workdir": s.WorkingDirectory,
            "icon": s.IconLocation, "description": s.Description}


def _app_id(path):
    from set_shortcut_appid import read_app_id

    return read_app_id(path)


@pytest.fixture
def paths(short_tmp):
    menu = short_tmp / "Programs"
    menu.mkdir()
    lnk = _make_lnk(menu / LNK_NAME, short_tmp / "caezen.exe", "--tray", short_tmp, f"{short_tmp / 'caezen.ico'},0",
                    "Caezen Home")
    startup_dir = short_tmp / "Startup"
    return Startup(startup_dir, lnk), startup_dir, lnk


def test_enabling_writes_a_startup_shortcut_with_the_menu_shortcuts_fields(paths):
    startup, startup_dir, lnk = paths
    startup.enable()
    copy = startup_dir / LNK_NAME
    assert copy.is_file()
    assert _fields(copy) == _fields(lnk)


def test_the_startup_copy_carries_the_app_user_model_id(paths):
    startup, startup_dir, _ = paths
    startup.enable()
    assert _app_id(startup_dir / LNK_NAME) == "Caezen.Home"


def test_state_is_whether_the_startup_shortcut_exists(paths):
    startup, _, _ = paths
    assert startup.enabled() is False
    startup.enable()
    assert startup.enabled() is True


def test_disabling_removes_the_startup_shortcut_and_is_fine_when_already_gone(paths):
    startup, startup_dir, _ = paths
    startup.enable()
    startup.disable()
    assert not (startup_dir / LNK_NAME).exists()
    startup.disable()  # nothing to remove: no error
    assert startup.enabled() is False


def test_enabling_twice_leaves_one_shortcut_with_the_same_fields(paths):
    startup, startup_dir, lnk = paths
    startup.enable()
    startup.enable()
    assert sorted(p.name for p in startup_dir.iterdir()) == [LNK_NAME]
    assert _fields(startup_dir / LNK_NAME) == _fields(lnk)


def test_without_the_start_menu_shortcut_enabling_is_refused_and_nothing_is_written(short_tmp):
    startup = Startup(short_tmp / "Startup", short_tmp / "Programs" / LNK_NAME)
    with pytest.raises(StartupError) as exc:
        startup.enable()
    assert "Start menu" in str(exc.value)
    assert not (short_tmp / "Startup" / LNK_NAME).exists()


def test_a_session_with_no_startup_folder_cannot_change_it(short_tmp):
    startup = Startup()
    assert startup.enabled() is False
    with pytest.raises(StartupError):
        startup.enable()


def _api(tmp, startup):
    return Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
               assign_path=tmp / "assign.json", startup=startup, apps_root=tmp, home_dir=tmp)


def test_the_bridge_turns_it_on_and_off_and_reports_the_state(paths, short_tmp):
    startup, startup_dir, _ = paths
    api = _api(short_tmp, startup)
    assert api.start_with_windows()["enabled"] is False
    assert api.set_start_with_windows(True)["enabled"] is True
    assert api.start_with_windows()["enabled"] is True
    assert api.set_start_with_windows(False)["enabled"] is False
    assert not (startup_dir / LNK_NAME).exists()


def test_the_bridge_refusal_says_why_and_reports_the_unchanged_state(short_tmp):
    startup = Startup(short_tmp / "Startup", short_tmp / "Programs" / LNK_NAME)
    result = _api(short_tmp, startup).set_start_with_windows(True)
    assert result["ok"] is False and "Start menu" in result["message"]
    assert result["enabled"] is False
