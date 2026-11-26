"""Tests for caezen_projects.ProjectStore: add, edit, archive, backups and folder suggestions.

Every test works on a temp projects.json, so the real file is never written.
"""
import json
from pathlib import Path

import pytest

from caezen_projects import (
    AUTO_APPS_PARTS, ProjectError, ProjectStore, automatic_folder, clean_keywords, projects_folder, slugify, suggestions,
)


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


# ----- sub-projects and groups -----


def keys(path: Path) -> list:
    return [r["key"] for r in read(path)]


def parent_of(path: Path, key: str) -> str:
    return next(r for r in read(path) if r["key"] == key).get("parent", "")


def test_add_a_group_has_no_folder_and_creates_nothing(env):
    tmp, path, store = env
    row = store.add("GRP", "", "#5b96ad", [])

    assert row["path"] == ""
    assert next(r for r in read(path) if r["key"] == "grp")["path"] == ""
    assert keys(path) == ["alphaapp", "work1", "grp", "misc"]
    assert not (tmp / "Apps" / "GRP").exists()


def test_two_groups_may_both_have_no_folder(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("Other", "", "#3d8bfd", [])

    assert [r["path"] for r in read(path) if r["key"] in ("grp", "other")] == ["", ""]


def test_a_group_never_runs_git_even_when_asked(env):
    _, path, _ = env
    store = ProjectStore(path, which=lambda name: None)  # would refuse if git were needed
    store.add("GRP", "", "#5b96ad", [], init_git=True)

    assert "grp" in keys(path)


def test_add_a_sub_project_records_its_parent_and_goes_after_the_last_sibling(env):
    tmp, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", str(tmp / "Apps" / "Acorn Farms"), "#5b96ad", [], parent="grp")
    store.add("Beta", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], parent="grp")
    store.add("Deep", "", "#c9a24a", [], parent="zeta")
    store.add("Late", "", "#c9a24a", [], parent="grp")

    assert keys(path) == ["alphaapp", "work1", "grp", "zeta", "deep", "beta", "late", "misc"]
    assert parent_of(path, "zeta") == "grp" and parent_of(path, "deep") == "zeta"


def test_a_new_top_level_project_goes_after_the_last_top_level_block_and_before_misc(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.add("Next", "", "#3d8bfd", [])

    assert keys(path) == ["alphaapp", "work1", "grp", "zeta", "next", "misc"]


def test_sub_project_needs_an_existing_parent_and_misc_cannot_be_one(env):
    tmp, path, store = env
    before = read(path)
    with pytest.raises(ProjectError, match="Couldn't find that parent"):
        store.add("X", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], parent="nope")
    with pytest.raises(ProjectError, match="Misc stays at the top level"):
        store.add("X", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], parent="misc")
    assert read(path) == before


def test_nesting_has_no_depth_limit(env):
    _, path, store = env
    parent = ""
    for i in range(25):
        parent = store.add(f"Level {i}", "", "#5b96ad", [], parent=parent)["key"]

    assert parent == "level-24"
    assert parent_of(path, "level-24") == "level-23"


