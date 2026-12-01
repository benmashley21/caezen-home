"""Read-only view of Claude Code's per-project memory for Caezen Home.

Claude Code keeps notes for each project folder in ~/.claude/projects/<encoded>/memory/:
MEMORY.md is the index and each other *.md is one note. The encoded name replaces every
character that is not a letter or digit with '-'. Nothing here writes to a memory folder.
A memory folder may be a junction into a git repo, so it is read through, never resolved.
"""
import os
import re
from pathlib import Path

from caezen_data import CLAUDE_PROJECTS

INDEX_NAME = "MEMORY.md"
TODO_NAME = "todo.md"  # the project's to-do list has its own tab, not a place in the notes
MEMORY_DIR = "memory"
BODY_MAX = 200 * 1024
NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
BLOCK_MARKS = {">", "|", ">-", "|-"}
NAME_MAX = 200  # Claude Code keeps a folder name at most this long, then adds a hash of the whole path
BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _hash_suffix(path: str) -> str:
    """Claude Code's 32-bit string hash over the path's UTF-16 code units, as base 36 of its absolute value."""
    units = path.encode("utf-16-le", "surrogatepass")
    h = 0
    for i in range(0, len(units), 2):
        h = (((h << 5) - h) + (units[i] | (units[i + 1] << 8))) & 0xFFFFFFFF
    if h >= 0x80000000:
        h -= 0x100000000  # signed, as the JavaScript | 0 leaves it
    n, out = abs(h), ""
    while True:
        n, r = divmod(n, 36)
        out = BASE36[r] + out
        if n == 0:
            return out


def encode(path) -> str:
    """The name Claude Code gives a project folder under ~/.claude/projects. Each UTF-16 code unit that is not a
    letter or digit becomes '-'; a name over 200 characters is cut to 200 and given '-' and the path's hash."""
    text = str(Path(path))
    name = "".join(ch if ch in NAME_CHARS else "-" for ch in map(chr, _utf16_units(text)))
    if len(name) <= NAME_MAX:
        return name
    return name[:NAME_MAX] + "-" + _hash_suffix(text)


def _utf16_units(text: str):
    units = text.encode("utf-16-le", "surrogatepass")
    return [units[i] | (units[i + 1] << 8) for i in range(0, len(units), 2)]


def _child_names(root) -> list:
    try:
        return [entry.name for entry in os.scandir(root)]
    except OSError:
        return []


def memory_dir_for(path, root=CLAUDE_PROJECTS):
    """The memory folder Claude Code keeps for path, or None. The encoded name may differ in case."""
    if not path:
        return None
    exact = encode(path)
    for name in sorted(_child_names(root), key=lambda n: n != exact):
        if name.casefold() == exact.casefold():
            mem = Path(root) / name / MEMORY_DIR
            if mem.is_dir():
                return mem
    return None


def memory_dir_for_project(path, misc=False, root=CLAUDE_PROJECTS, home=None):
    """Misc has no memory of its own when ad-hoc chats ran from home, so it falls back to home's."""
    own = memory_dir_for(path, root)
    if own is None and misc:
        return memory_dir_for(home if home is not None else Path.home(), root)
    return own


def _inside_root(mem_dir, root) -> bool:
    """Lexical check only: <root>/<one folder>/memory. Junctions are followed when read, not resolved."""
    try:
        rel = Path(mem_dir).relative_to(root)
    except ValueError:
        return False
    return len(rel.parts) == 2 and rel.parts[1] == MEMORY_DIR and ".." not in rel.parts


def _note_entries(base) -> list:
    """Regular *.md files in base, excluding the index and todo.md. Subfolders and other files are ignored."""
    try:
        return [e for e in os.scandir(base) if e.name.endswith(".md") and e.name != INDEX_NAME and e.name.lower() != TODO_NAME and e.is_file()]
    except OSError:
        return []


def summarise(mem_dir, root=CLAUDE_PROJECTS) -> int:
    if mem_dir is None or not _inside_root(mem_dir, root):
        return 0
    return len(_note_entries(Path(mem_dir)))


def _read_capped(path) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(BODY_MAX).decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _frontmatter(text: str) -> tuple:
    """Tolerant reader for the few YAML shapes memory uses. Returns (top-level, metadata, body)."""
    m = FRONTMATTER.match(text)
    if not m:
        return {}, {}, text
    top, meta = {}, {}
    section = block = None  # section: an open "metadata:" block; block: a key whose value is > or |
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if raw[0] in " \t":
            if block is not None:
                top[block] = f"{top[block]} {line}".strip()
            elif section == "metadata" and ":" in line:
                key, _, value = line.partition(":")
                meta.setdefault(key.strip(), _unquote(value.strip()))
            continue
        block = section = None
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            continue
        key, value = key.strip(), value.strip()
        if value in BLOCK_MARKS:
            block = key
            top[key] = ""
        elif value == "":
            section = key
        else:
            top[key] = _unquote(value)
    return top, meta, text[m.end():]


def _read_note(path: Path, mtime_ms: int) -> dict:
    top, meta, body = _frontmatter(_read_capped(path))
    return {
        "file": path.name,
        "slug": path.stem,
        "name": top.get("name") or meta.get("name") or path.stem,
        "description": top.get("description") or meta.get("description") or "",
        "type": (top.get("type") or meta.get("type") or "").strip().lower(),
        "mtime": mtime_ms,
        "body": body,
    }


def load(mem_dir, root=CLAUDE_PROJECTS) -> dict:
    empty = {"dir": "", "index_md": "", "files": []}
    if mem_dir is None or not _inside_root(mem_dir, root) or not Path(mem_dir).is_dir():
        return empty
    base = Path(mem_dir)
    files = []
    for entry in _note_entries(base):
        try:
            mtime_ms = int(entry.stat().st_mtime * 1000)
        except OSError:
            continue
        files.append(_read_note(Path(entry.path), mtime_ms))
    files.sort(key=lambda f: f["mtime"], reverse=True)
    return {"dir": str(base), "index_md": _read_capped(base / INDEX_NAME), "files": files}


def _claude_paths(project_path) -> list:
    if not project_path:
        return []
    base = Path(project_path)
    return [p for p in (base / "CLAUDE.md", base / ".claude" / "CLAUDE.md") if p.is_file()]


def has_claude_md(project_path) -> bool:
    try:
        return bool(_claude_paths(project_path))
    except OSError:
        return False


def claude_md(project_path) -> list:
    try:
        return [{"path": str(p), "text": _read_capped(p)} for p in _claude_paths(project_path)]
    except OSError:
        return []
