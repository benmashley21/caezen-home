"""Chat search methods for the Caezen Home bridge, mixed into caezen_app.Api: start a search of the chats' text,
poll it, and let a newer search cancel the older one. Uses Api's _current, _lock, _assign_path, _chat_state_path
and _memory_root, so it does not import caezen_app.
"""
import logging

from caezen_chats import chat_rows, load_state
from caezen_data import load_overrides
from caezen_search import ChatSearch

log = logging.getLogger("caezen_app")


class SearchActions:
    _chat_search = None  # the latest ChatSearch; an older one is cancelled when a new one starts
    _search_seq = 0

    def chat_search_start(self, query: str, include_archived: bool = False) -> dict:
        try:
            return self._start_chat_search(str(query or ""), bool(include_archived))
        except Exception:
            log.exception("could not start the chat search")
            return {"ok": False, "message": "Couldn't start the search.", "id": 0, "total": 0}

    def chat_search_poll(self, search_id) -> dict:
        job = self._chat_search
        if job is None or str(job.id) != str(search_id):
            return {"ok": False, "message": "That search was replaced.", "id": 0, "done": True,
                    "cancelled": True, "scanned": 0, "total": 0, "hits": [], "truncated": False}
        return {"ok": True, "message": "", "id": job.id, **job.snapshot()}

    def _start_chat_search(self, query: str, include_archived: bool) -> dict:
        projects, snap = self._current()
        overrides, _ = load_overrides(self._assign_path)
        state, _ = load_state(self._chat_state_path)
        rows = chat_rows(snap.chats, projects, overrides, state, snap.jobs)
        rows = [r for r in rows if include_archived or not r["archived"]]
        with self._lock:
            if self._chat_search is not None:
                self._chat_search.cancel()
            self._search_seq += 1
            job = ChatSearch(self._search_seq, query, rows, self._memory_root)
            self._chat_search = job
        job.start()
        return {"ok": True, "message": "", "id": job.id, "total": len(rows)}
