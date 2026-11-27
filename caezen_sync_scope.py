"""What sync shares and what stays on this computer: a project with "local_only": true (and everything inside it) is kept
out of the synced copy, and an import puts this computer's local-only projects back.

A flag counts only on a top-level project that is not Misc; a sub-project follows the project above it. Assignments
(assign.json) that point at a local-only project are left out. A chat-state.json entry is left out when its chat
belongs to a local-only project, worked out the way the app does it (caezen_data.assign_project): the chat's
assign.json override, else the project whose keywords match the chat's title, else the project whose folder holds the
chat's folder. Title and folder come from the chat list's cache, chats-cache.json in the data folder, which is
best-effort: a chat that is not in it (and has no override) is not placed, so its state is shared like any other.
Everything here takes whatever the files hold and never raises on odd data.
"""
import json
import logging
import os
from pathlib import Path

from caezen_data import Chat, Project, assign_project

log = logging.getLogger("caezen_sync")
PROJECTS, ASSIGN, CHAT_STATE = "projects.json", "assign.json", "chat-state.json"
CHAT_CACHE = "chats-cache.json"


def _key(row):
    key = row.get("key") if isinstance(row, dict) else None
    return key if isinstance(key, str) else None


def _parent(row):
    parent = row.get("parent") if isinstance(row, dict) else None
    return parent if isinstance(parent, str) else ""


def _is_top(row, known) -> bool:
    return _parent(row) not in known


def local_only_keys(rows) -> set:
    """Keys of the local-only projects: each flagged top-level project (not Misc) and all that is inside it."""
    if not isinstance(rows, list):
        return set()
    known = {k for k in map(_key, rows) if k}
    out = {k for r in rows if (k := _key(r)) and _is_top(r, known) and r.get("local_only") is True and r.get("misc") is not True}
    grew = bool(out)
    while grew:
        grew = False
        for r in rows:
            k = _key(r)
            if k and k not in out and _parent(r) in out:
                out.add(k)
                grew = True
    return out


def _cached_chats(cache_path) -> dict:
    """{chat id: (title, folder)} from the chat list's cache; empty when it is missing or odd."""
    found = {}
    try:
        data = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return found
    if not isinstance(data, dict):
        return found
    for path, entry in data.items():
        info = entry.get("data") if isinstance(entry, dict) else None
        if isinstance(path, str) and isinstance(info, dict):
            chat_id = os.path.splitext(path.replace("\\", "/").rsplit("/", 1)[-1])[0]
            found[chat_id] = (str(info.get("title") or ""), str(info.get("cwd") or ""))
    return found


def _projects(rows) -> list:
    out = []
    for r in rows:
        if _key(r):
            kw = r.get("keywords")
            out.append(Project(key=r["key"], name=str(r.get("name") or ""), path=str(r.get("path") or ""), color="",
                               keywords=tuple(str(k) for k in kw) if isinstance(kw, list) else (),
                               misc=r.get("misc") is True, parent=_parent(r)))
    return out


def _local_only_chats(local: dict, hidden: set, cache_path) -> set:
    """Ids in chat-state.json whose chat belongs to a local-only project."""
    state, rows, assign = local.get(CHAT_STATE), local.get(PROJECTS), local.get(ASSIGN)
    if not isinstance(state, dict) or not isinstance(rows, list) or not hidden:
        return set()
    assign = {str(k): str(v) for k, v in assign.items()} if isinstance(assign, dict) else {}
    projects = _projects(rows)
    if not any(p.misc for p in projects):
        return {i for i in state if assign.get(str(i)) in hidden}
    cache = _cached_chats(cache_path) if cache_path else {}
    out = set()
    for chat_id in state:
        title, cwd = cache.get(str(chat_id), ("", ""))
        try:
            owner = assign_project(Chat(str(chat_id), title, 0, 0, cwd), projects, assign).key
        except Exception:
            continue
        if owner in hidden:
            out.add(chat_id)
    return out


def shared_view(local: dict, cache_path) -> dict:
    """The parsed local files ({file name: object}) without what stays on this computer."""
    rows = local.get(PROJECTS)
    hidden = local_only_keys(rows)
    if not hidden:
        return local
    out = dict(local)
    out[PROJECTS] = [r for r in rows if _key(r) not in hidden]
    if isinstance(local.get(ASSIGN), dict):
        out[ASSIGN] = {k: v for k, v in local[ASSIGN].items() if not (isinstance(v, str) and v in hidden)}
    private = _local_only_chats(local, hidden, cache_path)
    if private:
        out[CHAT_STATE] = {k: v for k, v in local[CHAT_STATE].items() if k not in private}
    return out


def _after_subtree(rows: list, top: str) -> int:
    """The index just past the project `top` and everything inside it."""
    inside = {top}
    grew = True
    while grew:
        grew = False
        for r in rows:
            k = _key(r)
            if k and k not in inside and _parent(r) in inside:
                inside.add(k)
                grew = True
    return max(i for i, r in enumerate(rows) if _key(r) in inside) + 1


