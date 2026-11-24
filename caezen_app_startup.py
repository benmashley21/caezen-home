"""Start-with-Windows methods for the Caezen Home bridge, mixed into caezen_app.Api: the state of the Startup
shortcut and turning it on or off. Refusals come back as ok: false with the reason and the state that is still true.
"""
import sys

from caezen_settings import VARIANT_REASON
from caezen_startup import StartupError


class StartupActions:
    def start_with_windows(self) -> dict:
        return {"ok": True, "message": "", "enabled": self._startup.enabled()}

    def set_start_with_windows(self, on) -> dict:
        return self._guarded(self._set_start_with_windows, bool(on))

    def _set_start_with_windows(self, on: bool) -> dict:
        if self._variant:
            return {"ok": False, "message": VARIANT_REASON, "enabled": self._startup.enabled()}
        if sys.platform != "win32":
            return {"ok": False, "message": "Start with Windows works only on Windows.", "enabled": False}
        try:
            if on:
                self._startup.enable()
            else:
                self._startup.disable()
        except StartupError as exc:
            return {"ok": False, "message": str(exc), "enabled": self._startup.enabled()}
        message = "Caezen Home will start when you sign in" if on else "Caezen Home won't start when you sign in"
        return {"ok": True, "message": message, "enabled": self._startup.enabled()}
