"""Tests for caezen_move_config: memory links, folder trust, background chats and Windows Terminal profiles.

Everything runs on temp files through MoveRoots, so the real ~/.claude.json and settings are never read.
"""
import json
import os
from datetime import datetime
from pathlib import Path

from caezen_memory import encode
from caezen_move_config import (
    background_files, memory_changes, terminal_changes, trust_changes, update_background_chats,
    update_folder_trust, update_memory_links, update_terminal_profiles,
)
from caezen_move_history import find_matches
from caezen_move_paths import Undo, norm_key
from caezen_move_roots import MoveRoots


def _roots(tmp: Path, sleep=lambda s: None) -> MoveRoots:
    home = tmp / "home"
    return MoveRoots(
        projects_file=tmp / "data" / "projects.json", apps_root=home / "Apps",
        claude_projects=home / ".claude" / "projects", memory_projects=home / ".claude" / "claude-memory" / "projects.json",
        claude_config=home / ".claude.json", jobs_dir=home / ".claude" / "jobs",
        wt_settings=tmp / "wt" / "settings.json", backup_root=tmp / "backups", home=home,
        running=lambda: [], git=None, rename=os.rename, sleep=sleep, clock=lambda: datetime(2026, 1, 1),
    )


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) if not isinstance(data, str) else data, encoding="utf-8")


def test_memory_links_keep_their_style(short_tmp):
    roots = _roots(short_tmp)
    apps, home = roots.apps_root, roots.home
    _write(roots.memory_projects, {"_home": "~", "WORK1": "{apps}/ZETA_WORK1", "Note": "~/Documents/Notebook",
                                   "AI": "{apps}/AlphaApp"})
    updates = [("work1", str(apps / "ZETA_WORK1"), str(apps / "GRP" / "ZETA_WORK1")),
               ("note", str(home / "Documents" / "Notebook"), str(home / "Docs" / "Note"))]
    assert memory_changes(roots, updates) == [
        ("WORK1", "{apps}/ZETA_WORK1", "{apps}/GRP/ZETA_WORK1"),
        ("Note", "~/Documents/Notebook", "~/Docs/Note"),
    ]
    assert update_memory_links(roots, updates, Undo()) == 2
    data = json.loads(roots.memory_projects.read_text(encoding="utf-8"))
    assert data == {"_home": "~", "WORK1": "{apps}/GRP/ZETA_WORK1", "Note": "~/Docs/Note", "AI": "{apps}/AlphaApp"}


def test_folder_trust_moves_the_key_and_new_fields_win(short_tmp):
    roots = _roots(short_tmp)
    old = roots.apps_root / "ZETA_WORK1"
    new = roots.apps_root / "GRP" / "ZETA_WORK1"
    projects = {
        old.as_posix(): {"hasTrustDialogAccepted": True, "allowedTools": []},
        (old / ".claude" / "worktrees" / "x").as_posix(): {"hasTrustDialogAccepted": True},
        new.as_posix(): {"hasTrustDialogAccepted": False, "x": 1},
        (roots.home / "Misc").as_posix(): {"hasTrustDialogAccepted": True},
    }
    _write(roots.claude_config, {"numStartups": 3, "projects": projects})
    renames = [(str(old), str(new))]
    assert trust_changes(roots, renames) == [
        (old.as_posix(), new.as_posix()),
        ((old / ".claude" / "worktrees" / "x").as_posix(), (new / ".claude" / "worktrees" / "x").as_posix()),
    ]
    undo = Undo()
    assert update_folder_trust(roots, renames, undo) == []
    data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
    assert data["numStartups"] == 3
    assert old.as_posix() not in data["projects"]
    merged = data["projects"][new.as_posix()]
    assert merged == {"hasTrustDialogAccepted": False, "allowedTools": [], "x": 1}
    assert (new / ".claude" / "worktrees" / "x").as_posix() in data["projects"]
    assert (roots.home / "Misc").as_posix() in data["projects"]


def test_folder_trust_is_reapplied_once_when_claude_rewrites_the_old_key(short_tmp):
    old = short_tmp / "home" / "Apps" / "A"
    new = short_tmp / "home" / "Apps" / "B"
    calls = []

    def claude_rewrites_once(seconds):
        calls.append(seconds)
        if len(calls) == 1:  # a running Claude Code puts the old key back from memory
            data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
            data["projects"][old.as_posix()] = {"hasTrustDialogAccepted": True}
            roots.claude_config.write_text(json.dumps(data), encoding="utf-8")

    roots = _roots(short_tmp, sleep=claude_rewrites_once)
    _write(roots.claude_config, {"projects": {old.as_posix(): {"hasTrustDialogAccepted": True}}})
    warnings = update_folder_trust(roots, [(str(old), str(new))], Undo())
    data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
    assert old.as_posix() not in data["projects"] and new.as_posix() in data["projects"]
    assert len(calls) == 2
    assert any("re-applied" in w for w in warnings)


