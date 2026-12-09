"""The People page's notes: one markdown note per person in the people folder (~/.claude/claude-memory/_people, or
CAEZEN_PEOPLE_DIR), in the same format as Claude Code's memory notes, with a MEMORY.md index beside them.
Reading and writing reuse caezen_memory (frontmatter reader) and caezen_memory_write (note text, atomic write, the
index line format), so a note edited here is byte-compatible with one written by Claude.

A note is <slug>.md; its body starts with "# Display Name". Nothing is written outside the people folder: a slug must
match a strict pattern and the file is checked to sit directly in that folder.
"""
import os
import re
from pathlib import Path

from caezen_memory import INDEX_NAME, _read_note
from caezen_memory_write import HEADER, LINK, _atomic_write, _read, note_text
import caezen_people_contact as contact
from caezen_people_structure import ID, PeopleError

NAME_MAX, DESC_MAX, BODY_MAX = 120, 300, 200 * 1024
RESERVED = {"memory"}  # would collide with MEMORY.md on a case-insensitive disk
H1 = re.compile(r"\A\s*#[ \t]+(.+?)[ \t]*(?:\r?\n|\Z)")
WIKI = re.compile(r"\[\[([^\]\n|#]+?)(?:[|#][^\]\n]*)?\]\]")


def people_dir() -> Path:
    env = os.environ.get("CAEZEN_PEOPLE_DIR")
    return Path(env) if env else Path.home() / ".claude" / "claude-memory" / "_people"


def check_slug(slug) -> str:
    text = str(slug or "")
    if not ID.match(text) or text in RESERVED:
        raise PeopleError("That isn't a usable person name.")
    return text


def slug_from(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:60].strip("-")
    if not base or base in RESERVED:
        raise PeopleError("A new person needs a name made of letters or digits.")
    return base


def _path(base: Path, slug: str) -> Path:
    path = Path(base) / f"{check_slug(slug)}.md"
    if path.parent != Path(base):  # belt and braces: the pattern already forbids separators
        raise PeopleError("That isn't a usable person name.")
    return path


def _title(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.split("-"))


def _split(note: dict) -> tuple:
    """(display name, body without its leading # heading)."""
    body = note["body"]
    m = H1.match(body)
    if m:
        return m.group(1).strip(), body[m.end():].lstrip("\r\n")
    fm = note["name"]
    return (fm if fm and fm != note["slug"] else _title(note["slug"])), body.lstrip("\r\n")


def _entries(base: Path) -> list:
    try:
        return sorted((e for e in os.scandir(base) if e.name.endswith(".md") and e.name.lower() != INDEX_NAME.lower() and e.is_file()),
                      key=lambda e: e.name)
    except OSError:
        return []


def list_notes(base=None) -> list:
    out = []
    for entry in _entries(Path(base or people_dir())):
        try:
            mtime = int(entry.stat().st_mtime * 1000)
            note = _read_note(Path(entry.path), mtime)
        except OSError:
            continue
        name, text = _split(note)
        emails, phones = contact.parse(text)
        out.append({"slug": note["slug"], "name": name, "description": note["description"], "type": note["type"],
                    "mtime": mtime, "text": text, "emails": emails, "phones": phones})
    return out


def backlinks(notes: list) -> dict:
    """slug -> sorted slugs of the notes that link to it with [[slug]] (not itself; only notes that exist)."""
    known = {n["slug"] for n in notes}
    out = {}
    for n in notes:
        for target in {m.strip().lower() for m in WIKI.findall(n["text"])}:
            if target in known and target != n["slug"]:
                out.setdefault(target, set()).add(n["slug"])
    return {k: sorted(v) for k, v in out.items()}


