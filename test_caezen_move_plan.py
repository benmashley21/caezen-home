"""Tests for the plan of a project move: which folders rename, what is created, what blocks, and the steps.

Plans only read. Each test works in a temp home with an Apps folder, a fake `claude agents` and a git
runner that reports no worktrees, so the real Claude folders and projects.json are never touched.
"""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from caezen_memory import encode
from caezen_move import plan_move
from caezen_move_roots import MoveRoots


def _row(key, name, path="", parent="", misc=False):
    row = {"key": key, "name": name, "path": path, "color": "#0062cc", "keywords": [], "archived": False}
    if parent:
        row["parent"] = parent
    if misc:
        row["misc"] = True
    return row


def _no_git(args, cwd):
    return subprocess.CompletedProcess(["git", *args], 0, stdout="", stderr="")


def _roots(tmp: Path, rows: list, running=lambda: []) -> MoveRoots:
    data = tmp / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "projects.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    home = tmp / "home"
    return MoveRoots(
        projects_file=data / "projects.json", apps_root=home / "Apps", claude_projects=tmp / "claude" / "projects",
        memory_projects=tmp / "claude" / "memory.json", claude_config=home / ".claude.json",
        jobs_dir=tmp / "claude" / "jobs", wt_settings=tmp / "wt" / "settings.json",
        backup_root=data / "backups", home=home, running=running, git=_no_git,
        rename=os.rename, sleep=lambda s: None, clock=lambda: datetime(2026, 11, 17, 12, 0, 0),
    )


@pytest.fixture
def apps(short_tmp):
    root = short_tmp / "home" / "Apps"
    for name in ("AlphaApp", "ZETA_WORK1", "ZETA"):
        (root / name).mkdir(parents=True)
    (short_tmp / "home" / "Misc").mkdir(parents=True)
    return root


def _misc(short_tmp):
    return _row("misc", "Misc", str(short_tmp / "home" / "Misc"), misc=True)


def _steps(result, kind):
    return [s for s in result["steps"] if s["kind"] == kind]


def _moves(result):
    return [(s["from"], s["to"]) for s in _steps(result, "move_folder")]


def test_moving_into_a_folder_project_moves_its_folder(short_tmp, apps):
    rows = [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1")),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"))]
    result = plan_move("ai", "work1", _roots(short_tmp, rows))
    assert result["ok"] and result["blockers"] == []
    assert _moves(result) == [(str(apps / "AlphaApp"), str(apps / "ZETA_WORK1" / "AlphaApp"))]
    assert _steps(result, "create_folder") == []


def test_moving_into_a_folderless_group_creates_its_folder_first(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    creates = _steps(result, "create_folder")
    assert [c["to"] for c in creates] == [str(apps / "GRP")]
    assert _moves(result) == [(str(apps / "ZETA_WORK1"), str(apps / "GRP" / "ZETA_WORK1"))]
    kinds = [s["kind"] for s in result["steps"]]
    assert kinds.index("create_folder") < kinds.index("move_folder")


def test_moving_into_a_project_whose_folder_is_missing_is_blocked(short_tmp, apps):
    gone = apps / "Gone"  # the new parent's folder is recorded but not on disk
    rows = [_misc(short_tmp), _row("gone", "Gone", str(gone)), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "gone", _roots(short_tmp, rows))
    assert result["ok"] is False
    assert any(b.startswith("Location not found:") and str(gone) in b for b in result["blockers"])


def test_moving_into_a_group_whose_folder_is_created_by_this_move_is_not_blocked(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows))
    assert result["ok"] and result["blockers"] == []


