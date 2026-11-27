"""Live-sync methods for the Caezen Home bridge, mixed into caezen_app.Api: a daemon timer that asks the sync to look at
the claude-memory copy about every 60 s, the page's view of a conflict or an "Updated" notice, and the data reload
after an import. The rules live in caezen_sync_live; a variant has no sync, so none of this runs there.
"""
import logging
import threading

log = logging.getLogger("caezen_app")
SYNC_CHECK_SECONDS = 60


class SyncActions:
    def sync_status(self) -> dict:
        """{conflict: {machine} | None, notice: str | None}; the notice is handed out once. Never raises."""
        sync = getattr(self, "_sync", None)
        if sync is None:
            return {"conflict": None, "notice": None}
        try:
            return sync.status()
        except Exception:
            log.exception("sync status failed")
            return {"conflict": None, "notice": None}

    def sync_resolve(self, choice: str) -> dict:
        """Settles a sync conflict: "theirs" takes the other computer's version, "mine" keeps this one's."""
        sync = getattr(self, "_sync", None)
        if sync is None or choice not in ("theirs", "mine"):
            return {"ok": False, "message": "Nothing to settle."}
        try:
            outcome = sync.resolve(choice)
        except Exception:
            log.exception("could not settle the sync conflict")
            return {"ok": False, "message": "Couldn't settle the sync conflict."}
        return {"ok": True, "message": "", "outcome": outcome}

    def _sync_imported(self, machine: str = "") -> None:
        """After a live import the files under us changed: forget the loaded data so the next read sees them."""
        self._reload()

    def _start_sync_watch(self, interval: float = SYNC_CHECK_SECONDS, start: bool = True) -> None:  # underscore: not published to the page
        """Hooks the reload to the sync and starts the daemon timer. Does nothing without a sync (tests, variants)."""
        self._sync_stop = None
        sync = getattr(self, "_sync", None)
        if sync is None:
            return
        sync.on_import = self._sync_imported
        if not start:
            return
        stop = self._sync_stop = threading.Event()

        def loop():
            while not stop.wait(interval):
                try:
                    sync.check()
                except Exception:
                    log.exception("live sync check failed")

        threading.Thread(target=loop, name="caezen-sync-watch", daemon=True).start()

    def _stop_sync_watch(self) -> None:
        stop = getattr(self, "_sync_stop", None)
        if stop is not None:
            stop.set()
