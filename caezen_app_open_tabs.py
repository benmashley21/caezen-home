"""Open-tab methods for the Caezen Home bridge, mixed into caezen_app.Api: the page saves which chat tabs are open,
and at start-up asks which of them it can offer to reopen (see caezen_open_tabs)."""
import logging

from caezen_alerts import DEFAULT_SETTINGS
from caezen_chats import chat_rows, load_state
from caezen_data import DATA_DIR, load_overrides
from caezen_open_tabs import load_tabs, save_tabs, tabs_path

log = logging.getLogger("caezen_app")


class OpenTabActions:
    def _tabs_file(self):
        return getattr(self, "_open_tabs_path", None) or tabs_path(DATA_DIR, self._variant)

    def save_open_tabs(self, ids, active=None) -> dict:
        """Remember the open chat tabs, in order, and which was in front. Never raises: a failed save is logged."""
        if not isinstance(ids, list):
            return {"ok": False, "message": "Open tabs must be a list of chat ids."}
        try:
            save_tabs(self._tabs_file(), ids, active if isinstance(active, str) else None)
        except OSError:
            log.exception("could not save the open tabs")
            return {"ok": False, "message": "Couldn't save the open tabs."}
        return {"ok": True, "message": ""}

    @staticmethod
    def _offer_row(chat_id: str, rows: dict, jobs: dict):
        """One chat for the offer, or None when it is gone or archived. A running background chat with no
        transcript row is still offered: opening it attaches (see Api._chat_target)."""
        row = rows.get(chat_id)
        if row is not None:
            return None if row["archived"] else {"id": chat_id, "title": row["title"], "project": row["project"]}
        job = jobs.get(chat_id)
        if job is not None and job.running:
            return {"id": chat_id, "title": job.name.strip() or f"Background chat {job.short_id}", "project": ""}
        return None

    def open_tabs_offer(self) -> dict:
        """The saved chats that still exist and are not archived, in saved order, for the start-up offer."""
        mode = DEFAULT_SETTINGS["reopen_mode"]
        none = {"ok": True, "mode": mode, "chats": [], "active": None}
        try:
            mode = none["mode"] = self._alert_settings().get("reopen_mode", mode)
            if mode == "off":
                return none
            ids, active = load_tabs(self._tabs_file())
            if not ids:
                return none
            projects, snap = self._current()
            overrides, _ = load_overrides(self._assign_path)
            state, _ = load_state(self._chat_state_path)
            rows = {c["id"]: c for c in chat_rows(snap.chats, projects, overrides, state, snap.jobs)}
            chats = [c for c in (self._offer_row(i, rows, snap.jobs) for i in ids) if c]
            return {**none, "chats": chats, "active": active if active in {c["id"] for c in chats} else None}
        except Exception:
            log.exception("could not build the reopen offer")
            return none
