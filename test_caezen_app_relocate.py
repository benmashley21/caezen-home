"""Tests for the relocate methods on the Caezen Home bridge (caezen_app_relocate, mixed into caezen_app.Api).

The chat, its transcript, its job record, Claude's config and the assign file all live under tmp_path. The chat
fixtures come from test_caezen_chat_relocate, so the folders and ids match those tests.
"""
import json

from caezen_app import Api
from caezen_data import Chat, Job, Snapshot, load_overrides
from caezen_memory import encode
from caezen_projects import ProjectStore, is_trusted
from test_caezen_chat_relocate import (
    HOME, NEW, OLD, SHORT, SID, chat, finished_job, jl, make_roots, project, setup_chat,
)


def add_chat(roots, sid: str) -> None:
    """A second chat that started in OLD, with a transcript of its own and no job record."""
    folder = roots.claude_projects / encode(OLD)
    (folder / f"{sid}.jsonl").write_bytes(jl({"type": "user", "cwd": OLD, "message": {"content": "another chat"}}))


def make_api(tmp_path, *, chats, jobs, projects=None, roots=None):
    roots = roots or make_roots(tmp_path)
    roots.claude_config.write_text(json.dumps({"projects": {}}), encoding="utf-8")
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, jobs=dict(jobs), errors=[]),
        projects_loader=lambda: list(projects if projects is not None else [project()]),
        store=ProjectStore(tmp_path / "projects.json", claude_config=roots.claude_config),
        move_roots=roots, assign_path=tmp_path / "assign.json", home_dir=HOME,
        now_ms=lambda: 1_800_000_000_000,
    )
    return api, roots


def test_plan_reports_the_move_and_changes_nothing(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    before = (src.read_bytes(), state.read_bytes())
    api, _ = make_api(tmp_path, chats=[chat()], jobs={SID: finished_job()}, roots=roots)

    result = api.plan_relocate_chat(SID, "tide")

    assert result["ok"] is True and result["blockers"] == []
    assert result["from"] == OLD and result["to"] == NEW
    assert result["default"] is True and result["rewrites"] == 2
    assert (src.read_bytes(), state.read_bytes()) == before


def test_relocate_moves_the_chat_saves_its_project_and_trusts_the_new_folder(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    api, _ = make_api(tmp_path, chats=[chat()], jobs={SID: finished_job()}, roots=roots)

    result = api.relocate_chat(SID, "tide")

    assert result["ok"], result
    assert result["backup"] and (tmp_path / "backups").is_dir()
    assert not src.exists()
    assert (roots.claude_projects / encode(NEW) / f"{SID}.jsonl").is_file()
    assert load_overrides(tmp_path / "assign.json")[0][SID] == "tide"
    assert is_trusted(roots.claude_config, NEW)
    assert "chats" in result["data"]  # the fresh page data comes back with the result


def test_a_running_chat_is_refused_with_the_stop_first_reason_and_nothing_moves(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    before = src.read_bytes()
    api, _ = make_api(tmp_path, chats=[chat()], jobs={SID: Job(SHORT, "busy", "working", name="Tide", cwd=OLD)},
                      roots=roots)

    result = api.relocate_chat(SID, "tide")

    assert result["ok"] is False and "Stop it first" in result["message"]
    assert src.read_bytes() == before


def test_a_group_project_is_refused_because_it_has_no_folder(tmp_path):
    roots, src, _ = setup_chat(tmp_path)
    api, _ = make_api(tmp_path, chats=[chat()], jobs={SID: finished_job()}, projects=[project(path="")], roots=roots)

    result = api.relocate_chat(SID, "tide")

    assert result["ok"] is False and "no folder" in result["message"].lower()
    assert src.exists()


def test_a_chat_already_in_the_project_folder_is_reported_as_already_there(tmp_path):
    roots, src, _ = setup_chat(tmp_path)
    api, _ = make_api(tmp_path, chats=[chat(cwd=NEW)], jobs={SID: finished_job()}, roots=roots)

    result = api.relocate_chat(SID, "tide")

    assert result["ok"] is True and "already" in result["message"]
    assert src.exists()


def test_bulk_skips_a_running_chat_with_a_reason_moves_the_rest_and_reports_each(tmp_path):
    roots, src_running, _ = setup_chat(tmp_path)
    other = "99998888-7777-6666-5555-444433332222"
    add_chat(roots, other)
    running_job = Job(SHORT, "busy", "working", name="Tide", cwd=OLD)
    other_chat = Chat(other, "Another", 0, 1, OLD)
    api, _ = make_api(tmp_path, chats=[chat(), other_chat], jobs={SID: running_job}, roots=roots)

    result = api.relocate_chats_bulk([
        {"chat_id": SID, "project_key": "tide"},
        {"chat_id": other, "project_key": "tide"},
        {"chat_id": "nope", "project_key": "tide"},
    ])

    statuses = [r["status"] for r in result["results"]]
    assert statuses == ["skipped", "moved", "failed"]
    assert "Stop it first" in result["results"][0]["message"]
    assert src_running.exists()
    assert not (roots.claude_projects / encode(OLD) / f"{other}.jsonl").exists()
    assert (roots.claude_projects / encode(NEW) / f"{other}.jsonl").is_file()
    assert result["ok"] is True and "Moved 1 of 3" in result["message"]


def test_bulk_takes_pairs_as_two_element_lists_too(tmp_path):
    roots, _, _ = setup_chat(tmp_path)
    api, _ = make_api(tmp_path, chats=[chat()], jobs={SID: finished_job()}, roots=roots)

    result = api.relocate_chats_bulk([[SID, "tide"]])

    assert [r["status"] for r in result["results"]] == ["moved"]
