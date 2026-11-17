"""Tests for the per-chat actions on the Caezen Home bridge (caezen_app_chats, mixed into caezen_app.Api).

The snapshot, the chat-state file, the claude runner and the terminal spawner are all fakes; no `claude`
process is started and nothing is written outside a temp folder.
"""
import json
import subprocess

import pytest

from caezen_app import Api
from caezen_data import Chat, Job, Live, Snapshot
from caezen_term import TermManager
from test_caezen_app import NOW, make_projects
from test_caezen_term import FakeSpawner

CLAUDE = "C:\\bin\\claude.exe"


class Fakes:
    """Records every `claude` call the Api makes, with the terminal state at the time of the call."""

    def __init__(self, tmp, chats, live=None, jobs=None, terms=None, spawner=None):
        self.tmp = tmp
        self.projects = make_projects(tmp)
        self.chats = chats
        self.live = live or {}
        self.jobs = jobs or {}
        self.calls = []
        self.reload_count = 0
        self.fail = None
        self.spawner = spawner or FakeSpawner()
        self.terms = terms
        self.api = Api(
            snapshot_loader=self._snapshot,
            projects_loader=lambda: self.projects,
            assign_path=tmp / "assign.json",
            chat_state_path=tmp / "chat-state.json",
            claude_run=self._run,
            claude_path=CLAUDE,
            terms=terms,
            now_ms=lambda: NOW,
            apps_root=tmp / "Apps",
            memory_root=tmp / "claude-projects",
            home_dir=tmp,
        )

    def _snapshot(self):
        self.reload_count += 1
        return Snapshot(chats=list(self.chats), live=dict(self.live), jobs=dict(self.jobs), errors=[])

    def _run(self, argv, **kw):
        terminated = [p.terminated for p in self.spawner.procs]
        self.calls.append((argv, kw, terminated))
        if self.fail is not None:
            raise self.fail
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    def state_file(self):
        path = self.tmp / "chat-state.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _chats(tmp):
    apps = tmp / "Apps"
    return [
        Chat("c1", "Beta Logic App", NOW - 5 * 60_000, 12, str(apps / "ZETA_WORK1")),
        Chat("c2", "Fix alphaapp build", NOW - 180 * 60_000, 4, str(apps / "AlphaApp")),
        Chat("c3", "Random thing", NOW - 2 * 86_400_000, 2, str(tmp / "Gone")),
    ]


@pytest.fixture
def fx(tmp_path):
    return Fakes(tmp_path, _chats(tmp_path))


@pytest.fixture
def running(tmp_path):
    """c1 is running in the background with a terminal attached; c2 is a finished background job."""
    spawner = FakeSpawner()
    terms = TermManager(spawner=spawner)
    return Fakes(tmp_path, _chats(tmp_path), live={"c1": Live("abcd1234", "busy")},
                 jobs={"c1": Job("abcd1234", "busy", "working"), "c2": Job("ef567890", "idle", "done")},
                 terms=terms, spawner=spawner)


def _chat(data, cid):
    return next(c for c in data["chats"] if c["id"] == cid)


# ----- get_data flags -----


def test_get_data_chats_carry_pinned_archived_and_job(running):
    running.api.pin_chat("c3", True)
    data = running.api.get_data()

    assert _chat(data, "c3")["pinned"] is True and _chat(data, "c3")["archived"] is False
    assert _chat(data, "c1")["job"] == {"id": "abcd1234", "status": "busy", "state": "working"}
    assert _chat(data, "c2")["job"] == {"id": "ef567890", "status": "idle", "state": "done"}
    assert _chat(data, "c3")["job"] is None
    assert data["live"] == {"c1": {"id": "abcd1234", "status": "busy"}}
    json.dumps(data)


def test_get_data_puts_pinned_chats_first_then_newest(fx):
    fx.api.pin_chat("c3", True)

    assert [c["id"] for c in fx.api.get_data()["chats"]] == ["c3", "c1", "c2"]


def test_archived_chats_are_flagged_but_not_counted_in_project_totals(fx):
    fx.api.archive_chat("c1", True)
    data = fx.api.get_data()

    assert _chat(data, "c1")["archived"] is True  # still listed, so the Archived view can show it
    by_key = {p["key"]: p for p in data["projects"]}
    assert by_key["work1"]["total_chats"] == 0
    assert by_key["alphaapp"]["total_chats"] == 1


# ----- pin / archive -----


def test_pin_saves_the_flag_and_returns_fresh_data(fx):
    result = fx.api.pin_chat("c2", True)

    assert result["ok"] is True and result["message"] == "Pinned “Fix alphaapp build”"
    assert _chat(result["data"], "c2")["pinned"] is True
    assert fx.state_file()["c2"]["pinned"] is True and "pinned_at" in fx.state_file()["c2"]


def test_unpin_removes_the_flag(fx):
    fx.api.pin_chat("c2", True)
    result = fx.api.pin_chat("c2", False)

    assert result["message"] == "Unpinned “Fix alphaapp build”"
    assert _chat(result["data"], "c2")["pinned"] is False
    assert fx.state_file() == {}


def test_archive_then_unarchive_round_trips(fx):
    result = fx.api.archive_chat("c1", True)
    assert result["ok"] is True and _chat(result["data"], "c1")["archived"] is True
    assert result["message"] == "Archived “Beta Logic App”"

    back = fx.api.archive_chat("c1", False)
    assert _chat(back["data"], "c1")["archived"] is False
    assert back["message"] == "Unarchived “Beta Logic App”"


