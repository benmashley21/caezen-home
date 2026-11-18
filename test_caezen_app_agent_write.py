"""Tests for the agent write methods on the Caezen Home bridge (caezen_app_agent_write, mixed into caezen_app.Api).

Everything happens in a throwaway home folder. Refusals come back as ok: false with a reason and never raise.
"""
import json

import pytest

from caezen_agents import file_stamp, global_dir
from caezen_app import Api
from caezen_data import Project, Snapshot
from test_caezen_agents import _agent, _home, _project
from test_caezen_app_agents import NOW

GLOBAL_NAMES = ["debugger", "implementer", "reviewer", "scout", "test-runner"]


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


def _spec(**over) -> dict:
    spec = {"name": "reviewer-two", "description": "Reviews a diff.", "rungs": None, "model": "haiku",
            "effort": "", "tools": None, "body": "Review the diff.", "project_key": "", "original": "", "stamp": ""}
    spec.update(over)
    return spec


def _script(home):
    return home / ".claude" / "scripts" / "set-tier.ps1"


@pytest.fixture
def world(short_tmp):
    home = _home(short_tmp)
    wr = short_tmp / "GammaApp"
    _agent(wr / ".claude" / "agents" / "deployer.md", "deployer")
    (short_tmp / "bare").mkdir()
    projects = [
        _project("gammaapp", wr, "GammaApp"),
        Project(key="misc", name="Misc", path="", color="#999999", misc=True),
        _project("bare", short_tmp / "bare", "Bare"),
    ]
    return short_tmp, home, projects


def test_save_a_new_global_agent_returns_the_refreshed_page_and_a_toast(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent(_spec())

    assert data["ok"] is True
    assert data["message"] == "Saved reviewer-two. New chats use it straight away."
    assert "reviewer-two" in [a["name"] for a in data["agents"]["global"]]
    assert "data" in data and "projects" in data["data"]
    assert (global_dir(home) / "reviewer-two.md").is_file()
    json.dumps(data)  # must be JSON-serialisable for pywebview


def test_save_following_the_tier_writes_the_resolved_model(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent(_spec(rungs=2))

    assert data["ok"] is True
    by_name = {a["name"]: a for a in data["agents"]["global"]}
    assert by_name["reviewer-two"]["model"] == "haiku"  # opus lead, two rungs down
    assert by_name["reviewer-two"]["drift"] is False


def test_save_into_a_project_creates_its_agents_folder(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent(_spec(name="helper", project_key="bare"))

    assert data["ok"] is True
    assert (tmp / "bare" / ".claude" / "agents" / "helper.md").is_file()


def test_save_into_an_unknown_project_or_a_group_is_refused(world):
    tmp, home, projects = world
    api = _api(tmp, home, projects)

    unknown = api.save_agent(_spec(project_key="nope"))
    group = api.save_agent(_spec(project_key="misc"))

    assert unknown["ok"] is False and "Couldn't find that project" in unknown["message"]
    assert group["ok"] is False
    assert not (home / ".claude" / "agents" / "reviewer-two.md").exists()


def test_save_of_a_project_agent_that_follows_the_tier_is_refused(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent(_spec(name="helper", project_key="gammaapp", rungs=1))

    assert data["ok"] is False and "global" in data["message"]


def test_save_with_a_non_dict_spec_does_not_raise(world):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent("oops")

    assert data == {"ok": False, "message": "The agent could not be read, so nothing was saved."}


def test_edit_a_project_agent_with_the_current_stamp_saves_it(world):
    tmp, home, projects = world
    path = tmp / "GammaApp" / ".claude" / "agents" / "deployer.md"

    data = _api(tmp, home, projects).save_agent(_spec(
        name="deployer", description="Deploys GammaApp.", project_key="gammaapp", original=str(path),
        stamp=file_stamp(path)))

    assert data["ok"] is True
    assert "description: Deploys GammaApp." in path.read_text(encoding="utf-8")
    assert data["data"]["projects"]  # the project's agent count is refreshed for the tab


def test_edit_with_a_stale_stamp_is_refused_and_the_file_is_kept(world):
    tmp, home, projects = world
    path = tmp / "GammaApp" / ".claude" / "agents" / "deployer.md"
    before = path.read_bytes()

    data = _api(tmp, home, projects).save_agent(_spec(
        name="deployer", project_key="gammaapp", original=str(path), stamp="0" * 64))

    assert data["ok"] is False and "changed elsewhere" in data["message"]
    assert path.read_bytes() == before


def test_rename_a_global_agent_moves_its_file_and_its_role(world):
    tmp, home, projects = world
    original = global_dir(home) / "reviewer.md"

    data = _api(tmp, home, projects).save_agent(_spec(
        name="critic", rungs=1, original=str(original), stamp=file_stamp(original)))

    assert data["ok"] is True
    assert not original.exists() and (global_dir(home) / "critic.md").is_file()
    assert '"critic"' in _script(home).read_text(encoding="utf-8")


def _plugin(home, tmp):
    claude = home / ".claude"
    install = tmp / "cache" / "superpowers" / "7.0.2"
    _agent(install / "agents" / "plug.md", "plug")
    (claude / "plugins").mkdir(exist_ok=True)
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
        "superpowers@market": [{"installPath": str(install)}]}}), encoding="utf-8")
    (claude / "settings.json").write_text(json.dumps({"model": "opus", "enabledPlugins": {
        "superpowers@market": True}}), encoding="utf-8")
    return install / "agents" / "plug.md"


