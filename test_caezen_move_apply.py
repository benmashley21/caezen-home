"""End-to-end tests for caezen_move.apply_move on a temp home: a real git repo with a real worktree, a Claude
history folder with a memory junction, and every config file that keys data to the folder path.

Rollback is checked by making a late step fail, and the open-folder refusal by making the rename probe fail.
"""
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from caezen_memory import encode
import caezen_move
from caezen_move import apply_move
from caezen_move_paths import norm_key
from caezen_move_roots import MoveRoots
import caezen_move_config as config

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is needed for the worktree checks")


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.com", *args],
                          cwd=str(cwd), capture_output=True, text=True, check=True)


def _git_runner(args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False)


def _junction(link: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def _has_worktree(listed, path) -> bool:
    """Whether git's porcelain listing names the folder path, however either is spelled (8.3 short name or long, case,
    slashes). Compared by the file system's own identity (samefile), not by the code under test."""
    named = [line[len("worktree "):] for line in listed.splitlines() if line.startswith("worktree ")]
    return any(os.path.exists(p) and os.path.samefile(p, path) for p in named)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _jsonl(*objects) -> str:
    return "".join(json.dumps(o) + "\n" for o in objects)


@pytest.fixture(params=["plain", "8dot3"])
def world(request):
    """The whole scene of a move, in an ordinary temp folder and in one spelled as a runner's 8.3 short path, where
    git names every folder by its long name."""
    short_tmp = request.getfixturevalue("short_tmp" if request.param == "plain" else "runner_tmp")
    home = short_tmp / "home"
    apps = home / "Apps"
    claude = home / ".claude"
    data = claude / "caezen"
    old = apps / "ZETA_WORK1"
    ai = apps / "AlphaApp"
    for folder in (old, ai, home / "Misc"):
        folder.mkdir(parents=True)
    _git(old, "init", "-q")
    _git(old, "commit", "-q", "--allow-empty", "-m", "init")
    worktree = old / ".claude" / "worktrees" / "x"
    worktree.parent.mkdir(parents=True)
    _git(old, "worktree", "add", "-q", "-b", "wt-x", str(worktree))

    rows = [
        {"key": "misc", "name": "Misc", "path": str(home / "Misc"), "color": "#8a94a6", "keywords": [], "misc": True},
        {"key": "grp", "name": "GRP", "path": "", "color": "#0062cc", "keywords": []},
        {"key": "work1", "name": "WORK1 · Beta", "path": str(old), "color": "#5b96ad", "keywords": ["work1"]},
        {"key": "ai", "name": "AlphaApp", "path": str(ai), "color": "#8b7fe0", "keywords": []},
    ]
    data.mkdir(parents=True)
    (data / "projects.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    projects = claude / "projects"
    history = projects / encode(old)
    (history / "subagents").mkdir(parents=True)
    (history / "session.jsonl").write_text(_jsonl(
        {"type": "user", "cwd": str(old), "text": "one"},
        {"type": "user", "cwd": "C:\\Elsewhere", "text": "two"},
        {"type": "assistant", "cwd": str(old) + "-old"}), encoding="utf-8")
    (history / "subagents" / "agent.jsonl").write_text(_jsonl({"cwd": str(old / "sub")}), encoding="utf-8")
    store = short_tmp / "memory-store"
    store.mkdir()
    (store / "note.md").write_text("note", encoding="utf-8")
    _junction(history / "memory", store)
    wt_history = projects / encode(worktree)
    wt_history.mkdir(parents=True)
    (wt_history / "w.jsonl").write_text(_jsonl({"cwd": str(worktree)}), encoding="utf-8")
    sibling = projects / encode(str(old) + "-old")
    sibling.mkdir(parents=True)
    (sibling / "s.jsonl").write_text(_jsonl({"cwd": str(old) + "-old"}), encoding="utf-8")

    config_file = home / ".claude.json"
    config_file.write_text(json.dumps({"numStartups": 2, "projects": {
        old.as_posix(): {"hasTrustDialogAccepted": True},
        worktree.as_posix(): {"hasTrustDialogAccepted": True},
        (home / "Misc").as_posix(): {"hasTrustDialogAccepted": True},
    }}, indent=2), encoding="utf-8")

    memory = claude / "claude-memory" / "projects.json"
    memory.parent.mkdir(parents=True)
    memory.write_text(json.dumps({"_home": "~", "WORK1": "{apps}/ZETA_WORK1", "AI": "{apps}/AlphaApp"}, indent=2),
                      encoding="utf-8")

    jobs = claude / "jobs"
    (jobs / "j1").mkdir(parents=True)
    (jobs / "j1" / "state.json").write_text(json.dumps({
        "cwd": str(old), "originCwd": str(home), "linkScanPath": str(history / "session.jsonl"),
        "linkScanOffset": "40"}, indent=2), encoding="utf-8")
    (jobs / "j2").mkdir(parents=True)
    (jobs / "j2" / "state.json").write_text(json.dumps({"cwd": str(home)}, indent=2), encoding="utf-8")

    wt = short_tmp / "wt" / "settings.json"
    wt.parent.mkdir(parents=True)
    wt.write_text(json.dumps({"profiles": {"list": [
        {"name": "Beta", "startingDirectory": "%USERPROFILE%\\Apps\\ZETA_WORK1"},
        {"name": "Docs", "startingDirectory": "%USERPROFILE%\\Documents"},
    ]}}, indent=4), encoding="utf-8")

    roots = MoveRoots(
        projects_file=data / "projects.json", apps_root=apps, claude_projects=projects,
        memory_projects=memory, claude_config=config_file, jobs_dir=jobs, wt_settings=wt,
        backup_root=data / "backups", home=home, running=lambda: [], git=_git_runner,
        rename=os.rename, sleep=lambda s: None, clock=lambda: datetime(2026, 11, 17, 12, 0, 0),
    )
    return {"roots": roots, "home": home, "apps": apps, "old": old, "ai": ai, "worktree": worktree,
            "history": history, "store": store, "wt_history": wt_history, "sibling": sibling,
            "config": config_file, "memory": memory, "jobs": jobs, "wt": wt, "data": data}


def _snapshot(w):
    return {
        "projects": _sha(w["data"] / "projects.json"),
        "claude_json": json.loads(w["config"].read_text(encoding="utf-8")),  # parsed: undo edits keys, not bytes
        "memory": _sha(w["memory"]),
        "state1": _sha(w["jobs"] / "j1" / "state.json"),
        "wt": _sha(w["wt"]),
        "session": _sha(w["history"] / "session.jsonl"),
    }


def test_a_move_renames_the_folder_and_migrates_everything_keyed_to_it(world):
    old, apps = world["old"], world["apps"]
    new = apps / "GRP" / "ZETA_WORK1"
    session_size = (world["history"] / "session.jsonl").stat().st_size
    result = apply_move("work1", "grp", world["roots"])
    assert result["ok"], result["message"]

    # the folder itself, with its git repo and worktree
    assert new.is_dir() and not old.exists()
    listed = _git(new, "worktree", "list", "--porcelain").stdout.replace("/", "\\")
    assert _has_worktree(listed, new / ".claude" / "worktrees" / "x")

    # projects.json: the row carries its new path and parent
    rows = {r["key"]: r for r in json.loads(world["data"].joinpath("projects.json").read_text(encoding="utf-8"))}
    assert rows["work1"]["path"] == str(new) and rows["work1"]["parent"] == "grp"
    assert rows["ai"]["path"] == str(world["ai"])
    assert rows["grp"]["path"] == str(apps / "GRP")

    # Claude chat history moved, rewritten only for the moved folder, memory junction still works
    dst = world["history"].parent / encode(new)
    lines = (dst / "session.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["cwd"] == str(new)
    assert json.loads(lines[1])["cwd"] == "C:\\Elsewhere"
    assert json.loads(lines[2])["cwd"] == str(old) + "-old"
    assert json.loads((dst / "subagents" / "agent.jsonl").read_text(encoding="utf-8"))["cwd"] == str(new / "sub")
    assert os.path.isjunction(dst / "memory") and (dst / "memory" / "note.md").read_text(encoding="utf-8") == "note"
    assert not world["history"].exists()
    wt_dst = world["wt_history"].parent / encode(str(new / ".claude" / "worktrees" / "x"))
    assert json.loads((wt_dst / "w.jsonl").read_text(encoding="utf-8"))["cwd"] == str(new / ".claude" / "worktrees" / "x")
    assert world["sibling"].exists()  # a sibling folder's history is not touched

    # folder trust follows the folder, and the other project keeps its entry
    trust = json.loads(world["config"].read_text(encoding="utf-8"))
    assert trust["numStartups"] == 2
    assert old.as_posix() not in trust["projects"]
    assert new.as_posix() in trust["projects"]
    assert (new / ".claude" / "worktrees" / "x").as_posix() in trust["projects"]
    assert (world["home"] / "Misc").as_posix() in trust["projects"]

    # Claude memory link, background chat and Windows Terminal profile
    memory = json.loads(world["memory"].read_text(encoding="utf-8"))
    assert memory == {"_home": "~", "WORK1": "{apps}/GRP/ZETA_WORK1", "AI": "{apps}/AlphaApp"}
    state = json.loads((world["jobs"] / "j1" / "state.json").read_text(encoding="utf-8"))
    new_session = dst / "session.jsonl"
    assert state["cwd"] == str(new) and state["originCwd"] == str(world["home"])
    assert state["linkScanPath"] == str(new_session)
    assert state["linkScanOffset"] == str(new_session.stat().st_size - (session_size - 40))
    profiles = json.loads(world["wt"].read_text(encoding="utf-8"))["profiles"]["list"]
    assert profiles[0]["startingDirectory"] == "%USERPROFILE%\\Apps\\GRP\\ZETA_WORK1"
    assert profiles[1]["startingDirectory"] == "%USERPROFILE%\\Documents"

    # a backup with the manifest and the move log
    backup = Path(result["backup"])
    assert (backup / "manifest.json").exists() and (backup / "move_log.json").exists()
    assert (backup / "projects.json").exists() and (backup / "history").is_dir()


def test_a_late_failure_rolls_every_step_back(world, monkeypatch):
    old, apps = world["old"], world["apps"]
    before = _snapshot(world)

    def disk_full(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(config, "update_background_chats", disk_full)
    result = apply_move("work1", "grp", world["roots"])
    assert result["ok"] is False
    assert "disk full" in result["message"] and "nothing was moved" in result["message"].lower()

    assert old.is_dir() and not (apps / "GRP" / "ZETA_WORK1").exists()
    assert _snapshot(world) == before
    assert world["history"].is_dir() and os.path.isjunction(world["history"] / "memory")
    assert (world["history"] / "memory" / "note.md").read_text(encoding="utf-8") == "note"
    assert not (world["history"].parent / encode(apps / "GRP" / "ZETA_WORK1")).exists()
    listed = _git(old, "worktree", "list", "--porcelain").stdout.replace("/", "\\")
    assert _has_worktree(listed, old / ".claude" / "worktrees" / "x")


def test_files_open_in_the_folder_refuse_the_move_and_change_nothing(world, monkeypatch):
    import caezen_move_paths
    monkeypatch.setattr(caezen_move_paths, "_lock_pause", lambda s: None)  # a lock that never lifts: skip the back-off
    old = world["old"]
    real_rename = os.rename

    def locked(src, dst):
        if Path(src) == old:
            raise PermissionError("in use")
        real_rename(src, dst)

    roots = world["roots"]
    roots = MoveRoots(**{**roots.__dict__, "rename": locked})
    before = _snapshot(world)
    result = apply_move("work1", "grp", roots)
    assert result["ok"] is False
    assert "files are open" in result["message"]
    assert old.is_dir()
    assert _snapshot(world) == before
    assert not (world["data"] / "backups").exists()


def test_two_moves_of_one_project_in_the_same_second_keep_both_backups(world):
    """The clock is fixed, so both moves stamp the same backup name; the second gets a -2 suffix."""
    first = apply_move("work1", "grp", world["roots"])
    assert first["ok"], first["message"]
    second = apply_move("work1", "", world["roots"])
    assert second["ok"], second["message"]
    assert Path(first["backup"]).name == "20261117-120000-move-work1"
    assert Path(second["backup"]).name == "20261117-120000-move-work1-2"
    assert json.loads((Path(first["backup"]) / "manifest.json").read_text(encoding="utf-8"))["status"] == "done"
    assert json.loads((Path(second["backup"]) / "manifest.json").read_text(encoding="utf-8"))["status"] == "done"


def test_a_blocked_plan_changes_nothing(world):
    before = _snapshot(world)
    result = apply_move("misc", "grp", world["roots"])
    assert result["ok"] is False
    assert "Misc" in result["message"]
    assert _snapshot(world) == before


def test_the_api_plans_and_applies_through_the_bridge(world):
    from caezen_app import Api
    from caezen_data import Snapshot, load_projects
    from caezen_projects import ProjectStore

    projects_file = world["data"] / "projects.json"
    api = Api(store=ProjectStore(projects_file), move_roots=world["roots"],
              projects_loader=lambda: load_projects(projects_file), snapshot_loader=Snapshot,
              home_dir=world["home"])
    plan = api.plan_move("ai", "work1")
    assert plan["ok"] and [s["kind"] for s in plan["steps"]][:1] == ["tree"]
    assert any("Git repository" in w for w in plan["warnings"])  # work1 is a repo, so AlphaApp's folder does not go inside it
    done = api.apply_move("ai", "work1")
    assert done["ok"], done.get("message")
    assert world["ai"].is_dir() and not (world["old"] / "AlphaApp").exists()
    assert done["data"]["projects"]


def _with_rename(roots, rename):
    return MoveRoots(**{**roots.__dict__, "rename": rename})


def test_a_probe_that_cannot_be_renamed_back_gives_the_preflight_message_and_no_crash(world, monkeypatch):
    import caezen_move_paths
    monkeypatch.setattr(caezen_move_paths, "_lock_pause", lambda s: None)  # a lock that never lifts: skip the back-off
    old = world["old"]
    real_rename = os.rename

    def cannot_come_back(src, dst):
        if str(src).endswith(".caezen-move-check"):
            raise PermissionError("in use")
        real_rename(src, dst)

    result = apply_move("work1", "grp", _with_rename(world["roots"], cannot_come_back))
    assert result["ok"] is False
    assert result["message"].startswith(str(old) + ".caezen-move-check")
    assert "could not be renamed back to" in result["message"] and result["message"].endswith("rename it back by hand")
    assert "Something went wrong" not in result["message"]
    assert Path(str(old) + ".caezen-move-check").is_dir()  # the folder is left where the probe put it, for the user


def test_a_rename_that_is_briefly_locked_is_retried_and_the_move_goes_through(world, monkeypatch):
    """Antivirus can hold a folder for a moment just after it was renamed. A short-lived PermissionError
    is retried after a pause, so the probe and the move still go through."""
    import caezen_move_paths
    old = world["old"]
    real_rename = os.rename
    denied = {"left": 2}
    naps = []

    def briefly_locked(src, dst):
        if str(src).endswith(".caezen-move-check") and denied["left"]:
            denied["left"] -= 1
            raise PermissionError("[WinError 5] Access is denied")
        real_rename(src, dst)

    real_pause = caezen_move_paths._lock_pause  # still really pauses: a real antivirus lock can follow the fake ones
    monkeypatch.setattr(caezen_move_paths, "_lock_pause", lambda s: (naps.append(s), real_pause(s)))
    result = apply_move("work1", "grp", _with_rename(world["roots"], briefly_locked))
    assert result["ok"], result["message"]
    assert not old.exists() and not Path(str(old) + ".caezen-move-check").exists()
    assert len(naps) >= 2


def test_a_journal_that_cannot_start_is_a_failed_move_with_a_message_not_a_crash(world, monkeypatch):
    from caezen_move import Journal
    old = world["old"]

    def no_folder(self):
        raise OSError(3, "The system cannot find the path specified")

    monkeypatch.setattr(Journal, "start", no_folder)
    result = apply_move("work1", "grp", world["roots"])
    assert result["ok"] is False
    assert result["message"].startswith("The move failed:")
    assert "Something went wrong" not in result["message"]
    assert old.is_dir()


def test_an_interrupt_during_the_move_still_rolls_everything_back_and_is_raised_again(world, monkeypatch):
    before = _snapshot(world)

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(config, "update_background_chats", interrupted)
    with pytest.raises(KeyboardInterrupt):
        apply_move("work1", "grp", world["roots"])
    assert world["old"].is_dir() and not (world["apps"] / "GRP" / "ZETA_WORK1").exists()
    assert _snapshot(world) == before


def test_moving_a_project_to_the_parent_it_already_has_is_a_no_op(world):
    before = _snapshot(world)
    result = apply_move("ai", "", world["roots"])
    assert result == {"ok": True, "message": "Already there — nothing to move", "backup": "", "warnings": [],
                      "steps": []}
    assert not (world["data"] / "backups").exists()
    assert _snapshot(world) == before


def test_a_git_repair_undo_that_fails_is_reported_not_silent(world, monkeypatch):
    old = world["old"]

    def repair_that_only_fails_going_back(args, cwd):
        if args[:2] == ["worktree", "repair"] and norm_key(cwd) == norm_key(old):
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="cannot repair")
        return _git_runner(args, cwd)

    def profile_write_fails(*args, **kwargs):
        raise RuntimeError("profile write failed")

    monkeypatch.setattr(config, "update_terminal_profiles", profile_write_fails)
    roots = _with_rename(world["roots"], os.rename)
    roots = MoveRoots(**{**roots.__dict__, "git": repair_that_only_fails_going_back})
    result = apply_move("work1", "grp", roots)
    assert result["ok"] is False
    assert "could not be put back" in result["message"] and "point the worktrees" in result["message"]


@pytest.mark.parametrize("failure", ["git_repair", "terminal_profile", "projects_json"])
def test_a_failure_at_any_late_step_rolls_back_the_whole_move(world, monkeypatch, failure):
    apps = world["apps"]
    new = apps / "GRP" / "ZETA_WORK1"
    before = _snapshot(world)
    roots = world["roots"]
    if failure == "git_repair":
        def repair_fails_in_the_new_folder(args, cwd):
            if args[:2] == ["worktree", "repair"] and norm_key(cwd) == norm_key(new):
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="repair refused")
            return _git_runner(args, cwd)
        roots = MoveRoots(**{**roots.__dict__, "git": repair_fails_in_the_new_folder})
    elif failure == "terminal_profile":
        def profile_write_fails(*args, **kwargs):
            raise RuntimeError("profile write failed")
        monkeypatch.setattr(config, "update_terminal_profiles", profile_write_fails)
    else:
        def rows_fail(*args, **kwargs):
            raise RuntimeError("projects.json write failed")
        monkeypatch.setattr(caezen_move, "rows_after", rows_fail)

    result = apply_move("work1", "grp", roots)
    assert result["ok"] is False
    assert result["message"].startswith("The move failed:")
    assert _snapshot(world) == before
    assert world["old"].is_dir() and not new.exists()
    assert not (world["history"].parent / encode(new)).exists()
    listed = _git(world["old"], "worktree", "list", "--porcelain").stdout.replace("/", "\\")
    assert _has_worktree(listed, world["old"] / ".claude" / "worktrees" / "x")


def test_the_interrupted_scan_finds_running_manifests_and_dismissing_marks_them_interrupted(short_tmp):
    from caezen_move import dismiss_interrupted, interrupted_moves

    backups = short_tmp / "backups"
    running = backups / "20261117-120000-move-work1"
    done = backups / "20261116-090000-move-ai"
    running.mkdir(parents=True)
    done.mkdir(parents=True)
    (running / "manifest.json").write_text(json.dumps({
        "key": "work1", "new_parent": "grp", "status": "running",
        "steps": [{"kind": "move_folder", "detail": "old → new"}]}), encoding="utf-8")
    (done / "manifest.json").write_text(json.dumps({"key": "ai", "status": "done", "steps": []}), encoding="utf-8")
    found = interrupted_moves(backups)
    assert [f["folder"] for f in found] == [str(running)]
    assert found[0]["key"] == "work1" and found[0]["new_parent"] == "grp"
    assert found[0]["steps"] == [{"kind": "move_folder", "detail": "old → new"}]

    dismiss_interrupted(running)
    assert interrupted_moves(backups) == []
    assert json.loads((running / "manifest.json").read_text(encoding="utf-8"))["status"] == "interrupted"


def test_a_missing_or_unreadable_backup_root_has_nothing_to_show(short_tmp):
    from caezen_move import interrupted_moves

    assert interrupted_moves(short_tmp / "nowhere") == []
    broken = short_tmp / "backups" / "bad"
    broken.mkdir(parents=True)
    (broken / "manifest.json").write_text("{not json", encoding="utf-8")
    assert interrupted_moves(short_tmp / "backups") == []


def test_the_bridge_reports_a_move_in_flight_while_it_runs(world, monkeypatch):
    from caezen_app import Api
    from caezen_data import Snapshot, load_projects
    from caezen_projects import ProjectStore
    import caezen_app_projects

    projects_file = world["data"] / "projects.json"
    api = Api(store=ProjectStore(projects_file), move_roots=world["roots"],
              projects_loader=lambda: load_projects(projects_file), snapshot_loader=Snapshot, home_dir=world["home"])
    seen = []
    real = caezen_app_projects.apply_move

    def watching(*args, **kwargs):
        seen.append(api.move_in_flight())
        return real(*args, **kwargs)

    monkeypatch.setattr(caezen_app_projects, "apply_move", watching)
    assert api.move_in_flight() is False
    assert api.apply_move("ai", "work1")["ok"]
    assert seen == [True] and api.move_in_flight() is False


def test_the_bridge_lists_an_interrupted_move_and_dismisses_only_a_backup_folder(world):
    from caezen_app import Api
    from caezen_data import Snapshot, load_projects
    from caezen_projects import ProjectStore

    projects_file = world["data"] / "projects.json"
    api = Api(store=ProjectStore(projects_file), move_roots=world["roots"],
              projects_loader=lambda: load_projects(projects_file), snapshot_loader=Snapshot, home_dir=world["home"])
    backups = world["data"] / "backups"
    stuck = backups / "20261117-120000-move-work1"
    stuck.mkdir(parents=True)
    (stuck / "manifest.json").write_text(json.dumps({"key": "work1", "new_parent": "grp", "status": "running",
                                                     "steps": []}), encoding="utf-8")
    listed = api.interrupted_moves()
    assert listed["ok"] and [m["folder"] for m in listed["data"]] == [str(stuck)]

    refused = api.dismiss_interrupted_move(str(world["home"] / "Documents"))
    assert refused["ok"] is False
    assert api.dismiss_interrupted_move(str(stuck))["ok"] is True
    assert api.interrupted_moves()["data"] == []
    assert json.loads((stuck / "manifest.json").read_text(encoding="utf-8"))["status"] == "interrupted"


def test_a_folder_that_cannot_be_probed_is_named_with_what_holds_it(world, monkeypatch):
    import caezen_move_holders
    import caezen_move_paths
    monkeypatch.setattr(caezen_move_paths, "_lock_pause", lambda s: None)
    seen = []
    monkeypatch.setattr(caezen_move_holders, "find_holders",
                        lambda folder: seen.append(folder) or [caezen_move_holders.Holder(4242, "claude.exe")])
    real_rename = os.rename

    def locked(src, dst):
        if str(dst).endswith(".caezen-move-check"):
            raise PermissionError("in use")
        real_rename(src, dst)

    result = apply_move("work1", "grp", _with_rename(world["roots"], locked))
    assert result["ok"] is False
    assert seen == [str(world["old"])]
    assert "WORK1 · Beta" in result["message"] and str(world["old"]) in result["message"]  # the project name, not just the folder
    assert "a Claude chat (claude.exe, PID 4242)" in result["message"]
    assert result["message"].endswith("Nothing was moved.")
