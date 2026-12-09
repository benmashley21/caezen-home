"""The People page's notes: one markdown note per person in the people folder (~/.claude/claude-memory/_people, or
CAEZEN_PEOPLE_DIR), in the same format as Claude Code's memory notes, with a MEMORY.md index beside them.
Reading and writing reuse caezen_memory (frontmatter reader) and caezen_memory_write (note text, index header), so a note
edited here is compatible with one written by Claude.

A note is <slug>.md; its body starts with "# Display Name". Nothing is written outside the people folder: a slug must
fully match a strict pattern and the file is checked to sit directly in that folder.

Safety rules: a note is edited only if it is within the size limit and valid UTF-8 (else it is shown read-only and a save
is refused, so nothing is truncated or garbled). get_note hands out a version (a hash of the file); a save or delete that
carries a version is refused if the file has changed since ("changed elsewhere"). Line endings (CRLF or LF) are kept as
the file had them. Writes use unique temp files under one lock. The index is matched on its (slug.md) link target only.
"""
import hashlib
import os
import re
from pathlib import Path

import caezen_people_contact as contact
import caezen_people_structure as structure
from caezen_memory import FRONTMATTER, INDEX_NAME, _frontmatter
from caezen_memory_write import HEADER, note_text
from caezen_people_structure import ID, LOCK, RESERVED, ConflictError, PartialError, PeopleError, slugify, write_bytes

NAME_MAX, DESC_MAX, BODY_MAX = 120, 300, 200 * 1024
H1 = re.compile(r"\A\s*#[ \t]+(.+?)[ \t]*(?:\n|\Z)")
WIKI = re.compile(r"\[\[([^\]\n|#]+?)(?:[|#][^\]\n]*)?\]\]")
TOO_BIG = "This note is too large to edit here, so it is read-only. Open the file in an editor to change it."
ODD_TEXT = "This note isn't plain UTF-8 text, so it is read-only here. Open the file in an editor to change it."
CHANGED = "This note changed elsewhere — reload to see the new version."


def people_dir() -> Path:
    env = os.environ.get("CAEZEN_PEOPLE_DIR")
    return Path(env) if env else Path.home() / ".claude" / "claude-memory" / "_people"


def check_slug(slug) -> str:
    text = str(slug or "")
    if not ID.fullmatch(text) or text in RESERVED:
        raise PeopleError("That isn't a usable person name.")
    return text


def slug_from(name: str) -> str:
    base = slugify(name)
    if not base or base in RESERVED:
        raise PeopleError("A new person's name needs some letters or numbers that can go in a file name (accented letters "
                          "are fine; other alphabets can't be used yet).")
    return base


def _path(base: Path, slug: str) -> Path:
    path = Path(base) / f"{check_slug(slug)}.md"
    if path.parent != Path(base):
        raise PeopleError("That isn't a usable person name.")
    return path


def _title(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.split("-"))


