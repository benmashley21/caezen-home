"""Tests for caezen_todo (parse, lossless edits) and caezen_todo_store (safe writes, backups, MEMORY.md index).
All names and files are invented."""
import os
import re
import subprocess

import pytest

import caezen_todo_store as store
from caezen_todo import Doc, Gone, TodoError, clean, items, new_file

TODAY = "2026-12-02"
SAMPLE = """---
name: todo
description: This project's to-do list (open, parked and done items). Read it when starting work here; change it with /todo.
metadata:
  type: project
---

Some notes Alex wrote by hand.

- [ ] Send the invoice export to Acme
  id: t4k9x2
  added: 2026-12-01
  from: Acme Portal
  parked: yes
  waiting: Alex - sign-off on the layout
  next: send it once signed off
  colour: teal
- [ ] Check the VAT column
  id: t7m1qa
  added: 2026-11-30
- [x] Rework the login page
  id: t0a0a0
  added: 2026-11-28
  done: 2026-12-01

## Footer
Left alone.
"""


def lf(text):
    return text.replace("\r\n", "\n")


def test_parse_reads_every_key():
    got = items(SAMPLE)

    assert [(i["id"], i["done"], i["parked"]) for i in got] == [("t4k9x2", False, True), ("t7m1qa", False, False), ("t0a0a0", True, False)]
    first = got[0]
    assert first["title"] == "Send the invoice export to Acme"
    assert (first["waiting"], first["next"], first["from"], first["added"]) == ("Alex - sign-off on the layout", "send it once signed off", "Acme Portal", "2026-12-01")
    assert got[2]["done_on"] == "2026-12-01"


@pytest.mark.parametrize("variant", [
    lambda t: t,
    lambda t: t.replace("\n", "\r\n"),
    lambda t: "﻿" + t,
    lambda t: "﻿" + t.replace("\n", "\r\n"),
    lambda t: t.replace("\n  ", "\n\t"),
    lambda t: t.rstrip("\n"),
])
def test_round_trip_is_byte_identical(variant):
    text = variant(SAMPLE)

    assert Doc(text).render() == text
    assert [i["id"] for i in items(text)] == ["t4k9x2", "t7m1qa", "t0a0a0"]


def test_unknown_keys_and_foreign_text_survive_an_edit():
    doc = Doc(SAMPLE)
    doc.set_done("t7m1qa", True, TODAY)
    out = doc.render()

    assert "  colour: teal\n" in out and "Some notes Alex wrote by hand." in out and out.endswith("## Footer\nLeft alone.\n")
    assert out.startswith(SAMPLE.split("- [ ] Check")[0])


def test_an_item_without_an_id_is_read_only_with_a_reason():
    text = "- [ ] No id here\n  added: 2026-12-01\n"

    (item,) = items(text)

    assert item["readonly"] and item["id"] == "" and "no id" in item["problem"]
    with pytest.raises(Gone):
        Doc(text).set_done("", True, TODAY)


def test_duplicate_ids_are_read_only_and_refused():
    text = "- [ ] One\n  id: t11111\n- [ ] Two\n  id: t11111\n"

    assert [i["readonly"] for i in items(text)] == [True, True]
    with pytest.raises(TodoError):
        Doc(text).delete("t11111")


def test_add_puts_the_new_item_after_the_open_ones_before_done_ones():
    doc = Doc(SAMPLE)

    new_id = doc.add("  Ring   Acme\tabout  the\nlayout ", TODAY, "Alex - reply", "chase on Friday")

    got = items(doc.render())
    assert [i["title"] for i in got] == ["Send the invoice export to Acme", "Check the VAT column", "Ring Acme about the layout", "Rework the login page"]
    added = got[2]
    assert re.fullmatch(r"t[0-9a-z]{5}", new_id) and added["id"] == new_id
    assert (added["added"], added["from"], added["waiting"], added["next"], added["parked"]) == (TODAY, "Caezen Home", "Alex - reply", "chase on Friday", False)


def test_add_to_a_file_with_only_done_items_goes_before_them():
    doc = Doc("- [x] Old\n  id: t00001\n")

    doc.add("New", TODAY)

    assert [i["title"] for i in items(doc.render())] == ["New", "Old"]


def test_add_to_an_empty_list_and_a_file_without_a_final_newline():
    doc = Doc(new_file())
    doc.add("First", TODAY)
    assert doc.render().startswith("---\nname: todo\n") and [i["title"] for i in items(doc.render())] == ["First"]

    tail = Doc("- [ ] Last\n  id: t00001")
    tail.add("Next", TODAY)
    assert [i["title"] for i in items(tail.render())] == ["Last", "Next"] and tail.render().startswith("- [ ] Last\n  id: t00001\n- [ ] Next")