def get_note(slug, base=None) -> dict:
    base = Path(base or people_dir())
    path = _path(base, slug)
    if not path.is_file():
        raise PeopleError("That person's note isn't there any more. Refresh and try again.")
    note = _read_note(path, int(path.stat().st_mtime * 1000))
    name, text = _split(note)
    emails, phones = contact.parse(text)
    return {"slug": path.stem, "name": name, "description": note["description"], "type": note["type"],
            "body": contact.strip(text).rstrip("\n"), "emails": emails, "phones": phones, "mtime": note["mtime"]}


def _index_set(base: Path, slug: str, name: str, desc: str) -> None:
    index = base / INDEX_NAME
    lines = _read(index).splitlines() if index.exists() else [HEADER, ""]
    line = f"- [{name}]({slug}.md) — {desc}"
    for i, old in enumerate(lines):
        m = LINK.match(old)
        if m and m.group(2) == f"{slug}.md":
            lines[i] = line
            break
    else:
        lines.append(line)
    _atomic_write(index, "\n".join(lines) + "\n")


def _index_drop(base: Path, slug: str) -> None:
    index = base / INDEX_NAME
    if not index.exists():
        return
    lines = _read(index).splitlines()
    kept = [x for x in lines if not (LINK.match(x) and LINK.match(x).group(2) == f"{slug}.md")]
    if len(kept) != len(lines):
        _atomic_write(index, "\n".join(kept) + "\n")


def save_note(slug, name, description, body, base=None, emails=None, phones=None) -> str:
    """Edits the note called slug, or adds a new one when slug is empty (its name becomes the slug). Returns the slug.
    body is the note text without its Contact section; emails and phones ([{value, label}]) are written back as that
    section. None for either keeps what the note has now."""
    base = Path(base or people_dir())
    name = " ".join(str(name or "").split())
    if not name or len(name) > NAME_MAX:
        raise PeopleError(f"A person needs a name of at most {NAME_MAX} characters.")
    desc = " ".join(str(description or "").split())[:DESC_MAX] or f"Note about {name}"
    body = str(body or "").replace("\r\n", "\n")
    if len(body.encode("utf-8")) > BODY_MAX:
        raise PeopleError("That note is too long to save.")
    body = H1.sub("", body, count=1).strip("\n") if H1.match(body) else body.strip("\n")  # the name field owns the heading
    new = not slug
    slug = slug_from(name) if new else check_slug(slug)
    target = _path(base, slug)
    if new and (target.exists() or any(e.name.lower() == target.name.lower() for e in _entries(base))):
        raise PeopleError(f"There is already a note called {slug}, so nothing was saved.")
    if not new and not target.is_file():
        raise PeopleError("That person's note isn't there any more, so nothing was saved.")
    existing = _read(target) if not new else ""
    old_body = _split(_read_note(target, 0))[1] if not new else ""
    if emails is None and phones is None and contact.parse(body) != ([], []):
        emails, phones = contact.parse(body)  # the caller sent the whole body, section included
    old_emails, old_phones = contact.parse(old_body)
    emails = contact.clean(old_emails if emails is None else emails, "email")
    phones = contact.clean(old_phones if phones is None else phones, "phone")
    body = contact.apply(body, old_body, emails, phones)
    if len(body.encode("utf-8")) > BODY_MAX:
        raise PeopleError("That note is too long to save.")
    type_ = _read_note(target, 0)["type"] if not new else ""
    base.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, note_text(slug, desc, type_ or "reference", f"# {name}\n\n{body}" if body else f"# {name}", existing))
    _index_set(base, slug, name, desc)
    return slug


def delete_note(slug, base=None) -> None:
    base = Path(base or people_dir())
    path = _path(base, slug)
    if not path.is_file():
        raise PeopleError("That person's note isn't there any more, so nothing was changed.")
    os.remove(path)
    _index_drop(base, path.stem)


def stamp(base=None) -> str:
    entries = _entries(Path(base or people_dir()))
    newest = 0
    for e in entries:
        try:
            newest = max(newest, e.stat().st_mtime_ns)
        except OSError:
            pass
    return f"{len(entries)}:{newest}"
