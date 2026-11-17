"""Per-chat actions for the Caezen Home bridge, mixed into caezen_app.Api: Pin, Archive, Stop and Remove from list.

Each method returns the ok/message envelope, with fresh data when something changed. They use Api's _guarded,
_lock, _current, _reload, _data_or_failure, _chat_state_path, _claude_path, _claude_run and _terms. Refusals are
raised as ChatError (caezen_chats), which Api._guarded turns into ok: false.
"""
import shutil

from caezen_chats import (
    ChatError, flags, iso_now, load_state, rm_argv, run_claude, safe_id, save_state, set_archived, set_pinned,
    stop_argv,
)


class ChatActions:
    def pin_chat(self, chat_id: str, pinned: bool) -> dict:
        return self._guarded(self._pin_chat, chat_id, bool(pinned))

    def archive_chat(self, chat_id: str, archived: bool) -> dict:
        return self._guarded(self._archive_chat, chat_id, bool(archived))

    def stop_chat(self, chat_id: str) -> dict:
        return self._guarded(self._stop_chat, chat_id)

    def remove_from_list(self, chat_id: str) -> dict:
        return self._guarded(self._remove_from_list, chat_id)

    # ----- pin and archive: only the state file changes -----

    def _pin_chat(self, chat_id: str, pinned: bool) -> dict:
        chat, _ = self._known_chat(chat_id)
        if pinned and flags(load_state(self._chat_state_path)[0], chat.id)[1]:
            raise ChatError("This chat is archived. Unarchive it first to pin it.")
        self._edit_chat_state(lambda state: set_pinned(state, chat.id, pinned, iso_now()))
        verb = "Pinned" if pinned else "Unpinned"
        return self._chat_changed(f"{verb} “{chat.title}”")

    def _archive_chat(self, chat_id: str, archived: bool) -> dict:
        chat, _ = self._known_chat(chat_id)
        self._edit_chat_state(lambda state: set_archived(state, chat.id, archived, iso_now()))
        verb = "Archived" if archived else "Unarchived"
        return self._chat_changed(f"{verb} “{chat.title}”")

    # ----- stop and remove: these call claude -----

    def _stop_chat(self, chat_id: str) -> dict:
        chat, snap = self._known_chat(chat_id)
        live = snap.live.get(chat.id)
        if live is None:
            raise ChatError("That chat isn't running in the background, so there's nothing to stop.")
        if not safe_id(live.short_id):
            raise ChatError("That session has an unexpected id, so it was not stopped.")
        claude = self._claude_or_fail()
        self._close_chat_terminals(chat.id)  # the attached tab goes first, so its client does not fight the stop
        ok, message = run_claude(self._claude_run, stop_argv(claude, live.short_id))
        if not ok:
            raise ChatError(message)
        self._reload()
        return {
            "ok": True,
            "message": f"Stopped “{chat.title}”. Its conversation is kept — Open resumes it.",
            "data": self._data_or_failure(self._current),
        }

    def _remove_from_list(self, chat_id: str) -> dict:
        chat, snap = self._known_chat(chat_id)
        job = snap.jobs.get(chat.id)
        if job is None:
            raise ChatError("This chat has no background record, so there is nothing to remove from Claude's ← list.")
        if job.running:
            raise ChatError("It's still running. Stop it first.")
        if not safe_id(job.short_id):
            raise ChatError("That session has an unexpected id, so it was not removed.")
        claude = self._claude_or_fail()
        ok, message = run_claude(self._claude_run, rm_argv(claude, job.short_id))
        if not ok:
            raise ChatError(message)
        self._reload()
        return {
            "ok": True,
            "message": f"Removed “{chat.title}” from Claude's ← list. Its conversation is kept — Open resumes it.",
            "data": self._data_or_failure(self._current),
        }

    # ----- helpers -----

    def _known_chat(self, chat_id: str):
        """(chat, snapshot) for a chat id, or ChatError when the list does not have it."""
        _, snap = self._current()
        chat = next((c for c in snap.chats if c.id == chat_id), None)
        if chat is None:
            raise ChatError("Couldn't find that chat. Try Refresh.")
        return chat, snap

    def _edit_chat_state(self, change) -> None:
        with self._lock:
            state, _ = load_state(self._chat_state_path)  # an unreadable file counts as empty; save_state backs it up
            try:
                save_state(change(state), self._chat_state_path)
            except OSError as exc:
                raise ChatError(f"Couldn't save the chat change: {exc}") from exc

    def _claude_or_fail(self) -> str:
        claude = self._claude_path or shutil.which("claude")
        if not claude:
            raise ChatError("claude was not found on PATH.")
        return claude

    def _close_chat_terminals(self, chat_id: str) -> int:
        return self._terms.close_matching("chat", chat_id) if self._terms is not None else 0

    def _chat_changed(self, message: str) -> dict:
        return {"ok": True, "message": message, "data": self._data_or_failure(self._current)}
