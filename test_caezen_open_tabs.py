"""Tests for remembering the open chat tabs (caezen_open_tabs, caezen_app_open_tabs mixed into caezen_app.Api)."""
import json

from caezen_app import Api
from caezen_data import Chat, Job, Project, Snapshot
from caezen_open_tabs import MAX_TABS, load_tabs, save_tabs, tabs_path

NOW = 1_800_000_000_000


def chat(cid, title="T"):
    return Chat(id=cid, title=title, mtime=NOW - 1000, msgs=3, cwd="C:/nowhere")


def make_api(tmp_path, chats, state=None, variant="", jobs=None):
    state_file = tmp_path / "chat-state.json"
    if state is not None:
        state_file.write_text(json.dumps(state), encoding="utf-8")
    api = Api(snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, jobs=jobs or {}, errors=[]),
              projects_loader=lambda: [Project("misc", "Misc", "", "#888", misc=True)], chat_state_path=state_file, assign_path=tmp_path / "assign.json",
              now_ms=lambda: NOW, variant=variant)
    api._open_tabs_path = tabs_path(tmp_path, variant)
    return api


def test_path_is_per_variant(tmp_path):
    assert tabs_path(tmp_path, "").name == "open-tabs.json"
    assert tabs_path(tmp_path, "newlook").name == "open-tabs-newlook.json"


def test_save_then_load_round_trips_in_order(tmp_path):
    p = tmp_path / "open-tabs.json"
    save_tabs(p, ["b", "a", "c"], "a")
    assert load_tabs(p) == (["b", "a", "c"], "a")
    assert not list(tmp_path.glob("*.tmp"))  # written atomically: no temp file left


def test_save_cleans_input(tmp_path):
    p = tmp_path / "open-tabs.json"
    save_tabs(p, ["a", "a", "../x", "", 5, "b"], "zz")  # dupes, unsafe, non-strings dropped; unknown active dropped
    assert load_tabs(p) == (["a", "b"], None)
    save_tabs(p, [f"c{i}" for i in range(MAX_TABS + 10)], None)
    assert len(load_tabs(p)[0]) == MAX_TABS


def test_missing_or_corrupt_file_is_empty(tmp_path):
    p = tmp_path / "open-tabs.json"
    assert load_tabs(p) == ([], None)
    for bad in ("{not json", '{"tabs": "nope"}', '["a"]'):
        p.write_text(bad, encoding="utf-8")
        assert load_tabs(p) == ([], None)


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    p = tmp_path / "open-tabs.json"
    save_tabs(p, ["a"], None)

    def boom(*a):
        raise OSError("locked")

    monkeypatch.setattr("caezen_open_tabs.os.replace", boom)
    try:
        save_tabs(p, ["b"], None)
    except OSError:
        pass
    monkeypatch.undo()
    assert load_tabs(p) == (["a"], None)


def test_api_save_and_offer(tmp_path):
    api = make_api(tmp_path, [chat("a", "Alpha"), chat("b", "Beta")])
    assert api.save_open_tabs(["b", "a"], "a")["ok"]
    r = api.open_tabs_offer()
    assert r["ok"] and r["mode"] == "auto"
    assert [c["id"] for c in r["chats"]] == ["b", "a"]
    assert [c["title"] for c in r["chats"]] == ["Beta", "Alpha"]
    assert r["active"] == "a"
    assert "project" in r["chats"][0]


def test_offer_drops_missing_and_archived_chats(tmp_path):
    api = make_api(tmp_path, [chat("a"), chat("b"), chat("c")], state={"b": {"archived": True}})
    api.save_open_tabs(["gone", "a", "b", "c"], "b")
    r = api.open_tabs_offer()
    assert [c["id"] for c in r["chats"]] == ["a", "c"]
    assert r["active"] is None  # the active one is archived


def test_offer_empty_when_nothing_saved_or_nothing_left(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    assert api.open_tabs_offer()["chats"] == []
    api.save_open_tabs(["gone"], None)
    assert api.open_tabs_offer()["chats"] == []


def test_offer_off_when_setting_is_off(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    api.save_open_tabs(["a"], "a")
    api._start_alerts(lambda *a: None, settings_path=tmp_path / "settings.json", start=False)
    assert api.set_alert_settings({"reopen_mode": "off"})["settings"]["reopen_mode"] == "off"
    r = api.open_tabs_offer()
    assert r["ok"] and r["mode"] == "off" and r["chats"] == []
    api.set_alert_settings({"reopen_mode": "ask"})
    assert api.open_tabs_offer()["mode"] == "ask" and api.open_tabs_offer()["chats"]


def test_setting_defaults_on(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    api._start_alerts(lambda *a: None, settings_path=tmp_path / "settings.json", start=False)
    assert api.alert_settings()["settings"]["reopen_mode"] == "auto"
    assert api.open_tabs_offer()["mode"] == "auto"


def test_variant_window_never_touches_the_main_list(tmp_path):
    main = make_api(tmp_path, [chat("a")])
    other = make_api(tmp_path, [chat("a")], variant="newlook")
    main.save_open_tabs(["a"], "a")
    other.save_open_tabs([], None)
    assert main.open_tabs_offer()["chats"][0]["id"] == "a"
    assert other.open_tabs_offer()["chats"] == []
    assert (tmp_path / "open-tabs-newlook.json").exists()


def test_bad_arguments_do_not_raise(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    assert api.save_open_tabs("nope", 3)["ok"] is False
    assert api.open_tabs_offer()["chats"] == []


def test_a_trailing_newline_is_not_a_safe_id(tmp_path):
    p = tmp_path / "open-tabs.json"
    save_tabs(p, ["a\n", "b"], None)
    assert load_tabs(p) == (["b"], None)


def test_save_uses_its_own_temp_file(tmp_path):
    p = tmp_path / "open-tabs.json"
    stale = tmp_path / "open-tabs.json.tmp"
    stale.write_text("another writer's half-written file", encoding="utf-8")
    save_tabs(p, ["a"], None)
    assert stale.read_text(encoding="utf-8") == "another writer's half-written file"
    assert load_tabs(p) == (["a"], None)
    assert [f.name for f in tmp_path.iterdir() if f != stale and f != p] == []


def test_offer_includes_a_running_background_chat_without_a_transcript(tmp_path):
    jobs = {"j1": Job("j1abc", "busy", "working", name="Overnight run"), "j2": Job("j2abc", "", "done")}
    api = make_api(tmp_path, [chat("a")], jobs=jobs)
    api.save_open_tabs(["j1", "a", "j2"], "j1")
    r = api.open_tabs_offer()
    assert [(c["id"], c["title"]) for c in r["chats"]] == [("j1", "Overnight run"), ("a", "T")]
    assert r["active"] == "j1"


def test_an_unknown_reopen_mode_changes_nothing(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    api._start_alerts(lambda *a: None, settings_path=tmp_path / "settings.json", start=False)
    api.set_alert_settings({"reopen_mode": "ask"})
    assert api.set_alert_settings({"reopen_mode": "bogus", "usage_alerts": "off"})["settings"]["reopen_mode"] == "ask"


def test_the_settings_getter_returns_the_reopen_mode_migrated(tmp_path):
    api = make_api(tmp_path, [chat("a")])
    settings = tmp_path / "settings.json"
    settings.write_text('{"reopen_offer": false}', encoding="utf-8")
    api._start_alerts(lambda *a: None, settings_path=settings, start=False)
    assert api.alert_settings()["settings"]["reopen_mode"] == "off"
    api.set_alert_settings({"reopen_mode": "ask"})
    assert api.alert_settings()["settings"]["reopen_mode"] == "ask"
