"""More tests for caezen_skills: linked skill folders (junctions and symlinks), the file-count shortcut, file-size
cap and a few small rules. Fixtures are built in a throwaway home; the real ~/.claude is never read."""
import os
from pathlib import Path

import pytest

from caezen_skills import (
    collect, command_folders, count_project_skills, project_skill_cards, scan_commands, scan_skills, skill_file_path,
    skill_folders,
)
from test_caezen_skills import BUCKET, _command, _installed_plugin, _project, _skill, _synced_plugin


# ----- links, counts and the smaller rules -----


def _link(real: Path, link: Path) -> None:
    """Makes link a directory junction (Windows) or symlink pointing at real; skips the test if neither can be made."""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        import _winapi
        _winapi.CreateJunction(str(real), str(link))
        return
    except (ImportError, AttributeError, OSError):
        pass
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create a junction or symlink here")


def test_a_skill_folder_that_is_a_link_to_somewhere_else_still_opens(tmp_path):
    home = tmp_path / "home"
    _skill(home / ".claude" / "skills" / "plain", "plain")
    outside = _skill(tmp_path / "ext" / "beta", "beta")
    _link(outside.parent, home / ".claude" / "skills" / "beta")
    (tmp_path / "ext" / "evil").mkdir()
    _skill(tmp_path / "ext" / "evil", "evil")
    folders = skill_folders(home, [])

    linked = home / ".claude" / "skills" / "beta" / "SKILL.md"

    assert [c["name"] for c in scan_skills(home / ".claude" / "skills")] == ["beta", "plain"]
    assert skill_file_path(str(linked), folders) == outside.resolve()
    assert skill_file_path(str(outside), folders) is None  # the real location, written directly, is not a skill folder
    assert skill_file_path(str(home / ".claude" / "skills" / "beta" / ".." / ".." / ".." / ".." / "ext" / "evil" / "SKILL.md"), folders) is None


def test_a_linked_commands_folder_file_and_a_linked_project_skills_folder_open(tmp_path):
    proj = tmp_path / "proj"
    real_cmds = tmp_path / "real-commands"
    _command(real_cmds / "go.md", "Go.\n")
    _link(real_cmds, proj / ".claude" / "commands")
    real_skills = tmp_path / "real-skills"
    _skill(real_skills / "deploy", "deploy")
    _link(real_skills, proj / ".claude" / "skills")
    projects = [_project("proj", proj)]
    skills, commands = skill_folders(tmp_path, projects), command_folders(tmp_path, projects)

    for good in (proj / ".claude" / "commands" / "go.md", proj / ".claude" / "skills" / "deploy" / "SKILL.md"):
        assert skill_file_path(str(good), skills, commands) == good.resolve()
    assert skill_file_path(str(proj / ".claude" / "commands" / "go.md"), skills) is None
    assert skill_file_path(str(proj / ".claude" / "skills" / "deploy" / "SKILL.md"), [], commands) is None


def test_a_home_whose_claude_folder_is_a_junction_opens_with_resolved_and_unresolved_paths(tmp_path):
    real = tmp_path / "real-claude"
    _skill(real / "skills" / "park", "park")
    _command(real / "commands" / "go.md", "Go.\n")
    home = tmp_path / "home"
    _link(real, home / ".claude")
    skills, commands = skill_folders(home, []), command_folders(home, [])

    for good in (home / ".claude" / "skills" / "park" / "SKILL.md", real / "skills" / "park" / "SKILL.md"):
        assert skill_file_path(str(good), skills, commands) == (real / "skills" / "park" / "SKILL.md").resolve()
    for good in (home / ".claude" / "commands" / "go.md", real / "commands" / "go.md"):
        assert skill_file_path(str(good), skills, commands) == (real / "commands" / "go.md").resolve()
    assert skill_file_path(str(home / ".claude" / "skills" / ".." / "settings.json"), skills, commands) is None
    assert skill_file_path("\\\\?\\" + str(real / "skills" / "park" / "SKILL.md"), skills, commands) is None
    assert skill_file_path(str(real / "skills" / "park" / "SKILL.md") + "\0", skills, commands) is None


