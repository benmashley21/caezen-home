"""Tests for the in-app terminal: caezen_term.TermManager and the Api term methods.

A fake pty stands in for pywinpty, so no processes start. The websocket transport is tested in
test_caezen_term_ws.py.
"""
import queue
from pathlib import Path

from caezen_term import TermManager
from test_caezen_app import NOW, Harness

CLAUDE = "C:\\bin\\claude.exe"
EOF_MARK = object()


class FakePty:
    """Stands in for winpty.PtyProcess: output is pushed by the test, input is recorded."""

    def __init__(self, argv, cwd, env, dimensions):
        self.argv, self.cwd, self.env, self.dimensions = argv, cwd, env, dimensions
        self.writes, self.sizes, self.terminated = [], [], False
        self.exitstatus = None
        self._out = queue.Queue()

    def emit(self, text: str) -> None:
        self._out.put(text)

    def finish(self, code=0) -> None:
        self.exitstatus = code
        self._out.put(EOF_MARK)

    def read(self, size=1024):
        item = self._out.get()
        if item is EOF_MARK:
            raise EOFError("pty closed")
        return item

    def write(self, data: str) -> None:
        self.writes.append(data)

    def setwinsize(self, rows: int, cols: int) -> None:
        self.sizes.append((rows, cols))

    def terminate(self, force=False) -> None:
        self.terminated = True
        self.finish(None)


class FakeSpawner:
    def __init__(self):
        self.procs = []
        self.fail = None

    def __call__(self, argv, cwd=None, env=None, dimensions=(24, 80)):
        if self.fail is not None:
            raise self.fail
        proc = FakePty(argv, cwd, env, dimensions)
        self.procs.append(proc)
        return proc


class Sink:
    """A subscriber: records everything posted to it, in order."""

    def __init__(self):
        self.items = queue.Queue()

    def post(self, item) -> None:
        self.items.put(item)

    def next(self, timeout=2.0):
        return self.items.get(timeout=timeout)


def wait_for(predicate, timeout=2.0) -> bool:
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# ----- TermManager -----


def test_start_spawns_with_argv_cwd_and_terminal_env(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)

    session = manager.start(kind="new", title="AlphaApp", argv=[CLAUDE], cwd=str(tmp_path))

    proc = spawner.procs[0]
    assert proc.argv == [CLAUDE] and proc.cwd == str(tmp_path)
    assert proc.env["TERM"] == "xterm-256color"
    assert proc.env["COLORTERM"] == "truecolor"
    assert "PATH" in proc.env  # the environment is inherited, not replaced
    assert proc.dimensions == (24, 80)
    assert session.title == "AlphaApp" and session.kind == "new"


