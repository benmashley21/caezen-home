"""Claude Code chat history for a moved folder: find it, copy it under the new encoded name, retire the originals.

Claude Code keeps a folder's chats in ~/.claude/projects/<encoded path>/, where every non-alphanumeric character
becomes '-'. A worktree under <folder>\\.claude\\worktrees has its own encoded name that starts with the folder's,
so those are matched by a recorded cwd inside the folder. The copy rewrites only "cwd" values under a moved folder
and copies every other line byte for byte. Memory junctions are recreated, never copied through.

Every filesystem call goes through long_path, because an encoded folder name repeats the whole project path and
can run past the 260-character limit. Paths kept in memory, shown or stored stay plain.
"""
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from caezen_memory import encode
from caezen_move_paths import clean, junction_target, long_path, make_dirs, make_junction, map_under, norm_key, rename_path, same_or_under

CWD_VALUE = re.compile(r'("cwd"\s*:\s*")((?:[^"\\]|\\.)*)(")')
PROBE_LINES = 2000  # how far into a transcript to look for a cwd when a folder name only starts the same
PROBE_FILES = 20


class HistoryError(Exception):
    """Chat history for a folder could not be moved; the message is user-facing."""


@dataclass(frozen=True)
class HistoryMatch:
    src: Path   # the encoded folder as it is now
    dst: Path   # where its copy goes
    old: str    # the moved folder this history belongs to
    new: str


def _map_exact(value: str, renames) -> str:
    """value, moved only when it is exactly one of the old folders (case-insensitive). A folder below it is not moved."""
    for old, new in renames:
        if clean(value).lower() == clean(old).lower():
            return clean(new)
    return value


def rewrite_line(text: str, renames, exact: bool = False) -> tuple:
    """(line, changed). Only "cwd" string values under a moved folder change; the rest of the line is kept.
    With exact=True a value changes only when it equals an old folder, so a folder below it is left alone."""
    changed = False
    mapping = _map_exact if exact else map_under

    def repl(match):
        nonlocal changed
        try:
            value = json.loads('"' + match.group(2) + '"')
        except ValueError:
            return match.group(0)
        mapped = mapping(value, renames)
        if mapped == value:
            return match.group(0)
        changed = True
        return match.group(1) + json.dumps(mapped, ensure_ascii=False)[1:-1] + match.group(3)

    return CWD_VALUE.sub(repl, text), changed


def _transcripts(folder: Path) -> list:
    """The .jsonl files directly in folder, sorted."""
    return sorted(folder / e.name for e in os.scandir(long_path(folder))
                  if e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False))


def _cwd_under(folder: Path, old: str) -> bool:
    """True when a transcript in folder records a cwd at or below old. Looks at the start of each transcript."""
    needle = json.dumps(clean(old))[1:-1].lower()  # the path as JSON writes it, with doubled backslashes
    for jsonl in _transcripts(folder)[:PROBE_FILES]:
        with open(long_path(jsonl), "rb") as fh:
            for number, raw in enumerate(fh):
                if number >= PROBE_LINES:
                    break
                low = raw.decode("utf-8", "replace").lower()
                at = low.find(needle)
                while at != -1:
                    after = low[at + len(needle): at + len(needle) + 2]
                    if after.startswith('"') or after.startswith("\\\\"):  # end of the path, or a folder below it
                        return True
                    at = low.find(needle, at + 1)
    return False


def _is_sub_project_folder(folder: Path, name: str, old: str, project_paths) -> bool:
    """True for a folder with no transcripts (say, only a memory junction) that a project under old encodes to exactly."""
    if _transcripts(folder):
        return False
    return any(p and same_or_under(p, old) and encode(clean(p)).lower() == name.lower() for p in project_paths)


def find_matches(root, renames, project_paths=()) -> list:
    """Encoded folders under root that hold the history of a moved folder, or of a worktree or sub-project inside one.

    project_paths are the folders of the known projects. A memory-only sub-project has no transcripts to match by
    cwd, so its folder is matched by a project path under the moved folder that encodes to the same name.
    """
    root = Path(root)
    if not os.path.isdir(long_path(root)):
        return []
    names = sorted(e.name for e in os.scandir(long_path(root)) if e.is_dir(follow_symlinks=False))
    found, seen = [], set()
    for old, new in renames:
        enc_old = encode(clean(old))
        for name in names:
            if name.lower() == enc_old.lower():
                suffix = ""
            elif name.lower().startswith(enc_old.lower() + "-") and (
                    _cwd_under(root / name, old) or _is_sub_project_folder(root / name, name, old, project_paths)):
                suffix = name[len(enc_old):]
            else:
                continue
            src = root / name
            if norm_key(src) in seen:
                continue
            seen.add(norm_key(src))
            found.append(HistoryMatch(src, root / (encode(clean(new)) + suffix), clean(old), clean(new)))
    return found


