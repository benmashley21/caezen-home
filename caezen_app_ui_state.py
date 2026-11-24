"""UI state methods for the Caezen Home bridge, mixed into caezen_app.Api: folded rail projects and the usage meter
style, kept in ui-state.json (see caezen_ui_state). The page loads them at start and writes through on every change.
"""
import logging

from caezen_ui_state import UiState

log = logging.getLogger("caezen_app")


class UiStateActions:
    _ui_state: UiState  # set in Api.__init__

    def ui_state(self) -> dict:
        return {"ok": True, "message": "", "state": self._ui_state.read()}

    def set_ui_state(self, key, value) -> dict:
        try:
            saved = self._ui_state.set(key, value)
        except OSError as exc:  # OneDrive or a virus scanner holding the file
            log.warning("could not save ui-state: %s", exc)
            return {"ok": False, "message": "Couldn't save that just now."}
        if not saved:
            return {"ok": False, "message": "That isn't something Caezen Home remembers."}
        return {"ok": True, "message": ""}
