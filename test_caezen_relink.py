"""An in-app tab follows its Claude to another conversation: /clear and /resume switch the session id inside the same
process, so the id the tab was opened with (--session-id / --resume) goes stale. `claude agents --json` lists each
interactive claude with its pid and its CURRENT session id; the app matches that to the tab's pty pid (or the claude
below it) and the page relinks the tab. Fakes stand in for pywinpty and for `claude agents`."""
import json
import subprocess
import sys

import pytest

from caezen_data import Snapshot, load_live, load_snapshot
from caezen_procs import descendants, parent_map
from caezen_term import TermManager
from test_caezen_app import Harness
from test_caezen_reopen import NODE, PRELUDE, UI
from test_caezen_term import CLAUDE, FakeSpawner

OLD, NEW, OTHER = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002", "cccccccc-0000-4000-8000-000000000003"


class PidSpawner(FakeSpawner):
    """FakeSpawner whose ptys have the pids given in order."""

    def __init__(self, *pids):
        super().__init__()
        self.pids = list(pids)

    def __call__(self, argv, cwd=None, env=None, dimensions=(24, 80)):
        proc = super().__call__(argv, cwd=cwd, env=env, dimensions=dimensions)
        proc.pid = self.pids.pop(0)
        return proc


def start(manager, chat_id, kind="new", ident="p1", **kw):
    return manager.start(kind, "T", [CLAUDE], ".", ident=ident, chat_id=chat_id, **kw)


def agents_run(rows, code=0):
    return lambda cmd, **kw: subprocess.CompletedProcess(cmd, code, json.dumps(rows), "")


# ----- the mapping: claude agents --json -----

ROWS = [
    {"id": "211250c8", "kind": "background", "sessionId": "bg-1", "state": "done", "cwd": "C:\\x"},
    {"pid": 10584, "kind": "interactive", "sessionId": NEW, "status": "busy", "cwd": "C:\\x"},
    {"pid": 3492, "kind": "interactive", "sessionId": OTHER, "status": "idle", "cwd": "C:\\y"},
    {"kind": "interactive", "sessionId": "no-pid"},
]


def test_load_live_reads_each_interactive_claudes_pid_and_current_session():
    result = load_live(run=agents_run(ROWS))
    live, jobs, err = result
    assert err is None and list(jobs) == ["bg-1"] and live == {}  # the three-part answer is unchanged
    assert result.interactive == {10584: NEW, 3492: OTHER}


def test_load_snapshot_carries_the_interactive_map(monkeypatch):
    import caezen_data
    monkeypatch.setattr(caezen_data, "load_live", lambda: load_live(run=agents_run(ROWS)))
    monkeypatch.setattr(caezen_data, "load_chats", lambda jobs=None: ([], None))
    assert load_snapshot().interactive == {10584: NEW, 3492: OTHER}
    monkeypatch.setattr(caezen_data, "load_live", lambda: ({}, {}, None))  # a plain triple: none
    assert load_snapshot().interactive == {}


def test_a_failed_agents_scan_carries_no_process_map_but_a_failed_chat_list_keeps_the_fresh_one():
    old = Snapshot(interactive={1: OLD})  # its map is stale by now: relinking from it could undo a newer move
    failed = Snapshot(errors=["claude agents --json failed"], live_ok=False)
    assert failed.keeping(old).interactive == {}
    assert Snapshot(chats_ok=False, interactive={2: NEW}).keeping(old).interactive == {2: NEW}


# ----- TermManager.relink -----


def test_a_tab_moves_to_the_session_its_claude_is_on_now():
    manager = TermManager(spawner=PidSpawner(10584, 3492))
    a, b = start(manager, OLD), start(manager, OTHER)
    moved = manager.relink({10584: NEW, 3492: OTHER})
    assert moved == {a.id: (OLD, NEW)}
    assert (a.chat_id, b.chat_id) == (NEW, OTHER)
    assert manager.chat_ids() == {a.id: NEW, b.id: OTHER}
    assert [r["chat_id"] for r in manager.list()] == [NEW, OTHER]
    assert manager.relink({10584: NEW, 3492: OTHER}) == {}  # nothing more to do


def test_a_resumed_chat_tab_is_followed_too():
    manager = TermManager(spawner=PidSpawner(7))
    s = start(manager, OLD, kind="chat")
    assert manager.relink({7: NEW}) == {s.id: (OLD, NEW)}


