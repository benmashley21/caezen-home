"""Tests for caezen_projects.ProjectStore: add, edit, archive, backups and folder suggestions.

Every test works on a temp projects.json, so the real file is never written.
"""
import json
from pathlib import Path

import pytest

from caezen_projects import ProjectError, ProjectStore, clean_keywords, slugify, suggestions


def raw_rows(tmp: Path) -> list:
    return [
        {"key": "alphaapp", "name": "AlphaApp", "path": str(tmp / "Apps" / "AlphaApp"),
         "color": "#8b7fe0", "keywords": ["alphaapp"]},
        {"key": "work1", "name": "WORK1 · Beta", "path": str(tmp / "Apps" / "ZETA_WORK1"),
         "color": "#5b96ad", "keywords": ["work1"], "archived": False},
        {"key": "misc", "name": "Misc", "sub": "laptop & ad-hoc", "path": str(tmp / "Misc"),
         "color": "#8a94a6", "keywords": [], "misc": True},
    ]


@pytest.fixture
def env(tmp_path):
    apps = tmp_path / "Apps"
    for folder in ("AlphaApp", "ZETA_WORK1", "Acorn Farms", "WLM", "New Thing", ".hidden"):
        (apps / folder).mkdir(parents=True)
    (tmp_path / "Misc").mkdir()
    (apps / "readme.txt").write_text("not a folder", encoding="utf-8")
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(raw_rows(tmp_path), indent=2), encoding="utf-8")
    return tmp_path, path, ProjectStore(path)


