"""To-do methods for the Caezen Home bridge, mixed into caezen_app.Api: a project's to-do list (todo.md in its Claude memory
folder) and the changes the To-do tab and the Parked page make to it. The file work is in caezen_todo_store, the text in
caezen_todo. Every call answers {ok, message, items, exists} with the list as it is after the call, so the page can
redraw from it; a refusal is ok: false with the reason. When an item's id is not in the file any more (a chat changed it)
nothing is written and the answer says the list changed elsewhere and carries the fresh list.

The folder is the project's under <home>/.claude/projects, found the way the Parked page finds it. A group has no folder,
so no list of its own. Uses Api's _project, _guarded, _run, _now, _home and _parked_home.
"""
from datetime import datetime
from pathlib import Path

from caezen_memory import memory_dir_for
from caezen_memory_write import MemoryWriteError, ensure_memory_dir
from caezen_todo import Gone, TodoError, items
from caezen_todo_store import change, read

CHANGED = "That to-do changed elsewhere, so the list was reloaded."
NO_LIST = "A group has no to-do list of its own. Open one of its projects."


class TodoActions:
    def get_todo(self, project_key: str) -> dict:
        return self._run(self._todo_get, project_key)

    def todo_add(self, project_key: str, title: str, waiting: str = "", next_step: str = "") -> dict:
        return self._guarded(self._todo_change, project_key, True, "Added to the to-do list",
                             lambda doc, today: doc.add(title, today, waiting, next_step))

    def todo_set_done(self, project_key: str, item_id: str, done: bool) -> dict:
        return self._guarded(self._todo_change, project_key, False, "Ticked off" if done else "Back on the list",
                             lambda doc, today: doc.set_done(str(item_id), bool(done), today))

    def todo_set_parked(self, project_key: str, item_id: str, parked: bool, waiting=None) -> dict:
        return self._guarded(self._todo_change, project_key, False, "Parked" if parked else "Unparked",
                             lambda doc, today: doc.set_parked(str(item_id), bool(parked), None if waiting is None else str(waiting)))

    def todo_edit(self, project_key: str, item_id: str, title: str) -> dict:
        return self._guarded(self._todo_change, project_key, False, "Saved",
                             lambda doc, today: doc.edit_title(str(item_id), title))

    def todo_delete(self, project_key: str, item_id: str) -> dict:
        return self._guarded(self._todo_change, project_key, False, "Deleted",
                             lambda doc, today: doc.delete(str(item_id)))

    def _todo_root(self) -> Path:
        return self._parked_home() / ".claude" / "projects"

    def _todo_target(self, key):
        """(project, memory folder or None), or raises TodoError for an unknown project or a group."""
        project = self._project(key) if isinstance(key, str) else None
        if project is None:
            raise TodoError("Couldn't find that project. Try Refresh.")
        if not project.path:
            raise TodoError(NO_LIST)
        return project, memory_dir_for(project.path, self._todo_root())

    def _todo_state(self, mem, ok: bool = True, message: str = "") -> dict:
        try:
            text, exists = read(mem) if mem is not None else ("", False)
        except TodoError as exc:
            return {"ok": False, "message": str(exc), "exists": True}  # no items: the page keeps what it shows
        return {"ok": ok, "message": message, "items": items(text), "exists": exists}

    def _todo_get(self, key) -> dict:
        try:
            _, mem = self._todo_target(key)
        except TodoError as exc:
            return {"ok": False, "message": str(exc), "items": [], "exists": False}
        return self._todo_state(mem)

    def _todo_change(self, key, create: bool, done_message: str, apply) -> dict:
        try:
            project, mem = self._todo_target(key)
        except TodoError as exc:
            return {"ok": False, "message": str(exc), "exists": False}
        today = datetime.fromtimestamp(self._now() / 1000).date().isoformat()
        try:
            if mem is None and create:
                mem = ensure_memory_dir(project.path, self._todo_root())
            if mem is None:
                raise Gone(CHANGED)
            _, _, warning = change(mem, self._parked_home(), lambda doc: apply(doc, today))
        except Gone:
            return self._todo_state(mem, False, CHANGED)
        except (TodoError, MemoryWriteError) as exc:
            return self._todo_state(mem, False, str(exc))
        return self._todo_state(mem, True, f"{done_message}. {warning}" if warning else done_message)
