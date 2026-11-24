"""Settings page methods for the Caezen Home bridge, mixed into caezen_app.Api: the registry laid out for the page,
saving one setting, and opening the data folder or the log. Saving goes through the alert settings path, so the
alerts watcher sees a change at once. How settings are added is explained at the top of caezen_settings.py.
"""
import logging
import os
import sys
from pathlib import Path

from caezen_data import APP_DIR, DATA_DIR
from caezen_settings import SECTIONS, SETTINGS, app_version, check, entry
from caezen_win import LOG_PATH

log = logging.getLogger("caezen_app")
VARIANT_REASON = "Set by the main Caezen Home window."


class SettingsActions:
    def settings_page(self) -> dict:
        return self._guarded(self._settings_page)

    def set_setting(self, key, value) -> dict:
        reason = check(key, value)
        if reason:
            return {"ok": False, "message": reason}
        if self._variant and not entry(key)["variants"]:
            return {"ok": False, "message": VARIANT_REASON}
        saved = self._guarded(self._save_alert_settings, {key: value})
        if not saved["ok"]:
            return {"ok": False, "message": saved["message"]}
        return {"ok": True, "message": "Saved", "key": key, "value": saved["settings"][key]}

    def open_data_folder(self) -> dict:
        return self._guarded(self._open_app_path, DATA_DIR, "the data folder")

    def open_log(self) -> dict:
        return self._guarded(self._open_app_path, self._log_path(), "the log")

    def _settings_page(self) -> dict:
        values = self._alert_settings()
        sections = []
        for name in SECTIONS:
            rows = []
            for e in (e for e in SETTINGS if e["section"] == name):
                row = {"key": e["key"], "label": e["label"], "help": e["help"], "type": e["type"],
                       "choices": [{"value": v, "label": t} for v, t in e.get("choices", ())]}
                if e["type"] == "startup":
                    row["value"], reason = self._startup_state()
                else:
                    row["value"], reason = values.get(e["key"], e["default"]), ""
                if self._variant and not e["variants"]:
                    reason = VARIANT_REASON
                if reason:
                    row["disabled_reason"] = reason
                rows.append(row)
            sections.append({"name": name, "entries": rows})
        about = {"version": self._app_version(), "data_dir": str(DATA_DIR), "log_file": str(self._log_path()),
                 "variant": self._variant}
        return {"ok": True, "message": "", "sections": sections, "about": about}

    def _startup_state(self):
        if sys.platform != "win32":
            return False, "Start with Windows works only on Windows."
        return bool(self._startup.enabled()), ""

    def _log_path(self) -> Path:
        return DATA_DIR / f"caezen_app-{self._variant}.log" if self._variant else LOG_PATH

    def _app_version(self) -> str:
        if getattr(self, "_version", None) is None:
            self._version = app_version(APP_DIR)
        return self._version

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