def test_a_plugin_agent_cannot_be_edited_or_deleted(world):
    tmp, home, projects = world
    plugin_file = _plugin(home, tmp)
    before = plugin_file.read_bytes()
    api = _api(tmp, home, projects)

    edit = api.save_agent(_spec(name="plug", original=str(plugin_file), stamp=file_stamp(plugin_file)))
    delete = api.delete_agent(str(plugin_file), file_stamp(plugin_file))

    assert edit["ok"] is False and "Plugin agents are managed by their plugin" in edit["message"]
    assert delete["ok"] is False and "Plugin agents are managed by their plugin" in delete["message"]
    assert plugin_file.read_bytes() == before


@pytest.mark.parametrize("make", [
    lambda tmp, home: home / ".claude" / "settings.json",
    lambda tmp, home: tmp / "GammaApp" / "CLAUDE.md",
    lambda tmp, home: global_dir(home) / ".." / "settings.json",
])
def test_a_file_that_is_not_an_agent_is_refused_for_edit_and_delete(world, make):
    tmp, home, projects = world
    (tmp / "GammaApp" / "CLAUDE.md").write_text("rules", encoding="utf-8")
    target = make(tmp, home)
    before = target.read_bytes()
    api = _api(tmp, home, projects)

    edit = api.save_agent(_spec(original=str(target), stamp=file_stamp(target)))
    delete = api.delete_agent(str(target), file_stamp(target))

    assert edit["ok"] is False and "nothing was changed" in edit["message"]
    assert delete["ok"] is False and "nothing was changed" in delete["message"]
    assert target.read_bytes() == before


@pytest.mark.parametrize("bad", ["", None, 42])
def test_delete_with_a_missing_or_non_text_path_is_refused_without_raising(world, bad):
    tmp, home, projects = world

    data = _api(tmp, home, projects).delete_agent(bad, "x")

    assert data["ok"] is False and data["message"]


@pytest.mark.parametrize("bad", [42, "   "])
def test_edit_with_a_non_text_or_blank_original_is_refused_without_creating_anything(world, bad):
    tmp, home, projects = world

    data = _api(tmp, home, projects).save_agent(_spec(original=bad, stamp="x"))

    assert data["ok"] is False
    assert not (global_dir(home) / "reviewer-two.md").exists()


def test_delete_a_global_agent_moves_it_to_backups_and_drops_its_role(world):
    tmp, home, projects = world
    path = global_dir(home) / "reviewer.md"

    data = _api(tmp, home, projects).delete_agent(str(path), file_stamp(path))

    assert data["ok"] is True
    assert data["message"] == "Moved reviewer.md to your backups folder."
    assert not path.exists()
    assert "reviewer" not in [a["name"] for a in data["agents"]["global"]]
    assert '"reviewer"' not in _script(home).read_text(encoding="utf-8")


def test_delete_with_a_stale_stamp_is_refused(world):
    tmp, home, projects = world
    path = global_dir(home) / "reviewer.md"

    data = _api(tmp, home, projects).delete_agent(str(path), "0" * 64)

    assert data["ok"] is False and "changed elsewhere" in data["message"]
    assert path.is_file()


def test_delete_a_project_agent_leaves_the_global_script_alone(world):
    tmp, home, projects = world
    path = tmp / "GammaApp" / ".claude" / "agents" / "deployer.md"
    before = _script(home).read_bytes()

    data = _api(tmp, home, projects).delete_agent(str(path), file_stamp(path))

    assert data["ok"] is True and not path.exists()
    assert _script(home).read_bytes() == before
    assert data["data"]["projects"]