def test_group_inside_a_folder_project_creates_its_folder_inside_that_folder(short_tmp, apps):
    rows = [_misc(short_tmp), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("grp2", "GRP2", parent="zeta"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp2", _roots(short_tmp, rows))
    assert [c["to"] for c in _steps(result, "create_folder")] == [str(apps / "ZETA" / "GRP2")]
    assert _moves(result) == [(str(apps / "ZETA_WORK1"), str(apps / "ZETA" / "GRP2" / "ZETA_WORK1"))]


def test_moving_to_top_level_from_inside_the_old_parent_folder_goes_to_apps(short_tmp, apps):
    inner = apps / "ZETA" / "WORK1Inner"
    inner.mkdir(parents=True)
    rows = [_misc(short_tmp), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("work1", "WORK1", str(inner), parent="zeta")]
    result = plan_move("work1", "", _roots(short_tmp, rows))
    assert _moves(result) == [(str(inner), str(apps / "WORK1Inner"))]


def test_moving_to_top_level_leaves_a_folder_outside_the_old_parent_where_it_is(short_tmp, apps):
    elsewhere = short_tmp / "Elsewhere" / "Thing"
    elsewhere.mkdir(parents=True)
    rows = [_misc(short_tmp), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("thing", "Thing", str(elsewhere), parent="zeta")]
    result = plan_move("thing", "", _roots(short_tmp, rows))
    assert result["ok"]
    assert _moves(result) == []
    assert [s["kind"] for s in result["steps"]] == ["tree"]


def test_subtree_move_rewrites_inside_children_and_moves_outside_children(short_tmp, apps):
    inside = apps / "ZETA" / "ZETA_WORK1"
    inside.mkdir(parents=True)
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("work1", "WORK1", str(inside), parent="zeta"),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"), parent="zeta")]
    result = plan_move("zeta", "grp", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    assert _moves(result) == [
        (str(apps / "ZETA"), str(apps / "GRP" / "ZETA")),
        (str(apps / "AlphaApp"), str(apps / "GRP" / "ZETA" / "AlphaApp")),
    ]
    assert _steps(result, "project_paths")[0]["detail"] == "Update 2 sub-project paths"


def test_child_of_a_folderless_group_goes_into_the_nearest_folder_above_it(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("loose", "Loose group", parent="zeta"),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"), parent="loose")]
    result = plan_move("zeta", "grp", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "ZETA"), str(apps / "GRP" / "ZETA")),
                              (str(apps / "AlphaApp"), str(apps / "GRP" / "ZETA" / "AlphaApp"))]


def test_misc_cannot_move(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "GRP")]
    result = plan_move("misc", "grp", _roots(short_tmp, rows))
    assert not result["ok"]
    assert any("Misc" in b for b in result["blockers"])


def test_existing_target_folder_blocks(short_tmp, apps):
    (apps / "GRP" / "ZETA_WORK1").mkdir(parents=True)
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows))
    assert any("already exists" in b for b in result["blockers"])


def test_running_chat_in_the_folder_blocks(short_tmp, apps):
    cwd = str(apps / "ZETA_WORK1" / ".claude" / "worktrees" / "x")
    running = lambda: [{"cwd": cwd, "status": "busy", "state": "working", "kind": "background"}]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1 · Beta", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["blockers"] == ["WORK1 · Beta is running there — stop it first"]


def test_a_chat_with_no_status_is_finished_by_the_same_rule_the_chat_list_uses(short_tmp, apps):
    # Job.running: only busy or idle, and not finished, holds a folder. A record with an empty status has finished.
    cwd = str(apps / "ZETA_WORK1")
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    finished = lambda: [{"cwd": cwd, "status": "", "state": "working"}]
    assert plan_move("work1", "grp", _roots(short_tmp, rows, finished))["blockers"] == []


def test_finished_chat_does_not_block(short_tmp, apps):
    running = lambda: [{"cwd": str(apps / "ZETA_WORK1"), "state": "done", "status": "idle"}]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["blockers"] == []


def test_busy_or_idle_chat_with_no_state_blocks_and_a_finished_one_does_not(short_tmp, apps):
    # Job.running: status busy or idle, and state not done/stopped/failed/exited. A null state is not finished.
    cwd = str(apps / "ZETA_WORK1")
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    idle = lambda: [{"cwd": cwd, "status": "idle", "state": None}]
    busy = lambda: [{"cwd": cwd, "status": "busy", "state": None}]
    done = lambda: [{"cwd": cwd, "status": "idle", "state": "done"}]
    assert plan_move("work1", "grp", _roots(short_tmp, rows, idle))["blockers"] == ["WORK1 is running there — stop it first"]
    assert plan_move("work1", "grp", _roots(short_tmp, rows, busy))["blockers"] == ["WORK1 is running there — stop it first"]
    assert plan_move("work1", "grp", _roots(short_tmp, rows, done))["blockers"] == []


def test_failing_chat_check_blocks_rather_than_guessing(short_tmp, apps):
    def broken():
        raise OSError("claude was not found on PATH")
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, broken))
    assert any("Couldn't check for running chats" in b for b in result["blockers"])


def test_moving_a_folder_into_itself_is_blocked(short_tmp, apps):
    inner = apps / "ZETA_WORK1" / "AI_INNER"
    inner.mkdir(parents=True)
    rows = [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1")),
            _row("ai", "AlphaApp", str(inner))]
    result = plan_move("work1", "ai", _roots(short_tmp, rows))
    assert any("inside itself" in b or "inside" in b for b in result["blockers"])


def test_missing_folder_blocks(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("gone", "Gone", str(apps / "Gone"))]
    result = plan_move("gone", "grp", _roots(short_tmp, rows))
    assert any("Folder not found" in b for b in result["blockers"])


