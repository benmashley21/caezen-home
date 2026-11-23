"""Chat-format methods for the Caezen Home bridge, mixed into caezen_app.Api: the early warning that shows when
Claude Code changes its transcript files (see caezen_format). Builds its FormatCheck on first use, so tests that
never ask for it never read the real ~/.claude."""
import logging
import shutil
import subprocess

from caezen_data import DATA_DIR
from caezen_format import FormatCheck

log = logging.getLogger("caezen_app")


class FormatActions:
    def _fmt(self) -> FormatCheck:
        if getattr(self, "_format_check", None) is None:
            claude = getattr(self, "_claude_path", None) or shutil.which("claude")  # None: no version, quietly
            run = getattr(self, "_claude_run", None) or subprocess.run
            self._format_check = FormatCheck(self._memory_root, DATA_DIR / "format-check.json", run=run, claude=claude)
        return self._format_check

    def chat_format_status(self, force: bool = False) -> dict:
        """ok / warning / broken, why, and a few example files. Never raises: a failed check reports ok."""
        try:
            return self._fmt().status(bool(force))
        except Exception:  # the early warning must never be the thing that breaks the app
            log.exception("format check failed")
            return {"status": "ok", "headline": "", "dismissed": False}

    def dismiss_chat_format_notice(self, key: str) -> dict:
        try:
            self._fmt().dismiss(key)
        except Exception:
            log.exception("format notice dismiss failed")
            return {"ok": False}
        return {"ok": True}
