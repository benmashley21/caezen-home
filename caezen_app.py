"""Caezen Home desktop window: a pywebview shell around ui/index.html.

`Api` is the bridge the page calls as window.pywebview.api. Every method returns JSON-ready
data and never raises into JS. Data comes from caezen_data; actions start Windows Terminal
tabs or Explorer with subprocess.Popen and do not wait for them.
"""
import logging
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from caezen_data import (
    ASSIGN_FILE,
    CLAUDE_PROJECTS,
    APP_DIR,
    PROJECTS_FILE,
    ConfigError,
    Project,
    Snapshot,
    assign_project,
    ensure_data_dir,
    load_overrides,
    load_projects,
    load_snapshot,
    save_overrides,
)
from caezen_git import GitCache, open_web_link, project_git_reply
from caezen_memory import claude_md, has_claude_md, load, memory_dir_for_project, summarise
from caezen_projects import APPS_ROOT, CLAUDE_CONFIG, ProjectError, ProjectStore, is_git_repo
from caezen_projects import suggestions as find_suggestions
from caezen_term import TermManager
from caezen_term_server import TermServer
from caezen_win import (
    ICON_PATH, WINDOW_TITLE, _on_loaded, _on_shown, claim_single_instance,
    set_app_user_model_id, setup_logging, window_background,
)

UI_PATH = APP_DIR / "ui" / "index.html"
log = logging.getLogger("caezen_app")
TAB_TITLE_MAX = 40
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")



class LaunchError(Exception):
    """A process could not be started; the message is user-facing."""


class ActionError(Exception):
    """An action was refused before anything started; the message is user-facing."""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _isdir(path: str) -> bool:
    return bool(path) and Path(path).is_dir()


def _tab_title(title: str) -> str:
    # wt.exe reads ';' as a command separator, so it never reaches the command line.
    clean = " ".join(title.replace(";", "").split())
    return clean if len(clean) <= TAB_TITLE_MAX else clean[: TAB_TITLE_MAX - 1] + "…"


def _ok(message: str) -> dict:
    return {"ok": True, "message": message}


def _fail(message: str) -> dict:
    return {"ok": False, "message": message}


def _added_message(name: str, create_folder: bool, made_git: bool) -> str:
    if create_folder:
        return f"Created {name} project with a new folder" + (" and Git repository" if made_git else "")
    return f"Added {name}" + (" and created a Git repository" if made_git else "")


def _memory_result(message: str) -> dict:
    return {"ok": False, "message": message, "dir": "", "index_md": "", "files": [], "claude_md": []}


def _project_json(p: Project) -> dict:
    return {
        "key": p.key, "name": p.name, "path": p.path, "color": p.color,
        "sub": p.sub, "misc": p.misc, "keywords": list(p.keywords), "archived": p.archived,
    }


