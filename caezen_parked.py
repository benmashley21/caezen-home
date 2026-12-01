"""Parked work for Caezen Home: reads the park-*.md notes that /park writes into each Claude Code project's memory
folder (~/.claude/projects/<project folder>/memory/) and lists them all in one place. Read-only: nothing is written.

The notes are written by hand or by Claude, so every part is read leniently. A missing section is just left empty, "-"
and "—" both split a Waiting on line, and a date may be "1 Dec 2026" or "2026-12-01". A note that cannot be read still
gets a card that says so. park_note_path is the one check for opening a note: only a park-*.md that sits in a
memory folder directly under ~/.claude/projects (never one reached through a link that leaves it).
"""
import re
from datetime import date, datetime
from pathlib import Path

NOTE_MAX = 200 * 1024
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FRONT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
LABEL = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)[ \t]*:?[ \t]*(.*)$|^\s*#{1,6}[ \t]*(.+?)[ \t]*:?[ \t]*()$")
DASHES = re.compile(r"\s[-–—]\s")
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
DATE_TEXT = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})")
SECTIONS = {"state": "state", "decisions": "decisions", "open items": "open_items", "waiting on": "waiting",
            "next step": "next", "next": "next", "where things are": "where"}


def _root(home) -> Path:
    return Path(home) / ".claude" / "projects"


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _is_note(name: str) -> bool:
    low = name.lower()
    return low.startswith("park-") and low.endswith(".md") and len(low) > len("park-.md")


