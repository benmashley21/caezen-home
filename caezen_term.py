"""In-app terminal sessions: Claude Code runs in a ConPTY (pywinpty), one per tab.

TermManager owns the sessions. Each session has a reader thread that pulls output from its pty
and fans it out to subscribers (the websocket clients in caezen_term_server, delivered on their own
asyncio loops). A bounded replay buffer lets a tab that connects late see what was already drawn.
"""
import codecs
import logging
import os
import threading
import time
import uuid
from collections import deque

from caezen_procs import descendants, parent_map

TERM_ENV = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
DEFAULT_SIZE = (24, 80)  # rows, cols
READ_SIZE = 4096
REPLAY_BYTES = 512 * 1024

log = logging.getLogger("caezen_term")


def default_spawner(argv, cwd=None, env=None, dimensions=DEFAULT_SIZE):
    """Starts argv in a new ConPTY. Imported lazily so the unit tests never load pywinpty."""
    import winpty

    return winpty.PtyProcess.spawn(argv, cwd=cwd, env=env, dimensions=dimensions)


class Session:
    def __init__(self, sid: str, title: str, kind: str, proc, attached: bool, ident: str = "", name: str = "",
                 options: dict = None, chat_id: str = ""):
        self.id = sid
        self.title = title
        self.kind = kind
        self.attached = attached
        self.options = dict(options or {})  # the per-chat model / effort / mode picked in the New chat dialog
        self.name = name  # the name given to a new chat ("" when unnamed), kept apart from the title
        self.ident = ident  # the chat id or project key this tab was opened for
        self.chat_id = chat_id  # the Claude session id the tab is on (--session-id / --resume); TermManager.relink follows /clear and /resume
        self.pid = getattr(proc, "pid", None)  # the process pywinpty started: Claude Code, or a shim that started it
        self.rows, self.cols = DEFAULT_SIZE  # the size the pty was last given, so a page that re-adopts the session can match it
        self.status = "running"
        self.exit_code = None
        self._proc = proc
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._lock = threading.Lock()
        self._replay = deque()
        self._replay_bytes = 0
        self._subscribers = set()

    # ----- output side (reader thread) -----

    def _publish(self, text: str) -> None:
        with self._lock:
            self._replay.append(text)
            self._replay_bytes += len(text)
            while self._replay_bytes > REPLAY_BYTES and self._replay:
                self._replay_bytes -= len(self._replay.popleft())
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub.post(("data", text))

    def _finish(self, code) -> None:
        with self._lock:
            if self.status == "ended":
                return
            self.status = "ended"
            self.exit_code = code
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub.post(("end", code))

    def _decode(self, data) -> str:
        if isinstance(data, bytes):
            return self._decoder.decode(data)
        return data

    # ----- subscribers (websocket handlers) -----

    def subscribe(self, sub) -> str:
        """Registers sub for live output and returns what was drawn before it joined.

        If the session has already ended, sub gets the end marker straight away.
        """
        with self._lock:
            replay = "".join(self._replay)
            if self.status == "ended":
                sub.post(("end", self.exit_code))
            else:
                self._subscribers.add(sub)
        return replay

    def unsubscribe(self, sub) -> None:
        with self._lock:
            self._subscribers.discard(sub)

    # ----- introspection -----

    def replay_text(self) -> list:
        with self._lock:
            return list(self._replay)

    def replay_size(self) -> int:
        with self._lock:
            return self._replay_bytes


