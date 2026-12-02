"""Parked methods for the Caezen Home bridge, mixed into caezen_app.Api: the Parked page (read-only) and opening a note.

open_parked_note opens only a park-*.md that sits in a project memory folder under ~/.claude/projects. Anything refused
gets a plain message, so the page never sees a raised error. Uses Api's _run, _current and _home.
"""
import os
from pathlib import Path

from caezen_memory import encode
from caezen_parked import park_note_path
from caezen_todo_parked import collect_all
from caezen_tree import descendants


def _trail(project, by_key: dict) -> list:
    """Names from the top-level project down to project, from the live parent links. A missing parent or a loop ends the
    walk there instead of continuing."""
    names, seen, p = [], set(), project
    while p is not None and p.key not in seen:
        seen.add(p.key)
        names.append(p.name)
        p = by_key.get(p.parent) if p.parent else None
    return names[::-1]


class ParkedActions:
    def get_parked(self) -> dict:
        return self._run(self._get_parked)

    def get_parked_for(self, project_key: str) -> dict:
        return self._run(self._get_parked_for, project_key)

    def open_parked_note(self, path: str) -> dict:
        return self._run(self._open_parked_note, path)

    def _parked_home(self) -> Path:
        return self._home or Path.home()

    def _get_parked(self) -> dict:
        projects, _ = self._current()
        by_key = {p.key: p for p in projects}
        names = {encode(p.path).casefold(): _trail(p, by_key) for p in projects if p.path}
        data = collect_all(self._parked_home(), names)  # park notes, and the open to-do items (section "todo" or "parked") from each todo.md
        keys = {encode(p.path).casefold(): p.key for p in projects if p.path}
        for item in data["items"]:  # which project the note's folder belongs to; "" when none matches
            item["project_key"] = keys.get(item["folder"].casefold(), "")
        return {"ok": True, "message": "", **data}

    def _get_parked_for(self, project_key) -> dict:
        """The notes for one project's page: its own first (own=True), then its sub-projects' at any depth, each part in
        the Parked page's order. Only the "parked" section (notes and parked to-dos): the project's open to-dos come from
        get_todo. An unknown key, or a project with nothing parked, gives no items."""
        projects, _ = self._current()
        key = project_key if isinstance(project_key, str) else ""
        below = descendants({p.key: p.parent for p in projects}, key) if key else set()
        data = self._get_parked()
        mine = [dict(i, own=i["project_key"] == key) for i in data["items"] if key and i["section"] == "parked" and (i["project_key"] == key or i["project_key"] in below)]
        mine.sort(key=lambda i: not i["own"])  # stable: keeps the page's order within each part
        return {"ok": True, "message": "", "items": mine}

    def _open_parked_note(self, path) -> dict:
        target = park_note_path(path, self._parked_home())
        if target is None:
            return {"ok": False, "message": "That isn't one of your parked notes, so it was not opened."}
        os.startfile(str(target))  # Windows: the default editor for .md
        return {"ok": True, "message": f"Opened {target.name}"}
