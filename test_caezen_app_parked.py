"""Tests for the parked methods on the Caezen Home bridge (caezen_app_parked, mixed into caezen_app.Api).

The home folder and the project list are temp data; os.startfile is replaced, so nothing opens. All names are invented.
"""
import json

import pytest

import caezen_app_parked
from caezen_app import Api
from caezen_data import Snapshot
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
