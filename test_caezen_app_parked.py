"""Tests for the parked methods on the Caezen Home bridge (caezen_app_parked, mixed into caezen_app.Api).

The home folder and the project list are temp data; os.startfile is replaced, so nothing opens. All names are invented.
"""
import json
from dataclasses import replace

import pytest

import caezen_app_parked
from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_memory import encode
from test_caezen_parked import FULL, _note
from test_caezen_skills import _project

NOW = 1_763_380_800_000


def _api(tmp, home, projects):
    return Api(
        snapshot_loader=lambda: Snapshot(),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        chat_state_path=tmp / "chat-state.json",
        now_ms=lambda: NOW,
        memory_root=tmp / "projects",
        home_dir=home,
    )


@pytest.fixture
def world(short_tmp):
    home = short_tmp / "home"
    folder = short_tmp / "AcmePortal"
    folder.mkdir()
    note = _note(home, encode(folder), "park-invoices.md", FULL)
    return short_tmp, home, [_project("acme", folder, "Acme Portal")], note


def test_get_parked_names_the_project_and_is_json(world):
    tmp, home, projects, _ = world

    data = _api(tmp, home, projects).get_parked()

    assert data["ok"] is True
    assert [(i["project"], i["thread"]) for i in data["items"]] == [("Acme Portal", "Invoice export")]
    assert data["waiting_on"] == ["Alex", "Acme billing system"]
    json.dumps(data)


def test_get_parked_with_nothing_parked(short_tmp):
    data = _api(short_tmp, short_tmp / "home", []).get_parked()

    assert data == {"ok": True, "message": "", "items": [], "waiting_on": []}


def test_open_parked_note_opens_a_listed_note(world, monkeypatch):
    tmp, home, projects, note = world
    opened = []
    monkeypatch.setattr(caezen_app_parked.os, "startfile", opened.append, raising=False)

    result = _api(tmp, home, projects).open_parked_note(str(note))

    assert result["ok"] is True and opened == [str(note.resolve())]


@pytest.mark.parametrize("bad", ["", "..\\x\\park-a.md", "C:\\Windows\\win.ini", "\\\\?\\C:\\x\\park-a.md", "a\0b"])
def test_open_parked_note_refuses_anything_else(world, monkeypatch, bad):
    tmp, home, projects, _ = world
    opened = []
    monkeypatch.setattr(caezen_app_parked.os, "startfile", opened.append, raising=False)

    result = _api(tmp, home, projects).open_parked_note(bad)

    assert result["ok"] is False and opened == []


def test_open_parked_note_refuses_a_non_string(world):
    tmp, home, projects, _ = world

    assert _api(tmp, home, projects).open_parked_note(None)["ok"] is False


def _tree(short_tmp, rows):
    """rows: (key, name, parent); each gets a folder with one note. Returns (home, projects)."""
    home, projects = short_tmp / "home", []
    for key, name, parent in rows:
        folder = short_tmp / key
        folder.mkdir()
        _note(home, encode(folder), "park-x.md", FULL)
        projects.append(Project(key=key, name=name, path=str(folder), color="#0062cc", parent=parent))
    return home, projects


def _paths(api):
    return {i["project"]: i["project_path"] for i in api.get_parked()["items"]}


def test_breadcrumb_follows_nested_projects_and_ignores_unmatched_folders(short_tmp):
    home, projects = _tree(short_tmp, [("clients", "Clients", ""), ("acme", "Acme", "clients"), ("portal", "Portal", "acme"), ("solo", "Solo", "")])
    _note(home, "C--Apps-Stray", "park-y.md", FULL)
    api = _api(short_tmp, home, projects)

    data = api.get_parked()

    assert _paths(api) == {
        "Clients": ["Clients"], "Acme": ["Clients", "Acme"], "Portal": ["Clients", "Acme", "Portal"], "Solo": ["Solo"], "Stray": ["Stray"]}
    assert [i["project"] for i in data["items"]] == ["Clients", "Acme", "Portal", "Solo", "Stray"]
    json.dumps(data)


