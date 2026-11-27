"""Shares Caezen Home's user data between machines through the optional claude-memory repo.

The synced copy lives in <claude-memory>\\_caezen-home\\ as projects.json, assign.json and chat-state.json,
with meta.json holding the newest save time and the machine that made it. Paths in the synced copy are
tokenised like claude-memory's own projects.json: {apps} is THIS computer's projects folder (the Projects folder
setting, or the folder named by CAEZEN_HOME_MEMORY_APPS_DIR, which wins; see caezen_projects.projects_folder) and ~ is
%USERPROFILE%. So a project at {apps}\\Foo lands under each computer's own folder. A custom folder that is the
home folder or above it is ignored (it would swallow every ~ path), as is a missing one: {apps} is then
%USERPROFILE%\\Projects, whether or not it exists. Any other
absolute path stays as it is. The local copy in the data folder keeps real paths. The apps folder is a parameter
(a path, or a function returning one so a change in Settings applies at once); without it the automatic
folder under home is assumed.

On start the newer copy wins. A newer synced copy is imported after the local files are backed up to
backups/<stamp>-sync-import/. Nothing is ever deleted. Without a claude-memory folder this does nothing.
While the app runs, check() (see caezen_sync_live) picks up a copy the other computer saved since.

A project marked local_only stays on this computer: only the shared part of the data is exported, imported, compared and
fingerprinted (caezen_sync_scope). The "Sync projects with my other computers" setting, when off, holds all of this like
a pause until it is turned on again, which then reconciles as usual (conflict-aware).
"""
import json
import logging
import os
import socket
from datetime import datetime, timezone
from pathlib import Path

from caezen_alerts import load_settings
from caezen_projects import AUTO_FOLDER_NAME, custom_folder, folder_configured, memory_apps_override
from caezen_sync_live import LiveSync, fingerprint
from caezen_sync_scope import CHAT_CACHE, clashing_keys, find_clash, free_key, merge_local_only, rename_keys, shared_view

log = logging.getLogger("caezen_sync")
SYNC_FOLDER = "_caezen-home"
SYNC_ENV = "CAEZEN_HOME_SYNC_DIR"
FILES = ("projects.json", "assign.json", "chat-state.json")
META = "meta.json"
LOCAL_STATE = "sync-state.json"  # the save time this machine last agreed with the synced copy
APPS_TOKEN = "{apps}"
HOME_TOKEN = "~"
APPS_SUFFIX = AUTO_FOLDER_NAME  # the automatic projects folder, under home


def _apps(home: str, apps=None) -> str:
    """What {apps} stands for on this machine, for tokenise and detokenise alike: the custom projects folder when one
    is given and it is neither the home folder nor above it, else the Projects folder under home (whether or not
    it exists, so a fresh machine still maps {apps} to that path and back)."""
    home = home.rstrip("\\/")
    if apps:
        custom = str(apps).rstrip("\\/")
        if custom and not _at_boundary(home + "\\", custom):  # home is not the folder itself or inside it
            return custom
    return home + "\\" + APPS_SUFFIX


def _at_boundary(path: str, prefix: str) -> bool:
    n = len(prefix)
    return path[:n].casefold() == prefix.casefold() and (len(path) == n or path[n] in "\\/")


def tokenise(path: str, home: str, apps=None) -> str:
    """Replaces the projects folder or the home folder at the start of path with its token. Other paths are unchanged."""
    for token, prefix in ((APPS_TOKEN, _apps(home, apps)), (HOME_TOKEN, home.rstrip("\\/"))):
        if _at_boundary(path, prefix):
            return token + path[len(prefix):]
    return path


def detokenise(path: str, home: str, apps=None) -> str:
    """Puts this machine's projects or home folder back in place of the token at the start of path."""
    for token, real in ((APPS_TOKEN, _apps(home, apps)), (HOME_TOKEN, home.rstrip("\\/"))):
        if path.startswith(token) and (len(path) == len(token) or path[len(token)] in "\\/"):
            return real + path[len(token):]
    return path


