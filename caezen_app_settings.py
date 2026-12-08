"""Settings page methods for the Caezen Home bridge, mixed into caezen_app.Api: the registry laid out for the page,
saving one setting, and opening the data folder or the log. Saving goes through the alert settings path, so the
alerts watcher sees a change at once. How settings are added is explained at the top of caezen_settings.py.
"""
import logging
import os
import sys
import threading
from pathlib import Path

from caezen_data import APP_DIR, DATA_DIR
import caezen_settings
from caezen_settings import LOCAL_AI_TEXT, SYNC_PAUSED_NOTE, VARIANT_REASON, entry, app_version, check, claude_labels, clean_folder, page_layout
from caezen_win import LOG_PATH

log = logging.getLogger("caezen_app")


class SettingsActions:
    _version = None  # git describe of the app folder, read once
    _version_lock = threading.Lock()

    def settings_page(self) -> dict:
        return self._run(self._settings_page)  # read-only: nothing to share

    def set_setting(self, key, value) -> dict:
        free_text = isinstance(key, str) and key in LOCAL_AI_TEXT  # an address or model name is checked once, by the save itself
        reason = "" if free_text and isinstance(value, str) else check(key, value)
        if reason:
            return {"ok": False, "message": reason}
        if entry(key)["type"] == "folder":
            value = clean_folder(value)[0]  # quotes and spaces off, a normal Windows path
        saved = self._guarded(self._save_alert_settings, {key: value})
        if not saved["ok"]:
            return {"ok": False, "message": saved["message"]}
        if free_text and saved["settings"][key] != value.strip():
            return {"ok": False, "message": "That value could not be saved."}
        reply = {"ok": True, "message": "Saved", "key": key, "value": saved["settings"][key]}
        if entry(key)["type"] == "folder":
            reply["resolved"] = str(self._apps_root)  # the folder now in effect (the automatic one after Use default)
            reply["note"] = self._folder_note()
        return reply

    def open_data_folder(self) -> dict:
        return self._run(self._open_app_path, DATA_DIR, "the data folder")

    def open_log(self) -> dict:
        return self._run(self._open_app_path, self._log_path(), "the log")

    def _settings_page(self) -> dict:
        about = {"version": self._app_version(), "data_dir": str(DATA_DIR), "log_file": str(self._log_path()),
                 "variant": self._variant}
        labels = claude_labels(caezen_settings.CLAUDE_SETTINGS)
        resolved = {"projects_folder": str(self._apps_root)}
        notes = {"projects_folder": self._folder_note()}
        return page_layout(self._alert_settings(), self._startup_state(), self._variant, about, labels, resolved, notes)

    def _folder_note(self) -> str:
        """Said under the Projects folder row when project sync has a claude-memory copy but no folder is chosen."""
        paused = self._sync is not None and getattr(self._sync, "lacks_folder", False)
        return SYNC_PAUSED_NOTE if paused else ""

    def _startup_state(self):
        if sys.platform != "win32":
            return False, "Start with Windows works only on Windows."
        return bool(self._startup.enabled()), ""

    def _log_path(self) -> Path:
        return DATA_DIR / f"caezen_app-{self._variant}.log" if self._variant else LOG_PATH

    def _app_version(self) -> str:
        with self._version_lock:
            if self._version is None:
                self._version = app_version(APP_DIR)
            return self._version

    def warm_version(self) -> None:
        """Reads the git version in the background, so opening Settings never waits on git."""
        threading.Thread(target=self._app_version, daemon=True).start()

    def _open_app_path(self, path: Path, what: str) -> dict:  # only ever the exact paths above, never one from the page
        if not Path(path).exists():
            return {"ok": False, "message": f"Couldn't find {what} yet."}
        try:
            self._shell_open(str(path))
        except OSError as exc:
            log.warning("could not open %s: %s", path, exc)
            return {"ok": False, "message": f"Couldn't open {what}."}
        return {"ok": True, "message": f"Opening {what}"}

    def _shell_open(self, path: str) -> None:  # tests replace this
        os.startfile(path)  # type: ignore[attr-defined]  # Windows only
