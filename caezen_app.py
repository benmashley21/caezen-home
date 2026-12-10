"""Caezen Home desktop window: a pywebview shell around ui/index.html.

`Api` is the bridge the page calls as window.pywebview.api. Every method returns JSON-ready
data and never raises into JS. Data comes from caezen_data; actions start Windows Terminal
tabs or Explorer with subprocess.Popen and do not wait for them.
"""
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

from caezen_app_agent_write import AgentWriteActions
from caezen_app_agents import AgentActions
from caezen_app_parked import ParkedActions
from caezen_app_people import PeopleActions
from caezen_app_todo import TodoActions
from caezen_app_skills import SkillActions
from caezen_app_alerts import AlertActions
from caezen_app_chats import ChatActions
from caezen_app_format import FormatActions
from caezen_app_git import GitActions
from caezen_app_health import HealthActions
from caezen_app_memory_write import MemoryWriteActions
from caezen_app_open_tabs import OpenTabActions
from caezen_app_projects import ProjectActions
from caezen_app_relocate import RelocateActions
from caezen_app_search import SearchActions
from caezen_app_local_ai import LocalAiActions
from caezen_app_local_share import LocalShareActions
from caezen_app_settings import SettingsActions
from caezen_app_startup import StartupActions
from caezen_app_tasks import TaskActions
from caezen_app_ui_state import UiStateActions
from caezen_app_update import UpdateActions
from caezen_app_sync import SyncActions
from caezen_app_usage import UsageActions
from caezen_chat_name import clean_chat_name, cmd_safe, name_args, ps_command
from caezen_chats import ChatError, chat_rows, load_state
from caezen_data import (
    ASSIGN_FILE,
    CHAT_STATE_FILE,
    CLAUDE_PROJECTS,
    DATA_DIR,
    APP_DIR,
    ConfigError,
    Project,
    Snapshot,
    load_overrides,
    load_projects,
    load_snapshot,
    save_overrides,
)
from caezen_git import GitCache
from caezen_health import HealthCache
from caezen_launch import args_for, effective_options, launch_args
from caezen_memory import claude_md, has_claude_md, load, memory_dir_for_project, summarise
from caezen_model_mix import ModelMix
from caezen_projects import ProjectError, ProjectStore, folder_configured, projects_folder
from caezen_startup import Startup
from caezen_ui_state import UiState, path_for
from caezen_tasks import GROUP_MESSAGE
from caezen_term import TermManager
from caezen_move_home import with_placement
from caezen_tree import tree_fields
from caezen_usage import UsageMonitor
from caezen_usage_feed import default_feed
from caezen_win import tell_move_in_progress
from caezen_wt import command_args as _command_args, tab_title as _tab_title

from caezen_app_util import _fail, _isdir, _memory_result, _now_ms, _ok, _project_json  # noqa: F401  (also used by other modules via caezen_app)
UI_PATH = APP_DIR / "ui" / "index.html"
log = logging.getLogger("caezen_app")
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


class LaunchError(Exception):
    """A process could not be started; the message is user-facing."""


class ActionError(Exception):
    """An action was refused before anything started; the message is user-facing."""


def _close_allowed(api: "Api") -> bool:
    """False while a project move runs: the window stays open and says why, because a move cannot stop half-way."""
    if not api.move_in_flight():
        return True
    tell_move_in_progress()
    return False