class TermManager:
    def __init__(self, spawner=default_spawner, env: dict = None):
        self._spawner = spawner
        self._env = env if env is not None else {**os.environ, **TERM_ENV}
        self._sessions = {}
        self._lock = threading.Lock()
        self._tree_warned = False  # relink logs a failed process-tree lookup once, not on every poll

    def start(self, kind: str, title: str, argv: list, cwd: str, attached: bool = False, ident: str = "", name: str = "",
              options: dict = None, chat_id: str = "") -> Session:
        proc = self._spawner(argv, cwd=cwd, env=self._env, dimensions=DEFAULT_SIZE)
        session = Session(uuid.uuid4().hex[:12], title, kind, proc, attached, ident, name, options, chat_id)
        with self._lock:
            self._sessions[session.id] = session
        threading.Thread(target=self._read_loop, args=(session,), name=f"pty-{session.id}", daemon=True).start()
        log.info("started %s session %s", kind, session.id)
        return session

    def get(self, sid: str):
        with self._lock:
            return self._sessions.get(sid)

    def list(self) -> list:
        with self._lock:
            sessions = list(self._sessions.values())
        return [
            {"session_id": s.id, "title": s.title, "kind": s.kind, "status": s.status, "attached": s.attached,
             "ident": s.ident, "name": s.name, "options": s.options, "chat_id": s.chat_id, "cols": s.cols, "rows": s.rows}
            for s in sessions
        ]

    def chat_ids(self) -> dict:
        """{session id: the Claude session id it is on now} for each running tab that follows one (not an attached background chat)."""
        with self._lock:
            return {s.id: s.chat_id for s in self._sessions.values() if s.chat_id and s.status == "running" and not s.attached}

    def relink(self, by_pid: dict, tree=None) -> dict:
        """Points each running tab at the session its claude is on now. /clear and /resume start another conversation in the
        same process, so the id the tab was opened with goes stale. by_pid is {claude pid: session id} from `claude agents`.
        A tab matches by its pty pid, else by the one interactive claude below it (a shim in between); an unclear match
        (none, or several that are not its own chat) leaves the tab alone. Returns {session id: (old, new)} for what changed.
        tree(pid) -> the pids below it; by default the real process tree, read once per call and only if a tab needs it."""
        if not by_pid:
            return {}
        parents = {}

        def below_of(pid):
            try:
                if tree is not None:
                    return tree(pid)
                if not parents:
                    parents.update(parent_map())
                return descendants(pid, parents)
            except Exception:
                if not self._tree_warned:
                    self._tree_warned = True
                    log.exception("could not look below tab process %s", pid)
                return set()

        with self._lock:
            tabs = [s for s in self._sessions.values() if s.chat_id and s.status == "running" and not s.attached and s.pid]
        moved = {}
        for s in tabs:
            now = by_pid.get(s.pid)
            if now is None:
                below = {by_pid[p] for p in below_of(s.pid) if p in by_pid}
                now = next(iter(below)) if len(below) == 1 else (s.chat_id if s.chat_id in below else None)
            if now and now != s.chat_id and not any(o.chat_id == now and o is not s and o.status == "running" for o in tabs):
                moved[s.id] = (s.chat_id, now)
                s.chat_id = now
                log.info("session %s moved from chat %s to %s", s.id, moved[s.id][0], now)
        return moved

    def write(self, sid: str, data: str) -> bool:
        session = self.get(sid)
        if session is None or session.status == "ended":
            return False
        session._proc.write(data)
        return True

    def resize(self, sid: str, rows: int, cols: int) -> bool:
        session = self.get(sid)
        if session is None or session.status == "ended":
            return False
        session._proc.setwinsize(rows, cols)
        session.rows, session.cols = rows, cols
        return True

    def close(self, sid: str) -> bool:
        """Terminates the process. For an attached session this only detaches the client."""
        with self._lock:
            session = self._sessions.pop(sid, None)
        if session is None:
            return False
        try:
            session._proc.terminate(force=True)
        except Exception:
            log.exception("could not terminate session %s", sid)
        session._finish(None)
        return True

    def close_matching(self, kind: str, ident: str) -> int:
        """Closes every session opened for this kind and chat id or project key. Returns how many were closed.
        A chat tab counts as the chat it is on now (it may have moved on with /clear or /resume), not the one it opened with."""
        with self._lock:
            sids = [s.id for s in self._sessions.values() if s.kind == kind and ((s.chat_id or s.ident) if kind == "chat" else s.ident) == ident]
        for sid in sids:
            self.close(sid)
        return len(sids)

    def close_all(self) -> None:
        for row in self.list():
            self.close(row["session_id"])

    def _read_loop(self, session: Session) -> None:
        while True:
            try:
                data = session._proc.read(READ_SIZE)
            except EOFError:
                break
            except Exception:
                log.exception("pty read failed for session %s", session.id)
                break
            text = session._decode(data) if data else ""
            if text:
                session._publish(text)
            else:
                time.sleep(0.01)  # an empty read should not spin a core
        code = getattr(session._proc, "exitstatus", None)
        session._finish(code)
        log.info("session %s ended with %s", session.id, code)
