"""Tests for caezen_format, the early warning for Claude Code changing its chat file format.

Fixtures in fixtures/chat_format/today are small invented transcripts in today's format (Claude Code 2.1.330).
Variants are made by rewriting a copy in a temp folder, never the fixtures and never the real ~/.claude.
"""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import threading
import time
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


@pytest.mark.parametrize("old, label", [("timestamp", "timestamp"), ("cwd", "folder (cwd)")])
def test_a_relied_on_field_missing_everywhere_is_a_warning(root, old, label):
    rewrite(root, rename_key(old, old + "X"))
    found = cf.run_check(str(root), NOW)
    status, headline = cf.derive(found, "2.1.330")
    assert status == "warning" and found["gaps"] == [old]
    assert label in headline and "may have changed" in headline


def test_no_titles_anywhere_is_informational_only(root):
    def strip_titles(e):
        return {k: v for k, v in e.items() if k not in ("aiTitle", "customTitle", "summary")}
    rewrite(root, strip_titles)
    for i in range(3):
        shutil.copy(next(root.glob("*/1111*.jsonl")), root / "C--Work-demo" / f"extra-{i}.jsonl")
    found = cf.run_check(str(root), NOW)
    assert found["gaps"] == [] and found["info"] == ["title"]  # the reader falls back to the first prompt
    assert cf.derive(found, "2.1.330") == ("ok", "")


def test_a_missing_session_id_is_not_a_gap(root):
    rewrite(root, rename_key("sessionId", "sessionIdX"))  # the reader takes the id from the file name
    found = cf.run_check(str(root), NOW)
    assert found["gaps"] == [] and cf.derive(found, "2.1.330")[0] == "ok"


def test_a_plain_title_key_counts_as_a_title(short_tmp):
    path = write_chat(short_tmp / "p" / "a.jsonl", [prompt("hello"), {"type": "ai-title", "title": "Named"}])
    assert cf.check_file(str(path), cf._reader().to_ms)["title"] is True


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


def _reader_reads():
    """(keys, entry types, raw substrings) that scripts/list_chats.py reads from transcripts, parsed from its source."""
    tree = ast.parse((HERE / "scripts" / "list_chats.py").read_text(encoding="utf-8"))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("scan", "last_stamp")]
    keys, types = set(), set()
    for fn in funcs:
        for n in ast.walk(fn):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                keys.add(n.args[0].value)
            if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str):
                keys.add(n.slice.value)
            if isinstance(n, ast.Compare):
                types.update(c.value for c in n.comparators if isinstance(c, ast.Constant) and isinstance(c.value, str))
    raw = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
           and len(n.value) > 2 and n.value.startswith('"') and n.value.endswith('"')}
    return keys, types, raw


def test_relied_on_fields_are_pinned():
    keys, types, raw = _reader_reads()
    declared = {leaf for k in cf.RELIED_ON for leaf in k.split(".")}
    hint = ("scripts/list_chats.py and caezen_format no longer agree. Update caezen_format.RELIED_ON / RELIED_TYPES / "
            "RAW_FILTERS, check_file() and the fixtures in fixtures/chat_format together")
    assert keys == declared, (f"{hint}. The reader reads {sorted(keys - declared)} which RELIED_ON lacks; "
                              f"RELIED_ON lists {sorted(declared - keys)} which the reader no longer reads.")
    assert types == set(cf.RELIED_TYPES), f"{hint}. Entry types differ: {sorted(types ^ set(cf.RELIED_TYPES))}."
    assert raw == set(cf.RAW_FILTERS), f"{hint}. Raw line filters differ: {sorted(raw ^ set(cf.RAW_FILTERS))}."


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


# ----- review fixes -----


def prompt(text, **kw):
    return dict({"type": "user", "isSidechain": False, "message": {"role": "user", "content": text},
                 "timestamp": "2026-11-10T09:00:00.000Z", "cwd": "C:\\Work\\demo", "version": "2.1.330"}, **kw)


def write_chat(path, entries, tail="\n", sep=(",", ":")):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e, separators=sep, ensure_ascii=False) for e in entries) + tail, encoding="utf-8")
    return path


def test_unicode_line_separators_inside_a_prompt_do_not_split_lines(short_tmp):
    path = write_chat(short_tmp / "p" / "a.jsonl", [prompt("hi\u2028there\u2029and\x85 and\x1c")])
    res = cf.check_file(str(path), cf._reader().to_ms)
    assert res["state"] == "ok" and res["bad"] == 0


