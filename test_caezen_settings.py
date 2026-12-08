"""Tests for the settings registry (caezen_settings) and the Settings page methods on the bridge (caezen_app_settings)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import caezen_alerts
import caezen_app_settings
import caezen_settings as cs
from caezen_alerts import load_settings, save_settings
from caezen_app_settings import VARIANT_REASON
from test_caezen_app_alerts import make_api as _make


def make_api(tmp_path):
    return _make(tmp_path)[0]


def test_every_entry_is_complete():
    keys = [e["key"] for e in cs.SETTINGS]
    assert len(keys) == len(set(keys)), "duplicate keys"
    for e in cs.SETTINGS:
        assert e["section"] in cs.SECTIONS and e["section"] != "About", e["key"]
        assert e["type"] in cs.TYPES, e["key"]
        assert e["label"].strip() and e["help"].strip(), e["key"]
        assert isinstance(e["variants"], bool), e["key"]
        if e["type"] == "bool":
            assert isinstance(e["default"], bool), e["key"]
        if e["type"] == "choice":
            assert e["choices"] and all(v and t for v, t in e["choices"]), e["key"]
            assert e["default"] in cs.choice_values(e), e["key"]


def test_defaults_and_old_names_derive_from_the_registry():
    assert cs.DEFAULT_SETTINGS == {"reopen_mode": "auto", "reopen_limit": "8", "ask_chat_name": True, "chat_mode": "claude", "chat_model": "claude", "chat_effort": "claude", "needs_input": True, "taskbar_badge": True, "finished": True, "usage_alerts": "80-95", "git_fetch_every": "15", "theme": "system", "rail_chats": False, "projects_folder": "", "sync_projects": True, "usage_fetch": True, "auto_update": True, "local_ai_mode": "off", "local_ai_engine": "ollama", "local_ai_url": "", "local_ai_model_summarise": "", "local_ai_model_extract": "", "local_ai_model_classify": "", "local_ai_model_draft": "", "local_ai_model_search": "", "local_ai_share": False}
    assert caezen_alerts.DEFAULT_SETTINGS is cs.DEFAULT_SETTINGS
    assert caezen_alerts.REOPEN_MODES == cs.REOPEN_MODES == ("auto", "ask", "off")
    assert "start_with_windows" not in cs.DEFAULT_SETTINGS  # it is the Startup shortcut, not a stored value


def test_a_new_registry_entry_is_loaded_saved_and_validated(tmp_path, monkeypatch):
    extra = {"key": "demo", "section": "General", "label": "Demo", "help": "Demo.", "type": "bool", "default": False, "variants": True}
    monkeypatch.setattr(cs, "STORED", cs.STORED + [extra])
    monkeypatch.setattr(caezen_alerts, "STORED", cs.STORED)
    monkeypatch.setitem(cs._BY_KEY, "demo", extra)
    monkeypatch.setitem(cs.DEFAULT_SETTINGS, "demo", False)
    path = tmp_path / "s.json"
    assert load_settings(path)["demo"] is False
    assert save_settings(path, {"demo": True})["demo"] is True
    assert load_settings(path)["demo"] is True
    assert cs.check("demo", True) == "" and cs.check("demo", "yes") != ""


def test_check_refuses_unknown_keys_bad_values_and_the_startup_row():
    assert cs.check("nope", True)
    assert cs.check(None, True)
    assert cs.check("finished", "yes") and cs.check("finished", 1)
    assert cs.check("usage_alerts", False) and cs.check("usage_alerts", "85") and cs.check("git_fetch_every", "7") and cs.check("reopen_limit", 8)
    assert cs.check("reopen_mode", "sometimes") and cs.check("reopen_mode", ["auto"])
    assert cs.check("start_with_windows", True)
    assert cs.check("reopen_mode", "ask") == "" and cs.check("usage_alerts", "off") == ""


def test_the_old_reopen_offer_toggle_still_migrates(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"reopen_offer": false}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "off"
    path.write_text('{"reopen_offer": false, "reopen_mode": "ask"}', encoding="utf-8")
    assert load_settings(path)["reopen_mode"] == "ask"


def test_app_version_uses_git_describe_and_falls_back():
    ok = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="v1-3-gabc123\n", stderr="")
    assert cs.app_version(Path("."), run=ok) == "v1-3-gabc123"
    bad = lambda *a, **k: subprocess.CompletedProcess(a, 128, stdout="", stderr="not a repo")
    assert cs.app_version(Path("."), run=bad) == "unknown"

    def missing(*a, **k):
        raise FileNotFoundError("git")
    assert cs.app_version(Path("."), run=missing) == "unknown"


# ---- the bridge ----

def page_entries(api):
    r = api.settings_page()
    assert r["ok"], r
    return r, {e["key"]: e for s in r["sections"] for e in s["entries"]}


def test_settings_page_lays_out_every_entry_by_section(tmp_path):
    api = make_api(tmp_path)
    r, rows = page_entries(api)
    assert [s["name"] for s in r["sections"]] == list(cs.SECTIONS)
    assert set(rows) == {e["key"] for e in cs.SETTINGS}
    assert rows["reopen_mode"]["value"] == "auto"
    assert rows["reopen_mode"]["choices"][1] == {"value": "ask", "label": "Ask me first"}
    assert rows["usage_alerts"]["value"] == "80-95" and rows["git_fetch_every"]["value"] == "15" and rows["reopen_limit"]["value"] == "8"
    assert {"data_dir", "log_file", "variant", "version"} <= set(r["about"])


def test_set_setting_saves_through_the_alerts_and_reads_back(tmp_path):
    api = make_api(tmp_path)
    assert api.set_setting("usage_alerts", "off") == {"ok": True, "message": "Saved", "key": "usage_alerts", "value": "off"}
    assert api.alert_settings()["settings"]["usage_alerts"] == "off"
    assert api.set_setting("reopen_mode", "ask")["value"] == "ask"
    assert page_entries(api)[1]["reopen_mode"]["value"] == "ask"
    assert load_settings(tmp_path / "settings.json")["reopen_mode"] == "ask"


def test_set_setting_rejects_bad_keys_and_values_without_saving(tmp_path):
    api = make_api(tmp_path)
    before = api.alert_settings()["settings"]
    for key, value in [("nope", True), ("usage_alerts", "yes"), ("reopen_mode", "sometimes"), ("start_with_windows", True), ([], 1)]:
        r = api.set_setting(key, value)
        assert r["ok"] is False and r["message"], (key, value)
    assert api.alert_settings()["settings"] == before


def test_a_variant_window_cannot_change_what_the_registry_reserves(tmp_path, monkeypatch):
    api = make_api(tmp_path)
    api._variant = "newlook"
    _, rows = page_entries(api)
    assert rows["start_with_windows"]["disabled_reason"] == VARIANT_REASON
    assert "disabled_reason" not in rows["usage_alerts"]
    assert api.set_setting("usage_alerts", "off")["ok"] is True  # alert settings are shared and open to a variant
    reserved = dict(cs.entry("usage_alerts"), variants=False)
    monkeypatch.setitem(cs._BY_KEY, "usage_alerts", reserved)
    assert api.set_setting("usage_alerts", "90") == {"ok": False, "message": VARIANT_REASON}
    assert api.alert_settings()["settings"]["usage_alerts"] == "off"


def test_the_startup_row_reports_the_shortcut(tmp_path, monkeypatch):
    api = make_api(tmp_path)
    api._startup = type("S", (), {"enabled": lambda self: True})()
    monkeypatch.setattr(caezen_app_settings.sys, "platform", "win32")
    row = page_entries(api)[1]["start_with_windows"]
    assert row["type"] == "startup" and row["value"] is True and "disabled_reason" not in row
    monkeypatch.setattr(caezen_app_settings.sys, "platform", "linux")
    row = page_entries(api)[1]["start_with_windows"]
    assert row["value"] is False and "Windows" in row["disabled_reason"]


def test_page_layout_is_pure_and_matches_the_cli():
    page = cs.page_layout({"usage_alerts": "off"}, startup=(True, ""), variant="newlook", about={"version": "x"})
    rows = {e["key"]: e for s in page["sections"] for e in s["entries"]}
    assert rows["usage_alerts"]["value"] == "off" and rows["finished"]["value"] is True
    assert rows["start_with_windows"]["value"] is True and rows["start_with_windows"]["disabled_reason"] == VARIANT_REASON
    assert page["about"] == {"version": "x"}
    done = subprocess.run([sys.executable, str(Path(cs.__file__)), "--page"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    cli = json.loads(done.stdout)
    assert [s["name"] for s in cli["sections"]] == list(cs.SECTIONS)
    assert {e["key"] for s in cli["sections"] for e in s["entries"]} == {e["key"] for e in cs.SETTINGS}


def test_ask_chat_name_is_one_registry_entry_and_comes_back_from_alert_settings(tmp_path):
    e = cs.entry("ask_chat_name")
    assert e["section"] == "Chats" and e["type"] == "bool" and e["default"] is True and e["variants"] is True
    api = make_api(tmp_path)
    assert api.alert_settings()["settings"]["ask_chat_name"] is True
    assert api.set_setting("ask_chat_name", False)["ok"]
    assert api.alert_settings()["settings"]["ask_chat_name"] is False


def test_the_save_path_itself_enforces_variants_and_real_bools(tmp_path, monkeypatch):
    api = make_api(tmp_path)
    assert api.set_alert_settings({"finished": "false"})["settings"]["finished"] is True  # a string is not a bool: unchanged
    assert api.set_alert_settings({"finished": 0})["settings"]["finished"] is True
    assert api.set_alert_settings({"usage_alerts": True})["settings"]["usage_alerts"] == "80-95"  # a bool is not a choice
    api._variant = "newlook"
    assert api.set_alert_settings({"usage_alerts": "off"})["ok"] is True
    monkeypatch.setitem(cs._BY_KEY, "usage_alerts", dict(cs.entry("usage_alerts"), variants=False))
    r = api.set_alert_settings({"usage_alerts": "90"})
    assert r["ok"] is False and r["message"] == VARIANT_REASON
    assert api.alert_settings()["settings"]["usage_alerts"] == "off"


def test_start_with_windows_is_refused_in_a_variant_window(tmp_path):
    api = make_api(tmp_path)
    calls = []
    api._startup = type("S", (), {"enabled": lambda self: False, "enable": lambda self: calls.append("on")})()
    api._variant = "newlook"
    r = api.set_start_with_windows(True)
    assert r["ok"] is False and r["message"] == VARIANT_REASON and calls == []


def test_saving_keeps_keys_this_build_does_not_know(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"usage": false, "git_fetch": false, "from_a_newer_build": {"a": 1}, "reopen_offer": false}', encoding="utf-8")
    save_settings(path, {**load_settings(path), "finished": False})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["from_a_newer_build"] == {"a": 1} and saved["finished"] is False
    assert saved["usage_alerts"] == "off" and saved["git_fetch_every"] == "off"  # old keys are migrated into the new ones


def test_the_version_is_read_once_and_warm_version_fills_it(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(caezen_app_settings, "app_version", lambda folder: calls.append(folder) or "v9")
    api = make_api(tmp_path)
    api._version = None
    api.warm_version()
    for _ in range(100):
        if api._version:
            break
        time.sleep(0.02)
    assert api._app_version() == "v9" and len(calls) == 1
def test_open_folder_and_log_open_only_the_apps_own_paths(tmp_path, monkeypatch):
    data, log = tmp_path / "data", tmp_path / "caezen_app.log"
    data.mkdir()
    log.write_text("x", encoding="utf-8")
    monkeypatch.setattr(caezen_app_settings, "DATA_DIR", data)
    monkeypatch.setattr(caezen_app_settings, "LOG_PATH", log)
    api = make_api(tmp_path)
    opened = []
    api._shell_open = opened.append
    assert api.open_data_folder()["ok"] and api.open_log()["ok"]
    assert opened == [str(data), str(log)]
    api._variant = "newlook"
    (data / "caezen_app-newlook.log").write_text("y", encoding="utf-8")
    assert api.open_log()["ok"] and opened[-1] == str(data / "caezen_app-newlook.log")
    for method in (api.open_data_folder, api.open_log):  # nothing from the page can choose a path
        try:
            method("C:/Windows/System32/calc.exe")
        except TypeError:
            continue
        raise AssertionError("open_* must take no path")


def test_open_log_says_so_when_there_is_no_log_yet_and_survives_a_shell_error(tmp_path, monkeypatch):
    monkeypatch.setattr(caezen_app_settings, "LOG_PATH", tmp_path / "missing.log")
    api = make_api(tmp_path)
    api._shell_open = lambda p: (_ for _ in ()).throw(AssertionError("must not open a missing file"))
    r = api.open_log()
    assert r["ok"] is False and "log" in r["message"]
    monkeypatch.setattr(caezen_app_settings, "DATA_DIR", tmp_path)

    def boom(path):
        raise OSError("no handler")
    api._shell_open = boom
    assert api.open_data_folder()["ok"] is False


# ---- the page renders what the registry holds (Node, no browser) ----

NODE_RENDER = r"""
const fs = require("fs"), vm = require("vm");
const settingsPage = JSON.parse(fs.readFileSync(0, "utf8"));
const el = () => ({ addEventListener() {}, setAttribute() {}, focus() {}, hidden: false });
const CZ = { $: () => el(), esc: (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])),
  isApp: () => false, getView: () => "settings", setView() {}, render() {}, toast() {},
  localai: { rows: () => '<div data-setting-row="local-ai"></div>', reset() {} } };  // the Local AI section is ui/localai.js's (uitests/cases-settings.cjs)
