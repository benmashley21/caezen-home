"""Tests for caezen_agents: the read-only scan of Claude Code's agents, the tier ladder and plugin agents.

Everything runs against a throwaway home folder built here; the real ~/.claude is never read.
"""
import json
from pathlib import Path

import pytest

from caezen_agents import (
    AgentFormatError, collect, expected_model, agent_file_path, lead_model, parse_frontmatter, parse_tier,
    scan_agents,
)
from caezen_data import Project

TIER_SCRIPT = """# set-tier.ps1 header
$Ladder = @("fable", "opus", "sonnet", "haiku")
$Roles  = [ordered]@{
    "debugger"    = 1
    "implementer" = 2
    "reviewer"    = 1
    "scout"       = 3
    "test-runner" = 3
}

function Read-Text([string]$Path) { [IO.File]::ReadAllText($Path) }
"""


def _agent(path: Path, name: str, model: str = None, extra: str = "", body: str = "Prompt body.") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    head = f"name: {name}\ndescription: Does {name} things.\n"
    if model:
        head += f"model: {model}\n"
    path.write_text(f"---\n{head}{extra}---\n\n{body}\n", encoding="utf-8")
    return path


def _home(tmp: Path, lead: str = "opus") -> Path:
    home = tmp / "home"
    claude = home / ".claude"
    (claude / "scripts").mkdir(parents=True)
    (claude / "scripts" / "set-tier.ps1").write_text(TIER_SCRIPT, encoding="utf-8")
    (claude / "settings.json").write_text(json.dumps({"model": lead, "enabledPlugins": {}}), encoding="utf-8")
    _agent(claude / "agents" / "debugger.md", "debugger", "sonnet", "effort: high\n")
    _agent(claude / "agents" / "implementer.md", "implementer", "haiku")
    _agent(claude / "agents" / "reviewer.md", "reviewer", "sonnet", "tools: Read, Grep, Glob\n")
    _agent(claude / "agents" / "scout.md", "scout", "haiku")
    _agent(claude / "agents" / "test-runner.md", "test-runner", "sonnet")
    return home


def _project(key: str, path: Path, name: str = None, archived: bool = False) -> Project:
    return Project(key=key, name=name or key.title(), path=str(path), color="#0062cc", archived=archived)


# ----- frontmatter -----


def test_frontmatter_reads_quoted_values_and_crlf_and_returns_the_body():
    text = '---\r\nname: "scout"\r\ndescription: \'Finds things\'\r\nmodel: haiku\r\n---\r\n\r\nThe prompt.\r\n'

    fields, extra, body = parse_frontmatter(text)

    assert fields == {"name": "scout", "description": "Finds things", "model": "haiku"}
    assert body.strip() == "The prompt."


def test_frontmatter_joins_a_folded_description_over_continuation_lines():
    text = "---\nname: x\ndescription: >\n  First part\n  second part\n---\nbody\n"

    fields, extra, _ = parse_frontmatter(text)

    assert " ".join([fields["description"], *extra["description"]]).strip() == "First part second part"


def test_frontmatter_none_when_the_file_has_no_frontmatter_block():
    assert parse_frontmatter("# Just a note\n") is None


def test_frontmatter_unclosed_block_raises():
    with pytest.raises(AgentFormatError):
        parse_frontmatter("---\nname: broken\nno closing fence\n")


def test_frontmatter_empty_block_is_allowed():
    fields, extra, body = parse_frontmatter("---\n---\nbody\n")

    assert fields == {} and body.strip() == "body"


# ----- scan -----


def test_scan_lists_agents_sorted_by_name_and_reads_each_field(tmp_path):
    home = _home(tmp_path)

    agents = scan_agents(home / ".claude" / "agents")

    assert [a["name"] for a in agents] == ["debugger", "implementer", "reviewer", "scout", "test-runner"]
    debugger = agents[0]
    assert debugger["model"] == "sonnet" and debugger["effort"] == "high"
    assert debugger["tools"] is None  # absent means all tools
    assert debugger["description"] == "Does debugger things."
    assert debugger["body"] == "Prompt body."
    assert "error" not in debugger
    assert agents[2]["tools"] == ["Read", "Grep", "Glob"]


