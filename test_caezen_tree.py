"""Tests for caezen_tree: parents, cycles, subtrees, rollups and the tree fields get_data reports.

Projects are stand-ins with just the attributes the tree code reads, so no file is touched.
"""
from types import SimpleNamespace as NS

import pytest

from caezen_tree import TreeError, ancestors, check_parent, children_of, descendants, rollup, tree_fields, validate


def P(key, parent="", path=None, archived=False):
    """A project stand-in. path="" makes a group; the default is a folder under C:\\Apps."""
    folder = f"C:\\Apps\\{key}" if path is None else path
    return NS(key=key, parent=parent, path=folder, archived=archived)


def chain(n: int) -> dict:
    """p0 at the top, each p(i) inside p(i-1): n levels deep."""
    return {f"p{i}": (f"p{i - 1}" if i else "") for i in range(n)}


# ----- the map of parents -----

def test_children_keep_list_order():
    parents = {"a": "", "b": "a", "c": "a", "d": "b"}
    assert children_of(parents) == {"a": ["b", "c"], "b": ["d"]}


def test_descendants_go_all_the_way_down():
    assert descendants(chain(30), "p0") == {f"p{i}" for i in range(1, 30)}
    assert descendants(chain(30), "p28") == {"p29"}
    assert descendants(chain(30), "p29") == set()


def test_ancestors_run_from_the_parent_up_to_the_top():
    assert ancestors({"a": "", "b": "a", "c": "b"}, "c") == ["b", "a"]
    assert ancestors({"a": ""}, "a") == []


def test_ancestors_stop_when_the_parents_loop_in_bad_data():
    assert ancestors({"a": "b", "b": "a"}, "a") == ["b"]


# ----- parent checks used by add and move -----

def test_top_level_is_always_allowed():
    check_parent({"a": ""}, set(), "b", "")


def test_nesting_is_allowed_at_any_depth():
    parents = chain(40)
    check_parent(parents, set(), "new", "p39")
    assert len(ancestors(parents, "p39")) == 39


@pytest.mark.parametrize("parents, misc, key, parent", [
    ({"a": ""}, set(), "b", "nope"),              # parent must exist
    ({"a": ""}, set(), "a", "a"),                 # nothing inside itself
    ({"a": "", "b": "a"}, set(), "a", "b"),       # nothing inside its own child
    (chain(5), set(), "p0", "p4"),                # nor inside any deeper descendant
    ({"m": "", "x": ""}, {"m"}, "x", "m"),        # Misc can't have sub-projects
    ({"m": "", "x": ""}, {"m"}, "m", "x"),        # Misc can't be moved under a project
])
def test_bad_parents_are_refused(parents, misc, key, parent):
    with pytest.raises(TreeError):
        check_parent(parents, misc, key, parent)


# ----- whole-file checks at load time -----

def test_a_sound_tree_passes_validation():
    validate({"m": "", "a": "", "b": "a", "c": "b"}, {"m"})


@pytest.mark.parametrize("parents, misc", [
    ({"a": "ghost"}, set()),                 # dangling parent
    ({"a": "b", "b": "a"}, set()),           # cycle
    ({"a": "a"}, set()),                     # self loop
    ({"m": "", "a": "m"}, {"m"}),            # a child of Misc
    ({"m": "a", "a": ""}, {"m"}),            # Misc itself inside a project
])
def test_a_broken_tree_fails_validation(parents, misc):
    with pytest.raises(TreeError):
        validate(parents, misc)


# ----- rollups and get_data fields -----

def test_rollup_adds_each_projects_own_count_to_its_descendants():
    parents = {"a": "", "b": "a", "c": "b"}
    assert rollup(parents, {"a": 2, "b": 3, "c": 1}) == {"a": 6, "b": 4, "c": 1}


def test_tree_fields_report_depth_children_group_and_rolled_up_totals():
    projects = [P("root"), P("kid", "root"), P("grand", "kid", path=""), P("misc")]
    fields = tree_fields(projects, {"grand": 2, "kid": 1, "root": 1}, {"grand": 4, "kid": 1, "root": 0})
    assert fields["root"] == {"parent": "", "children": ["kid"], "depth": 0, "is_group": False,
                              "hidden": False, "local_only": False, "total_chats": 4, "total_memory": 5}
    assert fields["grand"]["depth"] == 2
    assert fields["grand"]["is_group"] is True
    assert fields["grand"]["total_chats"] == 2
    assert fields["kid"]["children"] == ["grand"]
    assert fields["misc"]["total_chats"] == 0


def test_archiving_a_project_hides_its_whole_subtree_without_touching_their_flags():
    projects = [P("root", archived=True), P("kid", "root"), P("grand", "kid"), P("other")]
    fields = tree_fields(projects, {}, {})
    assert [fields[k]["hidden"] for k in ("root", "kid", "grand", "other")] == [True, True, True, False]
    assert projects[1].archived is False  # the child's own flag is not rewritten


def test_unarchiving_the_root_brings_the_subtree_back():
    projects = [P("root", archived=False), P("kid", "root", archived=True), P("grand", "kid")]
    fields = tree_fields(projects, {}, {})
    assert fields["root"]["hidden"] is False
    assert fields["kid"]["hidden"] is True  # its own archive still applies
    projects[1].archived = False
    assert tree_fields(projects, {}, {})["grand"]["hidden"] is False