def test_unchanged_parent_plans_nothing(short_tmp, apps):
    rows = [_misc(short_tmp), _row("ai", "AlphaApp", str(apps / "AlphaApp"))]
    result = plan_move("ai", "", _roots(short_tmp, rows))
    assert result == {"ok": True, "steps": [], "warnings": [], "blockers": [], "stoppable": [], "stop_only": False}


def test_folderless_group_moving_has_only_the_tree_step(short_tmp, apps):
    rows = [_misc(short_tmp), _row("grp", "Loose"), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))]
    result = plan_move("grp", "work1", _roots(short_tmp, rows))
    assert [s["kind"] for s in result["steps"]] == ["tree"]


def test_hypothetical_group_in_memory_is_planned_without_saving(short_tmp, apps):
    rows = [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1")), _row("newgrp", "NewGrp")]
    roots = _roots(short_tmp, [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1"))])
    result = plan_move("work1", "newgrp", roots, rows=rows)
    assert [s["to"] for s in _steps(result, "create_folder")] == [str(apps / "NewGrp")]


def test_chat_history_is_listed_and_counted(short_tmp, apps):
    src = short_tmp / "claude" / "projects" / encode(apps / "AlphaApp")
    src.mkdir(parents=True)
    (src / "one.jsonl").write_text(json.dumps({"cwd": str(apps / "AlphaApp")}) + "\n", encoding="utf-8")
    rows = [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1")),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"))]
    result = plan_move("ai", "work1", _roots(short_tmp, rows))
    assert [s["detail"] for s in _steps(result, "chat_history")] == ["Move 1 chat history (1 chat)"]


def test_chat_history_conflict_blocks(short_tmp, apps):
    src = short_tmp / "claude" / "projects" / encode(apps / "AlphaApp")
    src.mkdir(parents=True)
    (src / "one.jsonl").write_text(json.dumps({"cwd": str(apps / "AlphaApp")}) + "\n", encoding="utf-8")
    dst = short_tmp / "claude" / "projects" / encode(apps / "ZETA_WORK1" / "AlphaApp")
    dst.mkdir(parents=True)
    (dst / "one.jsonl").write_text("{}\n", encoding="utf-8")
    rows = [_misc(short_tmp), _row("work1", "WORK1", str(apps / "ZETA_WORK1")),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"))]
    result = plan_move("ai", "work1", _roots(short_tmp, rows))
    assert any("chat history" in b for b in result["blockers"])


def test_a_running_chat_is_offered_as_stoppable_and_is_the_only_blocker(short_tmp, apps):
    cwd = str(apps / "ZETA_WORK1")
    running = lambda: [{"cwd": cwd, "status": "busy", "state": "working", "sessionId": "s-1", "id": "abc12345",
                        "name": "WORK1 chat"}]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["blockers"] == ["WORK1 is running there — stop it first"]
    assert result["stoppable"] == [{"session": "s-1", "id": "abc12345", "title": "WORK1 chat"}]
    assert result["stop_only"] is True
    assert result["ok"] is False


def test_two_running_chats_in_one_folder_are_both_stoppable_under_one_message(short_tmp, apps):
    cwd = str(apps / "ZETA_WORK1")
    running = lambda: [
        {"cwd": cwd, "status": "busy", "state": "working", "sessionId": "s-1", "id": "aaaa1111", "name": "one"},
        {"cwd": cwd, "status": "idle", "state": "working", "sessionId": "s-2", "id": "bbbb2222", "name": "two"},
    ]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["blockers"] == ["WORK1 is running there — stop it first"]
    assert [c["session"] for c in result["stoppable"]] == ["s-1", "s-2"]
    assert result["stop_only"] is True


def test_a_running_chat_with_an_unsafe_id_is_a_blocker_that_cannot_be_stopped(short_tmp, apps):
    cwd = str(apps / "ZETA_WORK1")
    running = lambda: [{"cwd": cwd, "status": "busy", "state": "working", "sessionId": "s-1", "id": "a b"}]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["stoppable"] == []
    assert result["stop_only"] is False


def test_a_running_chat_plus_another_blocker_is_not_stop_only(short_tmp, apps):
    (apps / "GRP" / "ZETA_WORK1").mkdir(parents=True)
    cwd = str(apps / "ZETA_WORK1")
    running = lambda: [{"cwd": cwd, "status": "busy", "state": "working", "sessionId": "s-1", "id": "abc12345"}]
    rows = [_misc(short_tmp), _row("grp", "GRP"), _row("work1", "WORK1", cwd)]
    result = plan_move("work1", "grp", _roots(short_tmp, rows, running))
    assert result["stoppable"] and result["stop_only"] is False