def test_a_file_caught_mid_write_is_not_counted_bad(short_tmp):
    cut = short_tmp / "p" / "a.jsonl"
    cut.parent.mkdir()
    cut.write_text('{"type":"user","message":{"rol', encoding="utf-8")
    res = cf.check_file(str(cut), cf._reader().to_ms)
    assert res["state"] == "ignored" and res["bad"] == 0
    half = write_chat(short_tmp / "p" / "b.jsonl", [prompt("ok")], tail='\n{"type":"assistant","mess')
    res = cf.check_file(str(half), cf._reader().to_ms)
    assert res["state"] == "ok" and res["bad"] == 0
    ended = write_chat(short_tmp / "p" / "c.jsonl", [prompt("ok")], tail="\nnot json\n")
    assert cf.check_file(str(ended), cf._reader().to_ms)["bad"] == 1  # a finished bad line still counts


def test_a_big_file_caught_mid_write_is_not_counted_bad(short_tmp):
    filler = [prompt("x" * 1000, isMeta=True) for _ in range(400)]  # past HEAD_BYTES
    path = write_chat(short_tmp / "p" / "a.jsonl", [prompt("first")] + filler, tail='\n{"type":"user","mess')
    res = cf.check_file(str(path), cf._reader().to_ms)
    assert res["state"] == "ok" and res["bad"] == 0


def test_spaced_json_the_reader_cannot_see_is_broken(root):
    for p in root.rglob("*.jsonl"):
        entries = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]
        write_chat(p, entries, sep=(", ", ": "))  # default json.dumps spacing
    touch_all(root, NOW)
    found = cf.run_check(str(root), NOW)
    status, headline = cf.derive(found, "2.1.330")
    assert status == "broken"
    assert "Claude Code changed how it writes chat entries" in found["examples"][0]["reason"]


def test_unchanged_files_are_not_read_again(root, monkeypatch):
    for i in range(1000):
        write_chat(root / "C--Work-many" / f"{i:04d}.jsonl", [prompt(f"chat {i}")])
    touch_all(root, NOW)
    calls = []
    real = cf.check_file
    monkeypatch.setattr(cf, "check_file", lambda path, to_ms: calls.append(path) or real(path, to_ms))
    fc = check(root)
    fc.status()
    assert len(calls) == 1006
    calls.clear()
    fc.status(force=True)
    assert calls == []
    changed = root / "C--Work-many" / "0007.jsonl"
    write_chat(changed, [prompt("chat 7"), prompt("more")])
    fc.status(force=True)
    assert calls == [str(changed)]


def test_two_threads_refreshing_run_one_scan(root, monkeypatch):
    calls = []
    real = cf.run_check

    def slow(*a, **kw):
        calls.append(1)
        time.sleep(0.2)
        return real(*a, **kw)
    monkeypatch.setattr(cf, "run_check", slow)
    fc = check(root)
    threads = [threading.Thread(target=fc.status) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1


def test_orphans_need_the_minimum_even_with_no_other_chats(short_tmp):
    root = short_tmp / "projects"
    reply = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "hi"}]}}
    write_chat(root / "p" / "a.jsonl", [reply])
    write_chat(root / "p" / "b.jsonl", [reply])
    assert cf.run_check(str(root), NOW)["failed"] == 0
    write_chat(root / "p" / "c.jsonl", [reply])
    assert cf.run_check(str(root), NOW)["failed"] == 3


def test_observer_chats_are_skipped(short_tmp):
    root = short_tmp / "projects"
    obs = os.path.join(os.path.expanduser("~"), ".claude-mem", "observer")
    write_chat(root / "p" / "a.jsonl", [prompt("watching", cwd=obs)])
    write_chat(root / "p" / "b.jsonl", [prompt("real")])
    found = cf.run_check(str(root), NOW)
    assert found["parsed"] == 1 and found["ignored"] == 1


def test_dismissal_clears_when_healthy_again_and_a_failed_version_read_keeps_the_old_one(root, short_tmp):
    run, clock = Run("2.1.330"), Clock()
    fc = cf.FormatCheck(root, short_tmp / "format-check.json", run=run, clock=clock)
    rewrite(root, rename_key("type", "kind"))
    st = fc.status()
    fc.dismiss(st["key"])
    run.fail = True
    clock.now += cf.VERSION_SECONDS + 1
    st2 = fc.status()
    assert st2["version"] == "2.1.330" and st2["key"] == st["key"] and st2["dismissed"] is True
    shutil.rmtree(root)
    shutil.copytree(TODAY, root)
    touch_all(root, NOW)
    assert fc.status(force=True)["status"] == "ok"
    assert "dismissed" not in json.loads((short_tmp / "format-check.json").read_text())


