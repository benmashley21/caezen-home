"""Prunes old backups from the Caezen Home backups folder, once at start-up (main window only).

A backup is deleted only when it is older than MAX_AGE_DAYS *and* is not one of the newest KEEP of its kind. The
kinds are folder moves (<stamp>-move-*), chat relocations (<stamp>-chat-*), sync imports (<stamp>-sync-import*), and
in backups/agents one kind per agent file name plus one for set-tier.ps1 (<stamp>[-n]-<name>), and in backups/skills
one kind per settings file the Skills page changed (user-settings.json, <project folder>-settings.local.json), and in backups/todo
one kind per project's to-do list (<project folder>-todo.md). Age comes from the
timestamp in the name, never from file times (a copy keeps its own).

Left alone, always: anything whose name is not one of those shapes, anything that is a link or junction, a move
backup whose manifest still says "running" (an interrupted move needs it, see caezen_move.interrupted_moves), and
anything that does not resolve to a direct child of the backups folder. The backups folder itself may be a junction or
link (it is resolved and pruned in its target), but links INSIDE it are never followed, and links inside a backup are
unlinked, never followed, so nothing outside the backups folder can be touched. Deep paths use
caezen_move_paths.long_path.

Timestamps: sync-import stamps are UTC, the others local time. Against a 30-day cut-off the skew (at most an hour) is
harmless.
"""
import logging
import os
import re
import stat
import threading
from datetime import datetime, timedelta
from pathlib import Path

from caezen_move import interrupted_moves
from caezen_move_paths import long_path

log = logging.getLogger("caezen_backups_prune")
MAX_AGE_DAYS = 30
KEEP = 5
_STAMP = r"(?P<stamp>\d{8}-\d{6})"
_FOLDER = re.compile(_STAMP + r"(?:-\d+)?-(?P<kind>move|chat|sync-import)(?:-.*)?$")
# The writer (caezen_agent_write._backup_path) makes <stamp>-<file> or <stamp>-<n>-<file>, n >= 2, and files are
# <agent name>.md or set-tier.ps1, names starting with a letter. Anything else is not parsed, so never pooled or pruned.
_AGENT_FILE = re.compile(_STAMP + r"(?:-(?:[2-9]|[1-9]\d+))?-(?P<name>[a-z][a-z0-9-]*\.md|set-tier\.ps1)$")
# caezen_skill_switch writes <stamp>[-n]-user-settings.json or <stamp>[-n]-<project folder>-settings.local.json to backups/skills.
_SKILL_FILE = re.compile(_STAMP + r"(?:-(?:[2-9]|[1-9]\d+))?-(?P<name>user-settings\.json|[A-Za-z0-9_][A-Za-z0-9_.-]*-settings\.local\.json)$")
# caezen_todo_store writes <stamp>[-n]-<project folder tail>-todo.md to backups/todo.
_TODO_FILE = re.compile(_STAMP + r"(?:-(?:[2-9]|[1-9]\d+))?-(?P<name>[A-Za-z0-9_][A-Za-z0-9_.-]*-todo\.md)$")
FILE_FOLDERS = {"agents": (_AGENT_FILE, "agent:"), "skills": (_SKILL_FILE, "skill:"), "todo": (_TODO_FILE, "todo:")}


def _is_link(path: str) -> bool:
    """True for a symlink or a Windows junction / other reparse point. Never follows it."""
    try:
        st = os.lstat(path)
    except OSError:
        return True  # unreadable: treat as untouchable
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(st.st_mode) or bool(reparse and getattr(st, "st_file_attributes", 0) & reparse)


