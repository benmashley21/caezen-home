"""Tests for caezen_format, the early warning for Claude Code changing its chat file format.

Fixtures in fixtures/chat_format/today are small invented transcripts in today's format (Claude Code 2.1.330).
Variants are made by rewriting a copy in a temp folder, never the fixtures and never the real ~/.claude.
"""
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import caezen_format as cf
from caezen_app import Api

HERE = Path(__file__).resolve().parent
TODAY = HERE / "fixtures" / "chat_format" / "today"
NOW = 1_800_000_000.0
DAY = 86400


class Run:
    """A fake `claude --version`."""

    def __init__(self, version="2.1.330", fail=False):
        self.version, self.fail, self.calls = version, fail, 0

    def __call__(self, argv, **kw):
        self.calls += 1
        if self.fail:
            raise FileNotFoundError("claude")
        return subprocess.CompletedProcess(argv, 0, stdout=f"{self.version} (Claude Code)\n", stderr="")


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def root(short_tmp):
    """A writable copy of today's fixtures, with every file's mtime set to 'now' (so it counts as recent)."""
    dest = short_tmp / "projects"
    shutil.copytree(TODAY, dest)
    touch_all(dest, NOW)
    return dest


def touch_all(folder, when):
    for p in Path(folder).rglob("*.jsonl"):
        os.utime(p, (when, when))


def rewrite(folder, fn):
    """Applies fn(entry dict) -> entry dict to every line of every transcript under folder."""
    for p in Path(folder).rglob("*.jsonl"):
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            out.append(json.dumps(fn(json.loads(line)), separators=(",", ":")))
        p.write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")
    touch_all(folder, NOW)


def rename_key(old, new):
    def fn(entry):
        return {(new if k == old else k): v for k, v in entry.items()}
    return fn


def check(folder, run=None):
    return cf.FormatCheck(folder, Path(folder).parent / "format-check.json", run=run or Run(), clock=Clock())


# ----- today's format -----


def test_today_format_is_ok_and_every_chat_is_listed(root):
    found = cf.run_check(str(root), NOW)
    assert (found["files"], found["parsed"], found["failed"], found["ignored"]) == (6, 3, 0, 3)
    assert cf.derive(found, "2.1.330") == ("ok", "")
    assert found["transcript_version"] == "2.1.330"
    # The check agrees with the real reader: it lists exactly the chats the check calls parsed.
    spec = importlib.util.spec_from_file_location("lc", HERE / "scripts" / "list_chats.py")
    lc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lc)
    listed = [p for p in root.glob("*/*.jsonl") if lc.scan(str(p))["msgs"] >= 1]
    assert len(listed) == found["parsed"]


def test_status_for_today_format_has_no_notice(root):
    st = check(root).status()
    assert st["status"] == "ok" and st["headline"] == "" and st["version"] == "2.1.330" and not st["dismissed"]


def test_empty_or_missing_folder_is_ok(short_tmp):
    for folder in (short_tmp / "nothing-here", short_tmp):
        found = cf.run_check(str(folder), NOW)
        assert found["files"] == 0 and cf.derive(found, "2.1.330")[0] == "ok"


# ----- a changed format -----


def test_prompts_stored_under_a_new_type_is_broken(root):
    rewrite(root, lambda e: dict(e, type="human") if e.get("type") == "user" else e)
    found = cf.run_check(str(root), NOW)
    status, headline = cf.derive(found, "2.1.330")
    assert status == "broken"
    assert headline == "Claude Code 2.1.330 changed its chat files: 4 of 4 chats couldn't be read, so they're missing here."
    assert found["examples"][0]["reason"] == cf.ORPHAN_REASON


def test_renamed_message_content_is_broken_with_that_reason(root):
    def fn(e):
        if e.get("type") == "user":
            e["message"] = {"role": "user", "text": (e["message"] or {}).get("content")}
        return e
    rewrite(root, fn)
    found = cf.run_check(str(root), NOW)
    assert cf.derive(found, "2.1.331")[0] == "broken"
    assert "message.content" in found["examples"][0]["reason"]


def test_entries_without_a_type_field_fail(root):
    rewrite(root, rename_key("type", "kind"))
    found = cf.run_check(str(root), NOW)
    assert found["failed"] == 5 and "'type'" in found["examples"][0]["reason"]


