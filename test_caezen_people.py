"""Tests for the People page's data and bridge: the structure file (caezen_people_structure), the person notes
(caezen_people_notes) and the Api methods (caezen_app_people). Temp folders and invented people only."""
import json

import pytest

import caezen_people_notes as notes
import caezen_people_structure as st
from caezen_app import Api
from caezen_data import Snapshot

NOTE = """---
name: ada-sample
description: Runs the sample workshop
metadata:
  type: reference
  extra: kept
---
# Ada Sample

Works with [[bo-demo]] and [[nobody]].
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


def api(variant=""):
    return Api(snapshot_loader=lambda: Snapshot(), projects_loader=lambda: [], variant=variant)


# ----- structure -----


def test_missing_file_is_an_empty_structure(world):
    assert st.load() == ({"version": 1, "companies": [], "people": []}, "missing")


def test_company_round_trip_and_nesting(world):
    _, struct = world
    _, root = st.save_company({"name": "Acme Group", "lead": "ada-sample", "about": "Top"})
    st.save_company({"name": "Acme Works", "parent": root})
    data = json.loads(struct.read_text("utf-8"))
    assert [(c["id"], c["parent"]) for c in data["companies"]] == [("acme-group", None), ("acme-works", "acme-group")]
    assert data["version"] == 1 and not struct.with_name("structure.json.tmp").exists()


def test_company_cycles_and_bad_ids_are_refused(world):
    _, a = st.save_company({"name": "A"})
    _, b = st.save_company({"name": "B", "parent": a})
    with pytest.raises(st.PeopleError):
        st.save_company({"id": a, "name": "A", "parent": b})
    with pytest.raises(st.PeopleError):
        st.save_company({"id": a, "name": "A", "parent": a})
    with pytest.raises(st.PeopleError):
        st.save_company({"id": "Bad Id!", "name": "X"})
    with pytest.raises(st.PeopleError):
        st.save_company({"name": "  "})
    with pytest.raises(st.PeopleError):
        st.save_company({"name": "X", "parent": "nope"})


def test_reports_to_loops_are_refused(world):
    _, c = st.save_company({"name": "Co"})
    st.set_placement("ada-sample", c, "Head", None, [])
    st.set_placement("bo-demo", c, "Aide", "ada-sample", [])
    with pytest.raises(st.PeopleError):
        st.set_placement("ada-sample", c, "Head", "bo-demo", [])
    with pytest.raises(st.PeopleError):
        st.set_placement("ada-sample", c, "Head", "ada-sample", [])
    with pytest.raises(st.PeopleError):
        st.set_placement("../evil", c, "", None, [])
    with pytest.raises(st.PeopleError):
        st.set_placement("ada-sample", "missing-co", "", None, [])


def test_corrupt_file_is_kept_as_bak_before_a_write(world):
    _, struct = world
    struct.parent.mkdir(parents=True)
    struct.write_text("{ not json", "utf-8")
    assert st.load()[1] == "corrupt"
    st.save_company({"name": "Fresh"})
    assert struct.with_name("structure.json.bak").read_text("utf-8") == "{ not json"
    assert json.loads(struct.read_text("utf-8"))["companies"][0]["id"] == "fresh"


def test_a_repaired_file_is_backed_up_and_loops_are_cut(world):
    _, struct = world
    struct.parent.mkdir(parents=True)
    struct.write_text(json.dumps({"version": 1, "companies": [{"id": "a", "name": "A", "parent": "b"}, {"id": "b", "name": "B", "parent": "a"}, 5],
                                  "people": []}), "utf-8")
    s, issue = st.load()
    assert issue == "partial" and [c["parent"] for c in s["companies"]].count(None) == 1
    st.save_company({"name": "C"})
    assert struct.with_name("structure.json.bak").exists()


def test_unknown_keys_survive_an_edit(world):
    _, struct = world
    struct.parent.mkdir(parents=True)
    struct.write_text(json.dumps({"version": 1, "note": "hi", "companies": [{"id": "a", "name": "A", "colour": "red"}], "people": []}), "utf-8")
    st.save_company({"id": "a", "name": "A2"})
    data = json.loads(struct.read_text("utf-8"))
    assert data["note"] == "hi" and data["companies"][0]["colour"] == "red" and data["companies"][0]["name"] == "A2"


def test_delete_company_refuses_sub_companies_and_unplaces_people(world):
    _, a = st.save_company({"name": "A"})
    _, b = st.save_company({"name": "B", "parent": a})
    st.set_placement("ada-sample", b, "Head", None, [{"company": a, "role": "Adviser"}])
    with pytest.raises(st.PeopleError):
        st.delete_company(a)
    s = st.delete_company(b)
    assert s["people"][0]["company"] is None and s["people"][0]["also"] == [{"company": a, "role": "Adviser"}]
    s = st.delete_company(a)
    assert s["people"][0]["also"] == [] and s["companies"] == []


def test_each_write_rereads_the_file(world):
    _, struct = world
    st.save_company({"name": "One"})
    data = json.loads(struct.read_text("utf-8"))
    data["companies"].append({"id": "other-window", "name": "Other", "parent": None, "lead": None, "about": ""})
    struct.write_text(json.dumps(data), "utf-8")
    st.save_company({"name": "Two"})
    assert [c["id"] for c in st.load()[0]["companies"]] == ["one", "other-window", "two"]


# ----- notes -----


def test_list_notes_reads_names_and_skips_the_index(world):
    got = {n["slug"]: n for n in notes.list_notes()}
    assert set(got) == {"ada-sample", "bo-demo"}
    assert got["ada-sample"]["name"] == "Ada Sample" and got["ada-sample"]["description"] == "Runs the sample workshop"
    assert notes.backlinks(list(got.values())) == {"bo-demo": ["ada-sample"], "ada-sample": ["bo-demo"]}


def test_edit_keeps_unknown_metadata_and_updates_the_index(world):
    people, _ = world
    notes.save_note("ada-sample", "Ada Q Sample", "New line", "New body [[bo-demo]]")
    text = (people / "ada-sample.md").read_text("utf-8")
    assert "name: ada-sample" in text and "description: New line" in text and "extra: kept" in text and "type: reference" in text
    assert "# Ada Q Sample\n\nNew body [[bo-demo]]" in text
    assert "- [Ada Q Sample](ada-sample.md) — New line" in (people / "MEMORY.md").read_text("utf-8")
    assert notes.get_note("ada-sample")["body"] == "New body [[bo-demo]]"


def test_new_note_gets_a_slug_type_and_index_line(world):
    people, _ = world
    slug = notes.save_note("", "Cy D'Arcy", "A new person", "Hello")
    assert slug == "cy-d-arcy"
    assert "type: reference" in (people / "cy-d-arcy.md").read_text("utf-8")
    assert "- [Cy D'Arcy](cy-d-arcy.md) — A new person" in (people / "MEMORY.md").read_text("utf-8")
    with pytest.raises(st.PeopleError):
        notes.save_note("", "Cy D'Arcy", "again", "")


def test_delete_note_removes_file_and_index_line(world):
    people, _ = world
    notes.delete_note("bo-demo")
    assert not (people / "bo-demo.md").exists()
    assert "bo-demo" not in (people / "MEMORY.md").read_text("utf-8") and "ada-sample" in (people / "MEMORY.md").read_text("utf-8")


@pytest.mark.parametrize("bad", ["../x", "..", "a/b", "a\\b", "", "MEMORY", "memory", "UPPER", "x" * 90, "a.b"])
def test_path_tricks_are_refused(world, bad, tmp_path):
    with pytest.raises(st.PeopleError):
        notes.get_note(bad)
    with pytest.raises(st.PeopleError):
        notes.delete_note(bad)
    if bad:
        with pytest.raises(st.PeopleError):
            notes.save_note(bad, "Name", "d", "b")
    assert not (tmp_path / "x.md").exists()


# ----- the bridge -----


def test_people_list_joins_notes_structure_and_search(world):
    a = api()
    cid = a.people_save_company({"name": "Acme Group", "lead": "ada-sample"})["id"]
    assert a.people_set_placement("bo-demo", cid, "Planner", "ada-sample", [])["ok"]
    r = a.people_list()
    assert r["ok"] and [c["id"] for c in r["companies"]] == ["acme-group"]
    by = {p["slug"]: p for p in r["people"]}
    assert by["bo-demo"]["placement"]["role"] == "Planner" and by["ada-sample"]["placement"] is None
    assert "acme group" in by["bo-demo"]["search"] and "planner" in by["bo-demo"]["search"] and "see [[ada-sample]]" in by["bo-demo"]["search"]
    assert r["backlinks"]["bo-demo"] == ["ada-sample"]
    json.dumps(r)


def test_a_note_named_like_a_company_is_flagged_as_its_note(world):
    people, _ = world
    (people / "acme-group.md").write_text("---\nname: acme-group\ndescription: The group\nmetadata:\n  type: reference\n---\n# Acme Group\n", "utf-8")
    a = api()
    a.people_save_company({"name": "Acme Group"})
    assert {p["slug"]: p["company_note"] for p in a.people_list()["people"]}["acme-group"] == "acme-group"


def test_save_get_delete_through_the_bridge_and_variant_allowed(world):
    a = api(variant="people")
    r = a.people_save_note("", "Dee Fake", "Invented", "Body text")
    assert r["ok"] and r["slug"] == "dee-fake"
    got = a.people_get("dee-fake")
    assert got["ok"] and got["note"]["body"] == "Body text" and got["backlinks"] == []
    cid = a.people_save_company({"name": "Co"})["id"]
    a.people_set_placement("dee-fake", cid, "Lead", None, [])
    a.people_save_company({"id": cid, "name": "Co", "lead": "dee-fake"})
    assert a.people_delete_note("dee-fake")["ok"]
    s, _ = st.load()
    assert s["people"] == [] and s["companies"][0]["lead"] is None
    assert not a.people_get("dee-fake")["ok"]


def test_the_bridge_refuses_in_plain_english(world):
    a = api()
    for r in (a.people_get("../x"), a.people_delete_note("nobody"), a.people_save_note("ada-sample", "", "d", "b"),
              a.people_set_placement("ada-sample", "nope", "", None, []), a.people_delete_company("nope")):
        assert r["ok"] is False and r["message"]


def test_stamp_changes_when_a_note_or_the_structure_changes(world):
    a = api()
    first = a.people_stamp()["stamp"]
    notes.save_note("ada-sample", "Ada Sample", "changed", "x")
    second = a.people_stamp()["stamp"]
    st.save_company({"name": "Z"})
    assert len({first, second, a.people_stamp()["stamp"]}) == 3


# ----- contact details -----

import caezen_people_contact as contact  # noqa: E402

SECTION = "## Contact\n- Email: a@example.com (work)\n- email: b@example.org\n- PHONE: 07700 900111 (mobile)\n- Note: prefers texts"


def test_contact_parse_is_case_insensitive_with_labels():
    emails, phones = contact.parse("Intro\n\n" + SECTION + "\n\n## Other\n- Email: z@example.com")
    assert emails == [{"value": "a@example.com", "label": "work"}, {"value": "b@example.org", "label": ""}]
    assert phones == [{"value": "07700 900111", "label": "mobile"}]
    assert contact.parse("no section here") == ([], [])


def test_contact_strip_and_apply_round_trip_keeps_position_and_extras():
    body = "Intro line.\n\n" + SECTION.replace("- email:", "- Email:").replace("- PHONE:", "- Phone:") + "\n\n## History\nMet last year."
    text = contact.strip(body)
    assert "Contact" not in text and text == "Intro line.\n\n## History\nMet last year."
    emails, phones = contact.parse(body)
    assert contact.apply(text, body, emails, phones) == body
    changed = contact.apply(text, body, [{"value": "c@example.com", "label": ""}], [])
    assert "- Email: c@example.com\n- Note: prefers texts" in changed and "a@example.com" not in changed and "07700" not in changed


def test_contact_section_goes_after_the_first_block_when_new_and_empty_lists_remove_it():
    out = contact.apply("First para\nstill first.\n\nSecond.", "", [{"value": "a@example.com", "label": "work"}], [{"value": "01326 000000", "label": ""}])
    assert out == "First para\nstill first.\n\n## Contact\n- Email: a@example.com (work)\n- Phone: 01326 000000\n\nSecond."
    assert contact.apply(contact.strip(out), out, [], []) == "First para\nstill first.\n\nSecond."
    assert contact.apply("", "", [{"value": "a@example.com", "label": ""}], []) == "## Contact\n- Email: a@example.com"


@pytest.mark.parametrize("kind,value,label", [("email", "not-an-email", ""), ("phone", "abc", ""), ("phone", "12", ""),
                                              ("email", "a@example.com", "x" * 31), ("email", "a@example.com", "(w)")])
def test_contact_validation(kind, value, label):
    with pytest.raises(st.PeopleError):
        contact.clean([{"value": value, "label": label}], kind)


def test_contact_limit_is_ten_each():
    with pytest.raises(st.PeopleError):
        contact.clean([{"value": "a@example.com", "label": ""}] * 11, "email")


def test_save_writes_contacts_into_the_note_and_the_bridge_returns_them(world):
    people, _ = world
    a = api()
    r = a.people_save_note("ada-sample", "Ada Sample", "d", "Edited body.", [{"value": "ada@example.com", "label": "work"}], [{"value": "07700 900222", "label": "mobile"}])
    assert r["ok"], r
    text = (people / "ada-sample.md").read_text("utf-8")
    assert "# Ada Sample\n\nEdited body.\n\n## Contact\n- Email: ada@example.com (work)\n- Phone: 07700 900222 (mobile)" in text
    got = a.people_get("ada-sample")["note"]
    assert got["body"] == "Edited body." and got["emails"] == [{"value": "ada@example.com", "label": "work"}] and got["phones"][0]["label"] == "mobile"
    listed = {p["slug"]: p for p in a.people_list()["people"]}["ada-sample"]
    assert listed["emails"][0]["value"] == "ada@example.com" and "ada@example.com" in listed["search"]
    assert a.people_save_note("ada-sample", "Ada Sample", "d", "Edited again.")["ok"]  # lists left out: kept
    assert "ada@example.com (work)" in (people / "ada-sample.md").read_text("utf-8")
    assert a.people_save_note("ada-sample", "Ada Sample", "d", "Edited again.", [], [])["ok"]  # empty lists: removed
    assert "Contact" not in (people / "ada-sample.md").read_text("utf-8")
    bad = a.people_save_note("ada-sample", "Ada Sample", "d", "x", [{"value": "nope", "label": ""}], [])
    assert bad["ok"] is False and "email" in bad["message"]
