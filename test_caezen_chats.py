"""Tests for caezen_chats: the chat-state file (pinned and archived chats), the row shape for get_data,
and the argv and result rules for `claude stop` and `claude rm`. Nothing here starts a process.
"""
import json
import subprocess

from caezen_chats import (
    chat_rows, load_state, rm_argv, run_claude, save_state, set_archived, set_pinned, stop_argv,
)
from caezen_data import Chat, Job, Project

AT = "2026-11-17T09:00:00+00:00"
LATER = "2026-11-17T10:00:00+00:00"


# ----- chat-state file -----


def test_a_missing_state_file_reads_as_empty_with_no_message(tmp_path):
    assert load_state(tmp_path / "chat-state.json") == ({}, None)


def test_pin_then_unpin_round_trips_through_the_file_and_drops_the_empty_entry(tmp_path):
    path = tmp_path / "chat-state.json"
    state = set_pinned({}, "c1", True, AT)
    save_state(state, path)

    assert load_state(path) == ({"c1": {"pinned": True, "pinned_at": AT}}, None)

    save_state(set_pinned(load_state(path)[0], "c1", False, LATER), path)
    assert load_state(path) == ({}, None)


def test_archiving_a_pinned_chat_unpins_it(tmp_path):
    state = set_archived(set_pinned({}, "c1", True, AT), "c1", True, LATER)

    assert state == {"c1": {"archived": True, "archived_at": LATER}}


def test_unarchiving_clears_archived_at_and_keeps_nothing_when_unpinned(tmp_path):
    state = set_archived({}, "c1", True, AT)
    assert set_archived(state, "c1", False, LATER) == {}


def test_pinning_one_chat_leaves_the_others_alone():
    state = set_pinned({"c2": {"archived": True, "archived_at": AT}}, "c1", True, AT)

    assert state == {"c2": {"archived": True, "archived_at": AT}, "c1": {"pinned": True, "pinned_at": AT}}


def test_a_corrupt_state_file_reads_as_empty_with_a_warning_message(tmp_path):
    path = tmp_path / "chat-state.json"
    path.write_text("{not json", encoding="utf-8")

    state, err = load_state(path)

    assert state == {} and "chat-state.json" in err


def test_a_state_file_that_is_not_an_object_counts_as_corrupt(tmp_path):
    path = tmp_path / "chat-state.json"
    path.write_text("[1, 2]", encoding="utf-8")

    assert load_state(path)[0] == {} and load_state(path)[1]


def test_a_corrupt_file_is_backed_up_before_the_next_successful_write(tmp_path):
    path = tmp_path / "chat-state.json"
    path.write_text("{broken", encoding="utf-8")

    save_state({"c1": {"pinned": True, "pinned_at": AT}}, path)

    assert (tmp_path / "chat-state.json.corrupt").read_text(encoding="utf-8") == "{broken"
    assert load_state(path) == ({"c1": {"pinned": True, "pinned_at": AT}}, None)
    assert not (tmp_path / "chat-state.json.tmp").exists()


def test_an_earlier_backup_is_never_overwritten(tmp_path):
    path = tmp_path / "chat-state.json"
    (tmp_path / "chat-state.json.corrupt").write_text("first", encoding="utf-8")
    path.write_text("{second", encoding="utf-8")

    save_state({}, path)

    assert (tmp_path / "chat-state.json.corrupt").read_text(encoding="utf-8") == "first"
    assert (tmp_path / "chat-state.json.corrupt-2").read_text(encoding="utf-8") == "{second"


def test_a_failed_backup_refuses_the_save_and_leaves_the_corrupt_file_in_place(tmp_path, monkeypatch):
    import caezen_chats

    path = tmp_path / "chat-state.json"
    path.write_text("{broken", encoding="utf-8")

    def no_copy(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(caezen_chats.shutil, "copyfile", no_copy)

    try:
        save_state({"c1": {"pinned": True}}, path)
    except OSError as exc:
        assert "disk full" in str(exc)
    else:
        raise AssertionError("save should have been refused")
    assert path.read_text(encoding="utf-8") == "{broken"


# ----- rows for get_data -----


def _projects():
    return [
        Project("apps", "Apps", "C:\\Apps", "#0062cc"),
        Project("misc", "Misc", "C:\\Misc", "#8a94a6", (), "", True),
    ]


def test_chat_rows_carry_flags_and_job_and_sort_pinned_first_then_newest():
    chats = [
        Chat("old-pinned", "Old but pinned", 100, 3, "C:\\Apps\\a"),
        Chat("new", "Newest", 300, 3, "C:\\Apps\\a"),
        Chat("mid", "Middle", 200, 3, "C:\\Apps\\a"),
    ]
    state = {"old-pinned": {"pinned": True, "pinned_at": AT}}
    jobs = {"mid": Job("abcd1234", "idle", "done")}

    rows = chat_rows(chats, _projects(), {}, state, jobs)

    assert [r["id"] for r in rows] == ["old-pinned", "new", "mid"]
    assert rows[0]["pinned"] is True and rows[0]["archived"] is False and rows[0]["job"] is None
    assert rows[2]["job"] == {"id": "abcd1234", "status": "idle", "state": "done"}
    assert set(rows[1]) == {"id", "title", "mtime", "msgs", "cwd", "project", "pinned", "archived", "job"}


def test_chat_rows_flag_archived_chats_without_dropping_them():
    chats = [Chat("c1", "Gone", 100, 3, "C:\\Apps\\a")]
    rows = chat_rows(chats, _projects(), {}, {"c1": {"archived": True, "archived_at": AT}}, {})

    assert rows[0]["archived"] is True and rows[0]["pinned"] is False


# ----- claude stop / rm argv and results -----


def test_stop_and_rm_build_list_argv_with_the_short_id():
    assert stop_argv("C:\\bin\\claude.exe", "abcd1234") == ["C:\\bin\\claude.exe", "stop", "abcd1234"]
    assert rm_argv("C:\\bin\\claude.exe", "abcd1234") == ["C:\\bin\\claude.exe", "rm", "abcd1234"]


def test_run_claude_reports_success_with_the_exact_argv_and_a_timeout_of_30_seconds():
    seen = {}

    def fake(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    assert run_claude(fake, ["claude", "stop", "abcd1234"]) == (True, "")
    assert seen["argv"] == ["claude", "stop", "abcd1234"]
    assert seen["kw"]["timeout"] == 30
    assert "shell" not in seen["kw"]


def test_run_claude_reports_a_nonzero_exit_with_the_stderr_tail():
    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no such session")

    assert run_claude(fake, ["claude", "stop", "abcd1234"]) == (False, "claude stop failed: no such session")


def test_run_claude_reports_a_timeout_and_a_missing_binary_without_raising():
    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 30)

    def missing(argv, **kw):
        raise FileNotFoundError(argv[0])

    assert run_claude(slow, ["claude", "rm", "x"]) == (False, "claude rm timed out")
    ok, message = run_claude(missing, ["claude", "rm", "x"])
    assert ok is False and "claude rm failed" in message


def test_job_running_rule_follows_status_and_state():
    assert Job("a", "busy", "working").running is True
    assert Job("a", "idle", "blocked").running is True
    assert Job("a", "idle", "done").running is False
    assert Job("a", "", "done").running is False
    assert Job("a", "busy", "stopped").running is False