@pytest.mark.parametrize("old, label", [("timestamp", "timestamp"), ("cwd", "folder (cwd)"), ("sessionId", "session id")])
def test_a_relied_on_field_missing_everywhere_is_a_warning(root, old, label):
    rewrite(root, rename_key(old, old + "X"))
    found = cf.run_check(str(root), NOW)
    status, headline = cf.derive(found, "2.1.330")
    assert status == "warning" and found["gaps"] == [old]
    assert label in headline and "may have changed" in headline


def test_no_titles_anywhere_is_a_warning_only_with_enough_chats(root):
    def strip_titles(e):
        return {k: v for k, v in e.items() if k not in ("aiTitle", "customTitle", "summary")}
    rewrite(root, strip_titles)
    assert cf.run_check(str(root), NOW)["gaps"] == []  # three chats: too few to say
    for i in range(3):
        shutil.copy(next(root.glob("*/1111*.jsonl")), root / "C--Work-demo" / f"extra-{i}.jsonl")
    assert cf.run_check(str(root), NOW)["gaps"] == ["title"]


def test_one_recent_unreadable_chat_is_a_warning_not_broken(root):
    (root / "C--Work-demo" / "77777777-gggg-4ggg-8ggg-000000000007.jsonl").write_text("{{{ not json\n\x00\x01\n")
    touch_all(root, NOW)
    found = cf.run_check(str(root), NOW)
    status, headline = cf.derive(found, "2.1.330")
    assert (status, found["failed"], found["recent_failed"]) == ("warning", 1, 1)
    assert "1 recent chat couldn't be read" in headline


def test_an_old_unreadable_file_alone_stays_ok(root):
    bad = root / "C--Work-demo" / "88888888-hhhh-4hhh-8hhh-000000000008.jsonl"
    bad.write_text("garbage\n")
    os.utime(bad, (NOW - 30 * DAY, NOW - 30 * DAY))
    found = cf.run_check(str(root), NOW)
    assert found["failed"] == 1 and found["recent_failed"] == 0 and cf.derive(found, "2.1.330")[0] == "ok"


def test_garbage_lines_are_counted_and_do_not_crash(root):
    path = next(root.glob("*/1111*.jsonl"))
    path.write_text(path.read_text(encoding="utf-8") + "not json at all\n[1,2]\n\ufffd\ufffd{\n", encoding="utf-8")
    found = cf.run_check(str(root), NOW)
    assert found["bad_lines"] == 3 and found["parsed"] == 3 and cf.derive(found, "2.1.330")[0] == "ok"


def test_binary_garbage_file_is_failed_not_fatal(root):
    (root / "C--Work-demo" / "99999999-iiii-4iii-8iii-000000000009.jsonl").write_bytes(bytes(range(256)) * 40)
    assert cf.run_check(str(root), NOW)["failed"] == 1


def test_a_mixed_setup_with_most_files_failing_is_broken(root):
    for i in range(5):
        (root / "C--Work-demo" / f"bad-{i}.jsonl").write_text("{{{\n")
    status, headline = cf.derive(cf.run_check(str(root), NOW), None)
    assert status == "broken" and headline.startswith("Claude Code changed its chat files: 5 of 8")


def test_examples_are_capped_at_five(root):
    for i in range(9):
        (root / "C--Work-demo" / f"bad-{i}.jsonl").write_text("{{{\n")
    assert len(cf.run_check(str(root), NOW)["examples"]) == 5


# ----- versions, caching and dismissal -----


def test_healthy_version_is_remembered_silently(root, short_tmp):
    fc = check(root)
    assert fc.status()["status"] == "ok"
    assert json.loads((short_tmp / "format-check.json").read_text())["last_ok_version"] == "2.1.330"


def test_new_version_rechecks_at_once_and_names_the_update(root, short_tmp):
    run, clock = Run("2.1.330"), Clock()
    fc = cf.FormatCheck(root, short_tmp / "format-check.json", run=run, clock=clock)
    assert fc.status()["status"] == "ok"
    rewrite(root, lambda e: dict(e, type="human") if e.get("type") == "user" else e)
    assert fc.status()["status"] == "ok"  # same version, inside the cache time: the cached answer
    run.version, clock.now = "2.1.331", NOW + 1
    fc.installed_version(force=True)  # the version cache would otherwise hold for ten minutes
    st = fc.status()
    assert st["status"] == "broken" and st["version"] == "2.1.331"
    assert st["headline"].endswith("Claude Code was updated from 2.1.330 to 2.1.331.")