def test_folder_trust_reports_when_it_still_does_not_stick(short_tmp):
    old = short_tmp / "home" / "Apps" / "A"
    new = short_tmp / "home" / "Apps" / "B"

    def always_puts_it_back(seconds):
        data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
        data["projects"][old.as_posix()] = {"hasTrustDialogAccepted": True}
        roots.claude_config.write_text(json.dumps(data), encoding="utf-8")

    roots = _roots(short_tmp, sleep=always_puts_it_back)
    _write(roots.claude_config, {"projects": {old.as_posix(): {"hasTrustDialogAccepted": True}}})
    warnings = update_folder_trust(roots, [(str(old), str(new))], Undo())
    assert any("did not stick" in w for w in warnings)


def _jobs(short_tmp: Path, roots: MoveRoots, old: Path):
    projects = roots.home / ".claude" / "projects"
    session = projects / encode(old) / "session.jsonl"
    session.parent.mkdir(parents=True)
    session.write_text(json.dumps({"cwd": str(old)}) + "\n", encoding="utf-8")
    affected = roots.jobs_dir / "j1" / "state.json"
    _write(affected, {"cwd": str(old), "originCwd": str(roots.home), "linkScanPath": str(session),
                      "linkScanOffset": "30", "name": "Beta"})
    untouched = roots.jobs_dir / "j2" / "state.json"
    _write(untouched, {"cwd": str(roots.home), "linkScanOffset": 5})
    return session, affected, untouched


def test_background_chats_follow_the_move_and_adjust_the_offset(either_tmp):
    short_tmp = either_tmp
    roots = _roots(short_tmp)
    old = roots.apps_root / "ZETA_WORK1"
    new = roots.apps_root / "GRP" / "ZETA_WORK1"
    session, affected, untouched = _jobs(short_tmp, roots, old)
    untouched_bytes = untouched.read_bytes()
    matches = find_matches(roots.home / ".claude" / "projects", [(str(old), str(new))])
    assert background_files(roots, [(str(old), str(new))], matches) == [affected]

    dst_session = matches[0].dst / "session.jsonl"
    sizes = {norm_key(session): (1000, 1100, dst_session)}  # keyed as the history copy keys it, however spelled
    assert update_background_chats(roots, [(str(old), str(new))], matches, sizes, Undo()) == 1
    state = json.loads(affected.read_text(encoding="utf-8"))
    assert state["cwd"] == str(new)
    assert state["originCwd"] == str(roots.home)
    assert state["linkScanPath"] == str(dst_session)
    assert state["linkScanOffset"] == str(1100 - (1000 - 30))  # new size minus the bytes that were after the offset
    assert untouched.read_bytes() == untouched_bytes


def test_terminal_profiles_keep_the_userprofile_form(short_tmp):
    roots = _roots(short_tmp)
    old = roots.home / "Apps" / "ZETA_WORK1"
    new = roots.home / "Apps" / "GRP" / "ZETA_WORK1"
    _write(roots.wt_settings, {"profiles": {"defaults": {}, "list": [
        {"name": "Beta", "startingDirectory": "%USERPROFILE%\\Apps\\ZETA_WORK1"},
        {"name": "Absolute", "startingDirectory": str(old)},
        {"name": "Docs", "startingDirectory": "%USERPROFILE%\\Documents"},
    ]}})
    renames = [(str(old), str(new))]
    assert len(terminal_changes(roots, renames)) == 2
    count, warnings = update_terminal_profiles(roots, renames, Undo())
    assert (count, warnings) == (2, [])
    profiles = json.loads(roots.wt_settings.read_text(encoding="utf-8"))["profiles"]["list"]
    assert profiles[0]["startingDirectory"] == "%USERPROFILE%\\Apps\\GRP\\ZETA_WORK1"
    assert profiles[1]["startingDirectory"] == str(new)
    assert profiles[2]["startingDirectory"] == "%USERPROFILE%\\Documents"


