"""Live sync for caezen_sync.CaezenSync: noticing, while the app runs, that the other computer saved a newer synced copy.

check() runs on a timer (caezen_app_sync) and when export() finds a newer copy waiting. Whether THIS computer's data
changed since the last agreed state is told by a fingerprint (sha256 of the tokenised local data) that export and
import record in sync-state.json. An old state with no fingerprint falls back to file times (the data files saved
after the state file was written count as changed) until a reconcile or export finds the copies equal and adds one.
  * newer copy, nothing changed here  -> imported (local files backed up), a notice is queued
  * newer copy, changed here too       -> a conflict is raised and NOTHING is written; exports stay refused until
                                         resolve("theirs") (import, local backed up) or resolve("mine") (export)
reconcile() at start-up follows the same rule when a state file exists. A conflict is re-worked out on every check,
so it clears by itself if the situation does.
"""
import hashlib
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

log = logging.getLogger("caezen_sync")
CHOICES = ("theirs", "mine")
FRESH_SEED = {"key": "misc", "name": "Misc", "sub": "ad-hoc chats", "color": "#8a94a6", "keywords": [], "misc": True}


def fingerprint(payload: dict) -> str:
    """A stable hash of the tokenised text of each shared file."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class LiveSync:
    def _live_init(self) -> None:
        self._live_lock = threading.RLock()
        self._conflict = None  # {"machine": ...} while both computers have changes
        self._removed = 0  # projects the last import took out of this computer's list
        self._notice = None  # shown once, then cleared
        self._clash = None  # {name, machine} while the synced copy clashes with a local-only project here: refused, shown until it clears
        self.on_import = None  # called with the other machine's name after a live import (the app reloads its data)

    def status(self) -> dict:
        """{conflict, clash, notice} for the page. The notice is handed out once."""
        with self._live_lock:
            notice, self._notice = self._notice, None
            return {"conflict": dict(self._conflict) if self._conflict else None, "notice": notice,
                    "clash": dict(self._clash) if self._clash else None}

    def _is_default_data(self) -> bool:
        """True when the only local data is the Misc-only projects.json a fresh install writes (ensure_data_dir), or an empty list."""
        try:
            rows = json.loads((self.data_dir / "projects.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if rows == []:  # nothing in it: nothing to lose
            return True
        if not (isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict)):
            return False
        if {k: rows[0].get(k) for k in FRESH_SEED} != FRESH_SEED:
            return False
        other = self._read_local()
        return all(other.get(name) in ({}, [], None) for name in ("assign.json", "chat-state.json"))

    def _local_changed(self, payload: dict) -> bool:
        """True when this computer's data differs from the state it last agreed with the synced copy."""
        state = self._local_state()
        if state is None:
            return bool(payload) and not self._is_default_data()  # never agreed: only a fresh install's seed is not ours
        if state.get("fingerprint"):
            return state["fingerprint"] != fingerprint(payload)
        try:
            agreed = (self.data_dir / "sync-state.json").stat().st_mtime
            return any((self.data_dir / name).stat().st_mtime > agreed for name in payload)
        except OSError:
            return True

    def _adopt_fingerprint(self, payload: dict) -> None:
        """Local equals the synced copy: an agreed state that predates fingerprints gets one (same save time)."""
        state = self._local_state()
        if payload and state and state.get("saved_at") and not state.get("fingerprint"):
            self._write_local_state(state["saved_at"], str(state.get("machine", "")), payload)

    def _raise_conflict(self, machine: str) -> None:
        if self._conflict is None:
            log.warning("sync conflict: %s saved changes and this computer has unsaved changes too", machine or "the other computer")
        self._conflict = {"machine": machine}

    def check(self) -> str:
        """Looks at the synced copy now. Returns skipped, same, imported, conflict or refused. Never raises."""
        try:
            with self._live_lock:
                return self._check()
        except Exception:
            log.exception("live sync check failed")
            return "refused"

    def _check(self) -> str:
        if not self.enabled:
            self._skip_missing_repo()
            self._conflict = self._clash = None
            return "skipped"
        if self.paused:
            self._skip_paused()
            self._conflict = self._clash = None
            return "skipped"
        if self._reconcile_pending:  # the start-up reconcile never ran: do it now, as export would
            self._reconcile_pending = False
            log.info("sharing is back on; reconciling with the synced copy first")
            return self.reconcile(notify=True)
        if not self._synced_is_newer():
            self._conflict = self._clash = None
            return "same"
        meta = self._read_meta()
        machine = str(meta.get("machine") or "")
        self._keep_both()
        if self._local_changed(self._payload()):
            self._raise_conflict(machine)
            return "conflict"
        return self._take_theirs(meta, machine, notify=True)

    def _take_theirs(self, meta: dict, machine: str, notify: bool = False) -> str:
        outcome = self._import(meta)
        if outcome in ("imported", "same"):  # a refused import leaves the choice open
            self._conflict = self._clash = None
        if outcome == "imported":
            if notify:
                gone = f" ({self._removed} project{'' if self._removed == 1 else 's'} removed)" if self._removed else ""
                self._notice = f"Updated with changes from {machine or 'the other computer'}{gone}"
            log.info("live sync: imported the copy saved by %s", machine or "the other computer")
            if self.on_import:
                try:
                    self.on_import(machine)
                except Exception:
                    log.exception("live sync: could not reload after the import")
        return outcome

    def resolve(self, choice: str) -> str:
        """Settles a conflict: "theirs" imports the synced copy (local backed up), "mine" overwrites it with this
        computer's data. Returns imported, exported, same (nothing to settle), refused or skipped."""
        with self._live_lock:
            if not self.enabled or self.paused:
                if self.enabled:
                    self._skip_paused()
                self._conflict = None
                return "skipped"
            if choice not in CHOICES or self._conflict is None:
                return "same"
            meta = self._read_meta()
            if not meta:  # the synced copy vanished or became unreadable: nothing to choose between
                self._conflict = None
                return "same"
            self._keep_both()
            if choice == "mine" and self._clash:  # their project would be removed: refuse until it is settled
                return "refused"
            if choice == "theirs":
                return self._take_theirs(meta, str(meta.get("machine") or ""))
            payload = self._payload()
            if not payload:
                return "same"
            # Stamped after the copy it replaces, even when this computer's clock is behind, so the other one sees it as newer.
            later = datetime.fromisoformat(meta["saved_at"]) + timedelta(seconds=1)
            stamp = max(self._clock(), later).astimezone(timezone.utc).isoformat(timespec="seconds")
            self._write_synced(payload, stamp)
            self._conflict = None
            return "exported"