def test_cache_expires_and_force_rechecks(root, short_tmp):
    run, clock = Run(), Clock()
    fc = cf.FormatCheck(root, short_tmp / "format-check.json", run=run, clock=clock)
    fc.status()
    rewrite(root, rename_key("type", "kind"))
    assert fc.status()["status"] == "ok"
    assert fc.status(force=True)["status"] == "broken"
    shutil.rmtree(root)
    shutil.copytree(TODAY, root)
    touch_all(root, NOW)
    clock.now += cf.CACHE_SECONDS + 1
    assert fc.status()["status"] == "ok"
    assert run.calls == 2  # claude --version runs on the first call and the forced one; its own cache holds between


def test_unreadable_claude_version_is_skipped(root):
    st = check(root, Run(fail=True)).status()
    assert st["status"] == "ok" and st["version"] is None


def test_dismissed_until_status_or_version_changes(root, short_tmp):
    run, clock = Run("2.1.330"), Clock()
    fc = cf.FormatCheck(root, short_tmp / "format-check.json", run=run, clock=clock)
    rewrite(root, rename_key("type", "kind"))
    st = fc.status()
    assert st["status"] == "broken" and not st["dismissed"]
    fc.dismiss(st["key"])
    assert fc.status()["dismissed"] is True
    fresh = cf.FormatCheck(root, short_tmp / "format-check.json", run=run, clock=clock)
    assert fresh.status()["dismissed"] is True  # remembered across restarts
    run.version = "2.1.332"
    fc.installed_version(force=True)
    assert fc.status()["dismissed"] is False  # a new version: tell them again


# ----- the bridge -----


def test_api_methods_report_and_dismiss(root, short_tmp):
    rewrite(root, rename_key("type", "kind"))
    api = Api()
    api._format_check = check(root)
    st = api.chat_format_status()
    assert st["status"] == "broken" and st["affected"] == 5
    assert api.dismiss_chat_format_notice(st["key"]) == {"ok": True}
    assert api.chat_format_status()["dismissed"] is True


def test_api_never_raises(short_tmp):
    class Boom:
        def status(self, force):
            raise RuntimeError("x")

        def dismiss(self, key):
            raise RuntimeError("x")

    api = Api()
    api._format_check = Boom()
    assert api.chat_format_status()["status"] == "ok"
    assert api.dismiss_chat_format_notice("k") == {"ok": False}


# ----- the fields the reader relies on -----


def test_relied_on_fields_are_pinned():
    source = (HERE / "scripts" / "list_chats.py").read_text(encoding="utf-8")
    expected = {"type", "message.content", "isSidechain", "isMeta", "cwd", "timestamp", "customTitle", "aiTitle",
                "summary"}
    assert set(cf.RELIED_ON) == expected, (
        "caezen_format.RELIED_ON no longer matches what Caezen Home relies on. If scripts/list_chats.py now reads "
        "different transcript fields, update RELIED_ON, check_file() and the fixtures in fixtures/chat_format together.")
    for key in cf.RELIED_ON:
        leaf = key.split(".")[-1]
        assert f'"{leaf}"' in source or f"'{leaf}'" in source, (
            f"scripts/list_chats.py no longer reads '{key}'. Update caezen_format.RELIED_ON and check_file().")


def test_reader_gets_everything_from_todays_fixtures():
    spec = importlib.util.spec_from_file_location("lc2", HERE / "scripts" / "list_chats.py")
    lc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lc)
    got = lc.scan(str(next(TODAY.glob("*/1111*.jsonl"))))
    assert got["title"] == "Dark mode toggle" and got["msgs"] == 1 and got["cwd"] == "C:\\Work\\demo"
    assert got["stamp"] == lc.to_ms("2026-11-10T09:00:05.000Z")
    assert lc.scan(str(next(TODAY.glob("*/2222*.jsonl"))))["title"] == "Build script tour"
    assert lc.scan(str(next(TODAY.glob("*/3333*.jsonl"))))["title"] == "Sort test fix"


# ----- the page -----


def test_page_loads_the_banner_and_calls_real_api_methods():
    ui = HERE / "ui"
    index = (ui / "index.html").read_text(encoding="utf-8")
    assert 'href="formatcheck.css"' in index and 'src="formatcheck.js"' in index and 'id="fmtbanner"' in index
    js = (ui / "formatcheck.js").read_text(encoding="utf-8")
    for name in ("chat_format_status", "dismiss_chat_format_notice"):
        assert f"api.{name}(" in js and callable(getattr(Api, name))
    assert "format_status" in js  # the preview hook tests use: window.CAEZEN_SNAPSHOT.format_status