class Api(GitActions, HealthActions, SearchActions, StartupActions, MemoryWriteActions, ProjectActions, UsageActions,
          ChatActions, AgentActions, SkillActions, ParkedActions, TodoActions, AgentWriteActions, AlertActions, TaskActions, RelocateActions, FormatActions,
          OpenTabActions, SettingsActions, LocalAiActions, LocalShareActions, UiStateActions, UpdateActions, SyncActions, PeopleActions):
    def __init__(self, *, snapshot_loader=load_snapshot, projects_loader=load_projects,
                 assign_path=ASSIGN_FILE, spawn=subprocess.Popen, now_ms=_now_ms,
                 store: ProjectStore = None, apps_root: Path = None, folder_picker=None,
                 terms: TermManager = None, term_server=None, claude_path: str = None,
                 memory_root: Path = CLAUDE_PROJECTS, home_dir: Path = None, git: GitCache = None, browser=None,
                 move_roots=None, usage_monitor: UsageMonitor = None, mix: ModelMix = None,
                 chat_state_path: Path = CHAT_STATE_FILE, claude_run=subprocess.run, sync=None,
                 health: HealthCache = None, startup: Startup = None, variant: str = "", ui_state_path: Path = None):
        self._snapshot_loader = snapshot_loader
        self._sync = sync  # caezen_sync.CaezenSync: shares the data with the claude-memory copy; None in tests
        self._projects_loader = projects_loader
        self._assign_path = assign_path
        self._chat_state_path = chat_state_path  # pinned and archived chats; tests point it at a temp file
        self._claude_run = claude_run  # runs `claude stop` and `claude rm`; tests pass a fake
        self._spawn = spawn
        self._now = now_ms
        self._store = store
        self._apps_root_fixed = apps_root  # None: follow the Projects folder setting, live. Tests pass a temp folder.
        self._folder_picker = folder_picker  # callable(start_dir) -> list of paths, or None
        self._terms = terms
        self._term_server = term_server  # has .port and .token once started
        self._claude_path = claude_path  # None means look claude up on PATH each time
        self._lock = threading.RLock()
        self._loaded = None  # (projects, snapshot) from the last successful load
        self._loaded_epoch = 0  # bumped whenever _loaded is replaced; a background rescan that began earlier is dropped
        self._polling = threading.Lock()  # held while a poll_data rescan runs: a second poll does not queue behind it
        self._memory_root = memory_root  # ~/.claude/projects; tests point it at a temp folder
        self._home = home_dir  # None means the real home folder
        self._git, self._browser = git or GitCache(which=lambda name: None), browser  # default: no git runs
        self._move_roots_cfg = move_roots  # None means the real folders; tests point every root at temp folders
        self._usage = usage_monitor or UsageMonitor(now_ms=now_ms, feed=default_feed(), switch=self._usage_fetch_on)  # reads Claude Code's sign-in only when polled, and not at all with usage_fetch off
        self._mix = mix or ModelMix(memory_root, now_ms=now_ms)  # scans the transcripts only when asked
        self._alerts = None  # caezen_alerts.Alerts, once _start_alerts runs (main does; tests may not)
        self._focused_session = None  # the terminal tab in front, as reported by the page
        self._health = health or HealthCache(which=lambda name: None)  # default: no git or gh runs
        self._health.fetch_every = self._git_fetch_every
        self._startup = startup or Startup()  # the Startup shortcut; a session with none cannot change it
        self._variant = variant  # "" for the main window; the page hides what a variant leaves out
        self._ui_state = UiState(ui_state_path or path_for(DATA_DIR, variant))  # folded projects, usage meter style

    def _folder_known(self) -> bool:
        """A Projects folder is chosen (an injected one counts), or %USERPROFILE%\\Projects exists."""
        return self._apps_root_fixed is not None or folder_configured(self._alert_settings(), self._home)

    @property
    def _apps_root(self) -> Path:
        if self._apps_root_fixed is not None:
            return Path(self._apps_root_fixed)
        return projects_folder(self._alert_settings(), self._home)

    # ----- data -----

    def get_data(self) -> dict:
        return self._data_or_failure(self._current)

    def poll_data(self) -> dict:
        """The page's background poll: rescans the chats and live sessions so a chat started since the last load shows
        up. get_data keeps answering from the last load; refresh also forgets the Git and health caches, which a poll
        should not. The scan runs outside the lock, so other bridge calls never wait on it; only the swap takes it."""
        if not self._polling.acquire(blocking=False):
            return self._data_or_failure(self._current)  # one is already scanning: answer from the cache
        try:
            return self._data_or_failure(self._rescan)
        finally:
            self._polling.release()

    def refresh(self) -> dict:
        self._health.forget()
        return self._git.refresh(lambda: self._data_or_failure(self._reload), lambda: self._data_or_failure(self._current))

    def _current(self):
        with self._lock:
            if self._loaded is None:
                self._loaded = self._kept(self._load_raw())
            return self._loaded

    def _reload(self):
        with self._lock:
            self._loaded = self._kept(self._load_raw())
            self._loaded_epoch += 1
            return self._loaded

    def _rescan(self):
        with self._lock:
            epoch = self._loaded_epoch
        fresh = self._load_raw()
        with self._lock:
            if self._loaded is None or epoch == self._loaded_epoch:
                self._loaded = self._kept(fresh)
                self._loaded_epoch += 1
            # else: a refresh, project edit or chat action reloaded while this scan ran: that is newer, so this scan is dropped.
            return self._loaded

    def _kept(self, loaded):
        """For a scan being kept (under the lock): tabs whose claude moved on (/clear, /resume) follow it. A dropped older scan never gets here."""
        relink = getattr(self._terms, "relink", None)  # a stand-in terminal manager may not have one
        if relink and loaded[1].live_ok:
            relink(loaded[1].interactive)
        return loaded

    def _load_raw(self):
        projects = self._projects_loader()
        snap = self._snapshot_loader()
        snap = snap.keeping(self._loaded[1]) if self._loaded else snap  # a half that failed keeps what it had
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
                "suggestions": [], "projects_folder": str(self._apps_root), "needs": [], "now": self._now(), "variant": self._variant, "scan_failed": True}

    def _payload(self, projects: list, snap: Snapshot) -> dict:
        overrides, err = load_overrides(self._assign_path)
        if err:
            log.warning("%s", err)
        state, state_err = load_state(self._chat_state_path)
        if state_err:
            log.warning("%s", state_err)
        apps_root = self._apps_root
        chats = chat_rows(snap.chats, projects, overrides, state, snap.jobs)
        live = {sid: {"id": s.short_id, "status": s.status} for sid, s in snap.live.items()}
        memory = {p.key: self._memory_stats(p) for p in projects}
        tree = with_placement(tree_fields(projects, Counter(c["project"] for c in chats if not c["archived"]),
                                          {key: m["memory_count"] for key, m in memory.items()}), projects, apps_root)
        return {
            "projects": [{**_project_json(p), **memory[p.key], **tree[p.key], "git": self._git_facts(p),
                          "health": self._health_facts(p), "agent_count": self._agent_count(p),
                          "skill_count": self._skill_count(p)} for p in projects],
            "chats": chats,
            "live": live,
            "suggestions": self._suggestion_rows(projects),
            "projects_folder": str(apps_root),  # the default location for a new project or group
            "needs": self._needs(),
            "now": self._now(),
            "variant": self._variant,
            "scan_failed": snap.scan_failed,  # the page asks again soon instead of waiting for the 30 s poll
            "term_chats": self._terms.chat_ids() if self._terms is not None else {},  # tab session id -> the chat its claude is on now
        }

    def _git_facts(self, p: Project) -> dict:
        return self._git.peek(p.path) if p.path else {"is_repo": False}  # a group has no folder to check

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

    # ----- actions -----

    def open_chat(self, chat_id: str) -> dict:
        return self._guarded(self._open_chat, chat_id)

    def new_chat(self, project_key: str, name: str = "", options=None) -> dict:
        return self._guarded(self._new_chat, project_key, name, options)

    def open_folder(self, project_key: str) -> dict:
        return self._guarded(self._open_folder, project_key)

    def move_chat(self, chat_id: str, project_key: str) -> dict:
        return self._guarded(self._move_chat, chat_id, project_key)

    def term_open(self, kind: str, ident: str, name: str = "", options=None) -> dict:
        return self._guarded(self._term_open, kind, ident, name, options)

    def term_close(self, session_id: str) -> dict:
        return self._guarded(self._term_close, session_id)

    def term_list(self) -> dict:
        return self._guarded(self._term_list)

    def term_info(self) -> dict:
        return self._guarded(self._term_info)

    def _shutdown(self) -> None:  # underscore: pywebview would publish a public name to JS
        """Called when the window closes: ends every terminal and stops the socket server."""
        self._usage.stop()
        self._stop_auto_update()  # lets a merge that is under way finish
        self._stop_sync_watch()
        self._stop_local_share()
        if self._alerts is not None:
            self._alerts.stop()
        if self._terms is not None:
            self._terms.close_all()
        if self._term_server is not None:
            self._term_server.stop()

    def _guarded(self, action, *args) -> dict:
        result = self._run(action, *args)
        if self._sync is not None and result.get("ok"):
            try:
                with self._lock:  # the Api lock before the sync's own, as in the timer
                    self._sync.export()  # every successful action may have saved one of the shared files
            except Exception:
                log.exception("could not share Caezen Home data")
        return result

    def _run(self, action, *args) -> dict:
        try:
            return action(*args)
        except (ProjectError, ActionError, ChatError) as exc:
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
        if chat is None:  # a live background chat with no chat row: its job record is enough to attach it
            job = snap.jobs.get(chat_id)
            if job is None or not job.running or not SAFE_ID.match(job.short_id):
                raise ActionError("Couldn't find that chat. Try Refresh.")
            cwd = job.cwd if _isdir(job.cwd) else str(Path.home())
            return ["attach", job.short_id], cwd, job.name.strip() or f"Background chat {job.short_id}", True
        live = snap.live.get(chat.id)
        if live is not None and live.short_id:
            if not SAFE_ID.match(live.short_id):
                raise ActionError("That live session has an unexpected id, so it was not opened.")
            cwd = chat.cwd if _isdir(chat.cwd) else str(Path.home())
            return ["attach", live.short_id], cwd, self._shown_title(chat), True
        if not _isdir(chat.cwd):
            raise ActionError(f"Folder not found: {chat.cwd or '(unknown)'}")
        if not SAFE_ID.match(chat.id):
            raise ActionError("That chat has an unexpected id, so it was not opened.")
        return ["--resume", chat.id], chat.cwd, self._shown_title(chat), False

    def _open_chat(self, chat_id: str) -> dict:
        args, cwd, title, _ = self._chat_target(chat_id)
        self._start_tab(title, cwd, "claude " + " ".join(args))
        return _ok(f"Opened “{title}” in a new tab")

    def _term_open(self, kind: str, ident: str, name: str = "", options=None) -> dict:
        if self._terms is None:
            raise ActionError("The terminal is not available in this session.")
        if kind == "chat":
            args, cwd, title, attached = self._chat_target(ident)
        elif kind == "new":
            project = self._project(ident)
            if project is None:
                raise ActionError("Couldn't find that project. Try Refresh.")
            if not project.path:
                raise ActionError(GROUP_MESSAGE)
            if not _isdir(project.path):
                raise ActionError(f"Folder not found: {project.path}")
            args, cwd, attached, title = [], project.path, False, project.name
        else:
            raise ActionError("Unknown terminal kind.")
        claude = self._claude_path or shutil.which("claude")
        if not claude:
            raise ActionError("claude was not found on PATH.")
        picked = {}
        chat_id = ident if kind == "chat" and not attached else ""  # a resumed chat is followed too, in case it moves on with /clear or /resume
        if kind == "new":
            if claude.lower().endswith((".cmd", ".bat")):  # an npm shim runs through cmd.exe
                name = cmd_safe(clean_chat_name(name))
            picked = effective_options(self._alert_settings(), options)
            chat_id = str(uuid.uuid4())  # Claude starts the chat under this id, so its transcript can be matched to the tab
            args = [*name_args(name), *launch_args(**picked), f"--session-id={chat_id}"]
            title = clean_chat_name(name) or project.name
        used = clean_chat_name(name) if kind == "new" else ""
        try:
            session = self._terms.start(kind, title, [claude, *args], self._trusted(cwd), attached=attached, ident=ident,
                                        name=used, options=picked, chat_id=chat_id)
        except Exception as exc:
            log.exception("could not start claude in a terminal")
            raise ActionError(f"Couldn't start Claude Code: {exc}") from exc
        return {"ok": True, "message": f"Opened “{title}”", "session_id": session.id,
                "title": title, "attached": attached, "name": used, "options": picked, "chat_id": chat_id}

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

    def _new_chat(self, project_key: str, name: str = "", options=None) -> dict:
        project = self._project(project_key)
        if project is None:
            return _fail("Couldn't find that project. Try Refresh.")
        if not project.path:
            return _fail(GROUP_MESSAGE)
        if not _isdir(project.path):
            return _fail(f"Folder not found: {project.path}")
        clean = cmd_safe(clean_chat_name(name))  # wt starts pwsh, which hands a claude.cmd shim to cmd.exe
        self._start_tab(clean or project.name, project.path, ps_command(clean, args_for(self._alert_settings(), options)))
        return _ok(f"Started a new {project.name} chat")

    def _open_folder(self, project_key: str) -> dict:
        project = self._project(project_key)
        if project is None:
            return _fail("Couldn't find that project. Try Refresh.")
        if not project.path:
            return _fail(GROUP_MESSAGE)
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
        if not project.path:
            return _fail(GROUP_MESSAGE)
        mem = memory_dir_for_project(project.path, project.misc, self._memory_root, self._home)
        if mem is None:
            return _fail(f"No memory folder for {project.name} yet.")
        self._launch(["explorer.exe", str(mem)])
        return _ok(f"Opened {project.name} memory folder in Explorer")

    # ----- helpers -----

    def _project(self, project_key: str):
        projects, _ = self._current()
        return next((p for p in projects if p.key == project_key), None)

    def _start_tab(self, title: str, cwd: str, command: str) -> None:
        argv = [
            "wt.exe", "-w", "0", "nt", "--title", _tab_title(title), "--suppressApplicationTitle",
            "-d", cwd, "pwsh", "-NoLogo", "-NoExit", *_command_args(command),
        ]
        self._launch(argv, cwd=self._trusted(cwd))

    def _launch(self, argv: list, cwd: str = None) -> None:
        log.info("launch %s", argv[0])
        try:
            self._spawn(argv, cwd=cwd)
        except OSError as exc:
            raise LaunchError(f"Couldn't start {argv[0]}: {exc}") from exc


if __name__ == "__main__":
    from caezen_main import main
    sys.exit(main())
