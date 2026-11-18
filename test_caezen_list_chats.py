"""Tests for scripts/list_chats.py, the helper that lists Claude Code transcripts for Caezen Home.

It runs as a subprocess, the way the app runs it (python -I), over temp folders, with HOME pointed at a temp
profile so the observer skip never reads the real ~/.claude-mem.
"""
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parent / "scripts" / "list_chats.py"

spec = importlib.util.spec_from_file_location("list_chats", HELPER)
list_chats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(list_chats)

WIN_HOME = r"C:\Users\Jane Smith"


def jl(obj) -> str:
    """One transcript line in Claude Code's compact form: the scan's fast path looks for '"type":"user"' exactly."""
    return json.dumps(obj, separators=(",", ":")) + "\n"


def user_line(text, cwd):
    return jl({"type": "user", "cwd": cwd, "message": {"role": "user", "content": text}})


def write_transcript(root: Path, folder: str, sid: str, *lines: str) -> Path:
    path = root / folder / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")
    return path


def run_helper(root: Path, cache: Path, home: Path) -> list:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    done = subprocess.run([sys.executable, "-I", str(HELPER), str(root), str(cache)],
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_chat_with_one_real_prompt_is_listed(tmp_path):
    root, home = tmp_path / "projects", tmp_path / "home"
    write_transcript(root, "C--Users-Jane-Smith", "aaaa1111", user_line("check the tide tables", WIN_HOME))

    rows = run_helper(root, tmp_path / "cache.json", home)

    assert [(r["id"], r["title"], r["msgs"]) for r in rows] == [("aaaa1111", "check the tide tables", 1)]


def test_the_observer_folder_under_claude_mem_is_never_listed(tmp_path):
    home = tmp_path / "home"
    observer = str(home / ".claude-mem" / "observer-sessions")
    assert list_chats.is_observer(observer, str(home))
    assert list_chats.is_observer(str(home / ".claude-mem"), str(home))
    assert not list_chats.is_observer(str(home / ".claude-memory"), str(home))  # a sibling name is not the folder
    assert not list_chats.is_observer(str(home), str(home))
    assert not list_chats.is_observer("", str(home))

    root = tmp_path / "projects"
    write_transcript(root, "observer", "obs00001", user_line("observe this", observer))
    write_transcript(root, "home", "usr00001", user_line("a real chat", str(home)))

    rows = run_helper(root, tmp_path / "cache.json", home)

    assert [r["id"] for r in rows] == ["usr00001"]


def test_a_cache_written_by_the_old_rule_is_scanned_again(tmp_path):
    root, home, cache = tmp_path / "projects", tmp_path / "home", tmp_path / "cache.json"
    path = write_transcript(root, "C--Users-Jane-Smith", "bbbb2222", user_line("single prompt", WIN_HOME))
    st = path.stat()
    old = {str(path): {"key": f"{st.st_size}:{int(st.st_mtime)}",
                       "data": {"title": "", "msgs": 0, "cwd": ""}}}  # what the old scan stored
    cache.write_text(json.dumps(old), encoding="utf-8")

    rows = run_helper(root, cache, home)

    assert [r["id"] for r in rows] == ["bbbb2222"]
    assert rows[0]["title"] == "single prompt"


def test_title_order_is_custom_then_ai_then_first_prompt(tmp_path):
    root, home = tmp_path / "projects", tmp_path / "home"
    write_transcript(root, "p", "cccc3333",
                     user_line("first words", "C:\\x"),
                     jl({"type": "ai-title", "aiTitle": "AI name"}),
                     jl({"type": "custom-title", "customTitle": "Custom name"}))
    write_transcript(root, "p", "dddd4444",
                     user_line("first words", "C:\\x"),
                     jl({"type": "ai-title", "aiTitle": "AI name"}))

    rows = {r["id"]: r["title"] for r in run_helper(root, tmp_path / "cache.json", home)}

    assert rows == {"cccc3333": "Custom name", "dddd4444": "AI name"}


def test_a_transcript_with_no_real_prompt_is_still_reported_with_no_title(tmp_path):
    root, home = tmp_path / "projects", tmp_path / "home"
    command_only = jl({"type": "user", "message": {"role": "user", "content": "<command-name>/clear</command-name>"}})
    write_transcript(root, "p", "eeee5555", command_only)

    rows = run_helper(root, tmp_path / "cache.json", home)

    assert [(r["id"], r["title"], r["msgs"]) for r in rows] == [("eeee5555", "", 0)]


def ms(iso: str) -> int:
    return round(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def test_last_active_is_the_last_message_timestamp_not_the_file_mtime(tmp_path):
    # A relocation rewrites the file, so its mtime says nothing about when the chat was last used.
    root, home = tmp_path / "projects", tmp_path / "home"
    path = write_transcript(root, "p", "ffff6666",
                            jl({"type": "user", "timestamp": "2026-11-10T09:00:00.000Z", "cwd": "C:\\x",
                                "message": {"role": "user", "content": "hello there"}}),
                            jl({"type": "assistant", "timestamp": "2026-11-10T09:05:30.500Z",
                                "message": {"role": "assistant", "content": "hi"}}),
                            jl({"type": "last-prompt", "lastPrompt": "hi"}))  # no timestamp: skipped
    os.utime(path, (1_790_000_000, 1_790_000_000))

    rows = run_helper(root, tmp_path / "cache.json", home)

    assert rows[0]["mtime"] == ms("2026-11-10T09:05:30.500Z")


def test_a_transcript_with_no_timestamp_falls_back_to_the_file_mtime(tmp_path):
    root, home = tmp_path / "projects", tmp_path / "home"
    path = write_transcript(root, "p", "gggg7777", user_line("no stamps here", "C:\\x"))
    os.utime(path, (1_700_000_000, 1_700_000_000))

    rows = run_helper(root, tmp_path / "cache.json", home)

    assert rows[0]["mtime"] == 1_700_000_000_000


def test_a_cache_from_before_the_timestamp_rule_is_read_again(tmp_path):
    root, home, cache = tmp_path / "projects", tmp_path / "home", tmp_path / "cache.json"
    path = write_transcript(root, "p", "hhhh8888",
                            jl({"type": "user", "timestamp": "2026-11-12T08:00:00.000Z", "cwd": "C:\\x",
                                "message": {"role": "user", "content": "stamped"}}))
    os.utime(path, (1_790_000_000, 1_790_000_000))
    st = path.stat()
    old_key = f"2:{st.st_size}:{int(st.st_mtime)}"  # the version-2 cache key, which has no stamp
    cache.write_text(json.dumps({str(path): {"key": old_key, "data": {"title": "stamped", "msgs": 1, "cwd": "C:\\x"}}}),
                     encoding="utf-8")

    rows = run_helper(root, cache, home)

    assert rows[0]["mtime"] == ms("2026-11-12T08:00:00.000Z")
