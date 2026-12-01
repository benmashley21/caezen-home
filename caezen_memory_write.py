"""Writes Claude Code memory notes for Caezen Home: add, edit, rename and delete one note in a project's memory folder,
and keep MEMORY.md in step. caezen_memory reads these folders; this is the only module that writes to them.

A note is <slug>.md with a frontmatter block in Claude Code's format: name, description and metadata.type. When an
existing note is edited, keys this app does not know are kept as they were. Every write is atomic (a temp file, then
os.replace) and goes through the folder it is given, so a junction into claude-memory is written through, never replaced.
Nothing is written outside <root>/<folder>/memory.
"""
import os
import re
from pathlib import Path

from caezen_memory import FRONTMATTER, INDEX_NAME, MEMORY_DIR, _inside_root, encode

TYPES = ("user", "feedback", "project", "reference")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SLUG_MAX = 60
RESERVED = {"memory", "todo"}  # memory would collide with MEMORY.md on a case-insensitive disk; todo.md is the to-do list
LINK = re.compile(r"^- \[([^\]]*)\]\(([^)]+)\)")
HEADER = "# Memory index"


class MemoryWriteError(Exception):
    """A change was refused before anything was written; the message is user-facing."""


def check_slug(slug) -> str:
    text = str(slug or "")
    if not SLUG.match(text) or len(text) > SLUG_MAX or text in RESERVED:
        raise MemoryWriteError("A name is lowercase letters and digits joined by single hyphens, at most 60 "
                               "characters, and not “memory” or “todo”.")
    return text


def _check_dir(mem_dir, root) -> Path:
    if mem_dir is None or not _inside_root(mem_dir, root):
        raise MemoryWriteError("That memory folder is outside Claude's projects folder, so nothing was changed.")
    mem = Path(mem_dir)
    if not mem.is_dir():
        raise MemoryWriteError("That memory folder isn't there any more, so nothing was changed.")
    return mem


def _fields(description, type_) -> str:
    desc = " ".join(str(description or "").split())
    if not desc:
        raise MemoryWriteError("A note needs a one-line description.")
    if type_ not in TYPES:
        raise MemoryWriteError(f"Type must be one of: {', '.join(TYPES)}.")
    return desc


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


# ----- the note's frontmatter -----


def _entries(block: list) -> list:
    """Top-level keys with the lines under each: an indented or blank line belongs to the key above it."""
    out = []
    for line in block:
        if line and line[0] not in " \t" and ":" in line and not line.startswith("#"):
            out.append([line.split(":", 1)[0].strip(), [line]])
        elif out:
            out[-1][1].append(line)
    return out


def _metadata(lines: list, type_: str) -> list:
    """The metadata block with its type line replaced; any other lines under it are kept."""
    kept = [line for line in lines[1:] if not (line[:1] in (" ", "\t") and line.strip().startswith("type:"))]
    return ["metadata:", f"  type: {type_}", *kept]


def _frontmatter(existing: str, slug: str, description: str, type_: str) -> list:
    match = FRONTMATTER.match(existing or "")
    entries = _entries(match.group(1).splitlines() if match else [])
    out, seen = [], set()
    for key, lines in entries:
        if key == "name":
            out.append((key, [f"name: {slug}"]))
        elif key == "description":
            out.append((key, [f"description: {description}"]))
        elif key == "metadata":
            out.append((key, _metadata(lines, type_)))
        else:
            out.append((key, lines))  # unknown keys are kept exactly as they were
        seen.add(key)
    lead = [(key, [f"{key}: {value}"]) for key, value in (("name", slug), ("description", description))
            if key not in seen]
    if "metadata" not in seen:
        out.append(("metadata", ["metadata:", f"  type: {type_}"]))
    return [line for _, lines in lead + out for line in lines]


def note_text(slug: str, description: str, type_: str, body: str, existing: str = "") -> str:
    fm = _frontmatter(existing, slug, description, type_)
    return "---\n" + "\n".join(fm) + "\n---\n\n" + body.strip("\n") + "\n"


# ----- MEMORY.md -----


def _index_save(mem: Path, old: str, slug: str, description: str) -> None:
    """Updates the line for the note (found by its old file name) in place, or adds one at the end.
    A title that is just the old slug follows a rename; any other title stays. A new line uses the slug."""
    index = mem / INDEX_NAME
    lines = _read(index).splitlines() if index.exists() else [HEADER, ""]
    for i, line in enumerate(lines):
        match = LINK.match(line)
        if match and match.group(2) == f"{old}.md":
            title = slug if match.group(1) == old else match.group(1)
            lines[i] = f"- [{title}]({slug}.md) — {description}"
            break
    else:
        lines.append(f"- [{slug}]({slug}.md) — {description}")
    _atomic_write(index, "\n".join(lines) + "\n")


def _index_remove(mem: Path, slug: str) -> None:
    index = mem / INDEX_NAME
    if not index.exists():
        return
    lines = _read(index).splitlines()
    kept = [line for line in lines if not (LINK.match(line) and LINK.match(line).group(2) == f"{slug}.md")]
    if len(kept) != len(lines):
        _atomic_write(index, "\n".join(kept) + "\n")


# ----- the public writes -----


def save_note(mem_dir, root, *, slug: str, description: str, type_: str, body: str, original: str = None) -> str:
    """Adds a note, or edits the note called original (renaming it when slug differs). Returns the file name."""
    mem = _check_dir(mem_dir, root)
    desc = _fields(description, type_)
    slug = check_slug(slug)
    old = check_slug(original) if original else None
    target = mem / f"{slug}.md"
    if old is None and target.exists():
        raise MemoryWriteError(f"A note called {slug} already exists, so nothing was saved.")
    if old is not None and old != slug and target.exists():
        raise MemoryWriteError(f"A note called {slug} already exists, so nothing was renamed.")
    source = mem / f"{old}.md" if old is not None else None
    if source is not None and not source.is_file():
        raise MemoryWriteError(f"{old} was not found, so nothing was changed.")
    existing = _read(source) if source is not None else ""
    _atomic_write(target, note_text(slug, desc, type_, body, existing))
    if source is not None and old != slug:
        os.remove(source)
    _index_save(mem, old or slug, slug, desc)
    return target.name


def delete_note(mem_dir, root, slug: str) -> None:
    mem = _check_dir(mem_dir, root)
    name = check_slug(slug)
    path = mem / f"{name}.md"
    if not path.is_file():
        raise MemoryWriteError(f"{name} was not found, so nothing was changed.")
    os.remove(path)
    _index_remove(mem, name)


def ensure_memory_dir(project_path, root) -> Path:
    """The project's memory folder, created as a plain folder when it has none yet."""
    if not project_path:
        raise MemoryWriteError("This project has no folder, so it has no memory to add to.")
    mem = Path(root) / encode(project_path) / MEMORY_DIR
    if not _inside_root(mem, root):
        raise MemoryWriteError("That memory folder is outside Claude's projects folder, so nothing was created.")
    mem.mkdir(parents=True, exist_ok=True)
    return mem
