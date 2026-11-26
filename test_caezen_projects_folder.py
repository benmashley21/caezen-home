"""Tests for the projects folder resolver in caezen_projects."""
from pathlib import Path

from caezen_projects import AUTO_APPS_PARTS, automatic_folder, projects_folder


# ----- the projects folder -----

def test_automatic_folder_is_the_synced_apps_folder_when_it_exists_else_home(tmp_path):
    assert automatic_folder(tmp_path) == tmp_path
    apps = tmp_path.joinpath(*AUTO_APPS_PARTS)
    apps.mkdir(parents=True)
    assert automatic_folder(tmp_path) == apps


def test_projects_folder_prefers_an_existing_custom_folder(tmp_path):
    custom = tmp_path / "Work"
    custom.mkdir()
    tmp_path.joinpath(*AUTO_APPS_PARTS).mkdir(parents=True)
    assert projects_folder({"projects_folder": str(custom)}, tmp_path) == custom


def test_projects_folder_falls_back_when_the_custom_folder_is_empty_or_gone(tmp_path):
    for value in ("", "  ", str(tmp_path / "Gone"), None, 5):
        assert projects_folder({"projects_folder": value}, tmp_path) == tmp_path
    assert projects_folder({}, tmp_path) == tmp_path
    assert projects_folder(None, tmp_path) == tmp_path
    apps = tmp_path.joinpath(*AUTO_APPS_PARTS)
    apps.mkdir(parents=True)
    assert projects_folder({"projects_folder": str(tmp_path / "Gone")}, tmp_path) == apps
    assert projects_folder({"projects_folder": ""}, tmp_path) == apps


def test_projects_folder_defaults_to_the_real_home_without_a_setting(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert projects_folder({}) == tmp_path


def test_a_relative_saved_value_is_treated_as_unset(tmp_path):
    (tmp_path / "rel").mkdir()
    assert projects_folder({"projects_folder": "rel"}, tmp_path) == tmp_path