def _map_paths(rows, fn, home: str, apps=None):
    if not isinstance(rows, list):
        return rows
    out = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("path"), str):
            row = {**row, "path": fn(row["path"], home, apps)}
        out.append(row)
    return out


def _encode(text_obj) -> str:
    return json.dumps(text_obj, indent=2, ensure_ascii=False) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _parse_time(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("no save time")
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("save time has no timezone")
    return when


def _free_dir(path: Path) -> Path:
    """path, or path-2, path-3, ... so no earlier backup is overwritten."""
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name}-{n}")
        n += 1
    return candidate


class CaezenSync(LiveSync):
    def __init__(self, data_dir: Path, repo_dir: Path, sync_dir: Path = None, home=None, machine: str = None,
                 clock=None, apps=None, configured=None, switch=None):
        self.data_dir = Path(data_dir)
        self.repo_dir = Path(repo_dir)
        self.sync_dir = Path(sync_dir) if sync_dir else self.repo_dir / SYNC_FOLDER
        self.home = str(home) if home is not None else str(Path.home())
        self.machine = machine or os.environ.get("COMPUTERNAME") or socket.gethostname()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._missing_logged = False
        self._paused_logged = False
        self._reconcile_pending = False  # a reconcile was skipped while paused: run it before the next export
        self._configured = configured  # True, False or a function returning one; None means always configured
        self._switch = switch  # the Sync projects setting: True, False or a function returning one; None means on
        self._apps = apps  # this machine's projects folder: a path, a function returning one, or None for automatic
        self._live_init()
        self._warned = set()  # warnings already logged, so a standing problem is not repeated every minute

    @property
    def apps(self):
        """The projects folder {apps} stands for on this machine, or None for the automatic one under home."""
        return str(self._apps() if callable(self._apps) else self._apps) if self._apps else None

    @property
    def enabled(self) -> bool:
        return self.repo_dir.is_dir()

    @property
    def lacks_folder(self) -> bool:
        """True when there is a claude-memory copy to share through but no Projects folder is chosen. {apps} would
        then mean nothing on this computer, so nothing is imported or exported until one is."""
        if not self.enabled or self._configured is None:
            return False
        return not (self._configured() if callable(self._configured) else self._configured)

    @property
    def switched_off(self) -> bool:
        """True when the Sync projects setting is off on this computer: it keeps its own list."""
        if not self.enabled or self._switch is None:
            return False
        return (self._switch() if callable(self._switch) else self._switch) is False

    @property
    def paused(self) -> bool:
        """Nothing is imported or exported: no Projects folder is chosen, or the Sync projects setting is off."""
        return self.lacks_folder or self.switched_off

    def _skip_paused(self) -> None:
        self._reconcile_pending = True
        self._conflict = None  # nothing is shared while paused, so no stale conflict note
        if not self._paused_logged:
            log.info("Caezen Home data is not shared: %s", "sync is turned off on this computer" if self.switched_off
                     else "no Projects folder is chosen on this computer")
            self._paused_logged = True

    def _skip_missing_repo(self) -> None:
        if not self._missing_logged:
            log.info("claude-memory not found at %s; Caezen Home data is not shared", self.repo_dir)
            self._missing_logged = True

    def _stamp(self) -> str:
        return self._clock().astimezone(timezone.utc).isoformat(timespec="seconds")

    def _clear_warned(self, kind: str, name: str = None) -> None:
        """The condition cleared: forget its warnings so a recurrence is logged again."""
        self._warned = {k for k in self._warned if not (k[0] == kind and (name is None or k[1] == name))}

    def _warn_once(self, *key_and_message) -> None:
        """Logs a warning the first time this exact condition is seen: the last item is the message, the rest the key."""
        *key, message = key_and_message
        if tuple(key) not in self._warned:
            self._warned.add(tuple(key))
            log.warning("%s", message)

    # ----- reading -----

    def _read_local(self) -> dict:
        found = {}
        for name in FILES:
            path = self.data_dir / name
            if not path.exists():
                continue
            try:
                found[name] = json.loads(path.read_text(encoding="utf-8"))
                self._clear_warned("local", name)
            except (OSError, ValueError) as exc:
                self._warn_once("local", name, str(exc), f"not sharing {name}: it could not be read ({exc})")
        return found

    def _read_meta(self):
        path = self.sync_dir / META
        if not path.exists():
            return None
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
            _parse_time(meta.get("saved_at"))
            self._clear_warned("meta")
            return meta
        except (OSError, ValueError, AttributeError) as exc:
            self._warn_once("meta", str(exc), f"the synced copy's {META} could not be read ({exc})")
            return {}

    def _local_state(self):
        """The agreed-state file as a dict, or None when it is missing or unreadable."""
        try:
            state = json.loads((self.data_dir / LOCAL_STATE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return state if isinstance(state, dict) else None

    def _local_state_time(self):
        try:
            return _parse_time((self._local_state() or {}).get("saved_at"))
        except ValueError:
            return None

    def _write_local_state(self, saved_at: str, machine: str, payload: dict = None) -> None:
        """Records the agreed state: its save time, who saved it and a fingerprint of the tokenised local data then."""
        state = {"saved_at": saved_at, "machine": machine}
        if payload:
            state["fingerprint"] = fingerprint(payload)
        _write_atomic(self.data_dir / LOCAL_STATE, _encode(state))

    # ----- export: local to synced -----

    def export(self) -> bool:
        """Writes the tokenised copy when local data differs from it. Returns True if anything was written."""
        with self._live_lock:  # the background check may be importing at the same moment
            return self._export()

    def _export(self) -> bool:
        if not self.enabled:
            self._skip_missing_repo()
            return False
        if self.paused:
            self._skip_paused()
            return False
        if self._reconcile_pending:  # the start-up reconcile never ran: a newer synced copy may be waiting
            self._reconcile_pending = False
            log.info("sharing is back on; reconciling with the synced copy first")
            self.reconcile()
        if self._synced_is_newer():
            outcome = self.check()  # unchanged here: imported; changed here too: a conflict for the person to settle
            log.warning("not exporting: the synced copy is newer than this computer's last agreed state (%s)", outcome)
            return False
        self._keep_both()
        if self._clash:  # the rename failed: exporting would remove the other computer's project
            return False
        payload = self._payload()
        if not payload or not self._differs(payload):
            self._adopt_fingerprint(payload)  # the copies agree: an old state without a fingerprint gets one now
            return False
        self._write_synced(payload, self._stamp())
        return True

    def _synced_is_newer(self) -> bool:
        """True when the synced copy was saved after the last time this computer agreed with it (or never agreed)."""
        meta = self._read_meta()
        if not meta:  # no synced copy yet, or an unreadable one: reconcile decides
            return False
        if not any((self.sync_dir / name).exists() for name in FILES):
            return False  # a meta file alone: there is no data to protect
        local_at = self._local_state_time()
        return local_at is None or _parse_time(meta["saved_at"]) > local_at

    def _payload(self) -> dict:
        """The tokenised text of the shared part of each local file, keyed by file name."""
        shared = shared_view(self._read_local(), self.data_dir / CHAT_CACHE)  # what stays on this computer is left out
        return {name: self._to_synced(name, obj) for name, obj in shared.items()}

    def _differs(self, payload: dict) -> bool:
        for name, text in payload.items():
            path = self.sync_dir / name
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                return True
        return False

    def _write_synced(self, payload: dict, saved_at: str) -> None:
        for name, text in payload.items():
            _write_atomic(self.sync_dir / name, text)
        _write_atomic(self.sync_dir / META, _encode({"saved_at": saved_at, "machine": self.machine}))
        self._write_local_state(saved_at, self.machine, payload)

    def _to_synced(self, name: str, obj) -> str:
        if name == "projects.json":
            obj = _map_paths(obj, tokenise, self.home, self.apps)
        return _encode(obj)

    # ----- keeping both: a clash between the synced copy and this computer's local-only projects -----

    def _read_incoming(self) -> dict:
        found = {}
        for name in FILES:
            try:
                found[name] = json.loads((self.sync_dir / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return found

    def _keep_both(self) -> None:
        """Before the synced copy is read in any way: when it uses a key (as a project, a parent or an assignment target)
        that one of this computer's local-only projects has, rename that local project's key to a free one, so
        neither side can remove the other's. Only local-only data changes, so the shared fingerprint does not. If the
        rename cannot be written, the clash is flagged instead (self._clash) and importing or keeping this side is refused."""
        incoming, local = self._read_incoming(), self._read_local()
        clashing = clashing_keys(incoming, local)
        if not clashing:
            self._clash = None
            return
        machine = str((self._read_meta() or {}).get("machine") or "")
        rows = [r for r in local["projects.json"] if isinstance(r, dict) and isinstance(r.get("key"), str)]
        taken = {r["key"] for r in rows} | {r.get("key") for r in incoming.get("projects.json", ()) if isinstance(r, dict)}
        mapping = {}
        for row in rows:
            if row["key"] in clashing:
                mapping[row["key"]] = free_key(row["key"], taken | set(mapping.values()))
        try:
            self._apply_rename(local, mapping)
        except OSError as exc:
            self._clash = {"name": find_clash(incoming, local) or next(iter(clashing)), "machine": machine}
            self._warn_once("keep-both-failed", str(exc), f"could not keep this computer's local-only projects separate from the synced copy ({exc})")
            return
        self._clash = None
        for row in rows:
            if row["key"] in mapping:
                self._warn_once("keep-both", row["key"], f"Kept this computer's project '{row.get('name')}' separate from "
                                f"{machine or 'the other computer'}'s by renaming its id to {mapping[row['key']]}")
        if self.on_import:
            try:
                self.on_import(machine)  # the app forgets what it loaded
            except Exception:
                log.exception("sync: could not reload after keeping projects separate")

    def _apply_rename(self, local: dict, mapping: dict) -> None:
        """Writes the renamed projects.json and assign.json, and the folded-projects list in ui-state files, after a
        backup; puts the originals back if a write fails."""
        renamed = rename_keys(local, mapping)
        texts = {name: _encode(renamed[name]) for name in ("projects.json", "assign.json") if name in renamed and renamed[name] != local.get(name)}
        for path in self.data_dir.glob("ui-state*.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(state, dict) and isinstance(state.get("collapsed"), list):
                    state["collapsed"] = [mapping.get(k, k) if isinstance(k, str) else k for k in state["collapsed"]]
                    texts[path.name] = _encode(state)
            except (OSError, ValueError):
                continue
        backup = _free_dir(self.data_dir / "backups" / f"{self._clock():%Y%m%d-%H%M%S}-sync-keep-both")
        backup.mkdir(parents=True)
        for name in texts:
            if (self.data_dir / name).exists():
                (backup / name).write_bytes((self.data_dir / name).read_bytes())
        done = []
        try:
            for name, text in texts.items():
                _write_atomic(self.data_dir / name, text)
                done.append(name)
        except OSError:
            for name in done:
                try:
                    _write_atomic(self.data_dir / name, (backup / name).read_text(encoding="utf-8"))
                except OSError:
                    log.exception("could not put %s back after a failed rename", name)
            raise

    # ----- reconcile: newer wins -----

    def reconcile(self, notify: bool = False) -> str:
        """Compares the two copies and imports or exports. Returns imported, exported, same, conflict (a newer synced
        copy and changes here too: nothing is written), refused or skipped (no repo, or no Projects folder chosen)."""
        if not self.enabled:
            self._skip_missing_repo()
            return "skipped"
        if self.paused:
            self._skip_paused()
            return "skipped"
        meta = self._read_meta()
        if meta is None:
            return "exported" if self.export() else "same"
        if not meta:
            return "refused"
        synced_at = _parse_time(meta["saved_at"])
        local_at = self._local_state_time()
        if local_at is not None and local_at == synced_at:
            payload = self._payload()
            if payload and not self._differs(payload):  # an unexported local edit must not be stamped as agreed
                self._adopt_fingerprint(payload)
            return "same"
        if local_at is None or synced_at > local_at:
            self._keep_both()
            machine = str(meta.get("machine") or "")
            has_data = any((self.sync_dir / name).exists() for name in FILES)  # a meta file alone has nothing to clash with
            if has_data and self._local_changed(self._payload()):  # no state at all counts too, unless it is only the fresh-install seed
                self._raise_conflict(machine)  # closed with changes here while the other computer saved too
                return "conflict"
            return self._take_theirs(meta, machine, notify=notify)
        self._keep_both()
        if self._clash:
            return "refused"
        payload = self._payload()  # local is newer: adopt its save time even when the tokenised text is unchanged
        if not payload:
            return "same"
        self._write_synced(payload, local_at.isoformat(timespec="seconds"))
        return "exported"

    def _import(self, meta: dict) -> str:
        incoming = {}
        for name in FILES:
            path = self.sync_dir / name
            if not path.exists():
                continue
            try:
                incoming[name] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                self._warn_once("import", name, str(exc), f"import refused: the synced {name} could not be read ({exc})")
                return "refused"
        if not incoming:
            return "same"
        if "projects.json" in incoming:
            incoming["projects.json"] = _map_paths(incoming["projects.json"], detokenise, self.home, self.apps)
        local = self._read_local()
        clash = find_clash(incoming, local)
        if clash:  # importing would leave this computer to export a removal of the other one's project: refuse, say why
            machine = str(meta.get("machine") or "")
            self._clash = {"name": clash, "machine": machine}
            self._warn_once("clash", clash, f"import refused: the synced project {clash!r} clashes with a local-only project on this "
                            "computer; rename this computer's one or tick Share on it")
            return "refused"
        self._clash = None
        # this computer's local-only projects (and their assignments and chat state) are not in the synced copy: keep them
        merged = merge_local_only(incoming, local, self.data_dir / CHAT_CACHE, self._warn_once)
        old = {r.get("key") for r in local.get("projects.json") or () if isinstance(r, dict)} if isinstance(local.get("projects.json"), list) else set()
        new = {r.get("key") for r in merged.get("projects.json") or () if isinstance(r, dict)} if isinstance(merged.get("projects.json"), list) else set()
        self._removed = len(old - new)
        texts = {name: _encode(obj) for name, obj in merged.items()}
        existing = [name for name in FILES if (self.data_dir / name).exists()]
        if existing:
            backup = _free_dir(self.data_dir / "backups" / f"{self._clock():%Y%m%d-%H%M%S}-sync-import")
            backup.mkdir(parents=True)
            for name in existing:
                (backup / name).write_bytes((self.data_dir / name).read_bytes())
            log.info("backed up local Caezen Home data to %s before importing", backup)
        for name, text in texts.items():
            _write_atomic(self.data_dir / name, text)
        self._write_local_state(meta["saved_at"], str(meta.get("machine", "")), self._payload())
        self._clear_warned("import")
        return "imported"


def default_sync(data_dir: Path, repo_dir: Path = None) -> CaezenSync:
    """The sync for this machine: claude-memory in the home folder, or the folder named by CAEZEN_HOME_SYNC_DIR.
    {apps} is the folder in CAEZEN_HOME_MEMORY_APPS_DIR if set, else this machine's Projects folder setting, read
    from its settings.json each time it is needed; so is the Sync projects switch."""
    repo = Path(repo_dir) if repo_dir is not None else Path.home() / ".claude" / "claude-memory"
    override = os.environ.get(SYNC_ENV)
    settings_file = Path(data_dir) / "settings.json"
    return CaezenSync(data_dir=data_dir, repo_dir=repo, sync_dir=Path(override) if override else None,
                      apps=lambda: memory_apps_override() or custom_folder(load_settings(settings_file)),
                      configured=lambda: bool(memory_apps_override()) or folder_configured(load_settings(settings_file)),
                      switch=lambda: load_settings(settings_file).get("sync_projects", True))
