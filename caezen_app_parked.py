"""Parked methods for the Caezen Home bridge, mixed into caezen_app.Api: the Parked page (read-only) and opening a note.

open_parked_note opens only a park-*.md that sits in a project memory folder under ~/.claude/projects. Anything refused
gets a plain message, so the page never sees a raised error. Uses Api's _run, _current and _home.
"""
import os
from pathlib import Path

from caezen_memory import encode
from caezen_parked import collect, park_note_path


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

    def open_parked_note(self, path: str) -> dict:
        return self._run(self._open_parked_note, path)

    def _parked_home(self) -> Path:
        return self._home or Path.home()

    def _get_parked(self) -> dict:
        projects, _ = self._current()
        by_key = {p.key: p for p in projects}
        names = {encode(p.path).casefold(): _trail(p, by_key) for p in projects if p.path}
        return {"ok": True, "message": "", **collect(self._parked_home(), names)}

    def _open_parked_note(self, path) -> dict:
        target = park_note_path(path, self._parked_home())
        if target is None:
            return {"ok": False, "message": "That isn't one of your parked notes, so it was not opened."}
        os.startfile(str(target))  # Windows: the default editor for .md
        return {"ok": True, "message": f"Opened {target.name}"}