def _merge_rows(incoming: list, local: list, hidden: set, warn) -> list:
    out = []
    for r in incoming:
        if _key(r) in hidden:
            warn("clash", _key(r), f"the synced copy has a project with the key {_key(r)!r}, which is local-only on this "
                 "computer: kept this computer's local-only project and did not take the synced one")
        else:
            out.append(r)
    known = {k for k in map(_key, local) if k}
    prev_top = last = None  # the last shared top-level project passed, and the local-only row placed last
    for r in local:
        k = _key(r)
        if k in hidden:
            if _is_top(r, known) or last is None:
                at = _after_subtree(out, prev_top) if prev_top and any(_key(x) == prev_top for x in out) else 0
            else:
                at = next((i for i, x in enumerate(out) if _key(x) == last), len(out) - 1) + 1
            out.insert(at, r)
            last = k
        elif k and _is_top(r, known):
            prev_top = k
    return out


def merge_local_only(incoming: dict, local: dict, cache_path, warn) -> dict:
    """The incoming files ({file name: object}, paths already for this computer) with this computer's local-only
    projects, their assignments and their chats' state added back. warn(kind, name, message) reports a key clash once."""
    rows = local.get(PROJECTS)
    hidden = local_only_keys(rows)
    if not hidden:
        return incoming
    out = dict(incoming)
    if isinstance(incoming.get(PROJECTS), list):
        out[PROJECTS] = _merge_rows(incoming[PROJECTS], rows, hidden, warn)
    if isinstance(incoming.get(ASSIGN), dict) and isinstance(local.get(ASSIGN), dict):
        out[ASSIGN] = {**incoming[ASSIGN], **{k: v for k, v in local[ASSIGN].items() if isinstance(v, str) and v in hidden}}
    if isinstance(incoming.get(CHAT_STATE), dict) and isinstance(local.get(CHAT_STATE), dict):
        private = _local_only_chats(local, hidden, cache_path)
        out[CHAT_STATE] = {**incoming[CHAT_STATE], **{k: v for k, v in local[CHAT_STATE].items() if k in private}}
    return out


SHARE_FIRST = "Tick or untick “Share with my other computers” first: this would change whether the project is shared."


def sharing_changes(rows, key: str, new_parent: str, local_only=None) -> bool:
    """True when moving project `key` under new_parent ("" for the top level), with its own flag set to local_only when
    that is True or False (else left as it is), would change whether it is kept on this computer."""
    if not isinstance(rows, list):
        return False
    trial = [dict(r) if isinstance(r, dict) else r for r in rows]
    target = next((r for r in trial if _key(r) == key), None)
    if target is None:
        return False
    before = key in local_only_keys(rows)
    if new_parent:
        target["parent"] = new_parent
    else:
        target.pop("parent", None)
    if local_only is True:
        target["local_only"] = True
    elif local_only is False:
        target.pop("local_only", None)
    return (key in local_only_keys(trial)) != before


def find_clash(incoming: dict, local: dict):
    """The name of a project in the incoming files that collides with a local-only project here (same key, inside one,
    or an assignment to one), else None. Taking such a copy would leave this computer to export a removal of it."""
    hidden = local_only_keys(local.get(PROJECTS))
    if not hidden:
        return None
    names = {_key(r): str(r.get("name") or _key(r)) for r in local.get(PROJECTS) if _key(r)}
    rows = incoming.get(PROJECTS)
    for r in rows if isinstance(rows, list) else ():
        if _key(r) in hidden or _parent(r) in hidden:
            return str(r.get("name") or _key(r))
    assign = incoming.get(ASSIGN)
    for target in assign.values() if isinstance(assign, dict) else ():
        if isinstance(target, str) and target in hidden:
            return names.get(target, target)
    return None


def clashing_keys(incoming: dict, local: dict) -> set:
    """This computer's local-only project keys that the incoming files also use: as a row key, as a row's parent, or as
    an assignment target."""
    hidden = local_only_keys(local.get(PROJECTS))
    if not hidden:
        return set()
    found = set()
    rows = incoming.get(PROJECTS)
    for r in rows if isinstance(rows, list) else ():
        found.update(k for k in (_key(r), _parent(r)) if k in hidden)
    assign = incoming.get(ASSIGN)
    found.update(t for t in (assign.values() if isinstance(assign, dict) else ()) if isinstance(t, str) and t in hidden)
    return found


def free_key(key: str, taken: set) -> str:
    """key-2, key-3, ... the first not in taken."""
    n = 2
    while f"{key}-{n}" in taken:
        n += 1
    return f"{key}-{n}"


def rename_keys(local: dict, mapping: dict) -> dict:
    """The local files with project keys renamed (old -> new): each row's key and parent, and the assignment targets."""
    out = dict(local)
    if isinstance(local.get(PROJECTS), list):
        out[PROJECTS] = [{**r, **{f: mapping[r[f]] for f in ("key", "parent") if isinstance(r.get(f), str) and r[f] in mapping}}
                         if isinstance(r, dict) else r for r in local[PROJECTS]]
    if isinstance(local.get(ASSIGN), dict):
        out[ASSIGN] = {k: mapping.get(v, v) if isinstance(v, str) else v for k, v in local[ASSIGN].items()}
    return out
