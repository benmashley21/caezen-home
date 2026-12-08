"""Usage methods for the Caezen Home bridge, mixed into caezen_app.Api: the banner's limits and the model mix.

usage() only reads the last reading, so the page never waits on the network. The background poll (_start_usage_polling)
and the Refresh button (usage_refresh) are what call the endpoint. model_mix scans the transcripts when asked; the
bridge runs each call on its own thread, so the page stays responsive while it works.
"""
import caezen_local_savings as local_savings
from caezen_alerts import load_settings
from caezen_app_alerts import SETTINGS_FILE
from caezen_model_mix import WINDOWS, window_bounds


class UsageActions:
    def _usage_fetch_on(self) -> bool:
        """The usage_fetch setting, read live. Before the alerts are up (launch) the saved file is read directly, so a
        saved "off" holds from the very first poll."""
        settings = self._alert_settings() if self._alerts is not None else load_settings(SETTINGS_FILE)
        return settings.get("usage_fetch", True) is not False

    def usage(self) -> dict:
        snap = self._usage.snapshot()
        snap["alert_at"] = self._alerts.usage_alert_at() if self._alerts is not None else 0  # the page pulses on a change
        return snap

    def usage_refresh(self) -> dict:
        return self._guarded(self._usage_refresh)

    def model_mix(self, window_key: str) -> dict:
        return self._guarded(self._model_mix, window_key)

    def local_savings(self, window_key: str) -> dict:
        """The popover's Local AI meter for one window. Reads only the local ledger and settings: no network, no claude."""
        return self._run(self._local_savings, window_key)

    def _local_savings(self, window_key: str) -> dict:
        if window_key not in WINDOWS:
            return {"ok": False, "message": "Unknown usage window.", "show": False}
        start, end, label = window_bounds(window_key, self._now(), self._usage.snapshot()["windows"])
        return {**local_savings.meter(start, end, self._lai_config().mode), "label": label}

    def _start_usage_polling(self) -> None:
        self._usage.start()

    def _usage_refresh(self) -> dict:
        notice = self._usage.refresh(manual=True)  # "" when it asked; else why it did not (the page shows it as a toast)
        return {**self._usage.snapshot(), "notice": notice}

    def _model_mix(self, window_key: str) -> dict:
        if window_key not in WINDOWS:
            return {"ok": False, "message": "Unknown usage window.", "window": None, "models": [], "total_tokens": 0}
        start, end, label = window_bounds(window_key, self._now(), self._usage.snapshot()["windows"])
        summary = self._mix.summary(start, end)
        return {"ok": True, "message": "", "window": {"start": start, "end": end, "label": label},
                "models": summary["models"], "total_tokens": summary["total_tokens"]}
