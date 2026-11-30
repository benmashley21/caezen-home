"""Tests for the skill and plugin switches: caezen_skill_switch, the state fields caezen_skills adds to each card, and
the set_skill_on / set_plugin_on bridge methods. Every home and project is a throwaway folder; names are invented.
"""
import json

import pytest

from caezen_skill_switch import SwitchError, effective_overrides, set_plugin, set_skill
from caezen_skills import collect, plugin_sources
from test_caezen_app_skills import _api
from test_caezen_skills import _installed_plugin, _project, _skill, _synced_plugin


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _user(home, data=None, raw=None):
    path = home / ".claude" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return path


def _backups(home):
    folder = home / ".claude" / "caezen" / "backups" / "skills"
    return sorted(folder.iterdir()) if folder.exists() else []


# ----- your skills -----


def test_off_then_on_round_trips_and_removes_the_empty_object(tmp_path):
    path = _user(tmp_path, {"model": "opus", "skillOverrides": {}})
    path.write_text(json.dumps({"model": "opus"}), encoding="utf-8")

    state = set_skill(tmp_path, "park", False)

    assert _read(path) == {"model": "opus", "skillOverrides": {"park": "off"}}
    assert state["state"] == "off" and state["switch"] == "own"
    assert set_skill(tmp_path, "park", True)["state"] == "on"
    assert _read(path) == {"model": "opus"}


def test_turning_on_keeps_the_other_overrides(tmp_path):
    path = _user(tmp_path, {"skillOverrides": {"a": "off", "b": "name-only"}})

    set_skill(tmp_path, "a", True)

    assert _read(path) == {"skillOverrides": {"b": "name-only"}}


def test_a_partly_on_skill_shows_its_label_and_turns_off(tmp_path):
    path = _user(tmp_path, {"skillOverrides": {"a": "name-only", "b": "user-invocable-only"}})

    _skill(tmp_path / ".claude" / "skills" / "a", "a")
    _skill(tmp_path / ".claude" / "skills" / "b", "b")
    shown = {c["name"]: c for c in collect(tmp_path, [])["yours"]}

    assert (shown["a"]["state"], shown["a"]["state_label"]) == ("partial", "Partly on (name only)")
    assert (shown["b"]["state"], shown["b"]["state_label"]) == ("partial", "Partly on (you only)")
    assert set_skill(tmp_path, "a", False)["state"] == "off"
    assert _read(path)["skillOverrides"] == {"a": "off", "b": "user-invocable-only"}


def test_key_order_other_keys_and_format_are_kept(tmp_path):
    path = _user(tmp_path, raw='{\n    "z": 1,\n    "skillOverrides": {"b": "off"},\n    "a": {"é": [1, 2]}\n}')

    set_skill(tmp_path, "c", False)

    assert list(_read(path)) == ["z", "skillOverrides", "a"]
    assert list(_read(path)["skillOverrides"]) == ["b", "c"]
    text = path.read_bytes()
    assert not text.startswith(b"\xef\xbb\xbf") and text.endswith(b"\n") and b'\n  "z": 1' in text
    assert "é" in text.decode("utf-8")


def test_a_file_with_a_bom_is_read_and_written_without_one(tmp_path):
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"k": 1}).encode("utf-8"))

    set_skill(tmp_path, "park", False)

    assert not path.read_bytes().startswith(b"\xef\xbb\xbf") and _read(path)["k"] == 1


def test_a_missing_settings_file_is_created(tmp_path):
    set_skill(tmp_path, "park", False)

    assert _read(tmp_path / ".claude" / "settings.json") == {"skillOverrides": {"park": "off"}}
    assert _backups(tmp_path) == []  # nothing to back up


def test_invalid_json_is_refused_and_left_untouched(tmp_path):
    path = _user(tmp_path, raw='{"skillOverrides": {')

    with pytest.raises(SwitchError, match=r"Couldn't change it: ~/\.claude/settings\.json isn't valid JSON"):
        set_skill(tmp_path, "park", False)
    with pytest.raises(SwitchError, match="isn't valid JSON"):
        set_plugin(tmp_path, "x@synced", False)

    assert path.read_text(encoding="utf-8") == '{"skillOverrides": {' and _backups(tmp_path) == []


