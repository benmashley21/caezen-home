"""Review-fix tests for the People page's data layer: no lost text, read-only notes, conflicts, index matching, contact
anchoring, structure reads, reserved names, line endings and undoable deletes. Temp folders and invented people only."""
import json

import pytest

import caezen_people_contact as contact
import caezen_people_notes as notes
import caezen_people_structure as st
from caezen_app import Api
from caezen_data import Snapshot

NOTE = """---
name: ada-sample
description: Runs the sample workshop
metadata:
  type: reference
---
# Ada Sample

Works with [[bo-demo]].
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    people = tmp_path / "_people"
    people.mkdir()
    (people / "ada-sample.md").write_text(NOTE, "utf-8")
    (people / "bo-demo.md").write_text("---\nname: bo-demo\ndescription: Second\nmetadata:\n  type: reference\n---\n# Bo Demo\n\nSee [[ada-sample]].\n", "utf-8")
    (people / "MEMORY.md").write_text("# Memory index\n\n- [Ada Sample](ada-sample.md) — Runs the sample workshop\n- [Bo Demo](bo-demo.md) — Second\n", "utf-8")
    struct = tmp_path / "people" / "structure.json"
    monkeypatch.setenv("CAEZEN_PEOPLE_DIR", str(people))
    monkeypatch.setenv("CAEZEN_PEOPLE_STRUCTURE", str(struct))
    return people, struct


def api():
    return Api(snapshot_loader=lambda: Snapshot(), projects_loader=lambda: [])


def test_a_second_heading_in_the_body_is_content_and_survives(world):
    people, _ = world
    notes.save_note("ada-sample", "Ada Sample", "d", "Intro\n\n# Background\nMore")
    assert notes.get_note("ada-sample")["body"] == "Intro\n\n# Background\nMore"
    notes.save_note("ada-sample", "Ada Sample", "d", notes.get_note("ada-sample")["body"])
    assert "# Background\nMore" in (people / "ada-sample.md").read_text("utf-8")
    notes.save_note("ada-sample", "Ada Sample", "d", "# Ada Sample\n\nPasted whole")  # its own heading, pasted back, is not doubled
    assert (people / "ada-sample.md").read_text("utf-8").count("# Ada Sample") == 1


def test_big_or_odd_notes_are_read_only_and_never_truncated(world):
    people, _ = world
    big = "---\nname: big-one\ndescription: Big\nmetadata:\n  type: reference\n---\n# Big One\n\n" + "x" * (notes.BODY_MAX + 10)
    (people / "big-one.md").write_text(big, "utf-8")
    (people / "odd-one.md").write_bytes(b"---\nname: odd-one\ndescription: Odd\n---\n# Odd One\n\ncaf\xe9 \xff\n")
    listed = {n["slug"]: n for n in notes.list_notes()}
    assert listed["big-one"]["readonly"] and listed["odd-one"]["readonly"] and not listed["ada-sample"]["readonly"]
    assert notes.get_note("odd-one")["readonly"]
    for slug in ("big-one", "odd-one"):
        before = (people / f"{slug}.md").read_bytes()
        with pytest.raises(st.PeopleError):
            notes.save_note(slug, "Name", "d", "body")
        assert (people / f"{slug}.md").read_bytes() == before


def test_an_index_that_cannot_be_read_is_reported_after_the_note_is_saved(world):
    people, _ = world
    (people / "MEMORY.md").write_bytes(b"# Memory index\n\n- bad \xff\xfe line\n")
    r = api().people_save_note("ada-sample", "Ada Sample", "d", "Changed")
    assert r["ok"] is False and r["saved"] is True and "MEMORY.md" in r["message"] and r["slug"] == "ada-sample"
    assert "Changed" in (people / "ada-sample.md").read_text("utf-8")


def test_a_changed_file_refuses_save_and_delete_when_a_version_is_sent(world):
    people, _ = world
    a = api()
    v = a.people_get("ada-sample")["note"]["version"]
    (people / "ada-sample.md").write_text(NOTE + "\nAdded elsewhere\n", "utf-8")
    r = a.people_save_note("ada-sample", "Ada Sample", "d", "mine", None, None, v)
    assert r["ok"] is False and r["conflict"] is True and "changed elsewhere" in r["message"]
    assert "Added elsewhere" in (people / "ada-sample.md").read_text("utf-8")
    assert a.people_delete_note("ada-sample", v)["conflict"] is True and (people / "ada-sample.md").exists()
    v2 = a.people_get("ada-sample")["note"]["version"]
    assert a.people_save_note("ada-sample", "Ada Sample", "d", "mine", None, None, v2)["ok"]


def test_temp_files_are_unique_and_leave_nothing_behind(world):
    people, struct = world
    notes.save_note("ada-sample", "Ada Sample", "d", "x")
    st.save_company({"name": "Z"})
    assert not [p for p in list(people.iterdir()) + list(struct.parent.iterdir()) if p.name.endswith(".tmp")]
    (people / "ada-sample.md.tmp").write_text("someone else's temp", "utf-8")  # a fixed name would have been clobbered
    notes.save_note("ada-sample", "Ada Sample", "d", "y")
    assert (people / "ada-sample.md.tmp").read_text("utf-8") == "someone else's temp"


def test_index_lines_are_found_by_link_target_so_bracket_names_never_duplicate(world):
    people, _ = world
    slug = notes.save_note("", "Dr [Ann] Test", "First", "x")
    notes.save_note(slug, "Dr [Ann] Test", "Second", "x")
    index = (people / "MEMORY.md").read_text("utf-8")
    assert index.count(f"({slug}.md)") == 1 and "[Dr Ann Test](dr-ann-test.md) — Second" in index
    notes.delete_note(slug)
    assert slug not in (people / "MEMORY.md").read_text("utf-8")


def test_other_index_shapes_for_the_same_note_are_updated_in_place(world):
    people, _ = world
    (people / "MEMORY.md").write_bytes("# Memory index\r\n\r\n* [Ada, the first](ada-sample.md): old\r\n- [[ada-sample]] dup\r\n- keep me\r\n".encode("utf-8"))
    notes.save_note("ada-sample", "Ada Sample", "New", "x")
    assert (people / "MEMORY.md").read_bytes() == "# Memory index\r\n\r\n- [Ada Sample](ada-sample.md) — New\r\n- keep me\r\n".encode("utf-8")


def test_contact_section_stays_anchored_when_lines_change_above_it():
    body = "Intro\n\nMiddle para\n\n## Contact\n- Email: a@example.com\n\n## History\nOld"
    emails, phones = contact.parse(body)
    new = "Intro\n\nExtra line one\n\nExtra two\n\nMiddle para\n\n## History\nOld"
    out = contact.apply(new, body, emails, phones)
    assert out.index("Middle para") < out.index("## Contact") < out.index("## History")
    tail = contact.apply("Only this\n\nand that\n\nMiddle para", "Intro\n\nMiddle para\n\n## Contact\n- Email: a@example.com", emails, phones)
    assert tail.endswith("Middle para\n\n## Contact\n- Email: a@example.com")


def test_existing_odd_contact_lines_do_not_block_a_body_edit_and_are_kept(world):
    people, _ = world
    (people / "ada-sample.md").write_text(NOTE + "\n## Contact\n- Email: a@b.co, c@d.co\n- Phone: 07700 900111 ext 2\n- Email: ok@example.com\n", "utf-8")
    a = api()
    assert a.people_get("ada-sample")["note"]["emails"] == [{"value": "ok@example.com", "label": ""}]
    assert a.people_save_note("ada-sample", "Ada Sample", "d", "Body only edit")["ok"]
    text = (people / "ada-sample.md").read_text("utf-8")
    assert "- Email: a@b.co, c@d.co" in text and "- Phone: 07700 900111 ext 2" in text and "- Email: ok@example.com" in text
    assert a.people_save_note("ada-sample", "Ada Sample", "d", "Body", [{"value": "bad", "label": ""}], [])["ok"] is False


def test_only_a_missing_file_is_an_empty_structure(world, monkeypatch):
    _, struct = world
    struct.parent.mkdir(parents=True)
    struct.write_text('{"version": 1, "companies": [{"id": "keep", "name": "Keep"}], "people": []}', "utf-8")
    real = type(struct).read_text

    def locked(self, *a, **k):
        if self.name == "structure.json":
            raise PermissionError("locked")
        return real(self, *a, **k)
    monkeypatch.setattr(type(struct), "read_text", locked)
    with pytest.raises(st.PeopleError):
        st.load()
    with pytest.raises(st.PeopleError):
        st.save_company({"name": "New"})
    monkeypatch.undo()
    assert [c["id"] for c in st.load(struct)[0]["companies"]] == ["keep"] and not struct.with_name("structure.json.bak").exists()


@pytest.mark.parametrize("bad", ["foo\n", "con", "nul", "com1", "lpt9", "aux", "prn"])
def test_ids_are_matched_in_full_and_windows_names_are_reserved(world, bad):
    with pytest.raises(st.PeopleError):
        notes.check_slug(bad)
    if "\n" in bad:
        with pytest.raises(st.PeopleError):
            st.set_placement(bad, None, "r", None, [])


def test_unknown_per_person_keys_survive_a_placement_save(world):
    _, struct = world
    _, c = st.save_company({"name": "Co"})
    st.set_placement("ada-sample", c, "Head", None, [])
    data = json.loads(struct.read_text("utf-8"))
    data["people"][0]["colour"] = "teal"
    struct.write_text(json.dumps(data), "utf-8")
    st.set_placement("ada-sample", c, "Chief", None, [])
    assert json.loads(struct.read_text("utf-8"))["people"][0]["colour"] == "teal"


def test_frontmatter_name_and_line_endings_are_kept(world):
    people, _ = world
    crlf = NOTE.replace("name: ada-sample", "name: Ada The Sample").replace("\n", "\r\n")
    (people / "ada-sample.md").write_bytes(crlf.encode("utf-8"))
    notes.save_note("ada-sample", "Ada Sample", "New", "Line one\nLine two")
    raw = (people / "ada-sample.md").read_bytes()
    assert b"name: Ada The Sample\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n") and b"\r\r" not in raw


def test_files_with_unusable_names_are_not_listed_as_people(world):
    people, _ = world
    for name in ("UPPER.md", "has space.md", "con.md"):
        (people / name).write_text("---\nname: x\n---\n# X\n", "utf-8")
    assert {n["slug"] for n in notes.list_notes()} == {"ada-sample", "bo-demo"}


def test_delete_undoes_everything_when_the_file_cannot_be_removed(world, monkeypatch):
    people, struct = world
    _, c = st.save_company({"name": "Co"})
    st.set_placement("bo-demo", c, "Aide", None, [])
    index_before, struct_before = (people / "MEMORY.md").read_bytes(), struct.read_bytes()
    monkeypatch.setattr(notes.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "in use")))
    r = api().people_delete_note("bo-demo")
    monkeypatch.undo()
    assert r["ok"] is False and "nothing was changed" in r["message"]
    assert (people / "bo-demo.md").exists() and (people / "MEMORY.md").read_bytes() == index_before and struct.read_bytes() == struct_before


def test_names_with_accents_are_folded_and_unusable_names_get_a_clear_message(world):
    assert notes.save_note("", "José Álvarez", "d", "x") == "jose-alvarez"
    with pytest.raises(st.PeopleError) as e:
        notes.save_note("", "李小龍", "d", "x")
    assert "letters or numbers" in str(e.value)
    assert st.save_company({"name": "Café Zoë"})[1] == "cafe-zoe"
