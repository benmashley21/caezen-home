"""Stopping background chats before a move: claude stop per chat, then a wait until none is running.

Every claude call and the running list are fakes, so nothing real is stopped.
"""
import subprocess

import pytest

from caezen_chats import ChatError
from caezen_move_stop import stop_and_wait


class FakeRoots:
    """running() returns the rows the fake stop calls have not finished yet; sleep counts the waiting."""

    def __init__(self, rows, finish_on_stop=True, fail_running=False):
        self.rows = rows
        self.finish_on_stop = finish_on_stop
        self.fail_running = fail_running
        self.slept = 0.0

    def running(self):
        if self.fail_running:
            raise RuntimeError("agents unavailable")
        return list(self.rows)

    def sleep(self, seconds):
        self.slept += seconds


def _chat(sid="s-1", short="abc12345", title="WORK1 · Beta"):
    return {"session": sid, "id": short, "title": title}


def _row(sid="s-1", short="abc12345", status="busy", state="working"):
    return {"sessionId": sid, "id": short, "status": status, "state": state, "kind": "background"}


def _runner(returncode=0, stderr=""):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, returncode, stdout="", stderr=stderr)

    run.calls = calls
    return run


def test_each_chat_is_stopped_by_short_id_and_its_tab_is_closed_first(short_tmp):
    roots = FakeRoots(rows=[_row()])
    order = []

    def run(argv, **kwargs):
        order.append(("stop", argv[2]))
        roots.rows = []  # the stop works: the chat leaves the running list
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    stop_and_wait([_chat()], run, "claude", roots, lambda sid: order.append(("close", sid)))
    assert order == [("close", "s-1"), ("stop", "abc12345")]


def test_stop_command_is_claude_stop_with_the_short_id(short_tmp):
    run = _runner()
    roots = FakeRoots(rows=[])  # already not running, so the wait returns at once
    claude = r"C:\bin\claude.exe"
    stop_and_wait([_chat(short="abc12345")], run, claude, roots, lambda sid: None)
    assert run.calls == [[claude, "stop", "abc12345"]]


def test_a_chat_that_stops_at_once_needs_no_waiting(short_tmp):
    roots = FakeRoots(rows=[])
    stop_and_wait([_chat()], _runner(), "claude", roots, lambda sid: None)
    assert roots.slept == 0


def test_the_wait_polls_until_the_chat_leaves_the_running_list(short_tmp):
    roots = FakeRoots(rows=[_row()])
    polls = {"n": 0}
    original = roots.running

    def running_then_done():
        polls["n"] += 1
        return original() if polls["n"] < 4 else []

    roots.running = running_then_done
    stop_and_wait([_chat()], _runner(), "claude", roots, lambda sid: None, wait_seconds=15, poll=0.5)
    assert polls["n"] == 4
    assert roots.slept == pytest.approx(1.5)


def test_a_chat_that_keeps_running_is_refused_after_the_wait(short_tmp):
    roots = FakeRoots(rows=[_row()])
    with pytest.raises(ChatError) as exc:
        stop_and_wait([_chat(title="WORK1 · Beta")], _runner(), "claude", roots, lambda sid: None,
                      wait_seconds=15, poll=0.5)
    assert "WORK1 · Beta" in str(exc.value)
    assert "still running" in str(exc.value)
    assert "nothing was moved" in str(exc.value)
    assert roots.slept == pytest.approx(15)


def test_a_failed_stop_command_stops_the_move_and_names_the_chat(short_tmp):
    roots = FakeRoots(rows=[_row()])
    run = _runner(returncode=1, stderr="no such session")
    with pytest.raises(ChatError) as exc:
        stop_and_wait([_chat(title="Beta")], run, "claude", roots, lambda sid: None)
    assert "Beta" in str(exc.value)
    assert "nothing was moved" in str(exc.value)
    assert len(run.calls) == 1


def test_a_later_chat_is_not_stopped_once_an_earlier_one_refuses(short_tmp):
    roots = FakeRoots(rows=[])
    run = _runner(returncode=1, stderr="busy")
    chats = [_chat(sid="s-1", short="aaaa1111"), _chat(sid="s-2", short="bbbb2222")]
    with pytest.raises(ChatError):
        stop_and_wait(chats, run, "claude", roots, lambda sid: None)
    assert run.calls == [["claude", "stop", "aaaa1111"]]


def test_an_unreadable_running_list_refuses_rather_than_guessing(short_tmp):
    roots = FakeRoots(rows=[], fail_running=True)
    with pytest.raises(ChatError) as exc:
        stop_and_wait([_chat()], _runner(), "claude", roots, lambda sid: None)
    assert "Couldn't check whether the chats stopped" in str(exc.value)


# ----- through the bridge: Api.apply_move(key, parent, stop_chats=True) -----

import json  # noqa: E402
import os  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