def _parse_stamp(text: str):
    try:
        return datetime.strptime(text, "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def _tree_size(path: str) -> int:
    """Bytes under path, counting links as nothing and never following them."""
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if _is_link(entry.path):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    else:
                        try:
                            total += entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
        except OSError:
            pass
    return total


def _size(path: Path) -> int:
    p = long_path(path)
    if os.path.isdir(p) and not _is_link(p):
        return _tree_size(p)
    try:
        return os.lstat(p).st_size
    except OSError:
        return 0


def _candidates(root: Path, protected: set) -> dict:
    """{kind: [(stamp, name, path, protected)]} for every backup this module owns; protected ones count toward KEEP."""
    groups = {}
    try:
        names = os.listdir(long_path(root))
    except OSError:
        return groups
    for name in names:
        path = root / name
        if name in FILE_FOLDERS:
            groups.update(_file_candidates(path, *FILE_FOLDERS[name]))
            continue
        match = _FOLDER.match(name)
        stamp = _parse_stamp(match["stamp"]) if match else None
        if stamp is None or _is_link(long_path(path)) or not os.path.isdir(long_path(path)):
            continue
        groups.setdefault(match["kind"], []).append((stamp, name, path, str(path).lower() in protected))
    return groups


def _file_candidates(folder: Path, pattern, prefix: str) -> dict:
    groups = {}
    if _is_link(long_path(folder)) or not os.path.isdir(long_path(folder)):
        return groups
    for name in os.listdir(long_path(folder)):
        match = pattern.match(name)
        stamp = _parse_stamp(match["stamp"]) if match else None
        path = folder / name
        if stamp is None or _is_link(long_path(path)) or not os.path.isfile(long_path(path)):
            continue
        groups.setdefault(prefix + match["name"], []).append((stamp, name, path, False))
    return groups


def _plain(path) -> Path:
    return Path(str(path).removeprefix("\\\\?\\"))


def _contained(root: Path, path: Path) -> bool:
    """path's parent resolves to the backups folder (or its agents or skills folder) and path itself is not a link."""
    try:
        parent = _plain(os.path.realpath(long_path(Path(path).parent)))
        top = _plain(os.path.realpath(long_path(root)))
    except OSError:
        return False
    ok_parent = parent == top or (parent.parent == top and parent.name in FILE_FOLDERS)
    return ok_parent and not _is_link(long_path(path))


def plan(root, now: datetime = None, max_age_days: int = MAX_AGE_DAYS, keep: int = KEEP) -> list:
    """What would be pruned: [{"kind", "path", "bytes"}]. Reads only."""
    root, now = Path(root), now or datetime.now()
    if not os.path.isdir(long_path(root)):
        return []
    cutoff = now - timedelta(days=max_age_days)
    protected = {str(Path(f["folder"])).lower() for f in interrupted_moves(root)}
    out = []
    for kind, items in sorted(_candidates(root, protected).items()):
        items.sort(key=lambda it: (it[0], it[1]), reverse=True)  # newest first
        for stamp, _name, path, is_protected in items[keep:]:
            if stamp < cutoff and not is_protected and _contained(root, path):
                out.append({"kind": kind, "path": path, "bytes": _size(path)})
    return out


def _remove_tree(path: str) -> None:
    """Deletes path bottom-up, iteratively. A link or junction is unlinked on its own, so nothing behind it is touched."""
    if _is_link(path) or not os.path.isdir(path):
        _remove_leaf(path)
        return
    stack = [(path, False)]
    while stack:
        current, emptied = stack.pop()
        if emptied:
            os.rmdir(current)
            continue
        stack.append((current, True))
        with os.scandir(current) as it:
            children = [e.path for e in it]
        for child in children:
            if _is_link(child) or not os.path.isdir(child):
                _remove_leaf(child)
            else:
                stack.append((child, False))


def _remove_leaf(path: str) -> None:
    try:
        if stat.S_ISDIR(os.lstat(path).st_mode):
            os.rmdir(path)  # a junction or directory link: removes the link, not its target
        else:
            os.unlink(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.unlink(path)


def prune(root, now: datetime = None, dry_run: bool = False, max_age_days: int = MAX_AGE_DAYS, keep: int = KEEP) -> dict:
    """Deletes (or with dry_run only counts) the old backups. Returns {"count", "bytes", "errors", "kinds": {kind: {"count", "bytes"}}}."""
    result = {"count": 0, "bytes": 0, "errors": 0, "kinds": {}}
    for item in plan(root, now, max_age_days, keep):
        if not dry_run:
            try:
                _remove_tree(long_path(item["path"]))
            except Exception:  # one bad backup must not abandon the rest of the run
                log.exception("could not prune backup %s", item["path"])
                result["errors"] += 1
                continue
        kind = result["kinds"].setdefault(item["kind"], {"count": 0, "bytes": 0})
        kind["count"] += 1
        kind["bytes"] += item["bytes"]
        result["count"] += 1
        result["bytes"] += item["bytes"]
    return result


def run_at_start(root, now: datetime = None) -> dict:
    """prune with the outcome logged; never raises, since start-up must not depend on it."""
    try:
        result = prune(root, now)
    except Exception:
        log.exception("pruning old backups failed")
        return {"count": 0, "bytes": 0, "errors": 1, "kinds": {}}
    log.info("pruned %d old backups (%d bytes freed, %d errors) from %s", result["count"], result["bytes"],
             result["errors"], root)
    return result


def start_in_background(root, is_variant: bool):
    """Runs run_at_start on a daemon thread so start-up is not slowed. A --variant window never prunes."""
    if is_variant:
        return None
    thread = threading.Thread(target=run_at_start, args=(root,), name="prune-backups", daemon=True)
    thread.start()
    return thread