def test_scan_handles_a_yaml_list_for_tools_and_missing_optional_fields(tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    (folder / "plain.md").write_text("---\nname: plain\ntools:\n  - Read\n  - Bash\n---\nbody\n", encoding="utf-8")
    (folder / "bare.md").write_text("---\nname: bare\n---\nbody\n", encoding="utf-8")

    by_name = {a["name"]: a for a in scan_agents(folder)}

    assert by_name["plain"]["tools"] == ["Read", "Bash"]
    assert by_name["bare"]["model"] is None and by_name["bare"]["description"] == ""
    assert by_name["bare"]["tools"] is None


def test_scan_lists_a_malformed_file_with_an_error_and_skips_plain_markdown(tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    (folder / "README.md").write_text("# Not an agent\n", encoding="utf-8")
    (folder / "broken.md").write_text("---\nname: broken\n", encoding="utf-8")
    (folder / "nameless.md").write_text("---\nmodel: haiku\n---\nbody\n", encoding="utf-8")

    by_name = {a["name"]: a for a in scan_agents(folder)}

    assert set(by_name) == {"broken", "nameless"}
    assert "closing" in by_name["broken"]["error"]
    assert "name" in by_name["nameless"]["error"].lower()
    assert by_name["nameless"]["model"] == "haiku"


def test_scan_finds_agents_in_subfolders_and_ignores_non_markdown(tmp_path):
    folder = tmp_path / "agents"
    _agent(folder / "team" / "deep.md", "deep")
    (folder / "browser").mkdir()
    (folder / "browser" / "browser-agent.yaml").write_text("name: browser\n", encoding="utf-8")

    assert [a["name"] for a in scan_agents(folder)] == ["deep"]


def test_scan_of_a_missing_folder_is_empty(tmp_path):
    assert scan_agents(tmp_path / "nope") == []


def test_scan_survives_a_file_that_is_not_utf8(tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    (folder / "latin.md").write_bytes(b"---\nname: latin\ndescription: caf\xe9\n---\nbody\n")

    agents = scan_agents(folder)

    assert agents[0]["name"] == "latin" and "caf" in agents[0]["description"]


# ----- tier ladder -----


def test_parse_tier_reads_the_ladder_and_roles_in_order(tmp_path):
    script = tmp_path / "set-tier.ps1"
    script.write_text(TIER_SCRIPT, encoding="utf-8")

    ladder, roles = parse_tier(script)

    assert ladder == ["fable", "opus", "sonnet", "haiku"]
    assert roles == {"debugger": 1, "implementer": 2, "reviewer": 1, "scout": 3, "test-runner": 3}


def test_parse_tier_missing_script_gives_no_ladder(tmp_path):
    assert parse_tier(tmp_path / "missing.ps1") == ([], {})


def test_lead_model_reads_top_level_model_and_normalises_full_ids(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text('{"model": "claude-opus-5-5", "env": {"model": "x"}}', encoding="utf-8")

    assert lead_model(settings) == "claude-opus-5-5"  # raw; normalising happens against the ladder
    assert lead_model(tmp_path / "absent.json") == ""


def test_lead_model_bad_json_is_unset(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{not json", encoding="utf-8")

    assert lead_model(settings) == ""


@pytest.mark.parametrize("lead, rungs, want", [
    ("opus", 1, "sonnet"),
    ("opus", 2, "haiku"),
    ("opus", 3, "haiku"),  # floors at the bottom rung
    ("fable", 3, "haiku"),
    ("haiku", 3, "haiku"),
    ("nonsense", 1, None),  # a lead outside the ladder has no expectation
])
def test_expected_model_steps_down_the_ladder_and_floors_at_haiku(lead, rungs, want):
    assert expected_model(["fable", "opus", "sonnet", "haiku"], lead, rungs) == want


def test_expected_model_without_a_ladder_is_none():
    assert expected_model([], "opus", 1) is None


# ----- collect: drift, overrides, plugins -----


def test_collect_reports_lead_ladder_roles_and_drift(tmp_path):
    home = _home(tmp_path, lead="opus")
    # implementer should be haiku (2 rungs below opus); set it to sonnet to force a drift
    _agent(home / ".claude" / "agents" / "implementer.md", "implementer", "sonnet")

    data = collect(home, [])

    assert data["lead"] == "opus"
    assert data["ladder"] == ["fable", "opus", "sonnet", "haiku"]
    assert data["roles"]["scout"] == 3
    by_name = {a["name"]: a for a in data["global"]}
    assert by_name["debugger"]["expected_model"] == "sonnet" and by_name["debugger"]["drift"] is False
    assert by_name["implementer"]["expected_model"] == "haiku"
    assert by_name["implementer"]["drift"] is True
    assert by_name["scout"]["expected_model"] == "haiku" and by_name["scout"]["drift"] is False
    assert by_name["test-runner"]["expected_model"] == "haiku" and by_name["test-runner"]["drift"] is True


def test_collect_agent_without_a_role_has_no_expectation(tmp_path):
    home = _home(tmp_path)
    _agent(home / ".claude" / "agents" / "helper.md", "helper", "opus")

    helper = next(a for a in collect(home, [])["global"] if a["name"] == "helper")

    assert helper["expected_model"] is None and helper["drift"] is False


def test_collect_with_no_claude_folder_is_empty_but_still_shaped(tmp_path):
    data = collect(tmp_path / "bare", [])

    assert data["lead"] == "" and data["ladder"] == [] and data["roles"] == {}
    assert data["global"] == [] and data["projects"] == [] and data["plugins"] == []


def test_collect_marks_a_project_agent_that_overrides_a_global_one(tmp_path):
    home = _home(tmp_path)
    wr = tmp_path / "GammaApp"
    _agent(wr / ".claude" / "agents" / "deployer.md", "deployer")
    _agent(wr / ".claude" / "agents" / "debugger.md", "debugger", "haiku")
    empty = tmp_path / "Empty"
    empty.mkdir()
    projects = [_project("gammaapp", wr), _project("empty", empty), _project("old", wr, archived=True)]

    data = collect(home, projects)

    assert [p["key"] for p in data["projects"]] == ["gammaapp"]  # no agents, and archived, are left out
    by_name = {a["name"]: a for a in data["projects"][0]["agents"]}
    assert by_name["debugger"]["overrides_global"] is True
    assert by_name["deployer"]["overrides_global"] is False


def test_collect_plugin_agents_come_from_enabled_plugins_only(tmp_path):
    home = _home(tmp_path)
    cache = tmp_path / "cache"
    sp = cache / "superpowers" / "7.0.2"
    _agent(sp / "agents" / "reviewer-x.md", "reviewer-x")
    off = cache / "off" / "1.0.0"
    _agent(off / "agents" / "hidden.md", "hidden")
    no_agents = cache / "bare" / "1.0.0"
    no_agents.mkdir(parents=True)
    claude = home / ".claude"
    (claude / "settings.json").write_text(json.dumps({
        "model": "opus",
        "enabledPlugins": {"superpowers@market": True, "off@market": False, "bare@market": True},
    }), encoding="utf-8")
    (claude / "plugins").mkdir()
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
        "superpowers@market": [{"installPath": str(sp)}],
        "off@market": [{"installPath": str(off)}],
        "bare@market": [{"installPath": str(no_agents)}],
    }}), encoding="utf-8")

    data = collect(home, [])

    assert [(p["plugin"], [a["name"] for a in p["agents"]]) for p in data["plugins"]] == [
        ("superpowers", ["reviewer-x"]),
    ]


def test_collect_malformed_installed_plugins_file_gives_no_plugins(tmp_path):
    home = _home(tmp_path)
    (home / ".claude" / "plugins").mkdir()
    (home / ".claude" / "plugins" / "installed_plugins.json").write_text("[1, 2]", encoding="utf-8")

    assert collect(home, [])["plugins"] == []


# ----- open validation -----


def test_agent_file_inside_a_folder_is_allowed(tmp_path):
    home = _home(tmp_path)
    folders = [home / ".claude" / "agents"]
    target = home / ".claude" / "agents" / "debugger.md"

    assert agent_file_path(str(target), folders) == target.resolve()


@pytest.mark.parametrize("make", [
    lambda h: h / ".claude" / "settings.json",  # outside the agent folders
    lambda h: h / ".claude" / "agents" / ".." / "settings.json",  # traversal out of the folder
    lambda h: h / ".claude" / "agents" / "debugger.txt",  # not markdown
])
def test_refuses_files_outside_the_agent_folders_or_not_markdown(tmp_path, make):
    home = _home(tmp_path)
    _agent(home / ".claude" / "agents" / "debugger.md", "debugger")  # ensures the folder exists
    (home / ".claude" / "agents" / "debugger.txt").write_text("x", encoding="utf-8")
    folders = [home / ".claude" / "agents"]

    assert agent_file_path(str(make(home)), folders) is None


def test_refuses_a_missing_file_and_an_empty_path(tmp_path):
    home = _home(tmp_path)
    folders = [home / ".claude" / "agents"]

    assert agent_file_path(str(home / ".claude" / "agents" / "ghost.md"), folders) is None
    assert agent_file_path("", folders) is None


# ----- stamp: the editor refuses to save over a file that changed since the page read it -----


def test_each_card_carries_a_stamp_that_changes_with_the_file(tmp_path):
    folder = tmp_path / "agents"
    path = _agent(folder / "x.md", "x", "sonnet")
    before = scan_agents(folder)[0]["stamp"]

    assert len(before) == 64 and scan_agents(folder)[0]["stamp"] == before

    path.write_text(path.read_text(encoding="utf-8") + "\nmore\n", encoding="utf-8")

    assert scan_agents(folder)[0]["stamp"] != before