def test_archiving_a_pinned_chat_unpins_it(fx):
    fx.api.pin_chat("c1", True)
    result = fx.api.archive_chat("c1", True)

    assert _chat(result["data"], "c1")["pinned"] is False
    assert fx.state_file() == {"c1": {"archived": True, "archived_at": fx.state_file()["c1"]["archived_at"]}}


def test_an_archived_chat_cannot_be_pinned_until_it_is_unarchived(fx):
    fx.api.archive_chat("c1", True)
    result = fx.api.pin_chat("c1", True)

    assert result["ok"] is False and "Unarchive" in result["message"]
    assert fx.state_file()["c1"] == {"archived": True, "archived_at": fx.state_file()["c1"]["archived_at"]}


def test_pin_and_archive_on_an_unknown_chat_are_refused_and_write_nothing(fx):
    assert fx.api.pin_chat("nope", True)["ok"] is False
    assert fx.api.archive_chat("nope", True)["ok"] is False
    assert fx.state_file() is None


def test_a_corrupt_chat_state_file_is_backed_up_on_the_next_pin(fx):
    (fx.tmp / "chat-state.json").write_text("{oops", encoding="utf-8")

    result = fx.api.pin_chat("c2", True)

    assert result["ok"] is True
    assert (fx.tmp / "chat-state.json.corrupt").read_text(encoding="utf-8") == "{oops"
    assert fx.state_file()["c2"]["pinned"] is True


# ----- stop -----


def test_stop_runs_claude_stop_with_the_short_id_after_closing_the_attached_tab(running):
    running.api.term_open("chat", "c1")  # attaches a terminal tab to c1's background session
    result = running.api.stop_chat("c1")

    assert result == {"ok": True, "message": "Stopped “Beta Logic App”. Its conversation is kept — Open resumes it.",
                      "data": result["data"]}
    argv, kw, terminated = running.calls[-1]
    assert argv == [CLAUDE, "stop", "abcd1234"]
    assert kw["timeout"] == 30 and kw["capture_output"] is True
    assert terminated == [True]  # the attached tab was closed before claude stop ran
    assert running.terms.list() == []


def test_stop_leaves_other_chats_terminal_tabs_open(running):
    running.api.term_open("chat", "c2")  # resumes c2 in a tab
    running.api.term_open("chat", "c1")
    running.api.stop_chat("c1")

    remaining = running.terms.list()
    assert [row["title"] for row in remaining] == ["Fix alphaapp build"]


def test_stop_refuses_a_chat_that_is_not_running(running):
    result = running.api.stop_chat("c2")

    assert result["ok"] is False and "isn't running" in result["message"]
    assert running.calls == []


def test_stop_refuses_an_unsafe_short_id_without_running_anything(tmp_path):
    f = Fakes(tmp_path, _chats(tmp_path), live={"c1": Live("abc; calc", "busy")})

    result = f.api.stop_chat("c1")

    assert result["ok"] is False and "unexpected id" in result["message"]
    assert f.calls == []


def test_stop_unknown_chat_is_refused(fx):
    result = fx.api.stop_chat("nope")

    assert result["ok"] is False and fx.calls == []


def test_stop_without_claude_on_the_path_says_so(tmp_path, monkeypatch):
    import caezen_app_chats

    monkeypatch.setattr(caezen_app_chats.shutil, "which", lambda name: None)
    f = Fakes(tmp_path, _chats(tmp_path), live={"c1": Live("abcd1234", "busy")})
    f.api._claude_path = None

    result = f.api.stop_chat("c1")

    assert result == {"ok": False, "message": "claude was not found on PATH."}
    assert f.calls == []


def test_a_failed_stop_is_a_message_not_an_exception(running):
    running.fail = subprocess.TimeoutExpired(["claude"], 30)

    result = running.api.stop_chat("c1")

    assert result["ok"] is False and result["message"] == "claude stop timed out"


def test_a_nonzero_exit_from_claude_stop_is_reported_with_its_stderr(running):
    def boom(argv, **kw):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no such session")

    running.api._claude_run = boom
    result = running.api.stop_chat("c1")

    assert result == {"ok": False, "message": "claude stop failed: no such session"}


def test_stop_reloads_the_snapshot_after_a_successful_stop(running):
    before = running.reload_count
    running.api.stop_chat("c1")

    assert running.reload_count > before


# ----- remove from list -----


def test_remove_runs_claude_rm_for_a_finished_background_record(running):
    result = running.api.remove_from_list("c2")

    assert result["ok"] is True
    assert result["message"] == ("Removed “Fix alphaapp build” from Claude's ← list. "
                                 "Its conversation is kept — Open resumes it.")
    assert running.calls[-1][0] == [CLAUDE, "rm", "ef567890"]
    assert running.calls[-1][1]["timeout"] == 30


def test_remove_refuses_a_running_chat(running):
    result = running.api.remove_from_list("c1")

    assert result == {"ok": False, "message": "It's still running. Stop it first."}
    assert running.calls == []


def test_remove_refuses_a_chat_with_no_background_record(fx):
    result = fx.api.remove_from_list("c3")

    assert result["ok"] is False and "no background record" in result["message"]
    assert fx.calls == []


def test_remove_unknown_chat_is_refused(running):
    assert running.api.remove_from_list("nope")["ok"] is False
    assert running.calls == []


def test_remove_failure_is_a_message(running):
    running.fail = OSError("access denied")

    result = running.api.remove_from_list("c2")

    assert result["ok"] is False and "claude rm failed" in result["message"]