def test_a_skill_overrides_value_that_is_not_an_object_is_refused(tmp_path):
    path = _user(tmp_path, {"skillOverrides": ["x"]})

    with pytest.raises(SwitchError, match="skillOverrides"):
        set_skill(tmp_path, "park", False)

    assert _read(path) == {"skillOverrides": ["x"]}


def test_a_backup_of_the_old_file_is_made_before_each_write(tmp_path):
    _user(tmp_path, {"model": "opus"})

    set_skill(tmp_path, "park", False)
    set_skill(tmp_path, "park", True)

    backups = _backups(tmp_path)
    assert len(backups) == 2 and all(b.name.endswith("-user-settings.json") for b in backups)
    assert {"model": "opus"} in [_read(b) for b in backups]


def test_a_change_made_after_the_page_loaded_is_kept(tmp_path):
    path = _user(tmp_path, {"skillOverrides": {"a": "off"}})
    effective_overrides(tmp_path)  # what the page read
    path.write_text(json.dumps({"skillOverrides": {"a": "off", "b": "off"}, "theme": "dark"}), encoding="utf-8")  # Claude Code wrote

    set_skill(tmp_path, "c", False)

    assert _read(path) == {"skillOverrides": {"a": "off", "b": "off", "c": "off"}, "theme": "dark"}


def test_turning_on_a_skill_that_is_already_on_writes_nothing(tmp_path):
    path = _user(tmp_path, {"model": "opus"})
    before = path.read_bytes()

    set_skill(tmp_path, "park", True)

    assert path.read_bytes() == before and _backups(tmp_path) == []


# ----- project skills -----


def test_a_project_switch_writes_the_local_settings_file_and_creates_it(tmp_path):
    project = tmp_path / "Proj"
    project.mkdir()

    state = set_skill(tmp_path, "deploy", False, str(project))

    local = project / ".claude" / "settings.local.json"
    assert _read(local) == {"skillOverrides": {"deploy": "off"}} and state["state"] == "off"
    assert not (tmp_path / ".claude" / "settings.json").exists() and not (project / ".gitignore").exists()
    assert set_skill(tmp_path, "deploy", True, str(project))["state"] == "on"
    assert _read(local) == {}


def test_effective_state_is_user_then_project_then_local(tmp_path):
    project = tmp_path / "Proj"
    _user(tmp_path, {"skillOverrides": {"a": "off", "b": "off", "c": "off", "d": "name-only"}})
    (project / ".claude").mkdir(parents=True)
    (project / ".claude" / "settings.json").write_text(json.dumps({"skillOverrides": {"b": "on", "c": "off"}}), encoding="utf-8")
    (project / ".claude" / "settings.local.json").write_text(json.dumps({"skillOverrides": {"c": "on"}}), encoding="utf-8")

    got = effective_overrides(tmp_path, str(project))

    assert got == {"a": ("off", "user"), "b": ("on", "project"), "c": ("on", "local"), "d": ("name-only", "user")}


def test_a_value_from_the_committed_project_file_is_shown_locked_and_refused(tmp_path):
    project = tmp_path / "Proj"
    _skill(project / ".claude" / "skills" / "deploy", "deploy")
    _skill(project / ".claude" / "skills" / "audit", "audit")
    (project / ".claude" / "settings.json").write_text(json.dumps({"skillOverrides": {"deploy": "off"}}), encoding="utf-8")
    projects = [_project("proj", project)]

    cards = {c["name"]: c for c in collect(tmp_path, projects)["projects"][0]["skills"]}

    assert (cards["deploy"]["state"], cards["deploy"]["switch"], cards["deploy"]["note"]) == (
        "off", "locked", "Set in this project's .claude/settings.json")
    assert (cards["audit"]["state"], cards["audit"]["switch"], cards["audit"]["note"]) == ("on", "own", "")
    with pytest.raises(SwitchError, match="settings.json"):
        set_skill(tmp_path, "deploy", True, str(project))
    assert not (project / ".claude" / "settings.local.json").exists()


