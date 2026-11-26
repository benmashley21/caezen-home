"""Tests for the projects folder on the bridge: the data payload and the move roots."""
from pathlib import Path

from caezen_app import Api
from caezen_data import Snapshot
from test_caezen_app import Harness


def test_get_data_carries_the_projects_folder_and_follows_the_setting(tmp_path):
    h = Harness(tmp_path)
    assert h.api.get_data()["projects_folder"] == str(tmp_path / "Apps")  # an injected folder wins
    live = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
               home_dir=tmp_path / "Home")
    (tmp_path / "Home").mkdir()
    assert live.get_data()["projects_folder"] == str(tmp_path / "Home")  # no setting, no Projects folder: the home folder
    (tmp_path / "Home" / "Projects").mkdir()
    assert live.get_data()["projects_folder"] == str(tmp_path / "Home" / "Projects")  # the automatic folder


def test_the_move_roots_use_the_projects_folder_in_effect(tmp_path):
    h = Harness(tmp_path)
    assert h.api._move_roots().apps_root == tmp_path / "Apps"


def test_the_real_move_roots_take_memory_apps_from_the_environment_only(monkeypatch):
    from caezen_move_roots import default_roots
    monkeypatch.delenv("CAEZEN_HOME_MEMORY_APPS_DIR", raising=False)
    roots = default_roots(apps_root=Path("E:/Work"))
    assert roots.apps_root == Path("E:/Work")
    assert roots.memory_apps is None  # {apps} then follows the Projects folder in effect
    monkeypatch.setenv("CAEZEN_HOME_MEMORY_APPS_DIR", "F:/Shared/Apps")
    assert default_roots(apps_root=Path("E:/Work")).memory_apps == Path("F:/Shared/Apps")
    monkeypatch.setenv("CAEZEN_HOME_MEMORY_APPS_DIR", "relative/Apps")
    assert default_roots(apps_root=Path("E:/Work")).memory_apps is None  # a relative path is ignored


def test_the_memory_apps_override_is_an_absolute_path_or_nothing():
    from caezen_projects import memory_apps_override
    assert memory_apps_override({}) is None
    assert memory_apps_override({"CAEZEN_HOME_MEMORY_APPS_DIR": "  "}) is None
    assert memory_apps_override({"CAEZEN_HOME_MEMORY_APPS_DIR": "Apps"}) is None
    assert memory_apps_override({"CAEZEN_HOME_MEMORY_APPS_DIR": r"D:\Apps"}) == Path(r"D:\Apps")
