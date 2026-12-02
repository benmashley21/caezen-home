"""Tests for the to-do methods on the Caezen Home bridge (caezen_app_todo), the parked to-do items on the Parked page
(caezen_todo_parked), the Memory tab leaving todo.md out, and the backups folder for to-do lists being pruned.
The home folder and the project list are temp data. All names are invented."""
import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

import caezen_backups_prune as bp
from caezen_app import Api
from caezen_data import Snapshot
from caezen_memory import encode, load, summarise
from caezen_memory_write import MemoryWriteError, save_note
from test_caezen_skills import _project

NOW = int(datetime(2026, 12, 2, 12, 0).timestamp() * 1000)
TODO = """---
name: todo
description: This project's to-do list.
metadata:
  type: project
---

- [ ] Send the invoice export
  id: t4k9x2
  added: 2026-12-01
  parked: yes
  waiting: Alex - sign-off on the layout
  next: send it once signed off
- [ ] Check the VAT column
  id: t7m1qa
  added: 2026-11-30
- [x] Rework the login page
  id: t0a0a0
  added: 2026-11-28
  done: 2026-12-01
  parked: yes
"""


def _api(tmp, home, projects):
    return Api(snapshot_loader=lambda: Snapshot(), projects_loader=lambda: projects, assign_path=tmp / "assign.json",
               chat_state_path=tmp / "chat-state.json", now_ms=lambda: NOW, memory_root=tmp / "projects", home_dir=home)


@pytest.fixture
def world(short_tmp):
    home = short_tmp / "home"
    folder = short_tmp / "AcmePortal"
    folder.mkdir()
    mem = home / ".claude" / "projects" / encode(folder) / "memory"
    mem.mkdir(parents=True)
    group = replace(_project("clients", folder, "Clients"), path="")
    return short_tmp, home, mem, [_project("acme", folder, "Acme Portal"), group]


