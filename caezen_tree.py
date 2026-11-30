"""Tree rules for Caezen Home projects: parents, cycles, subtrees and the rolled-up numbers.

A project's parent is another project's key; no parent means top level. Misc is top level and
has no children. A project with no folder path is a group: it organises sub-projects and has no
chats of its own. Everything works on a {key: parent} map so the store (raw rows) and the
loader (Project objects) share the same rules.
"""
from collections import defaultdict


class TreeError(ValueError):
    """A parent or move is not allowed; the message is user-facing."""


def children_of(parents: dict) -> dict:
    """Parent key -> child keys, in the order the map lists them (projects.json order)."""
    kids = defaultdict(list)
    for key, parent in parents.items():
        if parent:
            kids[parent].append(key)
    return dict(kids)


def ancestors(parents: dict, key: str) -> list:
    """Parent, grandparent and so on up to the top. Stops if bad data loops."""
    out, cur = [], parents.get(key, "")
    while cur and cur not in out and cur != key:
        out.append(cur)
        cur = parents.get(cur, "")
    return out


def descendants(parents: dict, key: str) -> set:
    kids = children_of(parents)
    found, todo = set(), list(kids.get(key, []))
    while todo:
        cur = todo.pop()
        if cur not in found:
            found.add(cur)
            todo.extend(kids.get(cur, []))
    return found


def check_parent(parents: dict, misc: set, key: str, parent: str) -> None:
    """Raises TreeError unless key may sit inside parent. An empty parent means top level."""
    if not parent:
        return
    if parent not in parents:
        raise TreeError("Couldn't find that parent project. Try Refresh.")
    if key in misc or parent in misc:
        raise TreeError("Misc stays at the top level and can't have sub-projects.")
    if parent == key or parent in descendants(parents, key):
        raise TreeError("A project can't be moved inside itself or one of its own sub-projects.")


def validate(parents: dict, misc: set) -> None:
    """Load-time check of a whole file: every parent exists, Misc stays alone, and nothing loops."""
    for key, parent in parents.items():
        if not parent:
            continue
        if parent not in parents:
            raise TreeError(f"{key} is inside {parent}, which is not a project in this file.")
        if key in misc or parent in misc:
            raise TreeError("Misc stays at the top level and can't have sub-projects.")
        cur, seen = parent, set()
        while cur and cur not in seen:  # a loop that does not pass through key is reported when its own key is checked
            if cur == key:
                raise TreeError(f"{key} is inside itself through its parents.")
            seen.add(cur)
            cur = parents.get(cur, "")


def rollup(parents: dict, own: dict) -> dict:
    """Each key's own count plus every descendant's own count."""
    return {k: own.get(k, 0) + sum(own.get(d, 0) for d in descendants(parents, k)) for k in parents}


def tree_fields(projects: list, own_chats: dict, own_memory: dict) -> dict:
    """Tree facts per project key, for get_data. projects need key, parent, path and archived."""
    parents = {p.key: p.parent for p in projects}
    archived = {p.key: bool(p.archived) for p in projects}
    own_local = {p.key: bool(getattr(p, "local_only", False)) and not p.parent and not getattr(p, "misc", False) for p in projects}
    kids = children_of(parents)
    chats = rollup(parents, own_chats)
    memory = rollup(parents, own_memory)
    out = {}
    for p in projects:
        up = ancestors(parents, p.key)
        out[p.key] = {
            "parent": p.parent,
            "children": kids.get(p.key, []),
            "depth": len(up),
            "is_group": not p.path,
            "hidden": archived[p.key] or any(archived.get(a, False) for a in up),
            "local_only": own_local[p.key] or any(own_local.get(a, False) for a in up),  # kept off the other computers: its own flag, or the project above it
            "total_chats": chats.get(p.key, 0),
            "total_memory": memory.get(p.key, 0),
        }
    return out
