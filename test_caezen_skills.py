"""Tests for caezen_skills: the read-only scan of Claude Code's skills from every place they live.

Everything runs against a throwaway home folder built here; the real ~/.claude is never read. Names are invented.
"""
import json
from pathlib import Path

import pytest

from caezen_data import Project
from caezen_skills import (
    collect, command_folders, count_project_skills, scan_commands, scan_skills, skill_file_path, skill_folders,
    synced_plugins,
)

BUCKET = "bucket-1111_2222"


def _skill(folder: Path, name: str = None, description: str = None, extra: str = "", raw: str = None) -> Path:
    """A SKILL.md in folder. raw replaces the whole file."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    if raw is None:
        head = f"name: {name}\n" if name else ""
        head += f"description: {description or f'Does {folder.name} things.'}\n"
        raw = f"---\n{head}{extra}---\n\nBody.\n"
    path.write_text(raw, encoding="utf-8")
    return path


def _project(key: str, path: Path, name: str = None, archived: bool = False) -> Project:
    return Project(key=key, name=name or key.title(), path=str(path), color="#0062cc", archived=archived)


def _synced_plugin(home: Path, folder: str, plugin: str, skills: list, bucket: str = BUCKET) -> Path:
    root = home / ".claude" / "plugins" / "synced" / bucket / folder
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": plugin}), encoding="utf-8")
    for skill in skills:
        _skill(root / "skills" / skill)
    return root


def _installed_plugin(home: Path, plugin: str, skills: list, enabled: bool = True) -> Path:
    claude = home / ".claude"
    root = claude / "plugins" / "cache" / "market" / plugin / "1.0"
    for skill in skills:
        _skill(root / "skills" / skill)
    registry = claude / "plugins" / "installed_plugins.json"
    settings = claude / "settings.json"
    installed = json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {"version": 2, "plugins": {}}
    enabled_map = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {"enabledPlugins": {}}
    installed["plugins"][f"{plugin}@market"] = [{"scope": "user", "installPath": str(root)}]
    enabled_map["enabledPlugins"][f"{plugin}@market"] = enabled
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(installed), encoding="utf-8")
    settings.write_text(json.dumps(enabled_map), encoding="utf-8")
    return root


# ----- one folder -----


def test_scan_reads_name_description_and_path_and_sorts_by_name(tmp_path):
    _skill(tmp_path / "zeta", "zeta", "Last one.")
    _skill(tmp_path / "alpha", "alpha", "First one.")

    cards = scan_skills(tmp_path)

    assert [c["name"] for c in cards] == ["alpha", "zeta"]
    assert cards[0]["invoke"] == "/alpha"
    assert cards[0]["description"] == "First one."
    assert cards[0]["path"] == str(tmp_path / "alpha" / "SKILL.md")
    assert cards[0]["invocation"] == "both" and "error" not in cards[0]


def test_scan_falls_back_to_the_folder_name_without_a_name_or_frontmatter(tmp_path):
    _skill(tmp_path / "no-name", description="Has no name line.")
    _skill(tmp_path / "plain", raw="# Just notes\n")

    by_folder = {Path(c["path"]).parent.name: c for c in scan_skills(tmp_path)}

    assert by_folder["no-name"]["name"] == "no-name" and by_folder["no-name"]["description"] == "Has no name line."
    assert by_folder["plain"]["name"] == "plain" and by_folder["plain"]["description"] == ""


def test_scan_joins_a_folded_or_quoted_description(tmp_path):
    _skill(tmp_path / "folded", raw="---\nname: folded\ndescription: >\n  First part\n  second part\n---\nx\n")
    _skill(tmp_path / "quoted", raw='---\nname: quoted\ndescription: "Use it when: a thing, or another."\n---\nx\n')

    by_name = {c["name"]: c for c in scan_skills(tmp_path)}

    assert by_name["folded"]["description"] == "First part second part"
    assert by_name["quoted"]["description"] == "Use it when: a thing, or another."


@pytest.mark.parametrize("extra, want", [
    ("", "both"),
    ("user-invocable: false\n", "claude"),
    ("disable-model-invocation: true\n", "you"),
    ("user-invocable: true\ndisable-model-invocation: false\n", "both"),
    ("user-invocable: false\ndisable-model-invocation: true\n", "none"),
])
def test_invocation_flags(tmp_path, extra, want):
    _skill(tmp_path / "s", "s", extra=extra)

    assert scan_skills(tmp_path)[0]["invocation"] == want


def test_a_malformed_skill_shows_its_folder_name_with_an_error_and_does_not_stop_the_scan(tmp_path):
    _skill(tmp_path / "broken", raw="---\nname: broken\nno closing fence\n")
    _skill(tmp_path / "fine", "fine")

    by_name = {c["name"]: c for c in scan_skills(tmp_path)}

    assert by_name["broken"]["error"] == "Couldn't read this skill's details."
    assert by_name["broken"]["invoke"] == "/broken"
    assert "error" not in by_name["fine"]


def test_scan_ignores_dot_folders_plain_files_and_folders_without_a_skill_file(tmp_path):
    _skill(tmp_path / ".hidden", "hidden")
    _skill(tmp_path / "real", "real")
    (tmp_path / "empty-folder").mkdir()
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")

    assert [c["name"] for c in scan_skills(tmp_path)] == ["real"]


def test_scan_of_a_missing_folder_is_empty(tmp_path):
    assert scan_skills(tmp_path / "nope") == []


# ----- your skills, and the ones from claude.ai -----


def test_your_skills_leave_out_the_synced_subtree_and_claude_ai_skills_come_from_it(tmp_path):
    skills = tmp_path / ".claude" / "skills"
    _skill(skills / "park", "park")
    _skill(skills / ".dotted", "dotted")
    _skill(skills / "synced" / BUCKET / "docx", "docx")
    _skill(skills / "synced" / BUCKET / "pdf", "pdf")
    _skill(skills / "synced" / f".bucket-{BUCKET}" / "ghost", "ghost")
    _skill(skills / "synced" / "other-bucket" / "pdf", "pdf")  # the same skill in a second bucket shows once
    (skills / "synced" / BUCKET / "manifest.json").write_text("{}", encoding="utf-8")

    data = collect(tmp_path, [])

    assert [c["invoke"] for c in data["yours"]] == ["/park"]
    assert [c["invoke"] for c in data["claude_ai"]] == ["anthropic-skills:docx", "anthropic-skills:pdf"]


# ----- plugins -----


def test_installed_plugins_give_namespaced_skills_and_disabled_ones_are_listed_as_off(tmp_path):
    _installed_plugin(tmp_path, "sample-plugin", ["plan", "build"])
    _installed_plugin(tmp_path, "off-plugin", ["nope"], enabled=False)

    plugins = collect(tmp_path, [])["plugins"]

    assert [(g["plugin"], g["id"], g["on"]) for g in plugins] == [
        ("off-plugin", "off-plugin@market", False), ("sample-plugin", "sample-plugin@market", True)]
    assert [c["invoke"] for c in plugins[1]["skills"]] == ["sample-plugin:build", "sample-plugin:plan"]
    assert plugins[1]["skills"][0]["plugin"] == "sample-plugin"


def test_synced_plugin_uses_the_name_in_plugin_json_and_skips_dot_and_trash_folders(tmp_path):
    _synced_plugin(tmp_path, "6ba53849-demo~g2", "demo-tools", ["alpha"])
    _synced_plugin(tmp_path, ".trash", "trashed", ["gone"])
    trash = tmp_path / ".claude" / "plugins" / ".trash"
    _skill(trash / "old" / "skills" / "lost", "lost")

    plugins = collect(tmp_path, [])["plugins"]

    assert [(g["plugin"], [c["invoke"] for c in g["skills"]]) for g in plugins] == [("demo-tools", ["demo-tools:alpha"])]


def test_synced_plugin_without_plugin_json_is_named_after_its_folder_without_the_generation(tmp_path):
    root = tmp_path / ".claude" / "plugins" / "synced" / BUCKET / "design~g3"
    _skill(root / "skills" / "critique")

    assert [g["plugin"] for g in collect(tmp_path, [])["plugins"]] == ["design"]


def test_only_the_highest_generation_of_a_synced_plugin_is_shown(tmp_path):
    _synced_plugin(tmp_path, "design", "design", ["old-skill"])
    _synced_plugin(tmp_path, "design~g2", "design", ["mid-skill"])
    _synced_plugin(tmp_path, "design~g10", "design", ["new-skill"])
    _synced_plugin(tmp_path, "design~g3", "design", ["newer-skill"], bucket="other-bucket")
    _synced_plugin(tmp_path, "data~g3", "data", ["query"])

    chosen = {name: folder.name for name, folder in synced_plugins(tmp_path)}
    plugins = {g["plugin"]: [c["name"] for c in g["skills"]] for g in collect(tmp_path, [])["plugins"]}

    assert chosen == {"data": "data~g3", "design": "design~g10"}
    assert plugins == {"data": ["query"], "design": ["new-skill"]}


def test_a_plugin_that_is_also_installed_is_shown_once_from_the_install(tmp_path):
    _installed_plugin(tmp_path, "shared", ["from-install"])
    _synced_plugin(tmp_path, "shared~g2", "shared", ["from-sync"])

    plugins = collect(tmp_path, [])["plugins"]

    assert [(g["plugin"], [c["name"] for c in g["skills"]]) for g in plugins] == [("shared", ["from-install"])]


def test_a_plugin_without_skills_is_not_listed(tmp_path):
    _synced_plugin(tmp_path, "empty", "empty", [])

    assert collect(tmp_path, [])["plugins"] == []


# ----- projects -----


def test_project_skills_skip_archived_projects_and_ones_without_a_folder(tmp_path):
    live, gone = tmp_path / "live", tmp_path / "gone"
    _skill(live / ".claude" / "skills" / "deploy", "deploy")
    _skill(gone / ".claude" / "skills" / "hidden", "hidden")
    projects = [
        _project("live", live, "Live"),
        _project("gone", gone, "Gone", archived=True),
        Project(key="misc", name="Misc", path="", color="#999999", misc=True),
        _project("bare", tmp_path / "bare", "Bare"),
    ]

    data = collect(tmp_path, projects)

    assert [(p["key"], [c["invoke"] for c in p["skills"]]) for p in data["projects"]] == [("live", ["/deploy"])]
    assert count_project_skills(str(live)) == 1 and count_project_skills(str(tmp_path / "bare")) == 0
    assert count_project_skills("") == 0


# ----- Open: path safety -----


@pytest.fixture
def world(tmp_path):
    project = tmp_path / "proj"
    mine = _skill(tmp_path / ".claude" / "skills" / "park", "park")
    synced = _skill(tmp_path / ".claude" / "skills" / "synced" / BUCKET / "docx", "docx")
    theirs = _skill(project / ".claude" / "skills" / "deploy", "deploy")
    plugin = _synced_plugin(tmp_path, "tools~g2", "tools", ["one"])
    installed = _installed_plugin(tmp_path, "sample-plugin", ["plan"])
    (tmp_path / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    (project / "CLAUDE.md").write_text("x", encoding="utf-8")
    folders = skill_folders(tmp_path, [_project("proj", project)])
    return tmp_path, folders, {"mine": mine, "synced": synced, "project": theirs,
                               "plugin": plugin / "skills" / "one" / "SKILL.md",
                               "installed": installed / "skills" / "plan" / "SKILL.md"}


def test_skill_file_path_accepts_a_skill_file_from_each_source(world):
    _, folders, files = world

    for path in files.values():
        assert skill_file_path(str(path), folders) == path.resolve()


def test_skill_file_path_refuses_anything_else(world):
    tmp, folders, files = world
    skills = tmp / ".claude" / "skills"
    (skills / "park" / "notes.md").write_text("x", encoding="utf-8")
    outside = tmp / "elsewhere" / "SKILL.md"
    _skill(outside.parent, "elsewhere")
    refused = [
        skills / "park" / "notes.md",  # inside, but not named SKILL.md
        skills / "park" / ".." / ".." / "settings.local.json",  # traversal out of the folder
        skills / "park" / ".." / ".." / ".." / "elsewhere" / "SKILL.md",  # traversal to a SKILL.md elsewhere
        outside,  # a SKILL.md outside every folder
        tmp / "proj" / "CLAUDE.md",
        skills / "park",  # a folder
        skills / "missing" / "SKILL.md",  # does not exist
        "", "   ", None, 42,
    ]

    for bad in refused:
        assert skill_file_path(str(bad) if isinstance(bad, Path) else bad, folders) is None, bad


# ----- slash-command files -----


def _command(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_commands_use_the_file_name_and_the_frontmatter_or_first_line_description(tmp_path):
    _command(tmp_path / "open.md", "---\ndescription: Open a PDF\nname: ignored\n---\n\nBody text.\n")
    _command(tmp_path / "sign.md", "\n\n# Place a signature\n\nMore.\n")
    _command(tmp_path / "hidden-only.txt", "x")
    _command(tmp_path / ".dot.md", "x")
    _command(tmp_path / "nested" / "deep.md", "x")  # sub-folders are ignored

    cards = scan_commands(tmp_path, "tools:")

    assert [(c["name"], c["invoke"], c["kind"], c["description"]) for c in cards] == [
        ("open", "tools:open", "command", "Open a PDF"), ("sign", "tools:sign", "command", "Place a signature")]
    assert cards[0]["path"] == str(tmp_path / "open.md") and cards[0]["invocation"] == "both"


def test_a_command_is_yours_to_run_and_disable_model_invocation_is_respected(tmp_path):
    _command(tmp_path / "a.md", "---\ndisable-model-invocation: true\n---\nDoes a.\n")
    _command(tmp_path / "b.md", "---\nuser-invocable: false\n---\nDoes b.\n")
    _command(tmp_path / "c.md", "---\ndescription: broken\nno closing fence\n")

    by_name = {c["name"]: c for c in scan_commands(tmp_path)}

    assert by_name["a"]["invocation"] == "you" and by_name["b"]["invocation"] == "both"
    assert "error" not in by_name["c"] and by_name["c"]["description"] == "description: broken"  # unparsed: all body


def test_commands_join_your_project_and_plugin_skills_without_clashing_with_a_skill_of_the_same_name(tmp_path):
    _command(tmp_path / ".claude" / "commands" / "park.md", "Parks a command.\n")
    _skill(tmp_path / ".claude" / "skills" / "park", "park")
    proj = tmp_path / "proj"
    _command(proj / ".claude" / "commands" / "ship.md", "Ships it.\n")
    _skill(proj / ".claude" / "skills" / "deploy", "deploy")
    _synced_plugin(tmp_path, "tools~g2", "tools", ["one"])
    _command(tmp_path / ".claude" / "plugins" / "synced" / BUCKET / "tools~g2" / "commands" / "open.md", "Opens.\n")

    data = collect(tmp_path, [_project("proj", proj)])

    assert [(c["invoke"], c["kind"]) for c in data["yours"]] == [("/park", "skill"), ("/park", "command")]
    assert len({c["path"] for c in data["yours"]}) == 2  # the page keys cards by path
    assert [c["invoke"] for c in data["projects"][0]["skills"]] == ["/deploy", "/ship"]
    assert [c["invoke"] for c in data["plugins"][0]["skills"]] == ["tools:one", "tools:open"]
    assert count_project_skills(str(proj)) == 2


def test_a_project_with_only_commands_counts_them(tmp_path):
    _command(tmp_path / ".claude" / "commands" / "go.md", "Go.\n")

    assert count_project_skills(str(tmp_path)) == 1


def test_skill_file_path_opens_command_files_only_inside_commands_folders(tmp_path):
    proj = tmp_path / "proj"
    mine = _command(tmp_path / ".claude" / "commands" / "go.md", "Go.\n")
    theirs = _command(proj / ".claude" / "commands" / "ship.md", "Ship.\n")
    _synced_plugin(tmp_path, "tools", "tools", ["one"])
    plugin = _command(tmp_path / ".claude" / "plugins" / "synced" / BUCKET / "tools" / "commands" / "open.md", "Open.\n")
    (tmp_path / ".claude" / "commands" / "notes.txt").write_text("x", encoding="utf-8")
    other = _command(tmp_path / ".claude" / "agents" / "scout.md", "An agent.\n")  # a .md outside the commands folders
    _command(tmp_path / "elsewhere" / "x.md", "x")
    projects = [_project("proj", proj)]
    skills, commands = skill_folders(tmp_path, projects), command_folders(tmp_path, projects)

    for good in (mine, theirs, plugin):
        assert skill_file_path(str(good), skills, commands) == good.resolve()
    refused = [
        other,
        tmp_path / ".claude" / "commands" / "notes.txt",  # not .md
        tmp_path / ".claude" / "commands" / ".." / "agents" / "scout.md",  # traversal out of the commands folder
        tmp_path / ".claude" / "commands" / ".." / ".." / "elsewhere" / "x.md",
        tmp_path / ".claude" / "skills" / "park" / "notes.md",
    ]
    for bad in refused:
        assert skill_file_path(str(bad), skills, commands) is None, bad
    assert skill_file_path(str(mine), skills) is None  # without the commands folders a command is not allowed