def test_output_reaches_a_subscriber_in_order(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    sink = Sink()
    session.subscribe(sink)

    spawner.procs[0].emit("one ")
    spawner.procs[0].emit("two")

    assert sink.next() == ("data", "one ")
    assert sink.next() == ("data", "two")


def test_a_late_subscriber_is_replayed_what_was_already_drawn(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    spawner.procs[0].emit("already here")
    assert wait_for(lambda: "already here" in "".join(session.replay_text()))

    replay = session.subscribe(Sink())

    assert replay == "already here"


def test_replay_is_bounded(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    for _ in range(40):
        spawner.procs[0].emit("x" * 64 * 1024)
    assert wait_for(lambda: session.replay_size() > 0)
    assert wait_for(lambda: session.replay_size() <= 512 * 1024)


def test_exit_tells_subscribers_with_the_exit_code_and_marks_the_session(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    sink = Sink()
    session.subscribe(sink)

    spawner.procs[0].finish(3)

    assert sink.next() == ("end", 3)
    assert wait_for(lambda: session.status == "ended")
    assert session.exit_code == 3


def test_subscribing_after_exit_gets_the_end_straight_away(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    spawner.procs[0].finish(0)
    assert wait_for(lambda: session.status == "ended")

    sink = Sink()
    session.subscribe(sink)

    assert sink.next() == ("end", 0)


def test_input_and_resize_are_routed_to_that_session_only(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    a = manager.start(kind="chat", title="a", argv=[CLAUDE], cwd=str(tmp_path))
    b = manager.start(kind="chat", title="b", argv=[CLAUDE], cwd=str(tmp_path))

    assert manager.write(a.id, "ls\r") is True
    assert manager.resize(a.id, rows=30, cols=100) is True

    assert spawner.procs[0].writes == ["ls\r"]
    assert spawner.procs[0].sizes == [(30, 100)]
    assert spawner.procs[1].writes == [] and spawner.procs[1].sizes == []
    assert manager.write("no-such-session", "x") is False
    assert manager.resize("no-such-session", rows=1, cols=1) is False


def test_close_terminates_the_process_forgets_the_session_and_ends_subscribers(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = manager.start(kind="chat", title="t", argv=[CLAUDE], cwd=str(tmp_path))
    sink = Sink()
    session.subscribe(sink)

    assert manager.close(session.id) is True

    assert spawner.procs[0].terminated is True
    assert manager.get(session.id) is None
    assert sink.next() == ("end", None)
    assert manager.close(session.id) is False


def test_close_all_stops_every_session(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    manager.start(kind="chat", title="a", argv=[CLAUDE], cwd=str(tmp_path))
    manager.start(kind="new", title="b", argv=[CLAUDE], cwd=str(tmp_path))

    manager.close_all()

    assert all(p.terminated for p in spawner.procs)
    assert manager.list() == []


def test_list_describes_open_sessions_as_json_ready_rows(tmp_path):
    manager = TermManager(spawner=FakeSpawner())
    session = manager.start(kind="chat", title="Fix", argv=[CLAUDE], cwd=str(tmp_path), attached=True)

    rows = manager.list()

    assert rows == [{"session_id": session.id, "title": "Fix", "kind": "chat", "status": "running", "attached": True, "ident": "", "name": "", "options": {},
                     "chat_id": "", "cols": 80, "rows": 24}]


# ----- Api terminal methods -----


def make_api(tmp: Path, **kwargs):
    spawner = FakeSpawner()
    terms = TermManager(spawner=spawner)
    h = Harness(tmp, terms=terms, claude_path=CLAUDE, **kwargs)
    return h, spawner, terms


def test_term_open_live_chat_attaches_to_the_background_session(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("chat", "c1")

    assert result["ok"] is True and result["attached"] is True
    assert result["title"] == "Beta Logic App" and result["session_id"]
    proc = spawner.procs[0]
    assert proc.argv == [CLAUDE, "attach", "abcd1234"]
    assert proc.cwd == str(tmp_path / "Apps" / "ZETA_WORK1")


def test_term_open_idle_chat_resumes_it_in_its_own_folder(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("chat", "c2")

    assert result["ok"] is True and result["attached"] is False
    assert spawner.procs[0].argv == [CLAUDE, "--resume", "c2"]
    assert spawner.procs[0].cwd == str(tmp_path / "Apps" / "AlphaApp")


def test_term_open_chat_with_a_missing_folder_is_refused_without_spawning(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("chat", "c3")

    assert result["ok"] is False and "Folder not found" in result["message"]
    assert spawner.procs == []


def test_term_open_new_starts_claude_in_the_project_folder(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("new", "alphaapp")

    assert result["ok"] is True and result["title"] == "AlphaApp"
    assert spawner.procs[0].argv == [CLAUDE, f"--session-id={result['chat_id']}"]
    assert spawner.procs[0].cwd == str(tmp_path / "Apps" / "AlphaApp")


def test_term_open_refuses_unknown_kinds_and_projects(tmp_path):
    h, spawner, _ = make_api(tmp_path)

    assert h.api.term_open("bogus", "x")["ok"] is False
    assert h.api.term_open("new", "nope")["ok"] is False
    assert spawner.procs == []


def test_term_open_when_claude_is_not_on_path_says_so(tmp_path, monkeypatch):
    import caezen_app
    spawner = FakeSpawner()
    h = Harness(tmp_path, terms=TermManager(spawner=spawner))
    monkeypatch.setattr(caezen_app.shutil, "which", lambda name: None)

    result = h.api.term_open("new", "alphaapp")

    assert result["ok"] is False and "claude was not found" in result["message"]


def test_term_open_spawn_failure_becomes_a_message(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    spawner.fail = OSError("ConPTY unavailable")

    result = h.api.term_open("new", "alphaapp")

    assert result["ok"] is False and "Couldn't start Claude Code" in result["message"]


def test_term_open_without_a_terminal_manager_is_refused(tmp_path):
    h = Harness(tmp_path)
    assert h.api.term_open("new", "alphaapp")["ok"] is False


def test_term_close_on_an_attached_session_says_it_keeps_running(tmp_path):
    h, spawner, terms = make_api(tmp_path)
    sid = h.api.term_open("chat", "c1")["session_id"]

    result = h.api.term_close(sid)

    assert result["ok"] is True
    assert "keeps running" in result["message"]
    assert spawner.procs[0].terminated is True
    assert terms.get(sid) is None


def test_term_close_on_a_new_session_closes_it(tmp_path):
    h, _, _ = make_api(tmp_path)
    sid = h.api.term_open("new", "alphaapp")["session_id"]

    assert "Closed" in h.api.term_close(sid)["message"]
    assert h.api.term_close(sid)["ok"] is False


def test_term_list_returns_rows_in_the_ok_envelope(tmp_path):
    h, _, _ = make_api(tmp_path)
    sid = h.api.term_open("new", "alphaapp")["session_id"]

    result = h.api.term_list()

    assert result["ok"] is True
    assert [row["session_id"] for row in result["data"]] == [sid]


def test_term_info_needs_a_running_server(tmp_path):
    h, _, _ = make_api(tmp_path)
    assert h.api.term_info()["ok"] is False


def test_term_info_hands_the_page_the_port_and_token(tmp_path):
    class Server:
        port = 51234
        token = "tok"

    h, _, _ = make_api(tmp_path)
    h.api._term_server = Server()

    assert h.api.term_info() == {"ok": True, "message": "", "port": 51234, "token": "tok"}


def test_shutdown_closes_every_terminal(tmp_path):
    h, spawner, terms = make_api(tmp_path)
    h.api.term_open("new", "alphaapp")
    h.api.term_open("chat", "c2")

    h.api._shutdown()

    assert all(p.terminated for p in spawner.procs)
    assert terms.list() == []


# ----- sessions remember which chat or project they belong to -----


def test_close_matching_closes_only_the_sessions_for_that_kind_and_id(tmp_path):
    manager = TermManager(spawner=FakeSpawner())
    mine = manager.start(kind="chat", title="A", argv=[CLAUDE], cwd=str(tmp_path), attached=True, ident="c1")
    other = manager.start(kind="chat", title="B", argv=[CLAUDE], cwd=str(tmp_path), ident="c2")
    project = manager.start(kind="new", title="C", argv=[CLAUDE], cwd=str(tmp_path), ident="c1")

    closed = manager.close_matching("chat", "c1")

    assert closed == 1
    assert manager.get(mine.id) is None and manager.get(other.id) is other and manager.get(project.id) is project


def test_close_matching_with_nothing_open_returns_zero(tmp_path):
    manager = TermManager(spawner=FakeSpawner())

    assert manager.close_matching("chat", "c1") == 0


def test_list_reports_the_size_the_terminal_was_last_resized_to(tmp_path):
    manager = TermManager(spawner=FakeSpawner())
    session = manager.start(kind="chat", title="Fix", argv=[CLAUDE], cwd=str(tmp_path))
    assert manager.resize(session.id, 40, 132)
    row = manager.list()[0]
    assert (row["rows"], row["cols"]) == (40, 132)


# ----- a New chat tab knows its chat id -----


def test_term_open_new_starts_claude_under_a_session_id_and_reports_it(tmp_path):
    import uuid

    h, spawner, _ = make_api(tmp_path)
    first = h.api.term_open("new", "alphaapp", "Tidy")
    second = h.api.term_open("new", "alphaapp")
    for result, proc in zip((first, second), spawner.procs):
        assert str(uuid.UUID(result["chat_id"])) == result["chat_id"]  # a valid UUID, which claude requires
        assert [a for a in proc.argv if a.startswith("--session-id")] == [f"--session-id={result['chat_id']}"]  # one item
    assert first["chat_id"] != second["chat_id"]
    assert {r["session_id"]: r["chat_id"] for r in h.api.term_list()["data"]} == {
        first["session_id"]: first["chat_id"], second["session_id"]: second["chat_id"]}


def test_term_open_chat_keeps_its_argv_and_records_the_resumed_chat_id(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("chat", "c2")
    assert spawner.procs[0].argv == [CLAUDE, "--resume", "c2"]
    assert result["session_id"] and h.api.term_list()["data"][0]["chat_id"] == "c2"  # recorded so the tab can follow /clear and /resume
