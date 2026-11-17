"""Rename chats: the name Caezen Home shows, kept as title_override in chat-state.json.

Covers the state rules, the rows the page gets, the bridge action and the tab title. Claude's own list keeps its name:
`claude --help` has no rename command, so nothing here edits Claude's files.
"""
import json

from caezen_app import Api
from caezen_chats import TITLE_MAX, chat_rows, clean_title, load_state, save_state, set_pinned, set_title
from caezen_data import Chat, Project, Snapshot


# ----- the state rules -----


def test_a_name_is_trimmed_and_its_spaces_collapsed():
    assert clean_title("  Gantt   export\tfix ") == "Gantt export fix"
    assert clean_title(None) == ""


def test_setting_a_name_stores_title_override_and_keeps_the_chat_flags():
    state = set_pinned({}, "c1", True, "2026-11-01T00:00:00+00:00")
    state = set_title(state, "c1", "Gantt fix")
    assert state["c1"]["title_override"] == "Gantt fix"
    assert state["c1"]["pinned"] is True


def test_an_empty_name_clears_the_override_and_drops_a_row_with_nothing_left():
    state = set_title({}, "c1", "Gantt fix")
    cleared = set_title(state, "c1", "")
    assert cleared == {}


def test_a_name_on_a_chat_that_is_not_pinned_or_archived_is_kept(tmp_path):
    path = tmp_path / "chat-state.json"
    save_state(set_title({}, "c1", "Renamed"), path)
    state, err = load_state(path)
    assert err is None and state == {"c1": {"title_override": "Renamed"}}


# ----- the rows the page gets -----


def test_the_rows_show_the_name_and_the_chats_own_title_is_left_alone():
    chat = Chat("c1", "Original title", 1000, 2, "C:\\x")
    rows = chat_rows([chat], [Project("misc", "Misc", "", "#888", (), "", True)], {},
                     set_title({}, "c1", "Gantt fix"), {})
    assert rows[0]["title"] == "Gantt fix"


def test_a_chat_without_a_name_keeps_its_title():
    chat = Chat("c1", "Original title", 1000, 2, "C:\\x")
    rows = chat_rows([chat], [Project("misc", "Misc", "", "#888", (), "", True)], {}, {}, {})
    assert rows[0]["title"] == "Original title"


# ----- through the bridge -----


def _api(tmp, chats):
    state = tmp / "chat-state.json"
    projects = [Project("misc", "Misc", str(tmp), "#888", (), "", True)]
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        chat_state_path=state,
        apps_root=tmp,
        home_dir=tmp,
    )
    return api, state


def _title(api, chat_id):
    return next(c["title"] for c in api.get_data()["chats"] if c["id"] == chat_id)


def test_rename_shows_everywhere_the_rows_go_and_is_saved(short_tmp):
    api, state = _api(short_tmp, [Chat("c1", "Original", 1000, 2, str(short_tmp))])
    result = api.rename_chat("c1", "  Gantt   fix ")
    assert result["ok"], result.get("message")
    assert _title(api, "c1") == "Gantt fix"
    assert json.loads(state.read_text(encoding="utf-8"))["c1"]["title_override"] == "Gantt fix"


def test_renaming_to_nothing_goes_back_to_the_chats_own_title(short_tmp):
    api, _ = _api(short_tmp, [Chat("c1", "Original", 1000, 2, str(short_tmp))])
    api.rename_chat("c1", "Gantt fix")
    assert api.rename_chat("c1", "   ")["ok"]
    assert _title(api, "c1") == "Original"


def test_a_name_over_the_limit_is_refused_and_nothing_changes(short_tmp):
    api, state = _api(short_tmp, [Chat("c1", "Original", 1000, 2, str(short_tmp))])
    result = api.rename_chat("c1", "x" * (TITLE_MAX + 1))
    assert result["ok"] is False and str(TITLE_MAX) in result["message"]
    assert not state.exists()


def test_renaming_a_chat_that_is_not_in_the_list_is_refused(short_tmp):
    api, _ = _api(short_tmp, [])
    assert api.rename_chat("nope", "Name")["ok"] is False


def test_the_terminal_tab_takes_the_name_too(short_tmp):
    api, _ = _api(short_tmp, [Chat("c1", "Original", 1000, 2, str(short_tmp))])
    api.rename_chat("c1", "Gantt fix")
    _, _, title, _ = api._chat_target("c1")
    assert title == "Gantt fix"