def test_a_tab_without_a_matching_claude_is_left_alone():
    manager = TermManager(spawner=PidSpawner(10584, 5))
    a, b = start(manager, OLD), start(manager, OTHER)
    assert manager.relink({999: NEW}, tree=lambda pid: set()) == {}
    assert manager.relink({}) == {}
    assert (a.chat_id, b.chat_id) == (OLD, OTHER)


def test_ended_attached_and_idless_tabs_are_not_followed():
    manager = TermManager(spawner=PidSpawner(1, 2, 3))
    ended, attached, idless = start(manager, OLD), start(manager, OLD, attached=True), start(manager, "")
    ended.status = "ended"
    assert manager.relink({1: NEW, 2: NEW, 3: NEW}, tree=lambda pid: set()) == {}
    assert (ended.chat_id, attached.chat_id, idless.chat_id) == (OLD, OLD, "")
    assert manager.chat_ids() == {}  # none of them is a tab that follows a chat


def test_a_shim_in_between_is_seen_through_by_the_process_tree():
    manager = TermManager(spawner=PidSpawner(100, 200))
    a, b = start(manager, OLD), start(manager, OTHER)
    tree = {100: {101, 102}, 200: {201, 202}}
    by_pid = {102: NEW, 202: OTHER, 5000: "elsewhere"}  # 102 is claude under the shim 100; 202 is b's, unchanged
    assert manager.relink(by_pid, tree=lambda pid: tree[pid]) == {a.id: (OLD, NEW)}
    assert b.chat_id == OTHER


def test_a_tab_does_not_move_onto_a_chat_another_running_tab_is_already_on():
    manager = TermManager(spawner=PidSpawner(1, 2))
    a, b = start(manager, OLD), start(manager, OTHER)
    assert manager.relink({1: OTHER, 2: OTHER}, tree=lambda pid: set()) == {}
    assert (a.chat_id, b.chat_id) == (OLD, OTHER)


def test_two_claudes_below_a_tab_is_ambiguous_unless_one_is_its_own_chat():
    manager = TermManager(spawner=PidSpawner(100, 200))
    a, b = start(manager, OLD), start(manager, OTHER)
    tree = {100: {101, 102}, 200: {201, 202}}
    assert manager.relink({101: NEW, 102: "third", 201: OTHER, 202: NEW}, tree=lambda pid: tree[pid]) == {}
    assert (a.chat_id, b.chat_id) == (OLD, OTHER)


def test_closing_a_chat_closes_the_tab_that_is_on_it_now_not_the_one_it_opened_with():
    manager = TermManager(spawner=PidSpawner(1, 2))
    moved, steady = start(manager, OLD, kind="chat", ident=OLD), start(manager, OTHER, kind="chat", ident=OTHER)
    manager.relink({1: NEW}, tree=lambda pid: set())
    assert manager.close_matching("chat", OLD) == 0 and manager.get(moved.id) is not None
    assert manager.close_matching("chat", NEW) == 1 and manager.get(moved.id) is None
    assert manager.close_matching("chat", OTHER) == 1


# ----- the process tree must never fail a poll -----


def test_a_failing_process_lookup_leaves_the_tabs_alone(monkeypatch, tmp_path):
    import caezen_procs
    import caezen_term

    def boom(*a, **kw):
        raise OSError("toolhelp failed")

    monkeypatch.setattr(caezen_term, "parent_map", boom)
    manager = TermManager(spawner=PidSpawner(100, 200))
    a, b = start(manager, OLD), start(manager, OTHER)
    assert manager.relink({101: NEW}) == {}  # a shim case needs the tree, which is unavailable
    assert manager.relink({101: NEW}, tree=boom) == {}
    assert manager.relink({200: NEW}) == {b.id: (OTHER, NEW)}  # a direct match needs no tree
    assert a.chat_id == OLD
    monkeypatch.setattr(caezen_procs, "_parents", boom)
    assert caezen_procs.parent_map() == {} or sys.platform != "win32"
    # and a poll through the Api still answers
    terms = TermManager(spawner=PidSpawner(300))
    h = Harness(tmp_path, terms=terms, claude_path=CLAUDE)
    sid = h.api.term_open("new", h.projects[0].key)["session_id"]
    h.api._snapshot_loader = lambda: Snapshot(chats=list(h.chats), interactive={301: NEW})
    data = h.api.poll_data()
    assert data["term_chats"][sid] != NEW and "projects" in data