def test_a_project_skill_turned_on_stays_on_when_the_user_file_has_it_off(tmp_path):
    project = tmp_path / "Proj"
    project.mkdir()
    _user(tmp_path, {"skillOverrides": {"deploy": "off"}})
    set_skill(tmp_path, "deploy", False, str(project))

    state = set_skill(tmp_path, "deploy", True, str(project))

    assert state["state"] == "on"
    assert _read(project / ".claude" / "settings.local.json") == {"skillOverrides": {"deploy": "on"}}


def test_commands_have_no_switch_and_claude_ai_skills_are_managed_there(tmp_path):
    (tmp_path / ".claude" / "commands").mkdir(parents=True)
    (tmp_path / ".claude" / "commands" / "go.md").write_text("Go.", encoding="utf-8")
    _skill(tmp_path / ".claude" / "skills" / "synced" / "bucket" / "docx", "docx")

    data = collect(tmp_path, [])

    command = data["yours"][0]
    assert (command["switch"], command["state"], command["note"]) == ("command", "on", "Command files can't be switched off here")
    assert (data["claude_ai"][0]["switch"], data["claude_ai"][0]["state"]) == ("claude_ai", "on")


# ----- plugins -----


def test_installed_plugin_switch_writes_name_at_marketplace(tmp_path):
    _installed_plugin(tmp_path, "sample-plugin", ["plan"])
    _installed_plugin(tmp_path, "other", ["x"], enabled=False)
    path = tmp_path / ".claude" / "settings.json"

    set_plugin(tmp_path, "sample-plugin@market", False)
    set_plugin(tmp_path, "other@market", True)

    assert _read(path)["enabledPlugins"] == {"sample-plugin@market": False, "other@market": True}


def test_an_installed_plugin_absent_from_enabled_plugins_is_off_and_a_synced_one_is_on(tmp_path):
    _installed_plugin(tmp_path, "local", ["a"])
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text("{}", encoding="utf-8")
    _synced_plugin(tmp_path, "tools~g2", "tools", ["one"])

    groups = {g["id"]: g for g in collect(tmp_path, [])["plugins"]}

    assert groups["local@market"]["on"] is False and groups["tools@synced"]["on"] is True
    assert {c["state"] for c in groups["tools@synced"]["skills"]} == {"on"}
    assert groups["tools@synced"]["skills"][0]["note"] == "Follows the plugin"
    set_plugin(tmp_path, "tools@synced", False)
    assert _read(settings) == {"enabledPlugins": {"tools@synced": False}}
    after = {g["id"]: g for g in collect(tmp_path, [])["plugins"]}
    assert after["tools@synced"]["on"] is False and {c["state"] for c in after["tools@synced"]["skills"]} == {"off"}


def test_an_installed_plugin_that_is_off_gives_way_to_its_synced_copy_whose_switch_is_the_synced_one(tmp_path):
    _installed_plugin(tmp_path, "twin", ["local-only"], enabled=False)
    _synced_plugin(tmp_path, "twin~g2", "twin", ["from-claude-ai"])

    sources = plugin_sources(tmp_path)

    assert [(s["id"], s["on"]) for s in sources] == [("twin@synced", True)]


def test_a_required_synced_plugin_is_flagged_from_its_meta_file(tmp_path):
    root = _synced_plugin(tmp_path, "corp~g1", "corp", ["x"])
    root.with_name("corp~g1.meta.json").write_text(json.dumps({"installation_preference": "required"}), encoding="utf-8")
    _synced_plugin(tmp_path, "free~g1", "free", ["y"]).with_name("free~g1.meta.json").write_text(
        json.dumps({"installation_preference": "available"}), encoding="utf-8")

    required = {s["name"]: s["required"] for s in plugin_sources(tmp_path)}

    assert required == {"corp": True, "free": False}


