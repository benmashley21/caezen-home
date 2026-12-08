"""Alert methods for the Caezen Home bridge, mixed into caezen_app.Api: the Needs you row, the alert settings and
the focused terminal tab that is not toasted. The poll itself lives in caezen_alerts.Alerts; main() starts it.
"""
import logging
import threading
from pathlib import Path

from caezen_alerts import DEFAULT_SETTINGS, Alerts
from caezen_settings import LOCAL_AI_TEXT, STORED, VARIANT_REASON, clean_folder, clean_model, clean_url, entry, valid
from caezen_data import DATA_DIR, load_live

log = logging.getLogger("caezen_app")
SETTINGS_FILE = DATA_DIR / "settings.json"  # per machine: not part of the shared copy


class AlertActions:
    def alert_settings(self) -> dict:
        return {"ok": True, "message": "", "settings": self._alert_settings()}

    def set_alert_settings(self, changes) -> dict:
        if not isinstance(changes, dict):
            return {"ok": False, "message": "Settings must be a set of keys and values.", "settings": None}
        return self._guarded(self._save_alert_settings, changes)

    def dismiss_need(self, sid: str) -> dict:
        return self._guarded(self._dismiss_need, str(sid))

    def term_focus(self, session_id) -> dict:
        self._focused_session = str(session_id) if session_id else None  # the tab in front, not toasted
        return {"ok": True, "message": ""}

    def _alert_settings(self) -> dict:
        return self._alerts.settings() if self._alerts is not None else dict(DEFAULT_SETTINGS)

    def _save_alert_settings(self, changes: dict) -> dict:
        if self._alerts is None:
            return {"ok": False, "message": "Alerts are not running.", "settings": None}
        clean = {}
        for e in STORED:  # a toggle takes only a real bool, a choice only its own values; anything else changes nothing
            if e["key"] in changes and (valid(e, changes[e["key"]]) or e["key"] in LOCAL_AI_TEXT):
                value = changes[e["key"]]
                if e["type"] == "folder":  # only an existing folder (or "" for automatic) is ever stored
                    value, reason = clean_folder(value)
                    if reason:
                        continue
                elif e["type"] in ("url", "model"):  # the address check and the name pattern, once, here: every route comes through
                    value, reason = clean_url(value) if e["type"] == "url" else clean_model(value)
                    if reason:
                        return {"ok": False, "message": reason, "settings": None, "key": e["key"]}
                clean[e["key"]] = value
        if self._variant and any(not entry(k)["variants"] for k in clean):
            return {"ok": False, "message": VARIANT_REASON, "settings": None}
        saved = self._alerts.save(clean)
        if "usage_fetch" in clean:  # let the banner follow the switch now, not at the next background poll
            threading.Thread(target=self._usage.tick, name="caezen-usage-nudge", daemon=True).start()
        if clean.get("auto_update") is False:  # a can't-apply banner from before goes away with the switch
            self._clear_update_blocked()
        return {"ok": True, "message": "Saved", "settings": saved}

    def _dismiss_need(self, sid: str) -> dict:
        if self._alerts is not None:
            self._alerts.dismiss(sid)
        return {"ok": True, "message": ""}

    def _needs(self) -> list:
        return self._alerts.needs() if self._alerts is not None else []

    def _chat_titles(self) -> dict:
        _, snap = self._current()
        return {c.id: c.title for c in snap.chats}

    def _focused_chat(self):
        if self._focused_session is None or self._terms is None:
            return None
        session = self._terms.get(self._focused_session)
        return (session.chat_id or session.ident) if session is not None and session.kind == "chat" else None  # the chat its claude is on now

    def _start_alerts(self, notify, *, load_live=load_live, settings_path: Path = SETTINGS_FILE,
                      start: bool = True, badge=None) -> None:  # underscore: not published to the page
        self._alerts = Alerts(
            load_live=load_live,
            usage_windows=lambda: self._usage.snapshot()["windows"],
            titles=self._chat_titles,
            notify=notify,
            settings_path=settings_path,
            focused_chat=self._focused_chat,
            now_ms=self._now,
            badge=badge,
        )
        if start:
            self._alerts.start()
