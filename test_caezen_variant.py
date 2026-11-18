"""Tests for the window variant (caezen_variant): the --variant flag and CAEZEN_HOME_VARIANT, the mutex, AppUserModelID
and title each variant gets, the variant the page is told about, and the rule that two windows on one data folder
never overwrite each other's saved changes.

Nothing here opens a window. The shared-data tests use temp folders and fake snapshots.
"""
import json

import pytest

from caezen_app import Api
from caezen_data import Chat, Snapshot
from caezen_variant import Variant, VariantError, parse_variant
from test_caezen_app import NOW, make_projects


def test_no_flag_and_no_env_is_the_main_window():
    v = parse_variant([], {})

    assert v == Variant()
    assert not v.is_variant
    assert v.mutex_name == "CaezenHomeSingleInstance"
    assert v.app_user_model_id == "Caezen.Home"
    assert v.title == "Caezen Home"


def test_the_flag_takes_a_separate_value_or_an_equals_sign():
    assert parse_variant(["--variant", "newlook"], {}) == Variant("newlook")
    assert parse_variant(["--variant=newlook"], {}) == Variant("newlook")


def test_the_name_is_lower_cased():
    assert parse_variant(["--variant", "NewLook"], {}) == Variant("newlook")


def test_the_env_variable_sets_the_variant_and_the_flag_wins():
    assert parse_variant([], {"CAEZEN_HOME_VARIANT": "newlook"}) == Variant("newlook")
    assert parse_variant(["--variant", "other"], {"CAEZEN_HOME_VARIANT": "newlook"}) == Variant("other")
    assert parse_variant([], {"CAEZEN_HOME_VARIANT": "   "}) == Variant()


def test_a_variant_has_its_own_mutex_app_id_and_title():
    v = Variant("newlook")

    assert v.is_variant
    assert v.mutex_name == "CaezenHomeSingleInstance-newlook"
    assert v.app_user_model_id == "Caezen.Home.newlook"
    assert v.title == "Caezen Home (new look)"
    assert Variant("lab").title == "Caezen Home (lab)"


@pytest.mark.parametrize("argv", [["--variant"], ["--variant="], ["--variant", "../x"], ["--variant", "New Look"],
                                  ["--variant", "a" * 25], ["--variant", "-x"]])
def test_a_name_that_cannot_be_a_mutex_or_app_id_part_is_refused(argv):
    with pytest.raises(VariantError):
        parse_variant(argv, {})


def test_a_bad_env_name_is_refused_too():
    with pytest.raises(VariantError):
        parse_variant([], {"CAEZEN_HOME_VARIANT": "bad name"})


# ----- what the page and the data see -----


def make_api(tmp, chats=(), variant="", projects=None):
    projects = projects or make_projects(tmp)  # one set of project folders per temp folder
    return Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, jobs={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        chat_state_path=tmp / "chat-state.json",
        now_ms=lambda: NOW,
        apps_root=tmp / "Apps",
        memory_root=tmp / "claude-projects",
        home_dir=tmp,
        variant=variant,
    )


def test_the_page_is_told_which_window_it_is(tmp_path):
    projects = make_projects(tmp_path)
    assert make_api(tmp_path, projects=projects).get_data()["variant"] == ""
    assert make_api(tmp_path, projects=projects, variant="newlook").get_data()["variant"] == "newlook"


def test_a_pin_from_one_window_survives_a_pin_from_the_other(tmp_path):
    chats = [Chat("c1", "One", NOW, 3, str(tmp_path)), Chat("c2", "Two", NOW, 3, str(tmp_path))]
    projects = make_projects(tmp_path)
    main = make_api(tmp_path, chats, projects=projects)
    variant = make_api(tmp_path, chats, variant="newlook", projects=projects)
    main.get_data()
    variant.get_data()  # both windows have read the state before either one changes it

    assert main.pin_chat("c1", True)["ok"]
    assert variant.pin_chat("c2", True)["ok"]

    state = json.loads((tmp_path / "chat-state.json").read_text(encoding="utf-8"))
    assert state["c1"]["pinned"] and state["c2"]["pinned"]


def test_a_chat_move_from_one_window_survives_a_move_from_the_other(tmp_path):
    chats = [Chat("c1", "One", NOW, 3, str(tmp_path)), Chat("c2", "Two", NOW, 3, str(tmp_path))]
    projects = make_projects(tmp_path)
    main = make_api(tmp_path, chats, projects=projects)
    variant = make_api(tmp_path, chats, variant="newlook", projects=projects)
    main.get_data()
    variant.get_data()

    assert main.move_chat("c1", "alphaapp")["ok"]
    assert variant.move_chat("c2", "work1")["ok"]

    overrides = json.loads((tmp_path / "assign.json").read_text(encoding="utf-8"))
    assert overrides == {"c1": "alphaapp", "c2": "work1"}
