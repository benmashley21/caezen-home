"""Tests for the settings registry (caezen_settings) and the Settings page methods on the bridge (caezen_app_settings)."""
import subprocess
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
    assert cs.DEFAULT_SETTINGS == {"reopen_mode": "auto", "needs_input": True, "finished": True, "usage": True, "git_fetch": True}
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
    assert cs.check("usage", "yes") and cs.check("usage", 1)
    assert cs.check("reopen_mode", "sometimes") and cs.check("reopen_mode", ["auto"])
    assert cs.check("start_with_windows", True)
    assert cs.check("reopen_mode", "ask") == "" and cs.check("usage", False) == ""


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
    assert rows["usage"]["value"] is True
    assert {"data_dir", "log_file", "variant", "version"} <= set(r["about"])


def test_set_setting_saves_through_the_alerts_and_reads_back(tmp_path):
    api = make_api(tmp_path)
    assert api.set_setting("usage", False) == {"ok": True, "message": "Saved", "key": "usage", "value": False}
    assert api.alert_settings()["settings"]["usage"] is False
    assert api.set_setting("reopen_mode", "ask")["value"] == "ask"
    assert page_entries(api)[1]["reopen_mode"]["value"] == "ask"
    assert load_settings(tmp_path / "settings.json")["reopen_mode"] == "ask"


def test_set_setting_rejects_bad_keys_and_values_without_saving(tmp_path):
    api = make_api(tmp_path)
    before = api.alert_settings()["settings"]
    for key, value in [("nope", True), ("usage", "yes"), ("reopen_mode", "sometimes"), ("start_with_windows", True), ([], 1)]:
        r = api.set_setting(key, value)
        assert r["ok"] is False and r["message"], (key, value)
    assert api.alert_settings()["settings"] == before


def test_a_variant_window_cannot_change_what_the_registry_reserves(tmp_path, monkeypatch):
    api = make_api(tmp_path)
    api._variant = "newlook"
    _, rows = page_entries(api)
    assert rows["start_with_windows"]["disabled_reason"] == VARIANT_REASON
    assert "disabled_reason" not in rows["usage"]
    assert api.set_setting("usage", False)["ok"] is True  # alert settings are shared and open to a variant
    reserved = dict(cs.entry("usage"), variants=False)
    monkeypatch.setitem(cs._BY_KEY, "usage", reserved)
    assert api.set_setting("usage", True) == {"ok": False, "message": VARIANT_REASON}
    assert api.alert_settings()["settings"]["usage"] is False


def test_the_startup_row_reports_the_shortcut(tmp_path):
    api = make_api(tmp_path)
    api._startup = type("S", (), {"enabled": lambda self: True})()
    row = page_entries(api)[1]["start_with_windows"]
    assert row["type"] == "startup"
    assert row["value"] is True or "disabled_reason" in row  # off Windows the row says why it cannot be used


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
const data = JSON.parse(fs.readFileSync(0, "utf8"));
const el = () => ({ addEventListener() {}, setAttribute() {}, focus() {}, hidden: false });
const CZ = { $: () => el(), esc: (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])),
  isApp: () => false, getView: () => "settings", setView() {}, render() {}, toast() {} };
const window = { CZ, CAEZEN_SNAPSHOT: {} };
vm.runInNewContext(fs.readFileSync("ui/settings.js", "utf8"), { window, document: { activeElement: null, querySelector: () => null, querySelectorAll: () => [] }, setTimeout, clearTimeout, Promise });
const s = window.CZ.settings;
s.page();
setTimeout(() => {  // page() starts the preview load; once it lands the next call has the sample data
  const sample = s.sample();
  const keys = (d) => d.sections.flatMap((x) => x.entries.map((e) => e.key));
  const html = s.page();
  console.log(JSON.stringify({ sampleKeys: keys(sample), sampleSections: sample.sections.map((x) => x.name), html }));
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
    done = subprocess.run([node, "-e", NODE_RENDER], input="{}", capture_output=True, text=True, encoding="utf-8", cwd=root, timeout=30)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["sampleKeys"] and set(out["sampleKeys"]) == {e["key"] for e in cs.SETTINGS}, "the preview stub must list every registry entry"
    assert out["sampleSections"] == list(cs.SECTIONS)
    for e in cs.SETTINGS:
        assert f'data-setting-row="{e["key"]}"' in out["html"], e["key"]
        assert e["label"].replace("&", "&amp;") in out["html"], e["label"]
        assert e["help"] in out["html"], e["key"]
        for value, label in e.get("choices", ()):
            assert f'value="{value}"' in out["html"] and label.replace("'", "'") in out["html"].replace("&#39;", "'"), (e["key"], value)
