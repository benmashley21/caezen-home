"""Reads and writes a project's todo.md for Caezen Home. The parse and the changes are in caezen_todo; this module is
the file side, written the way caezen_skill_switch writes a settings file.

Every change re-reads the file inside one module lock, applies the change to that fresh text by item id (so something a
chat wrote since the page loaded is kept), copies the old file to ~/.claude/caezen/backups/todo first, and writes a
unique temp file in the same folder, then os.replace (tried again a few times while another program holds the file).
Just before the replace the file is read once more; if it changed in between, the change is applied again to the new
text. The file is handled as bytes, so line endings and a BOM survive. A file that is not valid UTF-8 is never written.

The first add in a project creates todo.md with its frontmatter and puts one line in the memory folder's MEMORY.md (made
with a "# Memory index" heading when missing); the line is not added a second time. The memory folder may be a junction
into another repo: it is written through, never replaced.
"""
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from caezen_agent_write import _backup_path
from caezen_memory import INDEX_NAME
from caezen_memory_write import HEADER, LINK
from caezen_todo import Doc, TodoError, new_file

TODO_NAME = "todo.md"
INDEX_LINE = "- [todo](todo.md) — this project's to-do list; read it when starting work, change it with /todo"
FILE_MAX = 2 * 1024 * 1024
REPLACE_TRIES = 5
REPLACE_WAIT = 0.1  # seconds between tries when another program holds the file
SETTLE_TRIES = 3
_LOCK = threading.RLock()


def backup_dir(home) -> Path:
    return Path(home) / ".claude" / "caezen" / "backups" / "todo"


def _tag(mem: Path) -> str:
    """The project's folder name (the memory folder's parent), tail and made safe for a backup file name."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", mem.parent.name)[-40:].strip(".-") or "project"


def _hook() -> None:
    """Runs between the last read and the replace; tests change the file here."""


def decode(raw: bytes) -> str:
    """Strict UTF-8 (a BOM is kept as a character, so it survives); anything else is refused."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise TodoError("todo.md isn't valid UTF-8 text, so it was left alone. Open the file to fix it.") from None


def read(mem) -> tuple:
    """(text, exists). A missing file is ("", False). Raises TodoError when it can't be read or is not UTF-8."""
    path = Path(mem) / TODO_NAME
    try:
        with open(path, "rb") as fh:
            raw = fh.read(FILE_MAX + 1)
    except FileNotFoundError:
        return "", False
    except OSError as exc:
        raise TodoError(f"todo.md can't be read ({exc.strerror or exc}).") from None
    if len(raw) > FILE_MAX:
        raise TodoError("todo.md is too big to show here, so it was left alone.")
    return decode(raw), True


def _replace(tmp: str, path: Path) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT)


def _write_bytes(path: Path, data: bytes, expect) -> bool:
    """Writes data over path unless the file is no longer expect (its bytes, or None for missing). False when it moved on."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        _hook()
        try:
            now = path.read_bytes()
        except FileNotFoundError:
            now = None
        if now != expect:
            return False
        _replace(tmp, path)
        return True
    except OSError:
        raise TodoError("Couldn't save the to-do list: the file is in use or read-only. Try again in a moment.") from None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _is_todo_link(target: str) -> bool:
    """True for todo.md written any way a person might: ./todo.md, Todo.md, <todo.md>."""
    name = target.strip().strip("<>").replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    return name.lower() == TODO_NAME


def _add_index_line(mem: Path) -> None:
    """Adds the todo line to MEMORY.md unless a line already links todo.md. Bytes in, bytes out: the rest is untouched."""
    index = mem / INDEX_NAME
    try:
        raw = index.read_bytes()
    except FileNotFoundError:
        raw = None
    text = raw.decode("utf-8") if raw is not None else ""
    if any((m := LINK.match(line)) and _is_todo_link(m.group(2)) for line in text.splitlines()):
        return
    if raw is None:
        data = f"{HEADER}\n\n{INDEX_LINE}\n".encode("utf-8")
    else:
        eol = "\r\n" if "\r\n" in text else "\n"
        data = raw + ((eol if text and not text.endswith("\n") else "") + INDEX_LINE + eol).encode("utf-8")
    if not _write_bytes(index, data, raw):
        _add_index_line(mem)  # something else wrote it meanwhile: look again


def change(mem, home, apply) -> tuple:
    """Applies apply(doc) to a fresh read of mem/todo.md and saves it. Returns (created, saved, warning). The warning is
    "" or says the MEMORY.md line could not be added (the list is saved either way). apply may raise TodoError
    (Gone for an id that has left the file). When the file is missing, apply gets a new one, and creating it adds
    the MEMORY.md line. No change in the text means no write."""
    mem = Path(mem)
    with _LOCK:
        for _ in range(SETTLE_TRIES):
            path = mem / TODO_NAME
            try:
                with open(path, "rb") as fh:
                    raw = fh.read(FILE_MAX + 1)
            except FileNotFoundError:
                raw = None
            except OSError as exc:
                raise TodoError(f"todo.md can't be read ({exc.strerror or exc}).") from None
            if raw is not None and len(raw) > FILE_MAX:
                raise TodoError("todo.md is too big to change here, so it was left alone.")
            text = decode(raw) if raw is not None else new_file()
            doc = Doc(text)
            apply(doc)
            out = doc.render()
            if raw is not None and out == text:
                return False, False, ""
            if raw is not None:
                shutil.copy2(path, _backup_path(backup_dir(home), f"{_tag(mem)}-todo.md"))
            if _write_bytes(path, out.encode("utf-8"), raw):
                warning = ""
                if raw is None:
                    try:
                        _add_index_line(mem)
                    except (OSError, UnicodeDecodeError, TodoError):  # the list is saved; chats find todo.md by name anyway
                        warning = "Couldn't add the line to MEMORY.md (in use or read-only); chats will still find todo.md."
                return raw is None, True, warning
        raise TodoError("The to-do list kept changing while it was being saved. Try again.")