def test_moving_a_project_takes_its_sub_projects_with_it(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.add("WLM Group", "", "#3d8bfd", [])
    store.edit("grp", {"parent": "wlm-group"})

    assert parent_of(path, "grp") == "wlm-group"
    assert parent_of(path, "zeta") == "grp"


def test_moving_a_project_puts_it_after_the_new_siblings(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.add("Other", "", "#3d8bfd", [])
    store.edit("other", {"parent": "grp"})

    assert keys(path) == ["alphaapp", "work1", "grp", "zeta", "other", "misc"]


def test_a_project_cannot_move_inside_itself_or_any_of_its_sub_projects(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.add("Beta", "", "#3d8bfd", [], parent="zeta")
    before = read(path)
    with pytest.raises(ProjectError, match="can't be moved inside"):
        store.edit("grp", {"parent": "grp"})
    with pytest.raises(ProjectError, match="can't be moved inside"):
        store.edit("grp", {"parent": "beta"})
    assert read(path) == before


def test_an_empty_parent_makes_a_project_top_level_again(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.edit("zeta", {"parent": ""})

    assert "parent" not in next(r for r in read(path) if r["key"] == "zeta")
    assert keys(path) == ["alphaapp", "work1", "grp", "zeta", "misc"]


def test_misc_cannot_be_nested_and_nothing_can_be_nested_in_misc(env):
    _, _, store = env
    with pytest.raises(ProjectError, match="Misc stays at the top level"):
        store.edit("misc", {"parent": "work1"})
    with pytest.raises(ProjectError, match="Misc stays at the top level"):
        store.edit("work1", {"parent": "misc"})


def test_a_folder_project_can_become_a_group_and_back(env):
    tmp, path, store = env
    store.edit("work1", {"path": ""})
    assert next(r for r in read(path) if r["key"] == "work1")["path"] == ""

    store.edit("work1", {"path": str(tmp / "Apps" / "WLM")})
    assert next(r for r in read(path) if r["key"] == "work1")["path"] == str(tmp / "Apps" / "WLM")


def test_misc_cannot_become_a_group(env):
    _, path, store = env
    with pytest.raises(ProjectError, match="Misc needs a folder"):
        store.edit("misc", {"path": ""})
    assert next(r for r in read(path) if r["key"] == "misc")["path"]


def test_archiving_a_parent_leaves_its_sub_projects_own_flags_alone(env):
    _, path, store = env
    store.add("GRP", "", "#5b96ad", [])
    store.add("ZETA", "", "#5b96ad", [], parent="grp")
    store.set_archived("grp", True)

    assert next(r for r in read(path) if r["key"] == "grp")["archived"] is True
    assert next(r for r in read(path) if r["key"] == "zeta").get("archived", False) is False


# ----- reorder: order among siblings only -----

def _tree_rows(tmp: Path) -> list:
    """a, a1 and a2 (sub-projects of a), a1x under a1, b, c, then Misc. Only the order is ever changed below."""
    def row(key, parent="", **extra):
        base = {"key": key, "name": key.upper(), "path": str(tmp / "Apps" / key), "color": "#0062cc", "keywords": []}
        if parent:
            base["parent"] = parent
        return {**base, **extra}
    return [row("a", archived=False), row("a1", "a"), row("a1x", "a1"), row("a2", "a"),
            row("b"), row("c"), {"key": "misc", "name": "Misc", "path": str(tmp / "Misc"), "color": "#8a94a6",
                                 "keywords": [], "misc": True}]


@pytest.fixture
def tree(tmp_path):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(_tree_rows(tmp_path), indent=2), encoding="utf-8")
    return path, ProjectStore(path)


def _fields_without_order(path: Path) -> dict:
    return {r["key"]: {k: v for k, v in r.items()} for r in read(path)}


def test_reorder_moves_a_top_level_project_before_another_and_changes_nothing_else(tree):
    path, store = tree
    before = _fields_without_order(path)
    store.reorder("c", "a")
    assert keys(path) == ["c", "a", "a1", "a1x", "a2", "b", "misc"]
    assert _fields_without_order(path) == before  # same rows: parents, paths and fields untouched


def test_reorder_with_no_target_moves_a_project_to_the_end_of_its_siblings(tree):
    path, store = tree
    store.reorder("a", None)
    assert keys(path) == ["b", "c", "a", "a1", "a1x", "a2", "misc"]


def test_reorder_carries_a_projects_whole_subtree(tree):
    path, store = tree
    store.reorder("a", "c")
    assert keys(path) == ["b", "a", "a1", "a1x", "a2", "c", "misc"]
    assert parent_of(path, "a1x") == "a1" and parent_of(path, "a1") == "a"


def test_reorder_among_sub_projects_keeps_them_under_their_parent(tree):
    path, store = tree
    store.reorder("a2", "a1")
    assert keys(path) == ["a", "a2", "a1", "a1x", "b", "c", "misc"]
    assert parent_of(path, "a2") == "a" and parent_of(path, "a1") == "a"


def test_reorder_a_sub_project_to_the_end_of_its_parents_children(tree):
    path, store = tree
    store.reorder("a1", None)  # a1 carries a1x with it, so the end is after a2
    assert keys(path) == ["a", "a2", "a1", "a1x", "b", "c", "misc"]


def test_dropping_onto_the_same_row_changes_nothing(tree):
    path, store = tree
    before = read(path)
    store.reorder("b", "b")
    assert read(path) == before


def test_misc_is_never_reordered(tree):
    path, store = tree
    before = read(path)
    with pytest.raises(ProjectError, match="Misc"):
        store.reorder("misc", "a")
    assert read(path) == before


def test_reordering_across_parents_is_refused_and_leaves_the_file_alone(tree):
    path, store = tree
    before = read(path)
    with pytest.raises(ProjectError, match="Edit"):
        store.reorder("a1", "b")  # a1 sits under a, b is top level
    with pytest.raises(ProjectError, match="Edit"):
        store.reorder("b", "a1")  # and the other way round
    with pytest.raises(ProjectError, match="Edit"):
        store.reorder("a2", "misc")
    assert read(path) == before


def test_reordering_an_unknown_project_or_onto_one_is_refused(tree):
    path, store = tree
    with pytest.raises(ProjectError, match="Couldn't find"):
        store.reorder("nope", "a")
    with pytest.raises(ProjectError, match="Couldn't find"):
        store.reorder("a", "nope")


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
