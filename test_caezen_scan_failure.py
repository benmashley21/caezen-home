"""A scan that half-failed must not blank the page: load_chats returns [] when its helper times out or prints bad JSON, and
load_live returns {} when `claude agents` fails. The poll (and F5) keep what they had for the failed half. The subprocesses
are started without a console window, because the app runs under pythonw and a poll would flash one every time."""
import json
import subprocess
import threading

import caezen_data
from caezen_data import Chat, Job, Live, Snapshot, load_chats, load_live, load_snapshot
from test_caezen_app import PM, Harness, NOW, chat_by_id

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
JOB = Job("abcd1234", "busy", "working", name="bg", cwd="")


def good(chats, live=None, jobs=None):
    return Snapshot(chats=list(chats), live=live or {}, jobs=jobs or {}, errors=[])


def failed_chats(live=None, jobs=None):
    return Snapshot(chats=[], live=live or {}, jobs=jobs or {}, errors=["Chat list failed: timeout"], chats_ok=False)


def failed_live():
    return Snapshot(chats=[Chat("fresh", "Fresh", NOW, 1, "")], errors=["claude agents --json failed"], live_ok=False)


# ----- the subprocesses run without a console window -----


def test_the_chat_and_live_subprocesses_run_without_a_console_window():
    seen = []

    def fake(cmd, **kw):
        seen.append(kw.get("creationflags"))
        return subprocess.CompletedProcess(cmd, 0, "[]", "")

    load_chats(run=fake)
    load_live(run=fake)
    assert seen == [NO_WINDOW, NO_WINDOW]
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        assert NO_WINDOW != 0


# ----- load_snapshot says which half failed -----


def test_load_snapshot_flags_the_half_that_failed(monkeypatch):
    monkeypatch.setattr(caezen_data, "load_live", lambda: ({}, {}, "claude agents --json failed"))
    monkeypatch.setattr(caezen_data, "load_chats", lambda jobs=None: ([], "Chat list failed: timeout"))
    snap = load_snapshot()
    assert (snap.chats_ok, snap.live_ok) == (False, False) and len(snap.errors) == 2
    monkeypatch.setattr(caezen_data, "load_live", lambda: ({}, {}, None))
    monkeypatch.setattr(caezen_data, "load_chats", lambda jobs=None: ([], None))
    snap = load_snapshot()
    assert (snap.chats_ok, snap.live_ok) == (True, True)


def test_claude_missing_is_not_a_failed_scan(monkeypatch):
    """No claude on PATH never recovers by itself, so keeping the old snapshot would freeze the chat list for good."""
    monkeypatch.setattr(caezen_data, "load_live", lambda: ({}, {}, "claude was not found on PATH"))
    monkeypatch.setattr(caezen_data, "load_chats", lambda jobs=None: ([Chat("a", "A", NOW, 1, "")], None))
    snap = load_snapshot()
    assert snap.live_ok is True and [c.id for c in snap.chats] == ["a"]


# ----- the poll and refresh keep the failed half -----


def test_a_poll_whose_chat_list_failed_keeps_the_old_chats_and_takes_the_fresh_live(tmp_path):
    h = Harness(tmp_path, live={})
    before = h.api.get_data()
    assert chat_by_id(before, "c1")
    h.api._snapshot_loader = lambda: failed_chats(live={"c1": Live("abcd1234", "busy")})
    data = h.api.poll_data()
    assert [c["id"] for c in data["chats"]] == [c["id"] for c in before["chats"]]
    assert data["live"] == {"c1": {"id": "abcd1234", "status": "busy"}}


def test_a_poll_whose_live_scan_failed_keeps_the_whole_old_snapshot(tmp_path):
    h = Harness(tmp_path, live={"c1": Live("abcd1234", "busy")})
    before = h.api.get_data()
    h.api._snapshot_loader = failed_live
    data = h.api.poll_data()
    assert data["chats"] == before["chats"] and data["live"] == before["live"]
    assert "fresh" not in [c["id"] for c in data["chats"]]  # it was computed without the job records: not trusted


def test_a_refresh_after_a_failed_scan_does_not_blank_the_page_either(tmp_path):
    h = Harness(tmp_path)
    before = h.api.get_data()
    h.api._snapshot_loader = lambda: failed_chats()
    assert h.api.refresh()["chats"] == before["chats"]


def test_a_failed_scan_with_nothing_before_it_is_shown_as_it_is(tmp_path):
    h = Harness(tmp_path)
    h.api._snapshot_loader = lambda: failed_chats()
    assert h.api.get_data()["chats"] == []


def test_the_next_good_scan_replaces_what_a_failed_one_kept(tmp_path):
    h = Harness(tmp_path)
    h.api.get_data()
    h.api._snapshot_loader = lambda: failed_chats()
    h.api.poll_data()
    h.api._snapshot_loader = lambda: good([Chat("n", "New", NOW, 1, "")])
    assert [c["id"] for c in h.api.poll_data()["chats"]] == ["n"]


# ----- a project edit during a scan -----


def test_a_project_edit_during_a_scan_is_not_undone_by_it(tmp_path):
    pm = PM(tmp_path)
    entered, release = threading.Event(), threading.Event()
    state = {"hold": False}

    def load():
        if state["hold"]:
            state["hold"] = False
            entered.set()
            assert release.wait(10)
        return good([])

    pm.api._snapshot_loader = load
    pm.api.get_data()
    state["hold"] = True
    t = threading.Thread(target=pm.api.poll_data)
    t.start()
    assert entered.wait(5)
    pm.api.set_archived("work1", True)  # _reload_projects, while the scan read the projects as they were
    release.set()
    t.join(5)
    assert next(p for p in pm.api.get_data()["projects"] if p["key"] == "work1")["archived"] is True