def test_add_keeps_crlf_and_the_tab_indent():
    text = SAMPLE.replace("\n  ", "\n\t").replace("\n", "\r\n")
    doc = Doc(text)

    doc.add("Another", TODAY)

    out = doc.render()
    assert "\r\n" in out and not re.search(r"(?<!\r)\n", out)
    assert re.search(r"- \[ \] Another\r\n\tid: t[0-9a-z]{5}\r\n\tadded: 2026-12-02\r\n\tfrom: Caezen Home\r\n", out)


def test_add_refuses_an_empty_title():
    with pytest.raises(TodoError):
        Doc(SAMPLE).add("  \n\t ", TODAY)


def test_new_ids_are_unique_and_well_formed():
    doc = Doc("")
    seen = set()
    for n in range(300):
        seen.add(doc.add(f"Item {n}", TODAY))

    assert len(seen) == 300 and all(re.fullmatch(r"t[0-9a-z]{5}", i) for i in seen)


def test_set_done_moves_the_item_to_the_done_block_and_back():
    doc = Doc(SAMPLE)

    doc.set_done("t4k9x2", True, TODAY)
    got = items(doc.render())
    assert [(i["id"], i["done"]) for i in got] == [("t7m1qa", False), ("t0a0a0", True), ("t4k9x2", True)]
    assert got[2]["done_on"] == TODAY and "- [x] Send the invoice export to Acme\n" in doc.render()

    doc.set_done("t4k9x2", False, TODAY)
    got = items(doc.render())
    assert [(i["id"], i["done"]) for i in got] == [("t7m1qa", False), ("t4k9x2", False), ("t0a0a0", True)]
    assert got[1]["done_on"] == "" and got[1]["parked"] and got[1]["waiting"]


def test_set_done_to_its_own_state_changes_nothing():
    doc = Doc(SAMPLE)
    doc.set_done("t0a0a0", True, TODAY)
    doc.set_done("t7m1qa", False, TODAY)

    assert doc.render() == SAMPLE


def test_edit_touching_one_item_leaves_the_others_lines_alone():
    doc = Doc(SAMPLE)
    doc.set_parked("t7m1qa", True, "Acme - Key Vault")
    out = doc.render()

    before, after = SAMPLE.split("- [ ] Check the VAT column"), out.split("- [ ] Check the VAT column")
    assert before[0] == after[0]
    assert after[1].endswith(before[1][before[1].index("- [x] Rework"):])
    assert items(out)[1]["parked"] and items(out)[1]["waiting"] == "Acme - Key Vault"


def test_unpark_removes_only_the_parked_line():
    doc = Doc(SAMPLE)

    doc.set_parked("t4k9x2", False)

    out = doc.render()
    assert "parked:" not in out and items(out)[0]["waiting"] == "Alex - sign-off on the layout"
    assert out == SAMPLE.replace("  parked: yes\n", "")


def test_park_waiting_is_replaced_or_cleared():
    doc = Doc(SAMPLE)
    doc.set_parked("t4k9x2", True, "Dana - reply")
    assert items(doc.render())[0]["waiting"] == "Dana - reply"
    doc.set_parked("t4k9x2", True, "")
    assert items(doc.render())[0]["waiting"] == ""


def test_edit_title_changes_only_the_title_line():
    doc = Doc(SAMPLE)

    doc.edit_title("t0a0a0", "Rework the sign-in page")

    assert doc.render() == SAMPLE.replace("- [x] Rework the login page", "- [x] Rework the sign-in page")
    with pytest.raises(TodoError):
        doc.edit_title("t0a0a0", "   ")


def test_delete_removes_exactly_that_item():
    doc = Doc(SAMPLE)

    doc.delete("t7m1qa")

    assert doc.render() == SAMPLE.replace("- [ ] Check the VAT column\n  id: t7m1qa\n  added: 2026-11-30\n", "")


def test_unknown_id_is_gone():
    for call in (lambda d: d.set_done("tzzzzz", True, TODAY), lambda d: d.delete("tzzzzz"), lambda d: d.edit_title("tzzzzz", "x"),
                 lambda d: d.set_parked("tzzzzz", True)):
        with pytest.raises(Gone):
            call(Doc(SAMPLE))


def test_clean_makes_one_short_line():
    assert clean("a\r\nb\tc\x00d e", 50) == "a b cd e"
    assert len(clean("x" * 1000, 200)) == 200


def test_item_lines_with_odd_spacing_are_read():
    got = items("-   [X]   Spaced out   \n \tid:t22222\n\t  added :  2026-12-01  \n")

    assert got[0]["title"] == "Spaced out" and got[0]["done"] and got[0]["id"] == "t22222" and got[0]["added"] == "2026-12-01"


# ----- the store -----


@pytest.fixture
def mem(short_tmp):
    folder = short_tmp / "home" / ".claude" / "projects" / "C--Users-Ann-Apps-AcmePortal" / "memory"
    folder.mkdir(parents=True)
    return folder