const window = { CZ, CAEZEN_SNAPSHOT: { settings_page: settingsPage } };
vm.runInNewContext(fs.readFileSync("ui/settings.js", "utf8"), { window, document: { activeElement: null, querySelector: () => null, querySelectorAll: () => [] }, setTimeout, clearTimeout, Promise });
const s = window.CZ.settings;
s.page();
setTimeout(() => {  // page() starts the preview load; once it lands the next call has the sample data
  console.log(JSON.stringify({ html: s.page() }));
}, 50);
"""


def test_the_page_renders_every_registry_entry():
    import json
    import shutil
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    root = Path(__file__).parent
    page = subprocess.run([sys.executable, str(root / "caezen_settings.py"), "--page"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert page.returncode == 0, page.stderr
    done = subprocess.run([node, "-e", NODE_RENDER], input=page.stdout, capture_output=True, text=True, encoding="utf-8", cwd=root, timeout=30)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert 'data-setting-row="local-ai"' in out["html"]
    for e in (e for e in cs.SETTINGS if e["section"] != "Local AI"):  # that section draws its own rows
        assert f'data-setting-row="{e["key"]}"' in out["html"], e["key"]
        assert e["label"].replace("&", "&amp;") in out["html"], e["label"]
        assert e["help"] in out["html"], e["key"]
        for value, label in e.get("choices", ()):
            assert f'value="{value}"' in out["html"] and label.replace("'", "'") in out["html"].replace("&#39;", "'"), (e["key"], value)


# ----- chat_mode: the permission mode new chats start in -----


def test_chat_mode_is_one_registry_entry_bypass_last_and_dontask_out():
    e = cs.entry("chat_mode")
    assert e["section"] == "Chats" and e["type"] == "choice" and e["default"] == "claude" and e["variants"] is True
    assert cs.choice_values(e) == ("claude", "manual", "acceptEdits", "plan", "auto", "bypassPermissions")
    assert e["choices"][-1] == ("bypassPermissions", "Bypass permissions (no checks)")
    assert "without asking" in e["help"] and "dontAsk" not in cs.choice_values(e)
    assert cs.check("chat_mode", "bypassPermissions") == "" and cs.check("chat_mode", "dontAsk") != ""


def test_claude_labels_read_only_mode_model_and_effort_from_claude_code_settings(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text('{"permissions": {"defaultMode": "auto"}, "model": "opus", "effortLevel": "high", "env": {"K": "secret"}}',
                 encoding="utf-8")
    assert cs.claude_labels(f) == {"chat_mode": {"claude": "Use my Claude Code setting (Auto)"},
                                   "chat_model": {"claude": "Use my Claude Code setting (Opus)"},
                                   "chat_effort": {"claude": "Use my Claude Code setting (High)"}}
    plain = {k: {"claude": "Use my Claude Code setting"} for k in ("chat_mode", "chat_model", "chat_effort")}
    for body in ('{"permissions": {"defaultMode": "bogus"}, "model": 5, "effortLevel": "huge"}', '{"permissions": 3}',
                 "not json", "[]", '{"model": "a b; rm -rf"}', '{"model": ["x"]}'):
        f.write_text(body, encoding="utf-8")
        assert cs.claude_labels(f) == plain, body
    assert cs.claude_labels(tmp_path / "missing.json") == plain
    f.write_text('{"permissions": {"defaultMode": "manual"}}', encoding="utf-8")  # the CLI's alias of default
    assert cs.claude_labels(f)["chat_mode"]["claude"] == "Use my Claude Code setting (Ask before acting)"
    f.write_text('{"model": "claude-opus-4-5"}', encoding="utf-8")
    assert cs.claude_labels(f)["chat_model"]["claude"] == "Use my Claude Code setting (claude-opus-4-5)"


def test_model_and_effort_are_registry_entries_in_chats_after_ask_chat_name():
    keys = [e["key"] for e in cs.SETTINGS if e["section"] == "Chats"]
    assert keys[:3] == ["reopen_mode", "reopen_limit", "ask_chat_name"] and keys[3:] == ["chat_mode", "chat_model", "chat_effort"]
    assert cs.choice_values(cs.entry("chat_model")) == ("claude", "fable", "opus", "sonnet", "haiku")
    effort = cs.entry("chat_effort")
    assert cs.choice_values(effort) == ("claude", "low", "medium", "high", "xhigh", "max", "ultracode")
    assert effort["choices"][-1] == ("ultracode", "Ultracode (multi-agent workflows)")
    assert "tokens" in effort["help"] and "dynamic workflows" in effort["help"]
    assert cs.entry("ask_chat_name")["label"] == "Ask for a name and options when starting a new chat"


def test_page_layout_takes_label_overrides_and_the_page_shows_the_current_mode(tmp_path, monkeypatch):
    page = cs.page_layout({}, labels={"chat_mode": {"claude": "Use X (Auto)"}})
    row = next(e for s in page["sections"] for e in s["entries"] if e["key"] == "chat_mode")
    assert row["choices"][0] == {"value": "claude", "label": "Use X (Auto)"} and row["value"] == "claude"
    f = tmp_path / "s.json"
    f.write_text('{"permissions": {"defaultMode": "plan"}}', encoding="utf-8")
    monkeypatch.setattr(cs, "CLAUDE_SETTINGS", f)
    _, rows = page_entries(make_api(tmp_path))
    assert rows["chat_mode"]["choices"][0]["label"] == "Use my Claude Code setting (Plan first)"
    assert rows["chat_model"]["choices"][0]["label"] == "Use my Claude Code setting"


def test_rail_chats_is_one_general_switch_off_by_default():
    e = cs.entry("rail_chats")
    assert (e["section"], e["type"], e["default"], e["label"]) == ("General", "bool", False, "Show chats in the sidebar")
    assert e["help"] == "List each project's chats under it in the sidebar."
    assert cs.check("rail_chats", True) == "" and cs.check("rail_chats", "yes") != ""


def test_page_layout_sends_the_read_only_shortcuts_list():
    page = cs.page_layout({})
    assert page["shortcuts"] == [dict(x) for x in cs.SHORTCUTS] and len(page["shortcuts"]) >= 10
    assert next(s for s in page["sections"] if s["name"] == "Shortcuts")["entries"] == []
    for x in page["shortcuts"]:
        assert x["what"].strip() and x["where"].strip() and x["keys"] and all(k.strip() for k in x["keys"])


# ----- projects_folder: a folder setting -----


def test_clean_folder_accepts_an_existing_absolute_folder_and_blank(tmp_path):
    assert cs.clean_folder("") == ("", "")
    assert cs.clean_folder("   ") == ("", "")
    want = str(tmp_path)
    assert cs.clean_folder(f'  "{tmp_path}"  ') == (want, "")
    assert cs.clean_folder(f"'{tmp_path}'") == (want, "")
    assert cs.clean_folder(want.replace("\\", "/") + "/") == (want, "")  # forward slashes and a trailing slash


def test_clean_folder_refuses_missing_relative_file_and_non_text_values(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    for bad in (str(tmp_path / "Gone"), "Projects", r"..\x", r"\Apps", str(tmp_path / "a.txt"), None, 5, ["C:\\"]):
        folder, reason = cs.clean_folder(bad)
        assert folder == "" and reason, bad
    assert cs.check("projects_folder", str(tmp_path / "Gone")) == "That folder doesn't exist."
    assert cs.check("projects_folder", str(tmp_path)) == ""
    assert cs.check("projects_folder", "") == ""


def test_projects_folder_is_a_machine_only_folder_entry():
    e = cs.entry("projects_folder")
    assert e["section"] == "Projects & Git" and e["type"] == "folder" and e["default"] == "" and e["variants"] is False
    assert e["label"] == "Projects folder"


def test_set_setting_saves_a_normalised_folder_and_use_default_clears_it(tmp_path):
    api = make_api(tmp_path)
    folder = tmp_path / "Work"
    folder.mkdir()
    r = api.set_setting("projects_folder", f'  "{folder}"  ')
    assert r["ok"] and r["value"] == str(folder)
    assert load_settings(tmp_path / "settings.json")["projects_folder"] == str(folder)
    assert api._apps_root == folder  # read live, no restart
    assert api.set_setting("projects_folder", "")["value"] == ""
    assert load_settings(tmp_path / "settings.json")["projects_folder"] == ""


def test_set_setting_refuses_a_bad_folder_and_keeps_the_old_one(tmp_path):
    api = make_api(tmp_path)
    folder = tmp_path / "Work"
    folder.mkdir()
    api.set_setting("projects_folder", str(folder))
    for bad in (str(tmp_path / "Gone"), r"relative\path", 7):
        r = api.set_setting("projects_folder", bad)
        assert r["ok"] is False and r["message"], bad
    assert api.alert_settings()["settings"]["projects_folder"] == str(folder)
    api.set_alert_settings({"projects_folder": str(tmp_path / "Gone")})  # the raw save path refuses it too
    assert api.alert_settings()["settings"]["projects_folder"] == str(folder)


def test_the_settings_page_carries_the_folder_in_effect(tmp_path):
    api = make_api(tmp_path)
    _, rows = page_entries(api)
    assert rows["projects_folder"]["type"] == "folder" and rows["projects_folder"]["value"] == ""
    assert Path(rows["projects_folder"]["resolved"]).is_dir()
    folder = tmp_path / "Work"
    folder.mkdir()
    api.set_setting("projects_folder", str(folder))
    _, rows = page_entries(api)
    assert rows["projects_folder"]["value"] == rows["projects_folder"]["resolved"] == str(folder)


def test_a_variant_window_cannot_change_the_projects_folder(tmp_path):
    api = make_api(tmp_path)
    api._variant = "newlook"
    _, rows = page_entries(api)
    assert rows["projects_folder"]["disabled_reason"] == VARIANT_REASON
    assert api.set_setting("projects_folder", str(tmp_path))["ok"] is False


def test_set_setting_reply_carries_the_folder_in_effect(tmp_path):
    api = make_api(tmp_path)
    folder = tmp_path / "Work"
    folder.mkdir()
    r = api.set_setting("projects_folder", str(folder))
    assert r["resolved"] == str(folder)
    back = api.set_setting("projects_folder", "")
    assert back["resolved"] == str(api._apps_root) and back["resolved"] != str(folder)
    assert "resolved" not in api.set_setting("usage_alerts", "off")


def test_the_help_says_changing_the_folder_moves_nothing():
    assert "doesn't move anything" in cs.entry("projects_folder")["help"]