def _note_files(home) -> list:
    """(folder name, file) for every park-*.md in a memory folder under ~/.claude/projects, links that leave it ignored."""
    root = _root(home)
    found = []
    try:
        folders = sorted(root.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return found
    for folder in folders:
        memory = folder / "memory"
        try:
            if not folder.is_dir() or not memory.is_dir() or not _inside(memory, root):
                continue
            entries = sorted(memory.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            continue
        for entry in entries:
            try:
                if _is_note(entry.name) and entry.is_file() and _inside(entry, root):
                    found.append((folder.name, entry))
            except OSError:
                continue
    return found


def park_note_path(path, home):
    """The resolved path when path is a park-*.md in <home>/.claude/projects/<folder>/memory, else None.
    A path with a .. part, a \\\\ prefix (UNC or \\\\?\\ forms) or a NUL is refused."""
    if not isinstance(path, str) or not path.strip() or "\0" in path or path.startswith("\\\\"):
        return None
    if ".." in Path(path).parts:
        return None
    try:
        target = Path(path).resolve(strict=True)
        rel = target.relative_to(_root(home).resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return None
    if len(rel.parts) != 3 or rel.parts[1].lower() != "memory" or not _is_note(target.name) or not target.is_file():
        return None
    return target


def parse_date(text):
    """A date from "1 Dec 2026", "1st December 2026" or "2026-12-01" found anywhere in text, else None."""
    for m in DATE_TEXT.finditer(text or ""):
        try:
            if m.group(1):
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            month = m.group(5)[:3].lower()
            if month in MONTHS:
                return date(int(m.group(6)), MONTHS.index(month) + 1, int(m.group(4)))
        except ValueError:
            continue
    return None


def _show_date(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1].title()} {d.year}"


def _front(text: str) -> tuple:
    m = FRONT.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line[:1].isspace() and key.strip():
            meta.setdefault(key.strip().lower(), value.strip().strip("\"'"))
    return meta, text[m.end():]


def _sections(body: str) -> dict:
    out, current = {}, None
    for line in body.splitlines():
        m = LABEL.match(line)
        if m:
            label = re.sub(r"\(.*?\)", "", m.group(1) or m.group(3) or "").strip(" :").lower()
            current = SECTIONS.get(label, "")  # an unknown heading ends the section before it
            out.setdefault(current, [])
            if m.group(2) and m.group(2).strip():
                out[current].append(m.group(2).strip())
        elif current:
            out[current].append(line.rstrip())
    return {k: "\n".join(v).strip() for k, v in out.items() if k}


def _waiting(text: str) -> list:
    rows = []
    for line in text.splitlines():
        if not BULLET.match(line) and (line[:1].isspace() or not line.strip()):
            continue  # a wrapped line of the bullet above
        line = BULLET.sub("", line).strip(" *_`")
        if not line or line.strip(" .").lower() in ("-", "—", "n/a", "na") or line.lower().startswith(("none", "nothing", "no one", "nobody")):
            continue
        parts = [p.strip(" *_`") for p in DASHES.split(line) if p.strip()]
        who, what, since = parts[0], "", ""
        for p in parts[1:]:
            if not since and re.match(r"since\b", p, re.I):
                since = re.sub(r"^since\s*", "", p, flags=re.I)
            elif not what:
                what = p
        rows.append({"who": who, "what": what, "since": since})
    return rows


def _clean(text: str) -> str:
    return re.sub(r"\s*\n\s*", " ", re.sub(r"[*_`]", "", text)).strip()


def _friendly(folder: str, names) -> str:
    known = (names or {}).get(folder.casefold())
    if known:
        return known
    parts = [p for p in folder.split("-") if p]
    return parts[-1] if parts else folder


def _blank(folder: str, entry: Path, names, error: str = "") -> dict:
    return {"path": str(entry), "folder": folder, "project": _friendly(folder, names), "slug": entry.stem,
            "thread": entry.stem[5:] or entry.stem, "parked": "", "sort": "", "summary": "", "waiting": [],
            "next": "", "state": "", "open_items": "", "error": error}


def _item(folder: str, entry: Path, names) -> dict:
    item = _blank(folder, entry, names)
    try:
        stamp = datetime.fromtimestamp(entry.stat().st_mtime).date()
        with open(entry, "rb") as fh:
            text = fh.read(NOTE_MAX).decode("utf-8-sig")
    except (OSError, ValueError) as exc:  # UnicodeDecodeError is a ValueError
        item["error"] = "Couldn't read this note (it isn't valid UTF-8 text)." if isinstance(exc, ValueError) else "Couldn't read this note."
        return item
    meta, body = _front(text)
    desc = meta.get("description", "")
    sec = _sections(body)
    head = re.split(r"\s[-–—]\s+parked\b", desc, maxsplit=1, flags=re.I)[0].strip()
    if head and head != desc:
        item["thread"] = head
    after = re.search(r"\bparked\b(.*)", desc, re.I)
    when = parse_date(after.group(1)) if after else None
    state_head = re.search(r"\*\*State\s*\(([^)]*)\)", body)
    when = when or (parse_date(state_head.group(1)) if state_head else None)
    item["parked"] = _show_date(when) if when else ""
    item["sort"] = (when or stamp).isoformat()
    item["summary"] = desc
    item["waiting"] = _waiting(sec.get("waiting", ""))
    nxt = _clean(sec.get("next", ""))
    if not nxt:
        m = re.search(r"\bnext:\s*(.+)$", desc, re.I)
        nxt = m.group(1).strip() if m else ""
    item["next"] = nxt
    item["state"] = sec.get("state", "")
    item["open_items"] = sec.get("open_items", "")
    if not meta and not sec:
        item["error"] = "This note isn't in the usual /park shape, so only its file name is shown."
    return item


def collect(home, names=None) -> dict:
    """Every parked note under home's ~/.claude/projects, newest first within each project, plus who is waited on.
    names maps an encoded project folder name (any case) to the Caezen Home project's name."""
    items = []
    for folder, entry in _note_files(home):
        try:
            items.append(_item(folder, entry, names))
        except Exception:  # one odd note must never hide the others
            items.append(_blank(folder, entry, names, "Couldn't read this note."))
    items.sort(key=lambda i: i["sort"], reverse=True)
    items.sort(key=lambda i: i["project"].casefold())
    seen, waiting_on = set(), []
    for item in items:
        for row in item["waiting"]:
            if row["who"].casefold() not in seen:
                seen.add(row["who"].casefold())
                waiting_on.append(row["who"])
    return {"items": items, "waiting_on": waiting_on}
