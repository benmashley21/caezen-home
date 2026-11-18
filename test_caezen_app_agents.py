"""Tests for the agent methods on the Caezen Home bridge (caezen_app_agents, mixed into caezen_app.Api).

The home folder and the project list are temp data; os.startfile is replaced, so nothing opens.
"""
import json

import pytest

import caezen_app_agents
from caezen_app import Api
from caezen_data import Project, Snapshot
from test_caezen_agents import _agent, _home, _project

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
    home = _home(short_tmp)
    wr = short_tmp / "GammaApp"
    _agent(wr / ".claude" / "agents" / "deployer.md", "deployer")
    _agent(wr / ".claude" / "agents" / "debugger.md", "debugger", "haiku")
    projects = [
        _project("gammaapp", wr, "GammaApp"),
        Project(key="misc", name="Misc", path="", color="#999999", misc=True),  # a group has no folder
        _project("bare", short_tmp / "bare", "Bare"),
    ]
    (short_tmp / "bare").mkdir()
    return short_tmp, home, projects


def test_get_agents_returns_the_setup_as_json(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).get_agents()

    assert data["ok"] is True
    assert data["lead"] == "opus"
    assert [a["name"] for a in data["global"]][:2] == ["debugger", "implementer"]
    assert [p["key"] for p in data["projects"]] == ["gammaapp"]
    json.dumps(data)  # must be JSON-serialisable for pywebview


def test_project_agents_lists_own_agents_marks_overrides_and_counts_global(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).project_agents("gammaapp")

    assert data["ok"] is True
    assert [a["name"] for a in data["agents"]] == ["debugger", "deployer"]
    assert {a["name"]: a["overrides_global"] for a in data["agents"]} == {"debugger": True, "deployer": False}
    assert data["global_count"] == 5


def test_project_agents_for_a_project_without_its_own_is_empty(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).project_agents("bare")

    assert data == {"ok": True, "message": "", "agents": [], "global_count": 5}


def test_project_agents_unknown_key_is_refused_without_raising(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).project_agents("nope")

    assert data["ok"] is False and data["agents"] == []


def test_get_data_gives_each_project_its_agent_count(world):
    tmp, home, projects = world

    by_key = {p["key"]: p for p in _api(tmp, home, projects).get_data()["projects"]}

    assert by_key["gammaapp"]["agent_count"] == 2
    assert by_key["bare"]["agent_count"] == 0
    assert by_key["misc"]["agent_count"] == 0


def test_open_agent_file_opens_a_file_the_scan_found(world, monkeypatch):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_agents.os, "startfile", lambda path: opened.append(path), raising=False)
    target = home / ".claude" / "agents" / "debugger.md"

    data = _api(tmp, home, projects).open_agent_file(str(target))

    assert data["ok"] is True
    assert opened == [str(target.resolve())]


def test_open_agent_file_opens_a_project_agent(world, monkeypatch):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_agents.os, "startfile", lambda path: opened.append(path), raising=False)
    target = tmp / "GammaApp" / ".claude" / "agents" / "deployer.md"

    assert _api(tmp, home, projects).open_agent_file(str(target))["ok"] is True
    assert opened == [str(target.resolve())]


@pytest.mark.parametrize("make", [
    lambda tmp, home: home / ".claude" / "settings.json",  # not an agent folder
    lambda tmp, home: home / ".claude" / "agents" / ".." / "settings.json",  # traversal out of the folder
    lambda tmp, home: home / ".claude" / "agents" / "notes.txt",  # not markdown
    lambda tmp, home: tmp / "GammaApp" / "CLAUDE.md",  # a project file, not an agent
])
def test_open_agent_file_refuses_anything_else(world, monkeypatch, make):
    tmp, home, projects = world
    (home / ".claude" / "agents" / "notes.txt").write_text("x", encoding="utf-8")
    opened = []
    monkeypatch.setattr(caezen_app_agents.os, "startfile", lambda path: opened.append(path), raising=False)

    data = _api(tmp, home, projects).open_agent_file(str(make(tmp, home)))

    assert data["ok"] is False and data["message"]
    assert opened == []


@pytest.mark.parametrize("bad", ["", "   ", None, 42])
def test_open_agent_file_refuses_a_missing_or_non_text_path(world, monkeypatch, bad):
    tmp, home, projects = world
    opened = []
    monkeypatch.setattr(caezen_app_agents.os, "startfile", lambda path: opened.append(path), raising=False)

    data = _api(tmp, home, projects).open_agent_file(bad)

    assert data["ok"] is False
    assert opened == []