def test_unreadable_terminal_settings_are_skipped_with_a_warning(short_tmp):
    roots = _roots(short_tmp)
    roots.wt_settings.parent.mkdir(parents=True)
    roots.wt_settings.write_text("{ // comments are not JSON\n", encoding="utf-8")
    count, warnings = update_terminal_profiles(roots, [(str(short_tmp), str(short_tmp / "x"))], Undo())
    assert count == 0
    assert warnings and "Windows Terminal" in warnings[0]


def test_undo_of_folder_trust_reverses_only_the_renamed_keys_and_keeps_what_claude_wrote_since(short_tmp):
    """Claude Code keeps rewriting ~/.claude.json while sessions run, so undo edits the current file rather than
    putting back a snapshot of the old bytes."""
    roots = _roots(short_tmp)
    old = roots.apps_root / "A"
    new = roots.apps_root / "B"
    _write(roots.claude_config, {"numStartups": 3, "projects": {
        old.as_posix(): {"hasTrustDialogAccepted": True}, "C:/Other": {"x": 1}}})
    undo = Undo()
    assert update_folder_trust(roots, [(str(old), str(new))], undo) == []

    data = json.loads(roots.claude_config.read_text(encoding="utf-8"))  # Claude Code writes after the move
    data["numStartups"] = 9
    data["projects"]["D:/Added/Later"] = {"hasTrustDialogAccepted": True}
    roots.claude_config.write_text(json.dumps(data), encoding="utf-8")

    done, problems = undo.run()
    assert problems == []
    data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
    assert data["numStartups"] == 9
    assert data["projects"][old.as_posix()] == {"hasTrustDialogAccepted": True}
    assert new.as_posix() not in data["projects"]
    assert data["projects"]["C:/Other"] == {"x": 1}
    assert data["projects"]["D:/Added/Later"] == {"hasTrustDialogAccepted": True}


def test_undo_puts_back_what_the_new_key_held_before_the_move(short_tmp):
    roots = _roots(short_tmp)
    old = roots.apps_root / "A"
    new = roots.apps_root / "B"
    before = {"hasTrustDialogAccepted": False, "x": 1}
    _write(roots.claude_config, {"projects": {old.as_posix(): {"hasTrustDialogAccepted": True},
                                              new.as_posix(): before}})
    undo = Undo()
    update_folder_trust(roots, [(str(old), str(new))], undo)
    undo.run()
    data = json.loads(roots.claude_config.read_text(encoding="utf-8"))
    assert data["projects"][new.as_posix()] == before
    assert data["projects"][old.as_posix()] == {"hasTrustDialogAccepted": True}


def test_memory_apps_token_follows_the_projects_folder_unless_the_environment_names_one(short_tmp):
    roots = _roots(short_tmp)
    roots.apps_root = short_tmp / "Work"
    _write(roots.memory_projects, {"Foo": "{apps}/Foo"})
    updates = [("foo", str(roots.apps_root / "Foo"), str(roots.apps_root / "Grp" / "Foo"))]
    assert memory_changes(roots, updates) == [("Foo", "{apps}/Foo", "{apps}/Grp/Foo")]


def test_memory_apps_is_never_the_home_folder_or_above_it(short_tmp):
    roots = _roots(short_tmp)
    roots.apps_root = roots.home  # the automatic folder when there is no Projects folder
    _write(roots.memory_projects, {"Foo": "{apps}/Foo"})
    updates = [("foo", str(roots.home / "Projects" / "Foo"), str(roots.home / "Projects" / "Grp" / "Foo"))]
    assert memory_changes(roots, updates) == [("Foo", "{apps}/Foo", "{apps}/Grp/Foo")]  # read as ~\\Projects


def test_memory_apps_override_keeps_its_own_meaning_with_a_custom_projects_folder(short_tmp):
    roots = _roots(short_tmp)
    fixed = roots.home / "Shared" / "Apps"
    roots.apps_root = short_tmp / "Work"  # the custom Projects folder
    roots.memory_apps = fixed             # what {apps} means in claude-memory
    _write(roots.memory_projects, {"Foo": "{apps}/Foo", "Bar": "~/Bar"})
    updates = [("foo", str(fixed / "Foo"), str(fixed / "Grp" / "Foo")),
               ("w", str(roots.apps_root / "W"), str(roots.apps_root / "V"))]
    assert memory_changes(roots, updates) == [("Foo", "{apps}/Foo", "{apps}/Grp/Foo")]  # read as the override
    # a path in the custom folder is never written as {apps}/...
    _write(roots.memory_projects, {"W": str(roots.apps_root / "W")})
    assert memory_changes(roots, updates) == [("W", str(roots.apps_root / "W"), str(roots.apps_root / "V"))]