def test_open_still_refuses_the_wrong_kind_of_file_for_each_folder(tmp_path):
    _skill(tmp_path / ".claude" / "skills" / "park", "park")
    _command(tmp_path / ".claude" / "skills" / "park" / "notes.md", "x")
    _command(tmp_path / ".claude" / "skills" / "loose.md", "x")
    _command(tmp_path / ".claude" / "commands" / "SKILL.md", "x")
    _command(tmp_path / ".claude" / "commands" / "sub" / "deep.md", "x")
    _skill(tmp_path / ".claude" / "skills" / "park" / "inner", "inner")  # SKILL.md one level too deep
    skills, commands = skill_folders(tmp_path, []), command_folders(tmp_path, [])
    claude = tmp_path / ".claude"

    for bad in (claude / "skills" / "park" / "notes.md", claude / "skills" / "loose.md", claude / "commands" / "SKILL.md",
                claude / "commands" / "sub" / "deep.md", claude / "skills" / "park" / "inner" / "SKILL.md"):
        assert skill_file_path(str(bad), skills, commands) is None, bad


def test_claude_ai_skills_can_be_opened(tmp_path):
    synced = _skill(tmp_path / ".claude" / "skills" / "synced" / BUCKET / "docx", "docx")

    assert skill_file_path(str(synced), skill_folders(tmp_path, [])) == synced.resolve()


def test_the_count_matches_the_cards_without_opening_files_even_with_bad_ones(tmp_path):
    root = tmp_path / ".claude"
    _skill(root / "skills" / "fine", "fine")
    _skill(root / "skills" / "broken", raw="---\nname: broken\nno closing fence\n")
    _skill(root / "skills" / ".hidden", "hidden")
    (root / "skills" / "empty").mkdir(parents=True)
    (root / "skills" / "stray.md").write_text("x", encoding="utf-8")
    _command(root / "commands" / "go.md", "Go.\n")
    _command(root / "commands" / "bad.md", "---\nno closing fence\n")
    _command(root / "commands" / ".dot.md", "x")
    _command(root / "commands" / "sub" / "deep.md", "x")
    (root / "commands" / "notes.txt").write_text("x", encoding="utf-8")

    assert count_project_skills(str(tmp_path)) == len(project_skill_cards(str(tmp_path))) == 4


def test_a_command_whose_frontmatter_does_not_parse_uses_its_first_text_line(tmp_path):
    _command(tmp_path / "rule.md", "---\nReal first line.\n")
    _command(tmp_path / "only-rules.md", "---\n===\n")

    by_name = {c["name"]: c for c in scan_commands(tmp_path)}

    assert by_name["rule"]["description"] == "Real first line." and "error" not in by_name["rule"]
    assert by_name["only-rules"]["description"] == "" and "error" not in by_name["only-rules"]


def test_a_huge_skill_file_is_read_only_to_its_first_64_kb(tmp_path):
    _skill(tmp_path / "big", raw="---\nname: big\ndescription: Start.\n---\n" + "x" * (200 * 1024))

    card = scan_skills(tmp_path)[0]

    assert card["name"] == "big" and card["description"] == "Start."


def test_the_synced_folder_is_left_out_of_your_skills_whatever_its_case(tmp_path):
    _skill(tmp_path / ".claude" / "skills" / "Synced" / BUCKET / "docx", "docx")
    _skill(tmp_path / ".claude" / "skills" / "park", "park")

    assert [c["invoke"] for c in collect(tmp_path, [])["yours"]] == ["/park"]


def test_a_plugin_installed_here_but_switched_off_still_shows_from_its_synced_copy(tmp_path):
    _installed_plugin(tmp_path, "twin", ["local-only"], enabled=False)
    _synced_plugin(tmp_path, "twin~g2", "twin", ["from-claude-ai"])

    plugins = collect(tmp_path, [])["plugins"]

    assert [(g["plugin"], [c["name"] for c in g["skills"]]) for g in plugins] == [("twin", ["from-claude-ai"])]