def _home(mem):
    return mem.parents[3]


def _backups(mem):
    folder = store.backup_dir(_home(mem))
    return sorted(folder.iterdir()) if folder.exists() else []


def test_first_add_creates_the_file_and_the_index_line_once(mem):
    created, saved, warning = store.change(mem, _home(mem), lambda d: d.add("First", TODAY))
    store.change(mem, _home(mem), lambda d: d.add("Second", TODAY))

    assert (created, saved) == (True, True) and warning == ""
    text = (mem / "todo.md").read_text("utf-8")
    assert text.startswith("---\nname: todo\n") and [i["title"] for i in items(text)] == ["First", "Second"]
    index = (mem / "MEMORY.md").read_text("utf-8")
    assert index == "# Memory index\n\n- [todo](todo.md) — this project's to-do list; read it when starting work, change it with /todo\n"
    assert len(_backups(mem)) == 1  # the second add backed up the first file; creating one has nothing to back up


def test_an_existing_index_gets_the_line_appended_without_other_changes(mem):
    original = "# Memory index\r\n\r\n- [feedback](feedback.md) — small fixes"
    (mem / "MEMORY.md").write_bytes(original.encode())

    store.change(mem, _home(mem), lambda d: d.add("First", TODAY))

    got = (mem / "MEMORY.md").read_bytes().decode()
    assert got.startswith(original + "\r\n- [todo](todo.md) — ") and got.count("todo.md") == 1


def test_an_index_that_already_links_todo_is_not_duplicated(mem):
    (mem / "MEMORY.md").write_text("# Memory index\n\n- [Tasks](todo.md) — mine\n", "utf-8")

    store.change(mem, _home(mem), lambda d: d.add("First", TODAY))

    assert (mem / "MEMORY.md").read_text("utf-8").count("todo.md") == 1


def test_every_change_backs_up_the_old_file_first(mem):
    (mem / "todo.md").write_text(SAMPLE, "utf-8", newline="")

    store.change(mem, _home(mem), lambda d: d.set_done("t7m1qa", True, TODAY))

    (backup,) = _backups(mem)
    assert re.fullmatch(r"\d{8}-\d{6}-C--Users-Ann-Apps-AcmePortal-todo\.md", backup.name)
    assert backup.read_text("utf-8") == SAMPLE


def test_no_change_means_no_write_and_no_backup(mem):
    (mem / "todo.md").write_text(SAMPLE, "utf-8", newline="")

    assert store.change(mem, _home(mem), lambda d: d.set_done("t0a0a0", True, TODAY)) == (False, False, "")
    assert not _backups(mem)


def test_a_chat_edit_made_since_the_page_loaded_is_kept(mem):
    path = mem / "todo.md"
    path.write_text(SAMPLE, "utf-8", newline="")
    store.read(mem)  # what the page showed
    path.write_text(SAMPLE + "- [ ] Added by a chat\n  id: t99999\n", "utf-8", newline="")  # a chat adds an item

    store.change(mem, _home(mem), lambda d: d.set_done("t7m1qa", True, TODAY))

    got = {i["id"]: i for i in items(path.read_text("utf-8"))}
    assert "t99999" in got and got["t7m1qa"]["done"] and not got["t99999"]["done"]


def test_an_item_that_has_gone_writes_nothing(mem):
    path = mem / "todo.md"
    path.write_text(SAMPLE.replace("- [ ] Check the VAT column\n  id: t7m1qa\n  added: 2026-11-30\n", ""), "utf-8", newline="")
    before = path.read_bytes()

    with pytest.raises(Gone):
        store.change(mem, _home(mem), lambda d: d.set_done("t7m1qa", True, TODAY))

    assert path.read_bytes() == before and not _backups(mem)


def test_a_change_between_the_read_and_the_replace_is_applied_again(mem, monkeypatch):
    path = mem / "todo.md"
    path.write_text(SAMPLE, "utf-8", newline="")
    calls = []

    def sneaky():
        if not calls:
            calls.append(1)
            path.write_bytes(path.read_bytes() + b"- [ ] Slipped in\n  id: t88888\n")

    monkeypatch.setattr(store, "_hook", sneaky)

    store.change(mem, _home(mem), lambda d: d.set_done("t7m1qa", True, TODAY))

    out = items(path.read_text("utf-8"))
    assert any(i["id"] == "t88888" for i in out) and any(i["id"] == "t7m1qa" and i["done"] for i in out)
    assert not [p for p in mem.iterdir() if p.name.endswith(".tmp")]