# ----- the bridge -----


@pytest.fixture
def world(short_tmp):
    home = short_tmp / "home"
    _skill(home / ".claude" / "skills" / "park", "park")
    project = short_tmp / "GammaApp"
    _skill(project / ".claude" / "skills" / "deploy", "deploy")
    _installed_plugin(home, "sample-plugin", ["plan"])
    corp = _synced_plugin(home, "corp~g1", "corp", ["x"])
    corp.with_name("corp~g1.meta.json").write_text(json.dumps({"installation_preference": "required"}), encoding="utf-8")
    projects = [_project("gammaapp", project, "GammaApp"), _project("old", short_tmp / "Old", "Old", archived=True)]
    return short_tmp, home, project, projects


def test_the_bridge_switches_your_skill_and_returns_the_new_state(world):
    tmp, home, _, projects = world

    result = _api(tmp, home, projects).set_skill_on("user", "park", False)

    assert result["ok"] is True and result["state"] == "off" and "Turned park off" in result["message"]
    assert _read(home / ".claude" / "settings.json")["skillOverrides"] == {"park": "off"}


def test_the_bridge_switches_a_project_skill_in_its_local_file(world):
    tmp, home, project, projects = world

    result = _api(tmp, home, projects).set_skill_on("gammaapp", "deploy", False)

    assert result["ok"] is True and result["state"] == "off"
    assert _read(project / ".claude" / "settings.local.json") == {"skillOverrides": {"deploy": "off"}}


@pytest.mark.parametrize("scope, name", [
    ("user", "nope"), ("user", "deploy"), ("gammaapp", "park"), ("nope", "deploy"), ("old", "deploy"),
    ("user", "../x"), ("user", ""), (None, "park"), ("user", 5),
])
def test_the_bridge_refuses_an_unlisted_skill_or_project_and_writes_nothing(world, scope, name):
    tmp, home, project, projects = world

    result = _api(tmp, home, projects).set_skill_on(scope, name, False)

    assert result["ok"] is False and result["message"]
    assert not (home / ".claude" / "settings.json").exists() or "skillOverrides" not in _read(home / ".claude" / "settings.json")
    assert not (project / ".claude" / "settings.local.json").exists()


def test_the_bridge_refuses_a_non_boolean_switch_value(world):
    tmp, home, _, projects = world

    assert _api(tmp, home, projects).set_skill_on("user", "park", "off")["ok"] is False


def test_the_bridge_says_so_when_the_settings_file_is_not_valid_json(world):
    tmp, home, _, projects = world
    _user(home, raw="{oops")

    result = _api(tmp, home, projects).set_skill_on("user", "park", False)

    assert result == {"ok": False, "message": "Couldn't change it: ~/.claude/settings.json isn't valid JSON"}


def test_the_bridge_switches_a_listed_plugin_and_refuses_others_and_required_ones_off(world):
    tmp, home, _, projects = world
    api = _api(tmp, home, projects)

    assert api.set_plugin_on("sample-plugin@market", False)["state"] == "off"
    assert api.set_plugin_on("evil@market", False)["ok"] is False
    assert api.set_plugin_on("corp@synced", False)["ok"] is False
    assert api.set_plugin_on("corp@synced", True)["ok"] is True
    assert api.set_plugin_on("sample-plugin@market", "yes")["ok"] is False
    assert _read(home / ".claude" / "settings.json")["enabledPlugins"] == {"sample-plugin@market": False, "corp@synced": True}


def test_project_skills_carry_their_state_for_the_projects_tab(world):
    tmp, home, _, projects = world
    api = _api(tmp, home, projects)
    api.set_skill_on("gammaapp", "deploy", False)

    cards = api.project_skills("gammaapp")["skills"]

    assert [(c["name"], c["state"]) for c in cards] == [("deploy", "off")]