def test_version_runs_without_a_console_window_and_skips_quietly_when_claude_is_missing(root, short_tmp):
    seen = {}

    def run(argv, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, stdout="2.1.330 (Claude Code)", stderr="")
    cf.FormatCheck(root, short_tmp / "s.json", run=run, clock=Clock()).status()
    assert seen["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    missing = cf.FormatCheck(root, short_tmp / "s2.json", run=run, claude=None, clock=Clock())
    assert missing.status()["version"] is None


def test_api_uses_the_given_memory_root_and_logs_failures(short_tmp, caplog):
    api = Api(memory_root=short_tmp / "nowhere")
    assert api._fmt()._root == str(short_tmp / "nowhere")

    class Boom:
        def status(self, force):
            raise RuntimeError("x")
    api._format_check = Boom()
    with caplog.at_level("ERROR"):
        assert api.chat_format_status()["status"] == "ok"
    assert "format check failed" in caplog.text


def test_status_sends_a_consistent_total(root):
    rewrite(root, lambda e: dict(e, type="human") if e.get("type") == "user" else e)
    st = check(root).status()
    assert st["total"] == st["parsed"] + st["affected"] == 4


# ----- the banner script, run under Node with stub DOM objects (skipped when Node is not installed) -----

BANNER_CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const writes = { host: 0 };
let focused = null, clickHandler = null;
const buttons = {};
const btn = (name) => (buttons[name] = buttons[name] || { dataset: { fmt: name }, focus() { focused = name; } });
let html = "";
const host = {
  hidden: true,
  get innerHTML() { return html; },
  set innerHTML(v) { html = v; writes.host += 1; },
  addEventListener(type, fn) { if (type === "click") clickHandler = fn; },
  querySelector(sel) { const m = /data-fmt="(\w+)"/.exec(sel); return m ? btn(m[1]) : null; },
};
const main = { attrs: {}, hasAttribute(k) { return k in this.attrs; }, setAttribute(k, v) { this.attrs[k] = v; }, focus() { focused = "main"; } };
const snap = (extra) => Object.assign({
  status: "broken", headline: "Claude Code 2.1.330 changed its chat files: 7 of 9 chats couldn't be read, so they're missing here.",
  version: "2.1.330", key: "broken:2.1.330", dismissed: false, files: 12, ignored: 3, parsed: 2, affected: 7, total: 9,
  missing_fields: [], bad_lines: 0, examples: Array.from({ length: 7 }, (_, i) => ({ file: `p/${i}.jsonl`, reason: "r" + i })),
}, extra || {});
const ctx = {
  window: { CAEZEN_SNAPSHOT: { format_status: snap() }, addEventListener() {} },
  document: { getElementById: (id) => ({ fmtbanner: host, main }[id] || null), createElement: () => ({}), body: {} },
  navigator: {}, setInterval() {}, setTimeout, console,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const F = ctx.window.CZFormat;
const tick = () => new Promise((r) => setTimeout(r, 5));

(async () => {
  await tick();
  assert.strictEqual(host.hidden, false);
  assert.strictEqual((html.match(/<li>/g) || []).length, 5, "five examples at most");
  assert.ok(html.includes("…and 2 more"), "says how many more");
  assert.ok(html.includes("9 chats affected") && !html.includes("2 chats affected"), "one total, matching the headline");
  const text = F.detailsText(ctx.window.CAEZEN_SNAPSHOT.format_status);
  assert.strictEqual((text.match(/^- /gm) || []).length, 5);
  assert.ok(text.includes("…and 2 more"));

  // the same status again: no repaint, so a screen reader doesn't hear the alert twice and focus stays put
  const before = writes.host;
  await F.refresh(false);
  await F.refresh(true);
  assert.strictEqual(writes.host, before);

  // toggling Details repaints, and the rebuilt Details button keeps keyboard focus
  clickHandler({ target: { closest: () => btn("details") } });
  assert.ok(writes.host > before && html.includes('aria-expanded="true"'));
  assert.strictEqual(focused, "details");

  // dismissing hides the banner and moves focus to the main area
  clickHandler({ target: { closest: () => btn("dismiss") } });
  await tick();
  assert.strictEqual(host.hidden, true);
  assert.strictEqual(focused, "main");
  assert.strictEqual(main.attrs.tabindex, "-1");
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_banner_caps_examples_uses_one_total_skips_unchanged_repaints_and_manages_focus():
    done = subprocess.run([shutil.which("node"), "-e", BANNER_CASES, str(HERE / "ui" / "formatcheck.js")],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