def chat_count(match: HistoryMatch) -> int:
    return sum(1 for e in os.scandir(long_path(match.src)) if e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False))


def _walk(base: Path, rel: Path = Path()):
    """(relative path, kind) for everything under base. Junctions are reported, never entered."""
    for entry in os.scandir(long_path(base / rel)):
        here = rel / entry.name
        if os.path.isjunction(long_path(entry.path)):
            yield here, "junction"
        elif entry.is_dir(follow_symlinks=False):
            yield here, "dir"
            yield from _walk(base, here)
        else:
            yield here, "file"


def conflicts(match: HistoryMatch) -> list:
    """Relative names that would collide with something already in the destination."""
    if not os.path.exists(long_path(match.dst)):
        return []
    return [str(rel) for rel, kind in _walk(match.src)
            if kind != "dir" and os.path.exists(long_path(match.dst / rel))]


def _copy_jsonl(src: Path, dst: Path, renames, exact: bool = False) -> None:
    count = 0
    with open(long_path(src), "rb") as fin, open(long_path(dst), "wb") as fout:
        for raw in fin:
            count += 1
            text, did = rewrite_line(raw.decode("utf-8", "surrogateescape"), renames, exact)
            if did:
                try:
                    json.loads(text)
                except ValueError as exc:
                    raise HistoryError(f"a rewritten line in {src.name} no longer parses: {exc}") from exc
            fout.write(text.encode("utf-8", "surrogateescape"))
    with open(long_path(dst), "rb") as fh:
        written = sum(1 for _ in fh)
    if written != count:
        raise HistoryError(f"{src.name} came out with {written} lines, not {count}")


def _copy_tree(src: Path, dst: Path, renames, created: list, sizes: dict, exact: bool = False) -> None:
    """Copies src into dst. Each destination is recorded in created before it is written, so a copy that fails
    part-way (a torn file included) is still removed by the undo."""
    for entry in os.scandir(long_path(src)):
        s, d = src / entry.name, dst / entry.name
        if os.path.isjunction(long_path(s)):
            created.append(d)
            make_junction(d, map_under(junction_target(s), renames))  # a target inside a moved folder moves with it
        elif entry.is_dir(follow_symlinks=False):
            if not os.path.exists(long_path(d)):
                created.append(d)
                os.mkdir(long_path(d))
            _copy_tree(s, d, renames, created, sizes, exact)
        elif entry.name.endswith(".jsonl"):
            created.append(d)
            _copy_jsonl(s, d, renames, exact)
            sizes[norm_key(s)] = (os.stat(long_path(s)).st_size, os.stat(long_path(d)).st_size, d)
        else:
            created.append(d)
            shutil.copy2(long_path(s), long_path(d))


def _undo_created(created: list) -> None:
    for path in reversed(created):
        p = long_path(path)
        if os.path.isjunction(p) or os.path.isdir(p):
            os.rmdir(p)  # a junction is unlinked, not followed; a folder must already be empty
        elif os.path.exists(p):
            os.unlink(p)


def migrate(match: HistoryMatch, renames, backup_dir, sizes: dict, undo) -> int:
    """Copies one encoded folder to its new name, then moves the original into backup_dir. Returns its chat count.

    sizes gets (old size, new size, new path) for every transcript, keyed by norm_key of the old path, so a
    background chat's read offset can follow the rewrite. Each step adds its own undo to `undo`.
    """
    clashes = conflicts(match)
    if clashes:
        raise HistoryError(f"Claude chat history for {match.new} already has {', '.join(clashes)}, so nothing was moved")
    created: list = []
    kept = Path(backup_dir) / "history" / match.src.name
    moved_aside = {"done": False}

    def undo_history() -> None:
        # The copy goes only after the original is back. If the put-back fails, the copy stays and the original
        # is still in the backup folder, so nothing is lost.
        if moved_aside["done"]:
            rename_path(kept, match.src)
        _undo_created(created)

    undo.add(f"put the original chat history back at {match.src.name} and remove its copy", undo_history)
    if not os.path.exists(long_path(match.dst)):
        created.append(match.dst)
        os.mkdir(long_path(match.dst))
    _copy_tree(match.src, match.dst, renames, created, sizes)
    chats = chat_count(match)
    make_dirs(kept.parent)
    rename_path(match.src, kept)
    moved_aside["done"] = True
    return chats
