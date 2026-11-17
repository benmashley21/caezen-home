"""Chat search through the Caezen Home bridge: start, poll, archived chats left out, and a newer search cancelling the older.

Transcripts are written under a temp ~/.claude/projects; the chats and projects are given directly.
"""
import json

from caezen_app import Api
from caezen_data import Chat, Project, Snapshot


def _api(tmp, chats, archived=()):
    root = tmp / "projects"
    for chat in chats:
        folder = root / "proj"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{chat.id}.jsonl").write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": f"notes about {chat.title} gantt"}})
            + "\n", encoding="utf-8")
    state = tmp / "chat-state.json"
    state.write_text(json.dumps({cid: {"archived": True, "archived_at": "2026-11-01T00:00:00+00:00"}
                                 for cid in archived}), encoding="utf-8")
    projects = [Project("misc", "Misc", str(tmp / "misc"), "#8a94a6", (), "", True)]
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        chat_state_path=state,
        memory_root=root,
        apps_root=tmp,
        home_dir=tmp,
    )
    return api


def _wait(api, search_id):
    api._chat_search._thread.join(5)
    return api.chat_search_poll(search_id)


def test_a_search_finds_the_chats_whose_text_matches_with_their_titles(short_tmp):
    api = _api(short_tmp, [Chat("c1", "Export fix", 1000, 2, ""), Chat("c2", "Other", 900, 2, "")])
    started = api.chat_search_start("gantt")
    assert started["ok"] and started["total"] == 2
    result = _wait(api, started["id"])
    assert result["ok"] and result["done"] is True
    assert [h["id"] for h in result["hits"]] == ["c1", "c2"]
    assert result["hits"][0]["title"] == "Export fix"


def test_archived_chats_are_left_out_unless_asked_for(short_tmp):
    api = _api(short_tmp, [Chat("c1", "Live", 1000, 2, ""), Chat("c2", "Old", 900, 2, "")], archived=["c2"])
    assert api.chat_search_start("gantt")["total"] == 1
    assert api.chat_search_start("gantt", include_archived=True)["total"] == 2


def test_a_newer_search_cancels_the_older_one_and_its_poll_says_so(short_tmp):
    api = _api(short_tmp, [Chat("c1", "Live", 1000, 2, "")])
    first = api.chat_search_start("gantt")
    second = api.chat_search_start("gantt")
    assert second["id"] != first["id"]
    old = api.chat_search_poll(first["id"])
    assert old["ok"] is False and old["cancelled"] is True
    assert _wait(api, second["id"])["hits"]


def test_polling_an_unknown_search_is_refused_without_error(short_tmp):
    api = _api(short_tmp, [])
    assert api.chat_search_poll(999)["ok"] is False


def test_an_empty_query_finishes_with_no_hits(short_tmp):
    api = _api(short_tmp, [Chat("c1", "Live", 1000, 2, "")])
    started = api.chat_search_start("   ")
    result = _wait(api, started["id"])
    assert result["done"] is True and result["hits"] == []
