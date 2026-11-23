"""Remembers which chat tabs were open, so the next start can offer to reopen them.

Stored as {"tabs": [chat id, ...], "active": chat id or null} in the data folder: open-tabs.json for the main window,
open-tabs-<variant>.json for a --variant window, so a second window never overwrites the main one's list.
Only ids are kept; titles and whether a chat still exists come from the live chat list when the offer is built.
"""
import json
import os
import re
import tempfile
import threading
from pathlib import Path

MAX_TABS = 50
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")
_write_lock = threading.Lock()  # the debounce timer and a window-close flush can both save


def tabs_path(data_dir: Path, variant: str = "") -> Path:
    return Path(data_dir) / (f"open-tabs-{variant}.json" if variant else "open-tabs.json")


def clean_ids(ids) -> list:
    """The ids that are safe strings, first occurrence only, in order, at most MAX_TABS."""
    out = []
    for i in ids if isinstance(ids, list) else []:
        if isinstance(i, str) and SAFE_ID.fullmatch(i) and i not in out:
            out.append(i)
    return out[:MAX_TABS]


def save_tabs(path: Path, ids, active) -> None:
    """Writes the list atomically (temp file, then replace). Raises OSError when the folder can't be written."""
    path = Path(path)
    tabs = clean_ids(ids)
    data = {"tabs": tabs, "active": active if active in tabs else None}
    path.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock:
        fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)  # a name no other writer shares
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(name, path)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise


def load_tabs(path: Path) -> tuple:
    """(ids, active). A missing, unreadable or malformed file is an empty list: the offer is just not shown."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], None
    if not isinstance(data, dict):
        return [], None
    tabs = clean_ids(data.get("tabs"))
    active = data.get("active")
    return tabs, active if active in tabs else None
