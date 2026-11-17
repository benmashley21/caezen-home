"""Memory note methods for the Caezen Home bridge, mixed into caezen_app.Api: add, edit and delete a note in a
project's memory folder. The folder is the one the Memory tab shows (with the same fallback for Misc); a project
with no memory folder yet gets a plain one. Refusals come back as ok: false with the reason.

Uses Api's _project, _memory_root, _home, _project_memory and _guarded.
"""
from caezen_memory import memory_dir_for_project
from caezen_memory_write import MemoryWriteError, delete_note, ensure_memory_dir, save_note


class MemoryWriteActions:
    def save_memory_note(self, key: str, note: dict, original: str = "") -> dict:
        return self._guarded(self._save_memory_note, key, note, str(original or ""))

    def delete_memory_note(self, key: str, slug: str) -> dict:
        return self._guarded(self._delete_memory_note, key, str(slug or ""))

    def _save_memory_note(self, key, note, original) -> dict:
        if not isinstance(note, dict):
            return {"ok": False, "message": "The note could not be read, so nothing was saved.", "memory": None}
        try:
            mem = self._note_folder(key, create=True)
            slug = str(note.get("name") or "").strip()
            save_note(mem, self._memory_root, slug=slug, description=str(note.get("description") or ""),
                      type_=str(note.get("type") or ""), body=str(note.get("body") or ""), original=original or None)
        except MemoryWriteError as exc:
            return {"ok": False, "message": str(exc), "memory": None}
        return {"ok": True, "message": f"Saved {slug}", "memory": self._project_memory(key)}

    def _delete_memory_note(self, key, slug) -> dict:
        try:
            delete_note(self._note_folder(key, create=False), self._memory_root, slug)
        except MemoryWriteError as exc:
            return {"ok": False, "message": str(exc), "memory": None}
        return {"ok": True, "message": f"Deleted {slug}", "memory": self._project_memory(key)}

    def _note_folder(self, key: str, create: bool):
        project = self._project(key)
        if project is None:
            raise MemoryWriteError("Couldn't find that project. Try Refresh.")
        if not project.path:
            raise MemoryWriteError("A group has no folder, so it has no memory.")
        mem = memory_dir_for_project(project.path, project.misc, self._memory_root, self._home)
        if mem is None:
            if not create:
                raise MemoryWriteError(f"{project.name} has no memory folder yet, so there is no note to delete.")
            mem = ensure_memory_dir(project.path, self._memory_root)
        return mem
