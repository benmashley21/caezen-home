"""Parked to-do items for the Parked page: the open items marked "parked: yes" in every project's todo.md, as cards of
kind "todo" beside the park notes (kind "note"). A done item never counts as parked. Read-only, and as lenient as
caezen_parked: a todo.md that cannot be read is skipped, never a failure for the page. The card's path is
"<todo.md>#<id>", which is unique, and the project is found the way park notes find theirs (the memory folder's name).
"""
import re
from datetime import datetime
from pathlib import Path

from caezen_parked import _blank, _inside, _root, _show_date, arrange, collect, parse_date
from caezen_todo import Doc
from caezen_todo_store import FILE_MAX, TODO_NAME

DASHES = re.compile(r"\s[-–—]\s")


def _waiting(text: str) -> list:
    if not text.strip():
        return []
    parts = DASHES.split(text, maxsplit=1)
    return [{"who": parts[0].strip(), "what": parts[1].strip() if len(parts) > 1 else "", "since": ""}]


def _cards(folder: str, entry: Path, names) -> list:
    try:
        stamp = datetime.fromtimestamp(entry.stat().st_mtime).date()
        with open(entry, "rb") as fh:
            raw = fh.read(FILE_MAX + 1)
        if len(raw) > FILE_MAX:
            return []
        doc = Doc(raw.decode("utf-8"))
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return []
    cards = []
    for item in doc.views():
        if item["done"] or not item["parked"]:
            continue
        card = _blank(folder, entry, names)
        added = parse_date(item["added"])
        card.update({"kind": "todo", "path": f"{entry}#{item['id'] or item['title']}", "slug": "todo", "todo_id": item["id"],
                     "thread": item["title"] or "(no title)", "parked": _show_date(added) if added else "",
                     "sort": (added or stamp).isoformat(), "summary": item["title"], "waiting": _waiting(item["waiting"]),
                     "next": item["next"], "added": item["added"], "from": item["from"], "readonly": item["readonly"]})
        cards.append(card)
    return cards


def todo_cards(home, names=None) -> list:
    """The parked open items of every project under home's ~/.claude/projects."""
    root, found = _root(home), []
    try:
        folders = sorted(root.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return found
    for folder in folders:
        entry = folder / "memory" / TODO_NAME
        try:
            if folder.is_dir() and _inside(folder, root) and entry.is_file() and _inside(entry, folder / "memory"):
                found.extend(_cards(folder.name, entry, names))
        except Exception:  # one odd file must never hide the others
            continue
    return found


def collect_all(home, names=None) -> dict:
    """collect(), with the parked to-do items among the notes."""
    data = collect(home, names)
    return arrange(data["items"] + todo_cards(home, names))