def test_a_missing_parent_stops_the_trail(short_tmp):
    home, projects = _tree(short_tmp, [("kid", "Kid", "gone")])

    assert _paths(_api(short_tmp, home, projects)) == {"Kid": ["Kid"]}


def test_a_parent_cycle_stops_instead_of_looping(short_tmp):
    home, projects = _tree(short_tmp, [("a", "Aa", "b"), ("b", "Bb", "a"), ("c", "Cc", "c")])

    assert _paths(_api(short_tmp, home, projects)) == {"Aa": ["Bb", "Aa"], "Bb": ["Aa", "Bb"], "Cc": ["Cc"]}


def test_reparenting_between_loads_shows_the_new_place(short_tmp):
    home, projects = _tree(short_tmp, [("one", "One", ""), ("two", "Two", ""), ("kid", "Kid", "one")])
    current = {"rows": projects}
    api = Api(snapshot_loader=lambda: Snapshot(), projects_loader=lambda: current["rows"], assign_path=short_tmp / "assign.json",
              chat_state_path=short_tmp / "chat-state.json", now_ms=lambda: NOW, memory_root=short_tmp / "projects", home_dir=home)
    assert _paths(api)["Kid"] == ["One", "Kid"]

    current["rows"] = [replace(p, parent="two") if p.key == "kid" else p for p in projects]
    api._reload()  # what the app does after a move or an edit

    assert _paths(api)["Kid"] == ["Two", "Kid"]


def test_items_carry_the_key_of_the_project_they_belong_to(short_tmp):
    home, projects = _tree(short_tmp, [("acme", "Acme", ""), ("portal", "Portal", "acme")])
    _note(home, "C--Apps-Stray", "park-y.md", FULL)

    keys = {i["project"]: i["project_key"] for i in _api(short_tmp, home, projects).get_parked()["items"]}

    assert keys == {"Acme": "acme", "Portal": "portal", "Stray": ""}


def test_get_parked_for_gives_own_notes_first_then_sub_projects_at_any_depth(short_tmp):
    home, projects = _tree(short_tmp, [("clients", "Clients", ""), ("acme", "Acme", "clients"), ("portal", "Portal", "acme"), ("solo", "Solo", "")])
    _note(home, "C--Apps-Stray", "park-y.md", FULL)
    api = _api(short_tmp, home, projects)

    data = api.get_parked_for("clients")

    assert [(i["project"], i["own"]) for i in data["items"]] == [("Clients", True), ("Acme", False), ("Portal", False)]
    assert data["items"][2]["project_path"] == ["Clients", "Acme", "Portal"]
    assert [i["project"] for i in api.get_parked_for("acme")["items"]] == ["Acme", "Portal"]
    assert [(i["project"], i["own"]) for i in api.get_parked_for("portal")["items"]] == [("Portal", True)]
    json.dumps(data)


def test_get_parked_for_a_project_with_nothing_parked_or_an_unknown_key_is_empty(short_tmp):
    home, projects = _tree(short_tmp, [("acme", "Acme", "")])
    empty = short_tmp / "empty"
    empty.mkdir()
    projects.append(Project(key="empty", name="Empty", path=str(empty), color="#0062cc", parent=""))
    api = _api(short_tmp, home, projects)

    for key in ("empty", "nobody", "", None):
        assert api.get_parked_for(key) == {"ok": True, "message": "", "items": []}


def test_get_parked_for_leaves_other_projects_and_unmatched_notes_out(short_tmp):
    home, projects = _tree(short_tmp, [("acme", "Acme", ""), ("other", "Other", "")])
    _note(home, "C--Apps-Stray", "park-y.md", FULL)

    assert [i["project"] for i in _api(short_tmp, home, projects).get_parked_for("acme")["items"]] == ["Acme"]