# ----- the process tree -----


def test_descendants_walks_children_and_grandchildren():
    parents = {1: 0, 2: 1, 3: 2, 4: 1, 5: 9, 6: 5}
    assert descendants(1, parents) == {2, 3, 4} and descendants(5, parents) == {6} and descendants(3, parents) == set()


@pytest.mark.skipif(sys.platform != "win32", reason="the process snapshot is Windows only")
def test_parent_map_sees_a_real_child_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        import os
        assert child.pid in descendants(os.getpid(), parent_map())
    finally:
        child.kill()
        child.wait()


# ----- the Api: a poll relinks the tab and tells the page -----


def test_a_poll_relinks_the_tab_and_the_data_names_the_chat_each_tab_is_on(tmp_path):
    spawner = PidSpawner(10584)
    terms = TermManager(spawner=spawner)
    h = Harness(tmp_path, terms=terms, claude_path=CLAUDE)
    h.api._project = lambda key: h.projects[0]
    opened = h.api.term_open("new", h.projects[0].key)
    assert opened["ok"], opened
    sid, first = opened["session_id"], opened["chat_id"]
    assert h.api.get_data()["term_chats"] == {sid: first}
    # claude moved on (/clear): the next scan lists its pid on another session
    h.api._snapshot_loader = lambda: Snapshot(chats=list(h.chats), interactive={10584: NEW})
    data = h.api.poll_data()
    assert data["term_chats"] == {sid: NEW}
    assert h.api.term_list()["data"][0]["chat_id"] == NEW
    # a scan that could not read `claude agents` must not undo it
    h.api._snapshot_loader = lambda: Snapshot(chats=list(h.chats), errors=["claude agents --json failed"], live_ok=False)
    assert h.api.poll_data()["term_chats"] == {sid: NEW}


def test_an_older_scan_finishing_after_a_newer_one_does_not_undo_its_relink(tmp_path):
    import threading
    terms = TermManager(spawner=PidSpawner(10584))
    h = Harness(tmp_path, terms=terms, claude_path=CLAUDE)
    sid = h.api.term_open("new", h.projects[0].key)["session_id"]
    first = terms.get(sid).chat_id
    started, release, calls = threading.Event(), threading.Event(), []

    def loader():
        calls.append(1)
        if len(calls) == 1:  # the older scan reads the stale session, then stalls
            snap = Snapshot(chats=list(h.chats), interactive={10584: first})
            started.set()
            release.wait(5)
            return snap
        return Snapshot(chats=list(h.chats), interactive={10584: NEW})

    h.api._snapshot_loader = loader
    older = threading.Thread(target=h.api.poll_data)
    older.start()
    assert started.wait(5)
    h.api._reload()  # a refresh scans after /clear, and is kept
    assert terms.get(sid).chat_id == NEW
    release.set()
    older.join(5)
    assert terms.get(sid).chat_id == NEW and h.api.poll_data()["term_chats"] == {sid: NEW}


def test_resuming_a_chat_records_it_so_it_can_be_followed(tmp_path):
    terms = TermManager(spawner=PidSpawner(5))
    h = Harness(tmp_path, terms=terms, claude_path=CLAUDE)
    opened = h.api.term_open("chat", "c2")
    assert opened["ok"], opened
    assert opened["chat_id"] == "c2" and terms.list()[0]["chat_id"] == "c2"


# ----- the page (ui/term.js, in the node-vm page of test_caezen_reopen) -----

