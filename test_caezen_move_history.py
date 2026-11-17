"""Tests for caezen_move_history: finding a folder's Claude chat history, rewriting cwd lines, migrating it.

Junctions are made with mklink /J, as Windows Terminal and Claude's memory links are. Every path is in a temp folder.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from caezen_memory import encode
from caezen_move_history import HistoryError, chat_count, conflicts, find_matches, migrate, rewrite_line
from caezen_move_paths import Undo

OLD = r"C:\Work\Apps\ZETA_WORK1"
NEW = r"C:\Work\Apps\GRP\ZETA_WORK1"


def _jsonl(*objects) -> str:
    return "".join(json.dumps(o) + "\n" for o in objects)


def _junction(link: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_rewrite_line_changes_only_cwd_values_under_the_moved_folder():
    line = _jsonl({"type": "user", "cwd": OLD + r"\.claude\worktrees\x", "text": "hi"})
    new, changed = rewrite_line(line, [(OLD, NEW)])
    assert changed
    assert json.loads(new)["cwd"] == NEW + r"\.claude\worktrees\x"
    assert json.loads(new)["text"] == "hi"


def test_rewrite_line_is_exact_about_the_folder_boundary_and_case():
    sibling = _jsonl({"cwd": OLD + "-old"})
    assert rewrite_line(sibling, [(OLD, NEW)]) == (sibling, False)
    lower = _jsonl({"cwd": OLD.lower()})
    assert json.loads(rewrite_line(lower, [(OLD, NEW)])[0])["cwd"] == NEW
    other = _jsonl({"type": "x", "note": "cwd is not a key here"})
    assert rewrite_line(other, [(OLD, NEW)]) == (other, False)


def test_find_matches_takes_the_folder_and_its_worktrees_but_not_siblings(short_tmp):
    root = short_tmp / "projects"
    exact = root / encode(OLD)
    worktree = root / encode(OLD + r"\.claude\worktrees\x")
    sibling = root / encode(OLD + "-old")
    unrelated = root / encode(r"C:\Elsewhere")
    for folder, cwd in ((exact, OLD), (worktree, OLD + r"\.claude\worktrees\x"),
                        (sibling, OLD + "-old"), (unrelated, r"C:\Elsewhere")):
        folder.mkdir(parents=True)
        (folder / "s.jsonl").write_text(_jsonl({"cwd": cwd}), encoding="utf-8")
    names = {m.src.name for m in find_matches(root, [(OLD, NEW)])}
    assert names == {exact.name, worktree.name}
    dst = {m.src.name: m.dst.name for m in find_matches(root, [(OLD, NEW)])}
    assert dst[worktree.name] == encode(NEW + r"\.claude\worktrees\x")


def _history(short_tmp: Path) -> tuple:
    root = short_tmp / "projects"
    src = root / encode(OLD)
    (src / "subagents").mkdir(parents=True)
    (src / "session.jsonl").write_text(
        _jsonl({"type": "user", "cwd": OLD}, {"type": "user", "cwd": "C:\\Elsewhere", "text": "keep"},
               {"type": "assistant", "cwd": OLD + "-old"}),
        encoding="utf-8")
    (src / "subagents" / "agent.jsonl").write_text(_jsonl({"cwd": OLD + r"\sub"}), encoding="utf-8")
    (src / "meta.json").write_text('{"ok": true}', encoding="utf-8")
    store = short_tmp / "store"
    store.mkdir()
    (store / "note.md").write_text("memory note", encoding="utf-8")
    _junction(src / "memory", store)
    return root, src, store


def test_migrate_copies_rewrites_and_keeps_the_memory_junction(short_tmp):
    root, src, store = _history(short_tmp)
    original_bytes = (src / "session.jsonl").read_bytes()
    original = original_bytes.splitlines(keepends=True)  # bytes, so CRLF endings are compared as written
    match = find_matches(root, [(OLD, NEW)])[0]
    assert chat_count(match) == 1
    backup = short_tmp / "backup"
    sizes = {}
    undo = Undo()
    assert migrate(match, [(OLD, NEW)], backup, sizes, undo) == 1

    dst = match.dst
    lines = (dst / "session.jsonl").read_bytes().splitlines(keepends=True)
    assert len(lines) == len(original) == 3
    assert json.loads(lines[0])["cwd"] == NEW
    assert lines[1] == original[1]  # untouched lines stay byte-identical
    assert json.loads(lines[2])["cwd"] == OLD + "-old"
    assert json.loads((dst / "subagents" / "agent.jsonl").read_text(encoding="utf-8"))["cwd"] == NEW + r"\sub"
    assert (dst / "meta.json").read_text(encoding="utf-8") == '{"ok": true}'
    assert os.path.isjunction(dst / "memory")
    assert (dst / "memory" / "note.md").read_text(encoding="utf-8") == "memory note"
    assert not src.exists()
    assert (backup / "history" / src.name / "session.jsonl").exists()
    assert sizes[str((src / "session.jsonl")).lower()][0] == len(original_bytes)


def test_undo_restores_the_originals_and_leaves_the_memory_target_alone(short_tmp):
    root, src, store = _history(short_tmp)
    match = find_matches(root, [(OLD, NEW)])[0]
    before = (src / "session.jsonl").read_bytes()
    undo = Undo()
    migrate(match, [(OLD, NEW)], short_tmp / "backup", {}, undo)
    done, problems = undo.run()
    assert problems == []
    assert (src / "session.jsonl").read_bytes() == before
    assert os.path.isjunction(src / "memory")
    assert not match.dst.exists()
    assert (store / "note.md").read_text(encoding="utf-8") == "memory note"


def test_a_destination_with_the_same_file_is_a_conflict(short_tmp):
    root, src, _ = _history(short_tmp)
    match = find_matches(root, [(OLD, NEW)])[0]
    match.dst.mkdir(parents=True)
    (match.dst / "session.jsonl").write_text("{}\n", encoding="utf-8")
    assert "session.jsonl" in conflicts(match)
    with pytest.raises(HistoryError):
        migrate(match, [(OLD, NEW)], short_tmp / "backup", {}, Undo())
    assert (src / "session.jsonl").exists()