def test_invalid_utf8_is_never_written(mem):
    path = mem / "todo.md"
    path.write_bytes(b"- [ ] Caf\xe9\n  id: t00001\n")

    with pytest.raises(TodoError, match="valid UTF-8"):
        store.change(mem, _home(mem), lambda d: d.add("More", TODAY))
    with pytest.raises(TodoError):
        store.read(mem)

    assert path.read_bytes() == b"- [ ] Caf\xe9\n  id: t00001\n" and not _backups(mem)


def test_bytes_are_kept_for_bom_and_crlf(mem):
    raw = ("﻿" + SAMPLE.replace("\n", "\r\n")).encode("utf-8")
    (mem / "todo.md").write_bytes(raw)

    store.change(mem, _home(mem), lambda d: d.set_done("t7m1qa", True, TODAY))

    out = (mem / "todo.md").read_bytes()
    assert out.startswith(b"\xef\xbb\xbf---\r\n") and b"\n" not in out.replace(b"\r\n", b"")


def test_no_temp_file_is_left_behind(mem):
    store.change(mem, _home(mem), lambda d: d.add("One", TODAY))

    assert sorted(p.name for p in mem.iterdir()) == ["MEMORY.md", "todo.md"]


def _junction(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("links are not available here")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_a_memory_folder_that_is_a_junction_is_written_through(short_tmp):
    real = short_tmp / "claude-memory" / "acme"
    real.mkdir(parents=True)
    projects = short_tmp / "home" / ".claude" / "projects" / "P-Acme"
    projects.mkdir(parents=True)
    _junction(projects / "memory", real)

    store.change(projects / "memory", short_tmp / "home", lambda d: d.add("Through the link", TODAY))

    assert "Through the link" in (real / "todo.md").read_text("utf-8") and (real / "MEMORY.md").exists()
    assert (projects / "memory").is_dir()  # the link itself was not replaced


# ----- review fixes -----


def test_a_read_only_memory_index_still_saves_the_list_and_warns(mem, monkeypatch):
    (mem / "MEMORY.md").write_text("# Memory index\n", "utf-8")
    real = store._replace

    def refuse(tmp, path):
        if path.name == "MEMORY.md":
            raise PermissionError("locked")
        real(tmp, path)

    monkeypatch.setattr(store, "_replace", refuse)
    monkeypatch.setattr(store, "REPLACE_TRIES", 1)

    created, saved, warning = store.change(mem, _home(mem), lambda d: d.add("First", TODAY))

    assert (created, saved) == (True, True) and "MEMORY.md" in warning and "todo.md" in warning
    assert [i["title"] for i in items((mem / "todo.md").read_text("utf-8"))] == ["First"]


@pytest.mark.parametrize("link", ["./todo.md", "Todo.md", "<todo.md>"])
def test_other_spellings_of_the_todo_link_count_as_indexed(mem, link):
    (mem / "MEMORY.md").write_text(f"# Memory index\n\n- [Tasks]({link}) — mine\n", "utf-8")

    store.change(mem, _home(mem), lambda d: d.add("First", TODAY))

    assert (mem / "MEMORY.md").read_text("utf-8").lower().count("todo.md") == 1


def test_a_file_over_the_size_cap_is_refused(mem, monkeypatch):
    (mem / "todo.md").write_bytes(b"x" * 100)
    monkeypatch.setattr(store, "FILE_MAX", 50)

    with pytest.raises(TodoError, match="too big"):
        store.change(mem, _home(mem), lambda d: d.add("More", TODAY))


def test_editing_never_shortens_a_long_title_a_chat_wrote():
    long = "L" * 500
    text = f"- [ ] {long}\n  id: t00001\n"
    doc = Doc(text)

    doc.edit_title("t00001", long)  # the box handed it back unchanged
    assert doc.render() == text
    doc.edit_title("t00001", long + " tail")
    assert items(doc.render())[0]["title"] == long + " tail"
    doc2 = Doc("")
    doc2.add("x" * 500, TODAY)
    assert len(items(doc2.render())[0]["title"]) == 200  # the cap is for new items only


def test_format_characters_are_stripped():
    assert clean("a‮b​c﻿d", 50) == "abcd"


def test_add_to_a_frontmatter_with_no_final_newline_puts_the_blank_line_before_the_item():
    doc = Doc("---\nname: todo\n---")

    doc.add("First", TODAY)

    assert doc.render().startswith("---\nname: todo\n---\n\n- [ ] First\n")


def test_moving_items_leaves_no_doubled_or_leading_blank_lines():
    text = "- [ ] A\n  id: t00001\n\n- [ ] B\n  id: t00002\n\n- [x] C\n  id: t00003\n"
    doc = Doc(text)
    doc.set_done("t00001", True, TODAY)
    out = doc.render()
    assert not out.startswith("\n") and "\n\n\n" not in out
    assert [i["id"] for i in items(out)] == ["t00002", "t00003", "t00001"]
    doc.delete("t00002")
    assert not doc.render().startswith("\n") and "\n\n\n" not in doc.render()