def read(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8"))


# ----- add -----


def test_add_inserts_before_misc_with_a_slug_key_and_archived_false(env):
    tmp, path, store = env
    row = store.add("Acorn Farms Horticulture", str(tmp / "Apps" / "Acorn Farms"), "#3fa58a", ["acorn", "farms"])

    rows = read(path)
    assert [r["key"] for r in rows] == ["alphaapp", "work1", "acorn-farms-horticulture", "misc"]
    assert row["key"] == "acorn-farms-horticulture"
    assert rows[2] == {
        "key": "acorn-farms-horticulture", "name": "Acorn Farms Horticulture",
        "path": str(tmp / "Apps" / "Acorn Farms"), "color": "#3fa58a",
        "keywords": ["acorn", "farms"], "archived": False,
    }


def test_add_makes_a_unique_key_when_the_slug_is_taken(env):
    tmp, path, store = env
    store.add("AlphaApp", str(tmp / "Apps" / "WLM"), "#3d8bfd", [])

    assert "alphaapp-2" in [r["key"] for r in read(path)]


def test_add_rejects_a_folder_that_already_belongs_to_a_project_ignoring_case(env):
    tmp, path, store = env
    with pytest.raises(ProjectError, match="already belongs to AlphaApp"):
        store.add("Other", str(tmp / "apps" / "alphaapp") + "\\", "#3d8bfd", [])
    assert len(read(path)) == 3


def test_add_rejects_a_folder_that_does_not_exist(env):
    tmp, _, store = env
    with pytest.raises(ProjectError, match="Folder not found"):
        store.add("Ghost", str(tmp / "Apps" / "Nope"), "#3d8bfd", [])


@pytest.mark.parametrize("colour", ["red", "#12345", "#gggggg", ""])
def test_add_rejects_a_colour_that_is_not_a_hex_code(env, colour):
    tmp, _, store = env
    with pytest.raises(ProjectError, match="colour"):
        store.add("Ok", str(tmp / "Apps" / "WLM"), colour, [])


def test_add_rejects_an_empty_name(env):
    tmp, _, store = env
    with pytest.raises(ProjectError, match="name"):
        store.add("   ", str(tmp / "Apps" / "WLM"), "#3d8bfd", [])


# ----- edit -----


def test_edit_changes_fields_but_never_the_key(env):
    tmp, path, store = env
    store.edit("work1", {"name": "WORK1", "color": "#0062cc", "keywords": "work1, beta"})

    row = next(r for r in read(path) if r["key"] == "work1")
    assert row["name"] == "WORK1"
    assert row["color"] == "#0062cc"
    assert row["keywords"] == ["work1", "beta"]


def test_edit_can_move_a_project_to_another_free_folder(env):
    tmp, path, store = env
    store.edit("work1", {"path": str(tmp / "Apps" / "WLM")})

    assert next(r for r in read(path) if r["key"] == "work1")["path"] == str(tmp / "Apps" / "WLM")


def test_edit_keeps_the_projects_own_folder_without_a_duplicate_error(env):
    tmp, _, store = env
    store.edit("work1", {"path": str(tmp / "Apps" / "ZETA_WORK1")})


def test_edit_refuses_a_folder_owned_by_another_project(env):
    tmp, _, store = env
    with pytest.raises(ProjectError, match="already belongs to AlphaApp"):
        store.edit("work1", {"path": str(tmp / "Apps" / "AlphaApp")})


def test_edit_refuses_unknown_fields_and_unknown_keys(env):
    _, _, store = env
    with pytest.raises(ProjectError, match="Unknown field"):
        store.edit("work1", {"key": "other"})
    with pytest.raises(ProjectError, match="Couldn't find"):
        store.edit("nope", {"name": "x"})


def test_edit_can_change_misc(env):
    _, path, store = env
    store.edit("misc", {"name": "Laptop"})

    assert next(r for r in read(path) if r["key"] == "misc")["name"] == "Laptop"


# ----- archive -----


def test_set_archived_flips_the_flag_both_ways(env):
    _, path, store = env
    store.set_archived("work1", True)
    assert next(r for r in read(path) if r["key"] == "work1")["archived"] is True

    store.set_archived("work1", False)
    assert next(r for r in read(path) if r["key"] == "work1")["archived"] is False


def test_misc_can_never_be_archived(env):
    _, path, store = env
    with pytest.raises(ProjectError, match="Misc can't be archived"):
        store.set_archived("misc", True)
    assert next(r for r in read(path) if r["key"] == "misc").get("archived", False) is False


# ----- persistence -----


def test_first_write_of_a_session_backs_up_the_original_only_once(env):
    _, path, store = env
    original = path.read_text(encoding="utf-8")

    store.set_archived("work1", True)
    bak = path.with_name("projects.json.bak")
    assert bak.read_text(encoding="utf-8") == original

    store.set_archived("alphaapp", True)
    assert bak.read_text(encoding="utf-8") == original  # not refreshed on the second write


def test_writes_leave_no_temp_file_and_keep_unknown_fields(env):
    _, path, store = env
    rows = read(path)
    rows[0]["notes"] = "kept"
    path.write_text(json.dumps(rows), encoding="utf-8")

    store.set_archived("work1", True)

    assert not path.with_name("projects.json.tmp").exists()
    assert read(path)[0]["notes"] == "kept"


def test_a_corrupt_projects_file_is_refused_not_overwritten(env):
    _, path, store = env
    path.write_text("[oops", encoding="utf-8")

    with pytest.raises(ProjectError, match="projects.json is invalid"):
        store.set_archived("work1", True)
    assert path.read_text(encoding="utf-8") == "[oops"


# ----- helpers -----


def test_clean_keywords_splits_trims_and_drops_duplicates_and_blanks():
    assert clean_keywords(" work1 ,beta,, WORK1 , logic   app ") == ["work1", "beta", "logic app"]
    assert clean_keywords(["a", " ", "b"]) == ["a", "b"]
    with pytest.raises(ProjectError):
        clean_keywords(42)


def test_slugify_is_lowercase_hyphenated_and_never_empty():
    assert slugify("Sigma · Exe estuary", set()) == "sigma-exe-estuary"
    assert slugify("!!!", set()) == "project"
    assert slugify("A", {"a"}) == "a-2"


def test_suggestions_are_immediate_unowned_visible_folders_sorted_by_name(env):
    tmp, _, store = env
    projects = store.rows_as_projects()
    found = suggestions(tmp / "Apps", projects)

    assert [s["name"] for s in found] == ["Acorn Farms", "New Thing", "WLM"]
    assert found[0]["path"] == str(tmp / "Apps" / "Acorn Farms")


def test_suggestions_are_empty_when_the_apps_folder_is_missing(env):
    tmp, _, store = env
    assert suggestions(tmp / "Nowhere", store.rows_as_projects()) == []
