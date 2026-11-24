"""Tests for caezen_move_history: finding a folder's Claude chat history, rewriting cwd lines, migrating it.

Junctions are made with mklink /J, as Windows Terminal and Claude's memory links are. Every path is in a temp folder.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from caezen_memory import encode
from caezen_move_history import HistoryError, HistoryMatch, chat_count, conflicts, find_matches, migrate, rewrite_line
from caezen_move_paths import Undo, long_path, norm_key

OLD = r"C:\Work\Apps\ZETA_WORK1"
NEW = r"C:\Work\Apps\GRP\ZETA_WORK1"
LONG_NEW = "C:\\Work\\Apps\\" + "-".join(["Acorn Farms Horticulture"] * 8)  # encodes to a folder name past 260 characters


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


def test_find_matches_takes_a_memory_only_sub_project_folder_that_a_project_path_encodes_to(short_tmp):
    root = short_tmp / "projects"
    old, new = r"C:\Work\Apps\WLM", r"C:\Work\Apps\GRP\WLM"
    sub = root / encode(old + r"\DELTA")  # holds only a memory junction, no transcripts
    sub.mkdir(parents=True)
    (sub / "memory").mkdir()
    matches = find_matches(root, [(old, new)], [old + r"\DELTA"])
    assert [m.src.name for m in matches] == [sub.name]
    assert matches[0].dst.name == encode(new + r"\DELTA")


def test_memory_only_folder_is_not_matched_without_a_project_path_for_it(short_tmp):
    root = short_tmp / "projects"
    old, new = r"C:\Work\Apps\WLM", r"C:\Work\Apps\GRP\WLM"
    sub = root / encode(old + r"\DELTA")
    sub.mkdir(parents=True)
    (sub / "memory").mkdir()
    assert find_matches(root, [(old, new)]) == []
    assert find_matches(root, [(old, new)], [old + r"\DELTA-v2"]) == []  # encodes to a different name
    assert find_matches(root, [(old, new)], [r"C:\Elsewhere\DELTA"]) == []  # not under the moved folder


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


def test_migrate_copies_rewrites_and_keeps_the_memory_junction(either_tmp):
    short_tmp = either_tmp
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
    assert sizes[norm_key(src / "session.jsonl")][0] == len(original_bytes)  # sizes are keyed by norm_key, however spelled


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


def _text(path) -> str:
    with open(long_path(path), encoding="utf-8") as fh:
        return fh.read()


def test_a_destination_past_260_characters_copies_rewrites_and_undoes_cleanly(short_tmp):
    """LongPathsEnabled is 0 here, so every call on the new folder, its tool-results file and its memory junction
    must use the extended-length form. Without it the copy fails with WinError 3."""
    root = short_tmp / "projects"
    src = root / encode(OLD)
    (src / "subagents").mkdir(parents=True)
    (src / "session.jsonl").write_text(_jsonl({"type": "user", "cwd": OLD, "text": "hi"}), encoding="utf-8")
    (src / "subagents" / "agent.jsonl").write_text(_jsonl({"cwd": OLD + r"\sub"}), encoding="utf-8")
    tool_results = src / "sess-1" / "tool-results"
    tool_results.mkdir(parents=True)
    (tool_results / ("hook-" + "x" * 120 + "-SessionStart.txt")).write_text("tool output", encoding="utf-8")
    store = short_tmp / "store"
    store.mkdir()
    (store / "note.md").write_text("memory note", encoding="utf-8")
    _junction(src / "memory", store)
    original = (src / "session.jsonl").read_bytes()
    deep_name = "hook-" + "x" * 120 + "-SessionStart.txt"

    match = find_matches(root, [(OLD, LONG_NEW)])[0]
    assert len(str(match.dst)) > 260
    undo = Undo()
    assert migrate(match, [(OLD, LONG_NEW)], short_tmp / "backup", {}, undo) == 1

    dst = match.dst
    assert json.loads(_text(dst / "session.jsonl").splitlines()[0])["cwd"] == LONG_NEW
    assert json.loads(_text(dst / "subagents" / "agent.jsonl"))["cwd"] == LONG_NEW + r"\sub"
    assert _text(dst / "sess-1" / "tool-results" / deep_name) == "tool output"
    assert os.path.isjunction(long_path(dst / "memory"))
    assert _text(dst / "memory" / "note.md") == "memory note"
    assert not os.path.exists(long_path(src))
    assert os.path.exists(long_path(short_tmp / "backup" / "history" / src.name / "session.jsonl"))

    done, problems = undo.run()
    assert problems == []
    assert not os.path.exists(long_path(dst))
    with open(long_path(src / "session.jsonl"), "rb") as fh:
        assert fh.read() == original
    assert _text(src / "sess-1" / "tool-results" / deep_name) == "tool output"
    assert os.path.isjunction(src / "memory")
    assert (store / "note.md").read_text(encoding="utf-8") == "memory note"


def test_a_copy_that_fails_midway_is_removed_by_undo_and_a_retry_is_not_blocked(short_tmp, monkeypatch):
    import caezen_move_history as history

    root, src, _ = _history(short_tmp)
    match = find_matches(root, [(OLD, NEW)])[0]
    real_copy = history._copy_jsonl

    def disk_full_on_the_subagent_file(s, d, renames, exact=False):
        if s.name == "agent.jsonl":
            with open(long_path(d), "wb") as fh:
                fh.write(b'{"partial"')  # a torn line, left behind by the failed write
            raise OSError(28, "disk full")
        return real_copy(s, d, renames, exact)

    monkeypatch.setattr(history, "_copy_jsonl", disk_full_on_the_subagent_file)
    undo = Undo()
    with pytest.raises(OSError, match="disk full"):
        migrate(match, [(OLD, NEW)], short_tmp / "backup", {}, undo)
    done, problems = undo.run()
    assert problems == []
    assert not os.path.exists(long_path(match.dst))  # the new encoded folder is gone, partial file and all
    assert conflicts(match) == []
    assert src.is_dir() and (src / "subagents" / "agent.jsonl").exists()

    monkeypatch.setattr(history, "_copy_jsonl", real_copy)
    assert migrate(match, [(OLD, NEW)], short_tmp / "backup2", {}, Undo()) == 1
    assert json.loads((match.dst / "session.jsonl").read_text(encoding="utf-8").splitlines()[0])["cwd"] == NEW


def test_undo_removes_the_copy_only_when_the_original_history_is_put_back(short_tmp, monkeypatch):
    import caezen_move_history as history

    root, src, _ = _history(short_tmp)
    match = find_matches(root, [(OLD, NEW)])[0]
    undo = Undo()
    migrate(match, [(OLD, NEW)], short_tmp / "backup", {}, undo)

    def cannot_rename(a, b):
        raise OSError("the folder is open")

    monkeypatch.setattr(history, "rename_path", cannot_rename)
    done, problems = undo.run()
    assert problems and "put the original chat history back" in problems[0]
    assert match.dst.is_dir()  # the copy stays, because the original is still in the backup


def test_a_junction_whose_target_is_inside_a_moved_folder_points_at_the_new_place(short_tmp):
    root = short_tmp / "projects"
    src = root / encode(OLD)
    src.mkdir(parents=True)
    (src / "session.jsonl").write_text(_jsonl({"cwd": OLD}), encoding="utf-8")
    moved_old = short_tmp / "moved"
    (moved_old / "notes").mkdir(parents=True)
    moved_new = short_tmp / "moved2"
    _junction(src / "linked", moved_old / "notes")
    os.rename(moved_old, moved_new)  # the move renames the folder before the history is migrated
    match = HistoryMatch(src, root / encode(NEW), OLD, NEW)
    migrate(match, [(str(moved_old), str(moved_new))], short_tmp / "backup", {}, Undo())
    from caezen_move_paths import junction_target
    assert junction_target(match.dst / "linked").lower() == str(moved_new / "notes").lower()


def test_what_follows_a_moved_folder_in_a_cwd_keeps_the_spelling_it_was_written_in():
    """Claude Code keys history by the exact text of a path, so only the moved folder's part changes."""
    line = _jsonl({"cwd": OLD.lower() + r"\.Claude\WorkTrees\X"})
    new, changed = rewrite_line(line, [(OLD, NEW)])
    assert changed and json.loads(new)["cwd"] == NEW + r"\.Claude\WorkTrees\X"
    exact, changed = rewrite_line(_jsonl({"cwd": OLD.upper()}), [(OLD, NEW)], exact=True)
    assert changed and json.loads(exact)["cwd"] == NEW