def _version(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()[:20]


def _eol(raw: bytes) -> str:
    return "\r\n" if b"\r\n" in raw and raw.count(b"\r\n") * 2 >= raw.count(b"\n") else "\n"


def _view(path: Path) -> tuple:
    """(text with \\n line ends, why it is read-only or "", version) — tolerant, for showing a note."""
    with open(path, "rb") as fh:
        raw = fh.read(BODY_MAX + 1)
    why = TOO_BIG if len(raw) > BODY_MAX else ""
    try:
        text = raw[:BODY_MAX].decode("utf-8-sig")
    except UnicodeDecodeError:
        text, why = raw[:BODY_MAX].decode("utf-8-sig", errors="replace"), why or ODD_TEXT
    return text.replace("\r\n", "\n"), why, _version(raw)


def _for_edit(path: Path) -> tuple:
    """(text, eol, version) read whole and strictly; refuses a note that is too big or not UTF-8."""
    raw = path.read_bytes()
    if len(raw) > BODY_MAX:
        raise PeopleError(TOO_BIG)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PeopleError(ODD_TEXT) from None
    return text.replace("\r\n", "\n"), _eol(raw), _version(raw)


def _parse(text: str, slug: str) -> dict:
    top, meta, body = _frontmatter(text)
    m = H1.match(body)
    fm = top.get("name") or meta.get("name") or ""
    name, rest = (m.group(1).strip(), body[m.end():].lstrip("\n")) if m else ((fm if fm and fm != slug else _title(slug)), body.lstrip("\n"))
    return {"slug": slug, "name": name, "description": top.get("description") or meta.get("description") or "",
            "type": (top.get("type") or meta.get("type") or "").strip().lower(), "text": rest}


def _entries(base: Path) -> list:
    try:
        return sorted((e for e in os.scandir(base) if e.name.endswith(".md") and e.name.lower() != INDEX_NAME.lower() and e.is_file()
                       and ID.fullmatch(e.name[:-3]) and e.name[:-3] not in RESERVED), key=lambda e: e.name)
    except OSError:
        return []


def list_notes(base=None) -> list:
    out = []
    for entry in _entries(Path(base or people_dir())):
        try:
            mtime = int(entry.stat().st_mtime * 1000)
            text, why, _ = _view(Path(entry.path))
        except OSError:
            continue
        note = _parse(text, entry.name[:-3])
        emails, phones = contact.parse(note["text"])
        out.append({**note, "mtime": mtime, "emails": emails, "phones": phones, "readonly": why})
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
    text, why, version = _view(path)
    note = _parse(text, path.stem)
    emails, phones = contact.parse(note["text"])
    return {"slug": path.stem, "name": note["name"], "description": note["description"], "type": note["type"],
            "body": contact.strip(note["text"]).rstrip("\n"), "emails": emails, "phones": phones,
            "mtime": int(path.stat().st_mtime * 1000), "version": version, "readonly": why}


# ----- MEMORY.md: lines are found by their (slug.md) target, never by their title -----


def _read_index(index: Path) -> tuple:
    raw = index.read_bytes()
    return raw.decode("utf-8-sig").replace("\r\n", "\n").split("\n"), _eol(raw)


def _write_text(path: Path, text: str, eol: str) -> None:
    write_bytes(path, text.replace("\n", eol).encode("utf-8"))


def _same_slug(slug: str):
    return re.compile(r"\]\(" + re.escape(slug) + r"\.md\)|\[\[" + re.escape(slug) + r"\]\]")


def _index_set(base: Path, slug: str, name: str, desc: str) -> None:
    index = base / INDEX_NAME
    lines, eol = _read_index(index) if index.exists() else ([HEADER, "", ""], "\n")
    title = re.sub(r"[\[\]]", "", name).strip() or slug
    line = f"- [{title}]({slug}.md) — {desc}"
    same, out, done = _same_slug(slug), [], False
    for old in lines:
        if same.search(old):
            if not done:
                out.append(line)
                done = True
            continue  # any second line for the same person goes
        out.append(old)
    if not done:
        out.insert(len(out) - 1, line) if out and out[-1] == "" else out.extend([line, ""])
    _write_text(index, "\n".join(out), eol)


def _index_drop(base: Path, slug: str) -> None:
    index = base / INDEX_NAME
    if not index.exists():
        return
    lines, eol = _read_index(index)
    same = _same_slug(slug)
    kept = [x for x in lines if not same.search(x)]
    if len(kept) != len(lines):
        _write_text(index, "\n".join(kept), eol)


# ----- the public writes -----


def _own_heading(body: str, name: str) -> str:
    """The body, minus a first line that is exactly the note's own heading (a pasted whole note); any other # line is content."""
    m = H1.match(body)
    return body[m.end():] if m and m.group(1).strip() == name else body


def save_note(slug, name, description, body, base=None, emails=None, phones=None, version=None) -> str:
    """Edits the note called slug, or adds a new one when slug is empty (its name becomes the slug). Returns the slug.
    body is the note text without its Contact section; emails and phones ([{value, label}]) are written back as that
    section (None for either keeps what the note has). version, from get_note, makes a changed file refuse the save."""
    base = Path(base or people_dir())
    name = " ".join(str(name or "").split())
    if not name or len(name) > NAME_MAX:
        raise PeopleError(f"A person needs a name of at most {NAME_MAX} characters.")
    desc = " ".join(str(description or "").split())[:DESC_MAX] or f"Note about {name}"
    body = _own_heading(str(body or "").replace("\r\n", "\n"), name).strip("\n")
    new = not slug
    slug = slug_from(name) if new else check_slug(slug)
    target = _path(base, slug)
    with LOCK:
        if new:
            if target.exists() or any(e.name.lower() == target.name.lower() for e in _entries(base)):
                raise PeopleError(f"There is already a note called {slug}, so nothing was saved.")
            existing, eol, type_, old_body = "", "\n", "", ""
        else:
            if not target.is_file():
                raise PeopleError("That person's note isn't there any more, so nothing was saved.")
            existing, eol, current = _for_edit(target)
            if version and version != current:
                raise ConflictError(CHANGED)
            old = _parse(existing, slug)
            type_, old_body = old["type"], old["text"]
        if emails is None and phones is None and contact.parse(body) != ([], []):
            emails, phones = contact.parse(body)  # the caller sent the whole body, section included
        old_emails, old_phones = contact.parse(old_body)
        emails = contact.clean(old_emails if emails is None else emails, "email")
        phones = contact.clean(old_phones if phones is None else phones, "phone")
        body = contact.apply(body, old_body, emails, phones)
        if len(body.encode("utf-8")) > BODY_MAX:
            raise PeopleError("That note is too long to save.")
        text = note_text(slug, desc, type_ or "reference", f"# {name}\n\n{body}" if body else f"# {name}", existing)
        fm = FRONTMATTER.match(existing)
        keep = re.search(r"^name:.*$", fm.group(1), re.M) if fm else None
        if keep:  # an existing name: line stays exactly as it was
            text = re.sub(r"^name:.*$", lambda _: keep.group(0), text, count=1, flags=re.M)
        base.mkdir(parents=True, exist_ok=True)
        _write_text(target, text, eol)
        try:
            _index_set(base, slug, name, desc)
        except Exception as exc:
            raise PartialError(f"The note was saved, but MEMORY.md couldn't be updated ({exc}). Fix the index by hand or save again.", slug) from exc
    return slug


def delete_note(slug, base=None, version=None, spath=None) -> None:
    """Removes the note, its index line and its placement together: each step is undone if a later one fails, and the
    message says exactly what happened."""
    base = Path(base or people_dir())
    path = _path(base, slug)
    index = base / INDEX_NAME
    with LOCK:
        if not path.is_file():
            raise PeopleError("That person's note isn't there any more, so nothing was changed.")
        if version and version != _version(path.read_bytes()):
            raise ConflictError(CHANGED)
        snaps = [(index, structure.snapshot(index)), (Path(spath or structure.structure_path()), structure.snapshot(spath))]
        try:
            _index_drop(base, path.stem)
            structure.forget_person(path.stem, spath)
        except Exception as exc:
            _undo(snaps)
            raise PeopleError(f"Nothing was deleted: the index or the company structure couldn't be updated ({exc}).") from exc
        try:
            os.remove(path)
        except OSError as exc:
            _undo(snaps)
            raise PeopleError(f"The note couldn't be deleted ({exc.strerror or exc}), so nothing was changed.") from exc


def _undo(snaps) -> None:
    for path, data in snaps:
        try:
            structure.restore(path, data)
        except Exception:
            pass


def stamp(base=None) -> str:
    entries = _entries(Path(base or people_dir()))
    newest = 0
    for e in entries:
        try:
            newest = max(newest, e.stat().st_mtime_ns)
        except OSError:
            pass
    return f"{len(entries)}:{newest}"
