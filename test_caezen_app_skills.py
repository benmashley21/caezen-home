"""Tests for the skills methods on the Caezen Home bridge (caezen_app_skills, mixed into caezen_app.Api).

The home folder and the project list are temp data; os.startfile is replaced, so nothing opens.
"""
import json

import pytest

import caezen_app_skills
from caezen_app import Api
from caezen_data import Project, Snapshot
from test_caezen_skills import _project, _skill

NOW = 1_763_380_800_000  # 2025-11-17, any fixed time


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
    _skill(home / ".claude" / "skills" / "park", "park")
    wr = short_tmp / "GammaApp"
    _skill(wr / ".claude" / "skills" / "deploy", "deploy")
    _skill(wr / ".claude" / "skills" / "audit", "audit")
    (short_tmp / "bare").mkdir()
    projects = [
        _project("gammaapp", wr, "GammaApp"),
        Project(key="misc", name="Misc", path="", color="#999999", misc=True),  # a group has no folder
        _project("bare", short_tmp / "bare", "Bare"),
    ]
    return short_tmp, home, projects


def test_get_skills_returns_every_group_as_json(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).get_skills()

    assert data["ok"] is True
    assert [c["invoke"] for c in data["yours"]] == ["/park"]
    assert [p["key"] for p in data["projects"]] == ["gammaapp"]
    assert data["claude_ai"] == [] and data["plugins"] == []
    json.dumps(data)  # must be JSON-serialisable for pywebview


def test_project_skills_lists_the_projects_own_skills(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).project_skills("gammaapp")

    assert data["ok"] is True
    assert [c["name"] for c in data["skills"]] == ["audit", "deploy"]
    assert _api(tmp, home, projects).project_skills("bare") == {"ok": True, "message": "", "skills": []}


def test_project_skills_unknown_key_is_refused_without_raising(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).project_skills("nope")

    assert data["ok"] is False and data["skills"] == []


def test_get_data_gives_each_project_its_skill_count(world):
    tmp, home, projects = world

    by_key = {p["key"]: p for p in _api(tmp, home, projects).get_data()["projects"]}

    assert by_key["gammaapp"]["skill_count"] == 2
    assert by_key["bare"]["skill_count"] == 0
    assert by_key["misc"]["skill_count"] == 0


def test_open_skill_file_opens_a_skill_from_your_folder_and_from_a_project(world, monkeypatch):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_skills.os, "startfile", lambda path: opened.append(path), raising=False)
    mine = home / ".claude" / "skills" / "park" / "SKILL.md"
    theirs = tmp / "GammaApp" / ".claude" / "skills" / "deploy" / "SKILL.md"

    api = _api(tmp, home, projects)

    assert api.open_skill_file(str(mine))["ok"] is True
    assert api.open_skill_file(str(theirs))["ok"] is True
    assert opened == [str(mine.resolve()), str(theirs.resolve())]


def test_open_skill_file_opens_a_command_file_from_a_commands_folder_only(world, monkeypatch):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_skills.os, "startfile", lambda path: opened.append(path), raising=False)
    command = home / ".claude" / "commands" / "go.md"
    command.parent.mkdir(parents=True)
    command.write_text("Go.", encoding="utf-8")
    stray = home / ".claude" / "agents" / "scout.md"
    stray.parent.mkdir(parents=True)
    stray.write_text("x", encoding="utf-8")
    api = _api(tmp, home, projects)

    assert api.open_skill_file(str(command))["ok"] is True
    assert api.open_skill_file(str(stray))["ok"] is False
    assert opened == [str(command.resolve())]


@pytest.mark.parametrize("make", [
    lambda tmp, home: home / ".claude" / "settings.json",  # not a skill folder
    lambda tmp, home: home / ".claude" / "skills" / "park" / ".." / ".." / "settings.json",  # traversal out
    lambda tmp, home: home / ".claude" / "skills" / "park" / "notes.md",  # not named SKILL.md
    lambda tmp, home: tmp / "GammaApp" / "CLAUDE.md",  # a project file, not a skill
])
def test_open_skill_file_refuses_anything_else(world, monkeypatch, make):
    tmp, home, projects = world
    (home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    (home / ".claude" / "skills" / "park" / "notes.md").write_text("x", encoding="utf-8")
    (tmp / "GammaApp" / "CLAUDE.md").write_text("x", encoding="utf-8")
    opened = []
    monkeypatch.setattr(caezen_app_skills.os, "startfile", lambda path: opened.append(path), raising=False)

    data = _api(tmp, home, projects).open_skill_file(str(make(tmp, home)))

    assert data["ok"] is False and data["message"]
    assert opened == []


@pytest.mark.parametrize("bad", ["", "   ", None, 42])
def test_open_skill_file_refuses_a_missing_or_non_text_path(world, monkeypatch, bad):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_skills.os, "startfile", lambda path: opened.append(path), raising=False)

    data = _api(tmp, home, projects).open_skill_file(bad)

    assert data["ok"] is False
    assert opened == []