PAGE = PRELUDE + r"""
(async () => {
  const OLD = "aaaaaaaa-0000-4000-8000-000000000001", NEW = "bbbbbbbb-0000-4000-8000-000000000002";
  const row = (id) => ({ id, project: "p1" });
  const toData = (p, chats, term_chats) => { p.box.data = { ...p.box.data, chats, term_chats }; };
  const kinds = (p) => { const k = []; p.CZ.reopen = { changed: (x) => k.push(x || "") }; return k; };
  const withIds = (p, chatId) => { p.api.term_open = async (kind, ident) => { p.opens.push(kind + ":" + ident); return { ok: true, session_id: "n" + p.opens.length, title: "T", attached: false, chat_id: chatId(kind, ident) }; }; };

  {
    // a New chat tab: /clear moves it to a conversation with no transcript yet, then its first message creates one
    const p = page(); withIds(p, (kind) => (kind === "new" ? OLD : ""));
    toData(p, [], {});
    const t = await p.term.open("new", "p1", { title: "T", projectKey: "p1" });
    const k = kinds(p);
    toData(p, [row(OLD)], { [t.sid]: OLD });
    p.term.show(t.sid); await wait(10);
    p.term.linkNew();
    same(p.term.snapshot(), { ids: [OLD], active: OLD }, "linked to the chat it began as");
    k.length = 0;
    toData(p, [row(OLD)], { [t.sid]: NEW });  // claude is on NEW now; it has no transcript yet
    assert.ok(p.term.linkNew(), "relinking is reported");
    same(k, ["link"], "told as a link, not as a deliberate change");
    same(p.term.snapshot(), { ids: [], active: null }, "the old chat is no longer this tab's, and the new one is not a chat yet");
    assert.strictEqual(p.term.tabFor("chat", OLD), null, "clicking the old chat's row no longer finds this tab");
    assert.ok(!p.term.linkNew(), "reported once");
    toData(p, [row(OLD), row(NEW)], { [t.sid]: NEW });  // its first message wrote the transcript
    assert.ok(p.term.linkNew());
    same(p.term.snapshot(), { ids: [NEW], active: NEW }, "now the tab is the new chat, in front");
    same(p.term.tabFor("chat", NEW).sid, t.sid, "found by its new id");
    assert.strictEqual(p.term.tabFor("chat", OLD), null);
    same(k, ["link", "link"], "both moves are links");
  }
  {
    // a resumed chat tab: /resume to another chat that already has a transcript moves it at once
    const p = page(); withIds(p, (kind, ident) => (kind === "chat" ? ident : ""));
    toData(p, [row(OLD), row(NEW)], {});
    const t = await p.term.open("chat", OLD, { title: "T", projectKey: "p1" });
    p.term.show(t.sid); await wait(10);
    same(p.term.snapshot(), { ids: [OLD], active: OLD });
    toData(p, [row(OLD), row(NEW)], { [t.sid]: NEW });
    assert.ok(p.term.linkNew());
    same(p.term.snapshot(), { ids: [NEW], active: NEW }, "saved as the chat it is on now, and still the one in front");
    same(p.term.chatOf(t.sid), NEW, "the sidebar highlight follows");
    assert.strictEqual(p.term.tabFor("chat", OLD), null, "the old chat's row does not find it");
    same(p.term.tabFor("chat", NEW).sid, t.sid);
    // /resume back to the first one
    toData(p, [row(OLD), row(NEW)], { [t.sid]: OLD });
    assert.ok(p.term.linkNew());
    same(p.term.snapshot().ids, [OLD], "and back again");
    same(p.term.tabFor("chat", OLD).sid, t.sid);
  }
  {
    // an unchanged map, a preview tab and a tab the app does not list change nothing
    const p = page(); withIds(p, (kind, ident) => (kind === "chat" ? ident : ""));
    toData(p, [row(OLD)], {});
    const t = await p.term.open("chat", OLD, { title: "T", projectKey: "p1" });
    toData(p, [row(OLD)], { [t.sid]: OLD, other: NEW });
    assert.ok(!p.term.linkNew());
    same(p.term.snapshot().ids, [OLD]);
    const q = page({ app: false, snapshot: {} }); await q.term.open("chat", "c1", { title: "One" });
    toData(q, [], { "preview-1": NEW });
    assert.ok(!q.term.linkNew(), "previews are never relinked");
  }
  {
    // a dead tab that moved on to a conversation with no transcript reopens as a new chat in its project, not as the old chat
    const p = page({ termOk: false }); withIds(p, (kind, ident) => (kind === "chat" ? ident : ""));
    toData(p, [row(OLD)], {});
    const t = await p.term.open("chat", OLD, { title: "T", projectKey: "p1" });
    await wait(20);
    toData(p, [row(OLD)], { [t.sid]: NEW });
    p.term.linkNew();
    await p.term.reopen(t.sid); await wait(20);
    same(p.opens.at(-1), "new:p1", "a new chat in the project");
  }
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_tab_follows_its_chat_when_claude_moves_to_another_conversation():
    done = subprocess.run([NODE, "-e", PAGE, str(UI)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
