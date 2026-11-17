"""Tests for the bridge with sub-projects: get_data's tree fields, groups, nested add/edit, archive, and totals.

The projects live in a real temp projects.json, so edits round-trip through the store. Git is faked
with the same FakeProcess as test_caezen_git, and no process is started.
"""
import json
from datetime import datetime

import pytest

from caezen_app import Api
from caezen_data import Chat, Snapshot, load_projects
from caezen_git import GitCache
from caezen_projects import ProjectStore
from test_caezen_git import FakeProcess

NOW = int(datetime(2026, 11, 16, 15, 0).timestamp() * 1000)
MIN = 60_000
GROUP_MSG = "This group has no folder — add one in Edit"


def tree_rows(tmp):
    apps = tmp / "Apps"
    return [
        {"key": "grp", "name": "GRP", "path": "", "color": "#5b96ad", "keywords": ["grp"]},
        {"key": "zeta", "name": "ZETA", "path": str(apps / "ZETA"), "color": "#3fa58a", "keywords": [], "parent": "grp"},
        {"key": "beta", "name": "Beta", "path": str(apps / "Beta"), "color": "#3d8bfd", "keywords": [], "parent": "zeta"},
        {"key": "wlm", "name": "WLM", "path": str(apps / "WLM"), "color": "#c9a24a", "keywords": [], "parent": "grp"},
        {"key": "delta", "name": "DELTA", "path": str(apps / "WLM" / "DELTA"), "color": "#8b7fe0", "keywords": [], "parent": "wlm"},
        {"key": "alphaapp", "name": "AlphaApp", "path": str(apps / "AlphaApp"), "color": "#8b7fe0", "keywords": []},
        {"key": "misc", "name": "Misc", "path": str(tmp / "Misc"), "color": "#8a94a6", "keywords": [], "misc": True},
    ]


def chats_for(tmp):
    apps = tmp / "Apps"
    return [
        Chat("c1", "DELTA notes", NOW - MIN, 3, str(apps / "WLM" / "DELTA" / "src")),
        Chat("c2", "WLM notes", NOW - 2 * MIN, 2, str(apps / "WLM" / "notes")),
        Chat("c3", "Beta run", NOW - 3 * MIN, 5, str(apps / "Beta")),
        Chat("c4", "laptop fan", NOW - 4 * MIN, 1, str(tmp)),
    ]


class Tree:
    """An Api over tree_rows (or rows given), recording every process it would start."""

    def __init__(self, tmp, rows=None, git=None, terms=None):
        self.tmp = tmp
        apps = tmp / "Apps"
        for folder in ("ZETA", "Beta", "WLM/DELTA", "AlphaApp", "New Thing", "GRP Folder"):
            (apps / folder).mkdir(parents=True, exist_ok=True)
        (tmp / "Misc").mkdir(exist_ok=True)
        self.path = tmp / "projects.json"
        self.path.write_text(json.dumps(rows if rows is not None else tree_rows(tmp), indent=2), encoding="utf-8")
        self.spawned = []
        chats = chats_for(tmp)
        self.api = Api(
            snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, errors=[]),
            projects_loader=lambda: load_projects(self.path),
            assign_path=tmp / "assign.json",
            spawn=lambda argv, cwd=None: self.spawned.append(argv),
            now_ms=lambda: NOW,
            store=ProjectStore(self.path),
            apps_root=apps,
            memory_root=tmp / "claude-projects",
            home_dir=tmp,
            terms=terms,
            git=git,
        )


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def project(data, key):
    return next(p for p in data["projects"] if p["key"] == key)


def chat(data, cid):
    return next(c for c in data["chats"] if c["id"] == cid)


# ----- get_data: the tree -----

def test_get_data_reports_depth_children_groups_and_rolled_up_totals(tree):
    data = tree.api.get_data()

    grp = project(data, "grp")
    assert grp["parent"] == "" and grp["depth"] == 0 and grp["path"] == ""
    assert grp["children"] == ["zeta", "wlm"] and grp["is_group"] is True
    assert grp["total_chats"] == 3 and grp["git"] == {"is_repo": False}
    assert project(data, "delta")["parent"] == "wlm" and project(data, "delta")["depth"] == 2
    assert project(data, "delta")["is_group"] is False and project(data, "delta")["total_chats"] == 1
    assert project(data, "wlm")["total_chats"] == 2
    assert project(data, "zeta")["total_chats"] == 1 and project(data, "beta")["depth"] == 2


def test_a_chat_goes_to_the_deepest_project_on_its_folder(tree):
    data = tree.api.get_data()

    assert chat(data, "c1")["project"] == "delta"
    assert chat(data, "c2")["project"] == "wlm"
    assert chat(data, "c3")["project"] == "beta"
    assert chat(data, "c4")["project"] == "misc"


