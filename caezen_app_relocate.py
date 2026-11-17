"""Relocate methods for the Caezen Home bridge, mixed into caezen_app.Api: move a chat's Claude history into its project's
folder (caezen_chat_relocate does the moving). Each method returns the ok/message envelope; a refusal is a ChatError,
which Api._run turns into ok: false. The bulk call runs the moves one by one and reports each chat.
"""
import logging

from caezen_chat_relocate import apply_relocate, plan_relocate
from caezen_chats import ChatError
from caezen_data import load_overrides, save_overrides

log = logging.getLogger("caezen_app")


def _pair(item) -> tuple:
    """(chat id, project key) from {"chat_id", "project_key"} or a two-item list or tuple."""
    if isinstance(item, dict):
        return str(item.get("chat_id") or ""), str(item.get("project_key") or "")
    if isinstance(item, (list, tuple)) and len(item) == 2:
        return str(item[0]), str(item[1])
    return "", ""


class RelocateActions:
    def plan_relocate_chat(self, chat_id: str, project_key: str) -> dict:
        return self._run(self._plan_relocate_chat, str(chat_id), str(project_key))

    def relocate_chat(self, chat_id: str, project_key: str) -> dict:
        return self._guarded(self._relocate_chat, str(chat_id), str(project_key))

    def relocate_chats_bulk(self, pairs) -> dict:
        return self._guarded(self._relocate_chats_bulk, pairs)

    def _relocation_parts(self, chat_id: str, project_key: str) -> tuple:
        """(chat, project, job record or None) for a move. Refuses when the chat or the project is not in the lists."""
        projects, snap = self._current()
        chat = next((c for c in snap.chats if c.id == chat_id), None)
        project = next((p for p in projects if p.key == project_key), None)
        if chat is None or project is None:
            raise ChatError("Couldn't find that chat or project. Try Refresh.")
        return chat, project, snap.jobs.get(chat.id)

    def _plan_relocate_chat(self, chat_id: str, project_key: str) -> dict:
        chat, project, job = self._relocation_parts(chat_id, project_key)
        plan = plan_relocate(chat, project, job, self._move_roots())
        return {"ok": not plan.blockers, "message": "; ".join(plan.blockers), "blockers": plan.blockers,
                "from": plan.old, "to": plan.new, "project": project.name, "default": plan.default,
                "rewrites": plan.rewrites, "stoppable": plan.stoppable, "noop": plan.noop}

    def _relocate_chat(self, chat_id: str, project_key: str) -> dict:
        outcome = self._relocate_one(chat_id, project_key)
        if outcome["status"] == "skipped":
            raise ChatError(outcome["message"])
        return {"ok": True, "message": outcome["message"], "backup": outcome["backup"],
                "data": self._data_or_failure(self._current)}

    def _relocate_chats_bulk(self, pairs) -> dict:
        results = []
        for item in pairs if isinstance(pairs, list) else []:
            chat_id, project_key = _pair(item)
            try:
                outcome = self._relocate_one(chat_id, project_key)
                results.append({"chat_id": chat_id, "ok": outcome["status"] in ("moved", "same"),
                                "status": outcome["status"], "message": outcome["message"],
                                "backup": outcome["backup"]})
            except ChatError as exc:
                results.append({"chat_id": chat_id, "ok": False, "status": "failed", "message": str(exc), "backup": ""})
        moved = sum(1 for r in results if r["status"] == "moved")
        return {"ok": True, "message": f"Moved {moved} of {len(results)} chats", "results": results,
                "data": self._data_or_failure(self._current)}

    def _relocate_one(self, chat_id: str, project_key: str) -> dict:
        """One move. Returns {status: moved | same | skipped, message, backup}; skipped is a running chat, and any
        other refusal is raised as ChatError. Nothing is changed for a skipped or refused chat."""
        chat, project, job = self._relocation_parts(chat_id, project_key)
        roots = self._move_roots()
        plan = plan_relocate(chat, project, job, roots)
        if plan.blockers and plan.stoppable:
            return {"status": "skipped", "message": "; ".join(plan.blockers), "backup": ""}
        if plan.noop:
            return {"status": "same", "message": f"“{chat.title}” already starts in {project.name}", "backup": ""}
        with self._lock:
            result = apply_relocate(plan, roots)  # raises ChatError, with the undo done, when it cannot finish
            self._save_relocate_override(chat.id, project.key)
        self._trusted(plan.new)  # Claude Code will not ask about the folder the chat now lives in
        self._reload()  # the chat list now shows the chat under its new folder
        return {"status": "moved", "message": f"Moved “{chat.title}” into {project.name}’s folder",
                "backup": result["backup"]}

    def _save_relocate_override(self, chat_id: str, project_key: str) -> None:
        """Puts the chat in the project it was moved to, even where a keyword would send it elsewhere."""
        overrides, err = load_overrides(self._assign_path)
        if err:
            log.warning("the chat was moved, but %s could not be read to record its project", self._assign_path)
            return
        overrides[chat_id] = project_key
        save_overrides(overrides, self._assign_path)