class Api:
    def __init__(self, *, snapshot_loader=load_snapshot, projects_loader=load_projects,
                 assign_path=ASSIGN_FILE, spawn=subprocess.Popen, now_ms=_now_ms,
                 store: ProjectStore = None, apps_root: Path = APPS_ROOT, folder_picker=None,
                 terms: TermManager = None, term_server=None, claude_path: str = None,
                 memory_root: Path = CLAUDE_PROJECTS, home_dir: Path = None, git: GitCache = None, browser=None):
        self._snapshot_loader = snapshot_loader
        self._projects_loader = projects_loader
        self._assign_path = assign_path
        self._spawn = spawn
        self._now = now_ms
        self._store = store
        self._apps_root = apps_root
        self._folder_picker = folder_picker  # callable(start_dir) -> list of paths, or None
        self._terms = terms
        self._term_server = term_server  # has .port and .token once started
        self._claude_path = claude_path  # None means look claude up on PATH each time
        self._lock = threading.RLock()
        self._loaded = None  # (projects, snapshot) from the last successful load
        self._memory_root = memory_root  # ~/.claude/projects; tests point it at a temp folder
        self._home = home_dir  # None means the real home folder
        self._git, self._browser = git or GitCache(which=lambda name: None), browser  # default: no git runs

    # ----- data -----

    def get_data(self) -> dict:
        return self._data_or_failure(self._current)

    def refresh(self) -> dict:
        return self._git.refresh(lambda: self._data_or_failure(self._reload), lambda: self._data_or_failure(self._current))

    def _current(self):
        with self._lock:
            if self._loaded is None:
                self._loaded = self._load_raw()
            return self._loaded

    def _reload(self):
        with self._lock:
            self._loaded = self._load_raw()
            return self._loaded

    def _load_raw(self):
        projects = self._projects_loader()
        snap = self._snapshot_loader()
        for err in snap.errors:
            log.warning("%s", err)
        return projects, snap

    def _data_or_failure(self, source) -> dict:
        try:
            projects, snap = source()
            return self._payload(projects, snap)
        except ConfigError as exc:
            log.error("%s", exc)
            return self._empty(str(exc))
        except Exception as exc:
            log.exception("data load failed")
            return self._empty(f"Couldn't load chats: {exc}")

    def _empty(self, message: str) -> dict:
        return {"ok": False, "message": message, "projects": [], "chats": [], "live": {},
                "suggestions": [], "now": self._now()}

    def _payload(self, projects: list, snap: Snapshot) -> dict:
        overrides, err = load_overrides(self._assign_path)
        if err:
            log.warning("%s", err)
        chats = [
            {
                "id": c.id, "title": c.title, "mtime": c.mtime, "msgs": c.msgs, "cwd": c.cwd,
                "project": assign_project(c, projects, overrides).key,
            }
            for c in snap.chats
        ]
        live = {sid: {"id": s.short_id, "status": s.status} for sid, s in snap.live.items()}
        return {
            "projects": [{**_project_json(p), **self._memory_stats(p), "git": self._git.peek(p.path)} for p in projects],
            "chats": chats,
            "live": live,
            "suggestions": find_suggestions(self._apps_root, projects),
            "now": self._now(),
        }

    def _memory_stats(self, p: Project) -> dict:
        mem = memory_dir_for_project(p.path, p.misc, self._memory_root, self._home)
        return {"memory_count": summarise(mem, self._memory_root), "has_claude_md": has_claude_md(p.path)}

    def project_memory(self, key: str) -> dict:
        try:
            return self._project_memory(key)
        except Exception as exc:  # never raise into the page
            log.exception("memory load failed")
            return _memory_result(f"Couldn't read memory: {exc}")

    def open_memory_folder(self, key: str) -> dict:
        return self._guarded(self._open_memory_folder, key)

    def project_git(self, key: str) -> dict:
        return self._guarded(lambda: project_git_reply(self._git, self._project(key)))

    def open_url(self, url: str) -> dict:
        return self._guarded(open_web_link, url, self._browser)

    # ----- actions -----

    def open_chat(self, chat_id: str) -> dict:
        return self._guarded(self._open_chat, chat_id)

    def new_chat(self, project_key: str) -> dict:
        return self._guarded(self._new_chat, project_key)

    def open_folder(self, project_key: str) -> dict:
        return self._guarded(self._open_folder, project_key)

    def move_chat(self, chat_id: str, project_key: str) -> dict:
        return self._guarded(self._move_chat, chat_id, project_key)

    def term_open(self, kind: str, ident: str) -> dict:
        return self._guarded(self._term_open, kind, ident)

    def term_close(self, session_id: str) -> dict:
        return self._guarded(self._term_close, session_id)

    def term_list(self) -> dict:
        return self._guarded(self._term_list)

    def term_info(self) -> dict:
        return self._guarded(self._term_info)

    def _shutdown(self) -> None:  # underscore: pywebview would publish a public name to JS
        """Called when the window closes: ends every terminal and stops the socket server."""
        if self._terms is not None:
            self._terms.close_all()
        if self._term_server is not None:
            self._term_server.stop()

    def _guarded(self, action, *args) -> dict:
        try:
            return action(*args)
        except (ProjectError, ActionError) as exc:
            return _fail(str(exc))
        except LaunchError as exc:
            log.error("%s", exc)
            return _fail(str(exc))
        except Exception as exc:
            log.exception("action failed")
            return _fail(f"Something went wrong: {exc}")

    def _chat_target(self, chat_id: str) -> tuple:
        """(claude args, folder, title, attached) for a chat: attach if it is live, else resume."""
        _, snap = self._current()
        chat = next((c for c in snap.chats if c.id == chat_id), None)
        if chat is None:
            raise ActionError("Couldn't find that chat. Try Refresh.")
        live = snap.live.get(chat.id)
        if live is not None and live.short_id:
            if not SAFE_ID.match(live.short_id):
                raise ActionError("That live session has an unexpected id, so it was not opened.")
            cwd = chat.cwd if _isdir(chat.cwd) else str(Path.home())
            return ["attach", live.short_id], cwd, chat.title, True
        if not _isdir(chat.cwd):
            raise ActionError(f"Folder not found: {chat.cwd or '(unknown)'}")
        if not SAFE_ID.match(chat.id):
            raise ActionError("That chat has an unexpected id, so it was not opened.")
        return ["--resume", chat.id], chat.cwd, chat.title, False

    def _open_chat(self, chat_id: str) -> dict:
        args, cwd, title, _ = self._chat_target(chat_id)
        self._start_tab(title, cwd, "claude " + " ".join(args))
        return _ok(f"Opened “{title}” in a new tab")

    def _term_open(self, kind: str, ident: str) -> dict:
        if self._terms is None:
            raise ActionError("The terminal is not available in this session.")
        if kind == "chat":
            args, cwd, title, attached = self._chat_target(ident)
        elif kind == "new":
            project = self._project(ident)
            if project is None:
                raise ActionError("Couldn't find that project. Try Refresh.")
            if not _isdir(project.path):
                raise ActionError(f"Folder not found: {project.path}")
            args, cwd, title, attached = [], project.path, project.name, False
        else:
            raise ActionError("Unknown terminal kind.")
        claude = self._claude_path or shutil.which("claude")
        if not claude:
            raise ActionError("claude was not found on PATH.")
        try:
            session = self._terms.start(kind, title, [claude, *args], cwd, attached=attached)
        except Exception as exc:
            log.exception("could not start claude in a terminal")
            raise ActionError(f"Couldn't start Claude Code: {exc}") from exc
        return {"ok": True, "message": f"Opened “{title}”", "session_id": session.id,
                "title": title, "attached": attached}

    def _term_close(self, session_id: str) -> dict:
        if self._terms is None:
            raise ActionError("The terminal is not available in this session.")
        session = self._terms.get(session_id)
        if session is None or not self._terms.close(session_id):
            return _fail("That terminal is already closed.")
        if session.attached:
            return _ok("Detached. The background Claude session keeps running.")
        return _ok("Closed the terminal.")

    def _term_list(self) -> dict:
        rows = self._terms.list() if self._terms is not None else []
        return {"ok": True, "message": "", "data": rows}

    def _term_info(self) -> dict:
        if self._term_server is None or not getattr(self._term_server, "port", None):
            return _fail("The terminal server is not running.")
        return {"ok": True, "message": "", "port": self._term_server.port, "token": self._term_server.token}

    def _new_chat(self, project_key: str) -> dict:
        project = self._project(project_key)
        if project is None:
            return _fail("Couldn't find that project. Try Refresh.")
        if not _isdir(project.path):
            return _fail(f"Folder not found: {project.path}")
        self._start_tab(project.name, project.path, "claude")
        return _ok(f"Started a new {project.name} chat")

    def _open_folder(self, project_key: str) -> dict:
        project = self._project(project_key)
        if project is None:
            return _fail("Couldn't find that project. Try Refresh.")
        if not _isdir(project.path):
            return _fail(f"Folder not found: {project.path}")
        self._launch(["explorer.exe", project.path])
        return _ok(f"Opened {project.name} folder in Explorer")

    def _move_chat(self, chat_id: str, project_key: str) -> dict:
        projects, snap = self._current()
        chat = next((c for c in snap.chats if c.id == chat_id), None)
        project = next((p for p in projects if p.key == project_key), None)
        if chat is None or project is None:
            return _fail("Couldn't find that chat or project. Try Refresh.")
        with self._lock:
            overrides, err = load_overrides(self._assign_path)
            if err:
                return _fail("assign.json could not be read, so the move was not saved.")
            overrides[chat.id] = project.key
            save_overrides(overrides, self._assign_path)
        return {
            "ok": True,
            "message": f"Moved “{chat.title}” to {project.name}",
            "data": self._data_or_failure(self._current),
        }

    # ----- projects -----

    def add_project(self, name: str, path: str, color: str, keywords,
                    create_folder: bool = False, init_git: bool = False) -> dict:
        return self._guarded(self._add_project, name, path, color, keywords, create_folder, init_git)

    def edit_project(self, key: str, fields: dict) -> dict:
        return self._guarded(self._edit_project, key, fields)

    def set_archived(self, key: str, archived: bool) -> dict:
        return self._guarded(self._set_archived, key, archived)

    def choose_folder(self, start_path: str = "") -> dict:
        return self._guarded(self._choose_folder, start_path)

    def folder_info(self, path: str) -> dict:
        return self._guarded(self._folder_info, path)

    def suggestions(self) -> dict:
        return self._guarded(self._suggestions)

    def _add_project(self, name, path, color, keywords, create_folder, init_git) -> dict:
        with self._lock:
            store = self._require_store()
            made_git = store.wants_git(path, create_folder, init_git)
            row = store.add(name, path, color, keywords, create_folder=create_folder, init_git=init_git)
            self._reload_projects()
        return self._changed(_added_message(row["name"], create_folder, made_git))

    def _folder_info(self, path) -> dict:
        target = str(path or "").strip().strip('"')
        exists = _isdir(target)
        return {"ok": True, "exists": exists, "is_git": exists and is_git_repo(target)}

    def _edit_project(self, key, fields) -> dict:
        with self._lock:
            row = self._require_store().edit(key, fields)
            self._reload_projects()
        return self._changed(f"Saved {row['name']}")

    def _set_archived(self, key, archived) -> dict:
        with self._lock:
            row = self._require_store().set_archived(key, bool(archived))
            self._reload_projects()
        verb = "Archived" if row["archived"] else "Unarchived"
        return self._changed(f"{verb} {row['name']}")

    def _choose_folder(self, start_path) -> dict:
        if self._folder_picker is None:
            return _fail("Choosing a folder needs the app window.")
        start = str(start_path or "")
        if not _isdir(start):
            start = str(self._apps_root) if _isdir(str(self._apps_root)) else ""
        picked = self._folder_picker(start)
        if not picked:
            return _fail("No folder chosen.")
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        return {"ok": True, "path": str(path), "message": "Folder chosen"}

    def _project_memory(self, key: str) -> dict:
        project = self._project(key)
        if project is None:
            return _memory_result("Couldn't find that project. Try Refresh.")
        mem = memory_dir_for_project(project.path, project.misc, self._memory_root, self._home)
        data = load(mem, self._memory_root)
        return {"ok": True, "dir": data["dir"], "index_md": data["index_md"], "files": data["files"],
                "claude_md": claude_md(project.path)}

    def _open_memory_folder(self, key: str) -> dict:
        project = self._project(key)
        if project is None:
            return _fail("Couldn't find that project. Try Refresh.")
        mem = memory_dir_for_project(project.path, project.misc, self._memory_root, self._home)
        if mem is None:
            return _fail(f"No memory folder for {project.name} yet.")
        self._launch(["explorer.exe", str(mem)])
        return _ok(f"Opened {project.name} memory folder in Explorer")

    def _suggestions(self) -> dict:
        projects, _ = self._current()
        return {"ok": True, "message": "", "data": find_suggestions(self._apps_root, projects)}

    def _require_store(self) -> ProjectStore:
        if self._store is None:
            raise ProjectError("Projects can't be changed in this session.")
        return self._store

    def _reload_projects(self) -> None:
        """Re-read projects.json but keep the chat snapshot: a project edit needs no chat scan."""
        _, snap = self._current()
        self._loaded = (self._projects_loader(), snap)

    def _changed(self, message: str) -> dict:
        return {"ok": True, "message": message, "data": self._data_or_failure(self._current)}

    # ----- helpers -----

    def _project(self, project_key: str):
        projects, _ = self._current()
        return next((p for p in projects if p.key == project_key), None)

    def _start_tab(self, title: str, cwd: str, command: str) -> None:
        argv = [
            "wt.exe", "-w", "0", "nt", "--title", _tab_title(title), "--suppressApplicationTitle",
            "-d", cwd, "pwsh", "-NoLogo", "-NoExit", "-Command", command,
        ]
        self._launch(argv, cwd=cwd)

    def _launch(self, argv: list, cwd: str = None) -> None:
        log.info("launch %s", argv[0])
        try:
            self._spawn(argv, cwd=cwd)
        except OSError as exc:
            raise LaunchError(f"Couldn't start {argv[0]}: {exc}") from exc