def test_a_projects_json_from_before_nesting_loads_flat_with_no_tree(tmp_path):
    rows = [
        {"key": "alphaapp", "name": "AlphaApp", "path": str(tmp_path / "Apps" / "AlphaApp"), "color": "#8b7fe0", "keywords": []},
        {"key": "misc", "name": "Misc", "path": str(tmp_path / "Misc"), "color": "#8a94a6", "keywords": [], "misc": True},
    ]
    data = Tree(tmp_path, rows).api.get_data()

    for p in data["projects"]:
        assert (p["parent"], p["children"], p["depth"], p["is_group"], p["hidden"]) == ("", [], 0, False, False)
    assert project(data, "alphaapp")["total_chats"] == 0
    assert project(data, "misc")["total_chats"] == 4  # nothing sits on a folder, so every chat is Misc's


def test_a_broken_tree_in_projects_json_gives_the_message_not_a_guess(tmp_path):
    rows = tree_rows(tmp_path)
    rows[1]["parent"] = "ghost"
    data = Tree(tmp_path, rows).api.get_data()

    assert data["ok"] is False and "projects.json is invalid" in data["message"]


# ----- groups -----

def test_a_group_refuses_the_actions_that_need_a_folder(tree):
    assert tree.api.new_chat("grp") == {"ok": False, "message": GROUP_MSG}
    assert tree.api.open_folder("grp") == {"ok": False, "message": GROUP_MSG}
    assert tree.api.open_memory_folder("grp") == {"ok": False, "message": GROUP_MSG}
    assert tree.spawned == []


def test_a_group_refuses_a_new_terminal_chat(tmp_path):
    tree = Tree(tmp_path, terms=object())  # any terminal manager: the group check comes first

    assert tree.api.term_open("new", "grp") == {"ok": False, "message": GROUP_MSG}


def test_a_group_reads_as_empty_memory_and_no_repository_without_touching_git(tmp_path):
    fake = FakeProcess()
    tree = Tree(tmp_path, git=GitCache(which=fake.which, run=fake.run))

    assert tree.api.project_memory("grp") == {"ok": True, "dir": "", "index_md": "", "files": [],
                                              "claude_md": []}
    assert tree.api.project_git("grp") == {"ok": True, "message": "", "git": {"is_repo": False}}
    tree.api.get_data()
    tree.api._git.wait()
    assert all(call[2] != "" for call in fake.calls if call[0] == "git")  # no git run for the empty folder


def test_a_folder_inside_a_group_still_opens_its_chats(tree):
    reply = tree.api.new_chat("delta")

    assert reply["ok"] is True
    assert tree.spawned and tree.spawned[0][0] == "wt.exe"


# ----- nested add and edit -----

def test_add_a_sub_project_from_a_project_page_puts_it_inside_that_project(tree):
    reply = tree.api.add_project("Beta 2", str(tree.tmp / "Apps" / "New Thing"), "#3d8bfd", "", parent="zeta")

    assert reply["ok"] is True and reply["key"] == "beta-2"
    added = project(reply["data"], "beta-2")
    assert added["parent"] == "zeta" and added["depth"] == 2
    assert project(reply["data"], "zeta")["children"] == ["beta", "beta-2"]


def test_add_a_group_with_no_folder_says_so(tree):
    reply = tree.api.add_project("Ash Group", "", "#3fa58a", "", False, False, "")

    assert reply["ok"] is True
    assert reply["message"] == "Added Ash Group as a group with no folder"
    assert project(reply["data"], reply["key"])["is_group"] is True


def test_add_under_an_unknown_parent_is_refused_with_a_message(tree):
    reply = tree.api.add_project("X", str(tree.tmp / "Apps" / "New Thing"), "#3d8bfd", "", parent="ghost")

    assert reply["ok"] is False and "Couldn't find that parent" in reply["message"]


def test_edit_moves_a_subtree_and_refuses_a_move_into_its_own_subtree(tree):
    refused = tree.api.edit_project("grp", {"parent": "beta"})
    assert refused["ok"] is False and "can't be moved inside" in refused["message"]

    moved = tree.api.edit_project("zeta", {"parent": "wlm"})
    assert moved["ok"] is True
    data = moved["data"]
    assert project(data, "zeta")["parent"] == "wlm" and project(data, "beta")["parent"] == "zeta"
    assert project(data, "wlm")["children"] == ["delta", "zeta"]
    assert project(data, "grp")["children"] == ["wlm"]


def test_edit_can_give_a_group_a_folder(tree):
    reply = tree.api.edit_project("grp", {"path": str(tree.tmp / "Apps" / "GRP Folder")})

    assert reply["ok"] is True and project(reply["data"], "grp")["is_group"] is False


# ----- archive -----

def test_archiving_a_project_hides_its_subtree_and_unarchiving_brings_it_back(tree):
    data = tree.api.set_archived("zeta", True)["data"]

    assert project(data, "zeta")["archived"] is True and project(data, "zeta")["hidden"] is True
    assert project(data, "beta")["hidden"] is True and project(data, "beta")["archived"] is False
    assert project(data, "wlm")["hidden"] is False and project(data, "grp")["hidden"] is False
    assert project(tree.api.set_archived("zeta", False)["data"], "beta")["hidden"] is False


def test_misc_still_cannot_be_archived_or_nested(tree):
    assert tree.api.set_archived("misc", True)["ok"] is False
    reply = tree.api.edit_project("misc", {"parent": "grp"})
    assert reply["ok"] is False and "Misc stays at the top level" in reply["message"]