def test_get_todo_lists_the_items_and_is_json(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")

    r = _api(tmp, home, projects).get_todo("acme")

    assert r["ok"] and r["exists"]
    assert [(i["id"], i["done"], i["parked"]) for i in r["items"]] == [("t4k9x2", False, True), ("t7m1qa", False, False), ("t0a0a0", True, True)]
    json.dumps(r)


def test_get_todo_without_a_file_is_an_empty_list(world):
    tmp, home, mem, projects = world

    assert _api(tmp, home, projects).get_todo("acme") == {"ok": True, "message": "", "items": [], "exists": False}


def test_a_group_and_an_unknown_project_have_no_list(world):
    tmp, home, mem, projects = world
    api = _api(tmp, home, projects)

    assert api.get_todo("clients")["ok"] is False and "group" in api.get_todo("clients")["message"]
    assert api.get_todo("nope")["ok"] is False
    assert api.todo_add("clients", "Nope")["ok"] is False and not any(home.rglob("todo.md"))


def test_add_creates_the_file_the_folder_and_the_index(world):
    tmp, home, mem, projects = world
    mem.rmdir()

    r = _api(tmp, home, projects).todo_add("acme", "  Call   Acme ")

    assert r["ok"] and [i["title"] for i in r["items"]] == ["Call Acme"]
    assert r["items"][0]["from"] == "Caezen Home" and r["items"][0]["added"] == "2026-12-02"
    assert "- [todo](todo.md)" in (mem / "MEMORY.md").read_text("utf-8")


def test_each_operation_changes_the_file_and_answers_with_the_new_list(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")
    api = _api(tmp, home, projects)

    r = api.todo_set_done("acme", "t7m1qa", True)
    assert r["ok"] and [(i["id"], i["done"]) for i in r["items"]] == [("t4k9x2", False), ("t0a0a0", True), ("t7m1qa", True)]
    assert r["items"][2]["done_on"] == "2026-12-02"

    r = api.todo_set_parked("acme", "t4k9x2", False)
    assert r["ok"] and not r["items"][0]["parked"]
    r = api.todo_set_parked("acme", "t4k9x2", True, "Dana - reply")
    assert r["items"][0]["parked"] and r["items"][0]["waiting"] == "Dana - reply"

    r = api.todo_edit("acme", "t4k9x2", "Send the export")
    assert r["items"][0]["title"] == "Send the export"

    r = api.todo_delete("acme", "t0a0a0")
    assert r["ok"] and [i["id"] for i in r["items"]] == ["t4k9x2", "t7m1qa"]
    assert len(list((home / ".claude" / "caezen" / "backups" / "todo").iterdir())) == 5


def test_an_item_that_changed_elsewhere_gives_a_friendly_message_and_the_fresh_list(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO.replace("- [ ] Check the VAT column\n  id: t7m1qa\n  added: 2026-11-30\n", ""), "utf-8", newline="")
    before = (mem / "todo.md").read_bytes()

    r = _api(tmp, home, projects).todo_set_done("acme", "t7m1qa", True)

    assert r["ok"] is False and "changed elsewhere" in r["message"] and "reloaded" in r["message"]
    assert [i["id"] for i in r["items"]] == ["t4k9x2", "t0a0a0"] and (mem / "todo.md").read_bytes() == before


def test_a_file_that_is_not_utf8_is_refused_with_a_message(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_bytes(b"- [ ] Caf\xe9\n  id: t00001\n")
    api = _api(tmp, home, projects)

    assert "UTF-8" in api.get_todo("acme")["message"]
    r = api.todo_add("acme", "More")
    assert r["ok"] is False and "UTF-8" in r["message"] and (mem / "todo.md").read_bytes() == b"- [ ] Caf\xe9\n  id: t00001\n"


def test_an_empty_title_is_refused_and_a_missing_id_is_not_changed(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text("- [ ] No id\n", "utf-8")
    api = _api(tmp, home, projects)

    assert api.todo_add("acme", "   ")["ok"] is False
    assert api.todo_set_done("acme", "", True)["ok"] is False
    assert (mem / "todo.md").read_text("utf-8") == "- [ ] No id\n"


# ----- the To-do page (open items and parked ones) -----


def test_open_items_join_the_page_with_a_section_and_done_ones_do_not(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")
    (mem / "park-invoices.md").write_text("---\nname: park-invoices\ndescription: Invoice export - parked 28 Nov 2026\n---\n**Next step:** Ring Alex.\n", "utf-8")

    data = _api(tmp, home, projects).get_parked()

    assert [(i["kind"], i["section"], i["thread"]) for i in data["items"]] == [
        ("todo", "parked", "Send the invoice export"), ("todo", "todo", "Check the VAT column"), ("note", "parked", "Invoice export")]
    card = data["items"][0]
    plain = data["items"][1]
    assert plain["todo_id"] == "t7m1qa" and plain["project_key"] == "acme" and plain["parked"] == "30 Nov 2026" and plain["waiting"] == []
    assert card["project"] == "Acme Portal" and card["project_key"] == "acme" and card["todo_id"] == "t4k9x2"
    assert card["waiting"] == [{"who": "Alex", "what": "sign-off on the layout", "since": ""}]
    assert card["next"] == "send it once signed off" and card["parked"] == "1 Dec 2026" and card["path"].endswith("todo.md#t4k9x2")
    assert data["waiting_on"] == ["Alex"]
    json.dumps(data)


def test_parked_for_a_project_includes_its_parked_todos_and_a_parents_view_includes_the_children(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")
    api = _api(tmp, home, [replace(projects[0], parent="clients"), projects[1]])

    assert [i["thread"] for i in api.get_parked_for("acme")["items"]] == ["Send the invoice export"]  # the project tab's Parked section: no open items
    assert [i["thread"] for i in api.get_parked_for("clients")["items"]] == ["Send the invoice export"]


def test_unparking_moves_it_to_the_todo_section_and_ticking_removes_it(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")
    api = _api(tmp, home, projects)

    def sections():
        return [(i["thread"], i["section"]) for i in api.get_parked()["items"]]

    api.todo_set_parked("acme", "t4k9x2", False)
    assert sections() == [("Send the invoice export", "todo"), ("Check the VAT column", "todo")]
    api.todo_set_parked("acme", "t4k9x2", True)
    api.todo_set_done("acme", "t4k9x2", True)
    assert sections() == [("Check the VAT column", "todo")]


def test_park_notes_carry_the_parked_section(world):
    tmp, home, mem, projects = world
    (mem / "park-invoices.md").write_text("---\nname: park-invoices\ndescription: Invoice export - parked 28 Nov 2026\n---\n**Next step:** Ring Alex.\n", "utf-8")

    items = _api(tmp, home, projects).get_parked()["items"]

    assert [(i["kind"], i["section"]) for i in items] == [("note", "parked")]


def test_a_todo_file_that_cannot_be_read_does_not_break_the_page(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_bytes(b"\xff\xfe broken")

    assert _api(tmp, home, projects).get_parked()["items"] == []


# ----- the Memory tab, and the backups -----


def test_the_memory_tab_leaves_todo_md_out_and_a_note_cannot_take_its_name(world):
    tmp, home, mem, projects = world
    root = home / ".claude" / "projects"
    (mem / "todo.md").write_text(TODO, "utf-8", newline="")
    (mem / "MEMORY.md").write_text("# Memory index\n\n- [todo](todo.md) — list\n", "utf-8")
    (mem / "feedback.md").write_text("---\nname: feedback\ndescription: x\nmetadata:\n  type: feedback\n---\nbody\n", "utf-8")

    data = load(mem, root)

    assert [f["file"] for f in data["files"]] == ["feedback.md"] and "todo.md" in data["index_md"] and summarise(mem, root) == 1
    with pytest.raises(MemoryWriteError):
        save_note(mem, root, slug="todo", description="d", type_="project", body="b")


def test_todo_backups_are_pruned_five_per_project_and_other_names_are_left_alone(short_tmp):
    now = datetime(2026, 12, 2, 12, 0)
    root = short_tmp / "backups"
    folder = root / "todo"
    folder.mkdir(parents=True)

    def stamp(days):
        return (now - timedelta(days=days)).strftime("%Y%m%d-%H%M%S")

    for i in range(7):
        (folder / f"{stamp(50 + i)}-C--Users-Ann-AcmePortal-todo.md").write_text("a")
        (folder / f"{stamp(50 + i)}-2-C--Users-Ann-Other-todo.md").write_text("b")
    (folder / f"{stamp(90)}-notes.txt").write_text("not ours")

    result = bp.prune(root, now)

    assert result["kinds"]["todo:C--Users-Ann-AcmePortal-todo.md"]["count"] == 2
    assert result["kinds"]["todo:C--Users-Ann-Other-todo.md"]["count"] == 2
    assert (folder / f"{stamp(90)}-notes.txt").exists()
    assert len(list(folder.iterdir())) == 11


def test_a_read_only_memory_index_does_not_fail_the_add(world, monkeypatch):
    import caezen_todo_store as store
    tmp, home, mem, projects = world
    (mem / "MEMORY.md").write_text("# Memory index\n", "utf-8")
    real = store._replace

    def refuse(tmp_name, path):
        if path.name == "MEMORY.md":
            raise PermissionError("locked")
        real(tmp_name, path)

    monkeypatch.setattr(store, "_replace", refuse)
    monkeypatch.setattr(store, "REPLACE_TRIES", 1)

    r = _api(tmp, home, projects).todo_add("acme", "First")

    assert r["ok"] is True and "Couldn't add the line to MEMORY.md" in r["message"] and [i["title"] for i in r["items"]] == ["First"]


def test_a_failed_read_after_a_change_carries_no_items(world):
    tmp, home, mem, projects = world
    (mem / "todo.md").write_bytes(b"- [ ] Caf\xe9\n  id: t00001\n")

    r = _api(tmp, home, projects).todo_add("acme", "More")

    assert r["ok"] is False and "items" not in r