def main() -> int:
    ensure_data_dir()  # the log and projects.json live here, so it must exist first
    setup_logging()
    if not claim_single_instance():
        log.info("Caezen Home is already running; exiting")
        return 0
    set_app_user_model_id()
    import webview  # imported here so the unit tests never load the GUI stack

    terms = TermManager()
    term_server = TermServer(terms, token=secrets.token_urlsafe(32))
    try:
        term_server.start()
    except Exception:
        log.exception("terminal server did not start; terminal tabs will be unavailable")
        term_server = None
    api = Api(store=ProjectStore(PROJECTS_FILE, claude_config=CLAUDE_CONFIG), terms=terms, term_server=term_server, git=GitCache())
    window = webview.create_window(
        WINDOW_TITLE, UI_PATH.as_uri(), js_api=api,
        width=1200, height=800, min_size=(760, 520), resizable=True,
        background_color=window_background(),
    )
    api._folder_picker = lambda start: window.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
    window.events.loaded += lambda: _on_loaded(window)
    window.events.shown += lambda: _on_shown(window)
    try:
        webview.start(gui="edgechromium", icon=str(ICON_PATH))
    except Exception:
        log.exception("window stopped with an error")
        return 1
    finally:
        api._shutdown()  # ends every terminal and the socket server
    log.info("window closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