from caezen_move_roots import MoveRoots  # noqa: E402


def _bridge(tmp: Path, running_rows: list, stop_works: bool = True, claude_on_path: bool = True):
    """A temp world with WORK1 in its folder, a running chat in that folder and a fake claude."""
    from caezen_app import Api
    from caezen_data import Snapshot, load_projects
    from caezen_projects import ProjectStore

    home = tmp / "home"
    apps = home / "Apps"
    old = apps / "ZETA_WORK1"
    target = apps / "GRP"
    for folder in (old, target, home / "Misc"):
        folder.mkdir(parents=True)
    data = tmp / "data"
    data.mkdir()
    rows = [
        {"key": "misc", "name": "Misc", "path": str(home / "Misc"), "color": "#8a94a6", "keywords": [], "misc": True},
        {"key": "grp", "name": "GRP", "path": str(target), "color": "#0062cc", "keywords": []},
        {"key": "work1", "name": "WORK1", "path": str(old), "color": "#5b96ad", "keywords": []},
    ]
    projects_file = data / "projects.json"
    projects_file.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    state = {"rows": list(running_rows)}
    calls = []

    def running():
        return list(state["rows"])

    def claude_run(argv, **kwargs):
        calls.append(list(argv))
        if argv[1] == "stop" and stop_works:
            state["rows"] = [r for r in state["rows"] if r.get("id") != argv[2]]
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="could not stop")

    roots = MoveRoots(
        projects_file=projects_file, apps_root=apps, claude_projects=tmp / "claude" / "projects",
        memory_projects=tmp / "claude" / "memory.json", claude_config=home / ".claude.json",
        jobs_dir=tmp / "claude" / "jobs", wt_settings=tmp / "wt" / "settings.json", backup_root=data / "backups",
        home=home, running=running, git=lambda args, cwd: subprocess.CompletedProcess(args, 0, "", ""),
        rename=os.rename, sleep=lambda s: None, clock=lambda: datetime(2026, 11, 17, 12, 0, 0),
    )
    api = Api(store=ProjectStore(projects_file), move_roots=roots, projects_loader=lambda: load_projects(projects_file),
              snapshot_loader=Snapshot, home_dir=home, claude_path="claude" if claude_on_path else None,
              claude_run=claude_run)
    return api, old, target, calls


def _running_work1(old: Path):
    return [{"cwd": str(old), "status": "busy", "state": "working", "sessionId": "s-1", "id": "abc12345",
             "name": "WORK1 chat"}]


def test_plan_offers_the_running_chat_as_stoppable_through_the_bridge(short_tmp):
    api, old, _, calls = _bridge(short_tmp, _running_work1(short_tmp / "home" / "Apps" / "ZETA_WORK1"))
    plan = api.plan_move("work1", "grp")
    assert plan["ok"] is False and plan["stop_only"] is True
    assert plan["stoppable"] == [{"session": "s-1", "id": "abc12345", "title": "WORK1 chat"}]
    assert calls == []  # planning never stops anything


def test_without_stop_chats_a_running_chat_still_refuses_and_changes_nothing(short_tmp):
    old = short_tmp / "home" / "Apps" / "ZETA_WORK1"
    api, old, target, calls = _bridge(short_tmp, _running_work1(old))
    result = api.apply_move("work1", "grp")
    assert result["ok"] is False and "stop it first" in result["message"]
    assert old.is_dir() and calls == []


def test_stop_chats_stops_the_chat_then_moves_the_folder(short_tmp):
    old = short_tmp / "home" / "Apps" / "ZETA_WORK1"
    api, old, target, calls = _bridge(short_tmp, _running_work1(old))
    result = api.apply_move("work1", "grp", stop_chats=True)
    assert result["ok"], result.get("message")
    assert ["claude", "stop", "abc12345"] in calls
    assert not old.exists() and (target / "ZETA_WORK1").is_dir()


def test_a_chat_that_will_not_stop_aborts_before_any_folder_is_touched(short_tmp):
    old = short_tmp / "home" / "Apps" / "ZETA_WORK1"
    api, old, target, calls = _bridge(short_tmp, _running_work1(old), stop_works=False)
    result = api.apply_move("work1", "grp", stop_chats=True)
    assert result["ok"] is False
    assert "WORK1 chat" in result["message"] and "nothing was moved" in result["message"]
    assert old.is_dir() and not (target / "ZETA_WORK1").exists()


def test_stop_chats_without_claude_on_path_refuses_and_moves_nothing(short_tmp, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)  # the real claude on this machine must not be found
    old = short_tmp / "home" / "Apps" / "ZETA_WORK1"
    api, old, target, calls = _bridge(short_tmp, _running_work1(old), claude_on_path=False)
    result = api.apply_move("work1", "grp", stop_chats=True)
    assert result["ok"] is False and "claude was not found" in result["message"]
    assert old.is_dir() and calls == []
