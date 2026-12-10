"""Project management methods for the Caezen Home bridge, mixed into caezen_app.Api.

Add, edit, archive, folder choice and folder suggestions. Each change returns the ok/message
envelope and fresh data, so the page never needs a second call. Uses Api's _guarded, _lock,
_current, _data_or_failure and friends; it does not import caezen_app, which would be circular.
"""
import logging
from pathlib import Path

from caezen_data import PROJECTS_FILE
from caezen_memory_register import register_memory, register_missing
from caezen_move import apply_gather, apply_move, dismiss_interrupted, interrupted_moves, plan_gather, plan_move
from caezen_move_roots import default_roots
from caezen_move_stop import stop_and_wait
from caezen_projects import ProjectError, ProjectStore, ensure_trusted, is_git_repo, is_trusted
from caezen_projects import suggestions as find_suggestions

log = logging.getLogger("caezen_app")


def _added_message(name: str, create_folder: bool, made_git: bool, group: bool) -> str:
    if group:
        return f"Added {name} as a group with no folder"
    if create_folder:
        return f"Created {name} project with a new folder" + (" and Git repository" if made_git else "")
    return f"Added {name}" + (" and created a Git repository" if made_git else "")


class ProjectActions:
    _link_memory = False  # on only for the main window (caezen_main): tests and variants never touch claude-memory
    _moving = False  # set while apply_move runs; see move_in_flight

    def add_project(self, name: str, path: str, color: str, keywords,
                    create_folder: bool = False, init_git: bool = False, parent: str = "") -> dict:
        return self._guarded(self._add_project, name, path, color, keywords, create_folder, init_git, parent)

    def edit_project(self, key: str, fields: dict) -> dict:
        return self._guarded(self._edit_project, key, fields)

    def set_archived(self, key: str, archived: bool) -> dict:
        return self._guarded(self._set_archived, key, archived)

    def reorder_project(self, key: str, before_key: str = "") -> dict:
        return self._guarded(self._reorder_project, key, before_key)

    def choose_folder(self, start_path: str = "") -> dict:
        return self._guarded(self._choose_folder, start_path)

    def folder_info(self, path: str) -> dict:
        return self._guarded(self._folder_info, path)

    def suggestions(self) -> dict:
        return self._guarded(self._suggestions)

    def plan_move(self, key: str, new_parent: str = "") -> dict:
        return self._guarded(lambda: plan_move(key, new_parent, self._move_roots()))

    def apply_move(self, key: str, new_parent: str = "", stop_chats: bool = False) -> dict:
        return self._guarded(self._apply_move, key, new_parent, bool(stop_chats))

    def plan_gather(self, key: str) -> dict:
        return self._guarded(lambda: plan_gather(key, self._move_roots()))

    def apply_gather(self, key: str, stop_chats: bool = False) -> dict:
        return self._guarded(self._apply_move, key, None, bool(stop_chats))

    def move_in_flight(self) -> bool:
        """True while a project move runs. The window does not close, and the move dialog does not cancel, meanwhile."""
        return self._moving

    def interrupted_moves(self) -> dict:
        """Moves that were still running when Caezen Home last stopped, for the warning banner."""
        return {"ok": True, "message": "", "data": interrupted_moves(self._move_roots().backup_root)}

    def dismiss_interrupted_move(self, folder: str) -> dict:
        return self._guarded(self._dismiss_interrupted_move, folder)

    def _apply_move(self, key, new_parent, stop_chats=False) -> dict:
        """new_parent None gathers key's sub-project folders instead of moving key."""
        with self._lock:
            self._require_store()
            self._moving = True
            try:
                if stop_chats:
                    self._stop_chats_for_move(key, new_parent)
                result = apply_gather(key, self._move_roots()) if new_parent is None else apply_move(key, new_parent, self._move_roots())
            finally:
                self._moving = False
            self._reload_projects()
        envelope = {"ok": result["ok"], "message": result["message"], "backup": result["backup"],
                    "warnings": result["warnings"], "data": self._data_or_failure(self._current)}
        return envelope

    def _stop_chats_for_move(self, key, new_parent) -> None:
        """Stops the running chats in the way, if they are the only thing in the way. Anything else is left for
        apply_move to refuse, so no chat is stopped for a move that could not happen anyway."""
        roots = self._move_roots()
        plan = plan_gather(key, roots) if new_parent is None else plan_move(key, new_parent, roots)
        if not plan["stoppable"] or not plan["stop_only"]:
            return
        stop_and_wait(plan["stoppable"], self._claude_run, self._claude_or_fail(), roots, self._close_chat_terminals)
        self._reload()  # the chat list now shows them as stopped

    def _dismiss_interrupted_move(self, folder: str) -> dict:
        """Only a folder directly inside the backup root can be marked; anything else is refused."""
        root = Path(self._move_roots().backup_root)
        target = Path(str(folder or ""))
        if target.parent != root or not (target / "manifest.json").is_file():
            return {"ok": False, "message": "That isn't a move backup, so nothing was changed."}
        dismiss_interrupted(target)
        return {"ok": True, "message": ""}

    def _move_roots(self):
        if self._move_roots_cfg is not None:
            return self._move_roots_cfg
        return default_roots(self._store.path if self._store is not None else PROJECTS_FILE, self._apps_root,
                             self._folder_known())

    def _add_project(self, name, path, color, keywords, create_folder, init_git, parent) -> dict:
        with self._lock:
            store = self._require_store()
            made_git = store.wants_git(path, create_folder, init_git)
            row = store.add(name, path, color, keywords, create_folder=create_folder, init_git=init_git, parent=parent)
            self._reload_projects()
        message = _added_message(row["name"], create_folder, made_git, not row["path"])
        message += self._link_new_memory(row)
        return {**self._changed(message), "key": row["key"]}

    def _link_new_memory(self, row: dict) -> str:
        """Registers a new project's memory in claude-memory. Returns a note for the message; never raises."""
        if not row["path"] or not self._link_memory:
            return ""
        try:
            projects, _ = self._current()
            parent_path = next((p.path for p in projects if p.key == row.get("parent")), "") if row.get("parent") else ""
            folder, warnings = register_memory(self._move_roots(), row["name"], row["path"], parent_path or None)
        except Exception as exc:
            log.exception("could not link memory for %s", row["name"])
            return f" (memory not linked: {exc})"
        if folder:
            log.info("memory: %s linked to claude-memory/%s", row["name"], folder)
        for warning in warnings:
            log.warning("memory for %s: %s", row["name"], warning)
        return f" ({warnings[-1]})" if warnings and not folder else ""

    def _register_memory_at_start(self) -> None:
        """Registers every active project that claude-memory does not know yet (made on another computer or by an
        older version). Once per launch, main window only; never raises."""
        if not self._link_memory:
            return
        try:
            projects = self._projects_loader()
            done = register_missing(self._move_roots(), projects)
        except Exception:
            log.exception("could not register project memory at start")
            return
        for name, folder, warnings in done:
            log.info("memory at start: %s -> %s", name, folder or "not registered")
            for warning in warnings:
                log.warning("memory for %s: %s", name, warning)
        log.info("memory at start: %d project(s) handled", len(done))

    def _folder_info(self, path) -> dict:
        target = str(path or "").strip().strip('"')
        exists = bool(target) and Path(target).is_dir()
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

    def _reorder_project(self, key, before_key) -> dict:
        with self._lock:
            self._require_store().reorder(key, before_key or None)
            self._reload_projects()
        return self._changed("")  # the order changes on screen; no toast

    def _choose_folder(self, start_path) -> dict:
        if self._folder_picker is None:
            return {"ok": False, "message": "Choosing a folder needs the app window."}
        start = str(start_path or "")
        if not (start and Path(start).is_dir()):
            start = str(self._apps_root) if Path(self._apps_root).is_dir() else ""
        picked = self._folder_picker(start)
        if not picked:
            return {"ok": False, "message": "No folder chosen."}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        return {"ok": True, "path": str(path), "message": "Folder chosen"}

    def _suggestion_rows(self, projects: list) -> list:
        """Folders to offer as projects: none while no Projects folder is chosen (the fallback is the home folder)."""
        return find_suggestions(self._apps_root, projects) if self._folder_known() else []

    def _suggestions(self) -> dict:
        projects, _ = self._current()
        return {"ok": True, "message": "", "data": self._suggestion_rows(projects)}

    def _trusted(self, folder: str) -> str:
        """The folder, after marking it trusted in Claude Code so a chat there does not ask. Never raises: a trust
        that fails must not stop the chat from opening."""
        config = self._store.claude_config if self._store is not None else None
        if config is not None and folder:
            try:
                ensure_trusted(config, folder, self._home or Path.home())
            except Exception:
                log.exception("could not mark %s as trusted", folder)
        return folder

    def _trust_projects_at_start(self) -> None:
        """Marks every project folder trusted, once per launch, and logs which ones it changed. Groups have no folder."""
        config = self._store.claude_config if self._store is not None else None
        if config is None:
            return
        changed = []
        try:
            projects = self._projects_loader()
        except Exception:
            log.exception("could not read projects to trust their folders")
            return
        for p in projects:
            if p.path and not is_trusted(config, p.path) and ensure_trusted(config, p.path, self._home or Path.home()):
                changed.append(p.name)
        log.info("Claude folder trust at start: marked %d folder(s) trusted%s", len(changed),
                 f": {', '.join(changed)}" if changed else "")

    def _require_store(self) -> ProjectStore:
        if self._store is None:
            raise ProjectError("Projects can't be changed in this session.")
        return self._store

    def _reload_projects(self) -> None:
        """Re-read projects.json but keep the chat snapshot: a project edit needs no chat scan."""
        _, snap = self._current()
        self._loaded = (self._projects_loader(), snap)
        self._loaded_epoch += 1

    def _changed(self, message: str) -> dict:
        return {"ok": True, "message": message, "data": self._data_or_failure(self._current)}
