"""Tests for the small store of window state that survives restarts (caezen_ui_state) and its bridge methods."""
import json
import threading

import caezen_settings as cs
from caezen_ui_state import UiState
from test_caezen_app_alerts import make_api as _make


def make_api(tmp_path):
    api = _make(tmp_path)[0]
    api._ui_state = UiState(tmp_path / "ui-state.json")
    return api


def test_a_fresh_store_gives_the_defaults(tmp_path):
    api = make_api(tmp_path)
    assert api.ui_state() == {"ok": True, "message": "", "state": {"collapsed": [], "usage_metric": "share", "people_layout": "companies", "people_open": []}}


def test_set_ui_state_round_trips_through_the_file(tmp_path):
    api = make_api(tmp_path)
    assert api.set_ui_state("collapsed", ["zeta-works", "mid-site"])["ok"] is True
    assert api.set_ui_state("usage_metric", "raw")["ok"] is True
    again = UiState(tmp_path / "ui-state.json").read()  # a new process reads the same file
    assert again == {"collapsed": ["zeta-works", "mid-site"], "usage_metric": "raw", "people_layout": "companies", "people_open": []}
    assert api.ui_state()["state"] == again


def test_unknown_keys_and_bad_values_are_refused_and_change_nothing(tmp_path):
    api = make_api(tmp_path)
    api.set_ui_state("usage_metric", "raw")
    bad = [("nope", 1), ("usage_metric", "huge"), ("usage_metric", 3), ("collapsed", "zeta"), ("collapsed", [1]),
           ("collapsed", [""]), ("collapsed", ["a\nb"]), ("collapsed", ["a\n"]), ("collapsed", ["x" * 300]), ("collapsed", [["a"]]),
           ([], 1), (None, None)]
    for key, value in bad:
        r = api.set_ui_state(key, value)
        assert r["ok"] is False and r["message"], (key, value)
    assert api.ui_state()["state"] == {"collapsed": [], "usage_metric": "raw", "people_layout": "companies", "people_open": []}


def test_collapsed_is_deduplicated_and_keeps_order(tmp_path):
    api = make_api(tmp_path)
    api.set_ui_state("collapsed", ["b", "a", "b"])
    assert api.ui_state()["state"]["collapsed"] == ["b", "a"]


def test_a_long_collapsed_list_keeps_the_latest_500_instead_of_being_refused(tmp_path):
    api = make_api(tmp_path)
    assert api.set_ui_state("collapsed", ["k%d" % i for i in range(700)])["ok"] is True
    got = api.ui_state()["state"]["collapsed"]
    assert len(got) == 500 and got[0] == "k200" and got[-1] == "k699"


def test_a_failed_write_answers_not_ok_instead_of_raising(tmp_path, monkeypatch):
    api = make_api(tmp_path)

    def blocked(self, target):
        raise PermissionError("OneDrive has it open")
    monkeypatch.setattr(type(tmp_path), "replace", blocked)
    r = api.set_ui_state("usage_metric", "raw")
    assert r["ok"] is False and r["message"]


def test_writes_one_after_another_end_with_the_last_value(tmp_path):
    store = UiState(tmp_path / "ui-state.json")
    for i in range(30):
        store.set("collapsed", ["k%d" % i])
    assert store.read()["collapsed"] == ["k29"]


def test_the_window_colours_match_the_page_background_so_the_first_paint_does_not_jump():
    import re
    from pathlib import Path
    import caezen_win
    css = (Path(__file__).parent / "ui" / "styles.css").read_text(encoding="utf-8")
    light = re.search(r":root \{\s*--bg: (#[0-9a-f]{6})", css).group(1)
    dark = re.search(r':root\[data-theme="dark"\] \{\s*--bg: (#[0-9a-f]{6})', css).group(1)
    assert caezen_win.LIGHT_BG.lower() == light and caezen_win.DARK_BG.lower() == dark


def test_a_damaged_or_hand_edited_file_falls_back_per_key(tmp_path):
    path = tmp_path / "ui-state.json"
    path.write_text("{not json", encoding="utf-8")
    assert UiState(path).read() == {"collapsed": [], "usage_metric": "share", "people_layout": "companies", "people_open": []}
    path.write_text(json.dumps({"collapsed": ["ok", 5], "usage_metric": "raw", "extra": 1}), encoding="utf-8")
    assert UiState(path).read() == {"collapsed": [], "usage_metric": "raw", "people_layout": "companies", "people_open": []}


def test_keys_a_newer_build_wrote_are_kept_when_saving(tmp_path):
    path = tmp_path / "ui-state.json"
    path.write_text(json.dumps({"future": [1, 2]}), encoding="utf-8")
    UiState(path).set("usage_metric", "raw")
    assert json.loads(path.read_text(encoding="utf-8")) == {"future": [1, 2], "usage_metric": "raw"}


def test_concurrent_writes_leave_a_valid_file(tmp_path):
    store = UiState(tmp_path / "ui-state.json")
    threads = [threading.Thread(target=store.set, args=("collapsed", ["k%d" % i])) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert store.read()["collapsed"] in [["k%d" % i] for i in range(20)]  # whichever ran last, never a mix
    assert not list(tmp_path.glob("*.tmp"))


def test_a_variant_window_keeps_its_own_file(tmp_path):
    from caezen_ui_state import path_for
    assert path_for(tmp_path, "").name == "ui-state.json"
    assert path_for(tmp_path, "newlook").name == "ui-state-newlook.json"


def test_theme_is_a_general_choice_first_in_its_section_defaulting_to_system():
    e = cs.entry("theme")
    assert e["section"] == "General" and e["type"] == "choice" and e["default"] == "system" and e["variants"] is True
    assert e["choices"] == [("system", "Match Windows"), ("light", "Light"), ("dark", "Dark")]
    assert [x["key"] for x in cs.SETTINGS if x["section"] == "General"][0] == "theme"
    assert cs.check("theme", "dark") == "" and cs.check("theme", "blue")


def test_the_theme_saves_like_any_setting(tmp_path):
    api = make_api(tmp_path)
    assert api.alert_settings()["settings"]["theme"] == "system"
    assert api.set_setting("theme", "dark")["value"] == "dark"
    assert api.alert_settings()["settings"]["theme"] == "dark"
    assert api.set_setting("theme", "purple")["ok"] is False


def test_the_window_starts_in_the_chosen_theme_so_the_first_paint_matches():
    import caezen_win
    assert caezen_win.window_background("light") == caezen_win.LIGHT_BG
    assert caezen_win.window_background("dark") == caezen_win.DARK_BG
    assert caezen_win.ui_uri("file:///x/index.html", "dark") == "file:///x/index.html?theme=dark"
    assert caezen_win.ui_uri("file:///x/index.html", "light").endswith("?theme=light")
    assert caezen_win.ui_uri("file:///x/index.html", "system") == "file:///x/index.html"
    assert caezen_win.ui_uri("file:///x/index.html", "bogus") == "file:///x/index.html"


def test_the_people_page_choices_are_remembered_and_checked(tmp_path):
    api = make_api(tmp_path)
    assert api.set_ui_state("people_layout", "orgchart")["ok"] is True
    assert api.set_ui_state("people_open", ["+acme-group", "-acme-works"])["ok"] is True
    assert api.set_ui_state("people_layout", "grid")["ok"] is False
    assert api.set_ui_state("people_open", "acme")["ok"] is False
    state = api.ui_state()["state"]
    assert state["people_layout"] == "orgchart" and state["people_open"] == ["+acme-group", "-acme-works"]
