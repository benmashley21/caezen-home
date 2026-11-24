"""UI state methods for the Caezen Home bridge, mixed into caezen_app.Api: folded rail projects and the usage meter
style, kept in ui-state.json (see caezen_ui_state). The page loads them at start and writes through on every change.
"""
from caezen_ui_state import UiState


class UiStateActions:
    _ui_state: UiState  # set in Api.__init__

    def ui_state(self) -> dict:
        return {"ok": True, "message": "", "state": self._ui_state.read()}

    def set_ui_state(self, key, value) -> dict:
        if not self._ui_state.set(key, value):
            return {"ok": False, "message": "That isn't something Caezen Home remembers."}
        return {"ok": True, "message": ""}
