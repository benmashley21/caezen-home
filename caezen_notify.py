"""Windows toast notifications for Caezen Home, through the pinned winotify package.

winotify is imported on first use, so the unit tests and a machine without it still load this module.
A toast that cannot be shown is logged and reported as False; it never stops the app.
"""
import logging
from pathlib import Path

log = logging.getLogger("caezen_notify")
APP_ID = "Caezen Home"


class ToastNotifier:
    def __init__(self, icon: Path = None):
        self._icon = str(icon) if icon else ""

    def show(self, title: str, body: str) -> bool:
        try:
            from winotify import Notification
        except ImportError:
            log.warning("winotify is not installed; no toast for %r", title)
            return False
        try:
            Notification(app_id=APP_ID, title=title, msg=body, icon=self._icon).show()
            return True
        except Exception as exc:  # no notification area, or PowerShell refused
            log.warning("could not show toast %r: %s", title, exc)
            return False
