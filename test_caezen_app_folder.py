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
    assert live.get_data()["projects_folder"] == str(tmp_path / "Home")  # no setting, no Apps folder: the home folder
    (tmp_path / "Home").joinpath("ExampleCloud", "ExampleCloud - Documents", "Studio", "Apps").mkdir(parents=True)
    assert live.get_data()["projects_folder"].endswith("Apps")  # the automatic folder, as before on the main machine


def test_the_move_roots_use_the_projects_folder_in_effect(tmp_path):
    h = Harness(tmp_path)
    assert h.api._move_roots().apps_root == tmp_path / "Apps"


def test_the_real_move_roots_keep_memory_apps_fixed_under_home():
    from caezen_move_roots import default_roots
    from caezen_projects import AUTO_APPS_PARTS
    roots = default_roots(apps_root=Path("E:/Work"))
    assert roots.apps_root == Path("E:/Work")
    assert roots.memory_apps == Path.home().joinpath(*AUTO_APPS_PARTS)
