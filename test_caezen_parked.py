"""Tests for caezen_parked: reading the park-*.md notes under ~/.claude/projects. All names and notes are invented."""
import os
import subprocess

import pytest

from caezen_parked import collect, park_note_path, parse_date

FULL = """---
name: park-invoices
description: Invoice export - parked 28 Nov 2026; export runs; next: send Alex the layout
metadata:
  type: project
---

**State (28 Nov 2026):** The export runs and totals match.
**Decisions:** Keep CSV.
**Open items:**
1. Rounding on part-paid invoices
2. VAT column
**Waiting on:**
- Alex - sign-off on the layout - since 24 Nov 2026 - ask in chat
- Acme billing system — test credentials — since 2026-11-20 — check the portal
**Next step:** Send Alex the draft layout.
**Where things are:** the exports folder.
"""


def _note(home, folder, name, text):
    mem = home / ".claude" / "projects" / folder / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    path = mem / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def home(short_tmp):
    return short_tmp / "home"


def test_full_note_is_parsed(home):
    _note(home, "C--Users-Ann-Apps-AcmePortal", "park-invoices.md", FULL)

    data = collect(home)

    (item,) = data["items"]
    assert item["thread"] == "Invoice export"
    assert item["project"] == "AcmePortal"
    assert item["parked"] == "28 Nov 2026"
    assert item["next"] == "Send Alex the draft layout."
    assert item["waiting"][0] == {"who": "Alex", "what": "sign-off on the layout", "since": "24 Nov 2026"}
    assert item["waiting"][1]["who"] == "Acme billing system" and item["waiting"][1]["since"] == "2026-11-20"
    assert "totals match" in item["state"] and "VAT column" in item["open_items"]
    assert item["error"] == ""
    assert data["waiting_on"] == ["Alex", "Acme billing system"]


def test_friendly_name_comes_from_the_known_projects_then_the_last_segment(home):
    _note(home, "C--Apps-Acme-Portal", "park-a.md", FULL)
    _note(home, "C--Apps-Other", "park-b.md", FULL)

    items = collect(home, {"c--apps-acme-portal": "Acme Portal"})["items"]

    assert sorted(i["project"] for i in items) == ["Acme Portal", "Other"]


def test_missing_sections_fall_back_to_the_description(home):
    _note(home, "P-Beta", "park-thing.md", "---\nname: park-thing\ndescription: Thing - parked 2026-12-01; half done; next: call Sam\n---\nJust prose.\n")

    (item,) = collect(home)["items"]

    assert item["thread"] == "Thing" and item["parked"] == "1 Dec 2026"
    assert item["next"] == "call Sam" and item["waiting"] == [] and item["error"] == ""


def test_no_frontmatter_no_sections_still_listed_with_a_message(home):
    _note(home, "P-Beta", "park-bare.md", "hello\n")

    (item,) = collect(home)["items"]

    assert item["thread"] == "bare" and "usual /park shape" in item["error"]


def test_invalid_utf8_is_shown_as_unreadable_not_garbage(home):
    mem = home / ".claude" / "projects" / "P-Beta" / "memory"
    mem.mkdir(parents=True)
    (mem / "park-bad.md").write_bytes(b"---\nname: x\n---\n\xff\xfe\x80 bad")

    (item,) = collect(home)["items"]

    assert "couldn't read" in item["error"].lower() and item["state"] == ""


def test_waiting_none_and_wrapped_lines_are_handled(home):
    text = "---\ndescription: T - parked 1 Dec 2026\n---\n**Waiting on:** none\n**Next step:** go\n"
    _note(home, "P-A", "park-a.md", text)
    wrapped = "---\ndescription: T - parked 1 Dec 2026\n---\n**Waiting on:**\n- Sam - the keys - since 1 Dec 2026 - ask\n  and more words\n**Next step:** go\n"
    _note(home, "P-B", "park-b.md", wrapped)

    by_project = {i["project"]: i for i in collect(home)["items"]}

    assert by_project["A"]["waiting"] == []
    assert [w["who"] for w in by_project["B"]["waiting"]] == ["Sam"]


def test_sorted_by_project_then_newest_first_and_waiting_is_distinct(home):
    for name, day in (("park-old.md", "1 Oct 2026"), ("park-new.md", "5 Nov 2026")):
        _note(home, "P-Zed", name, f"---\ndescription: {name} - parked {day}\n---\n**Waiting on:**\n- Alex - x - since {day}\n")
    _note(home, "P-Alpha", "park-mid.md", "---\ndescription: Mid - parked 1 Jan 2026\n---\n**Waiting on:**\n- alex - y\n")

    data = collect(home)

    assert [i["slug"] for i in data["items"]] == ["park-mid", "park-new", "park-old"]
    assert data["waiting_on"] == ["alex"]


def test_ignores_other_files_folders_and_missing_roots(home):
    _note(home, "P-A", "notes.md", FULL)
    _note(home, "P-A", "park-x.txt", FULL)
    (home / ".claude" / "projects" / "P-A" / "memory" / "park-dir.md").mkdir()
    (home / ".claude" / "projects" / "stray.md").write_text("x", encoding="utf-8")

    assert collect(home)["items"] == []
    assert collect(home / "nowhere") == {"items": [], "waiting_on": []}


def _link_dir(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("links are not available here")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)  # a junction needs no privilege


def test_a_project_folder_that_links_out_is_ignored(home, short_tmp):
    outside = short_tmp / "outside"
    (outside / "memory").mkdir(parents=True)
    (outside / "memory" / "park-evil.md").write_text(FULL, encoding="utf-8")
    projects = home / ".claude" / "projects"
    projects.mkdir(parents=True)
    _link_dir(projects / "P-B", outside)

    assert collect(home)["items"] == []
    assert park_note_path(str(projects / "P-B" / "memory" / "park-evil.md"), home) is None


def test_a_junctioned_memory_folder_is_listed_and_openable(home, short_tmp):
    store = short_tmp / "store"
    store.mkdir()
    (store / "park-x.md").write_text(FULL, encoding="utf-8")
    folder = home / ".claude" / "projects" / "P-A"
    folder.mkdir(parents=True)
    _link_dir(folder / "memory", store)

    (item,) = collect(home)["items"]

    assert item["thread"] == "Invoice export"
    assert park_note_path(item["path"], home) == (store / "park-x.md").resolve()


def test_a_note_linked_out_of_its_memory_folder_is_ignored(home, short_tmp):
    outside = short_tmp / "park-evil.md"
    outside.write_text(FULL, encoding="utf-8")
    mem = home / ".claude" / "projects" / "P-A" / "memory"
    mem.mkdir(parents=True)
    try:
        os.symlink(outside, mem / "park-link.md")
    except (OSError, NotImplementedError):
        pytest.skip("file links need privileges here")

    assert collect(home)["items"] == []
    assert park_note_path(str(mem / "park-link.md"), home) is None


def test_bold_text_that_is_not_a_label_stays_in_its_section(home):
    text = ("---\ndescription: T - parked 1 Dec 2026\n---\n**State:** a\n**Alex** said hi\nmore state\n"
            "**Open items:**\n1. one\n**Note** two\n**Waiting on:**\n- Sam - keys - since 1 Dec 2026\n**Alex** replied\n"
            "**Next step:** go\n")
    _note(home, "P-A", "park-a.md", text)

    (item,) = collect(home)["items"]

    assert item["state"] == "a\n**Alex** said hi\nmore state"
    assert "**Note** two" in item["open_items"]
    assert [w["who"] for w in item["waiting"]] == ["Sam"] and item["next"] == "go"


def test_a_big_note_cut_inside_a_character_is_not_reported_as_bad(home):
    from caezen_parked import NOTE_MAX
    head = b"---\ndescription: Big - parked 1 Dec 2026\n---\n**State:** "
    body = head + b"x" * (NOTE_MAX - len(head) - 1) + "é".encode("utf-8") + b" and more"  # the cap splits the e-acute
    mem = home / ".claude" / "projects" / "P-A" / "memory"
    mem.mkdir(parents=True)
    (mem / "park-big.md").write_bytes(body)
    (mem / "park-bad.md").write_bytes(head + b"\xff" + b"x" * NOTE_MAX)

    items = {i["slug"]: i for i in collect(home)["items"]}

    assert items["park-big"]["error"] == "" and items["park-big"]["thread"] == "Big"
    assert "valid UTF-8" in items["park-bad"]["error"]


def test_alternate_data_streams_are_refused(home):
    good = _note(home, "P-A", "park-x.md", FULL)

    assert park_note_path(str(good) + ":evil", home) is None
    assert park_note_path(str(good) + "::$DATA", home) is None


def test_two_folders_with_one_display_name_do_not_interleave(home):
    for folder, day in (("C--A-Portal", "1 Jan 2026"), ("C--B-Portal", "9 Jan 2026"), ("C--A-Portal", "5 Feb 2026"), ("C--B-Portal", "2 Feb 2026")):
        _note(home, folder, f"park-{day.replace(' ', '')}.md", f"---\ndescription: T - parked {day}\n---\n")

    items = collect(home, {"c--a-portal": "Portal", "c--b-portal": "Portal"})["items"]

    assert [i["folder"] for i in items] == ["C--A-Portal"] * 2 + ["C--B-Portal"] * 2
    assert [i["parked"] for i in items] == ["5 Feb 2026", "1 Jan 2026", "2 Feb 2026", "9 Jan 2026"]


@pytest.mark.parametrize("text,want", [
    ("parked 1 Dec 2026", (2026, 12, 1)), ("on 3rd March 2026", (2026, 3, 3)), ("2026-1-9", (2026, 1, 9)),
])
def test_parse_date_forms(text, want):
    d = parse_date(text)
    assert (d.year, d.month, d.day) == want


@pytest.mark.parametrize("text", ["", "no date", "31 Feb 2026", "5 Foo 2026"])
def test_parse_date_rejects_nonsense(text):
    assert parse_date(text) is None


def test_park_note_path_accepts_only_notes_in_memory_folders(home, short_tmp):
    good = _note(home, "P-A", "park-x.md", FULL)
    other = _note(home, "P-A", "MEMORY.md", "x")
    deep = _note(home, "P-A", "sub/park-y.md", "x")
    out = short_tmp / "park-z.md"
    out.write_text("x", encoding="utf-8")

    assert park_note_path(str(good), home) == good.resolve()
    for bad in (other, deep, out):
        assert park_note_path(str(bad), home) is None
    base = str(good.parent)
    for bad in ("", "  ", None, 5, base, base + "\\..\\..\\park-x.md", "\\\\?\\" + str(good), "\\\\host\\s\\park-x.md", str(good) + "\0",
                str(good.parent / "park-missing.md")):
        assert park_note_path(bad, home) is None


def test_a_known_folder_can_map_to_a_trail_and_groups_sort_by_it(home):
    for folder in ("C--a", "C--b", "C--c", "C--d"):
        _note(home, folder, "park-a.md", "---\ndescription: T - parked 1 Dec 2026\n---\n")
    names = {"c--a": ["clients", "Acme", "Portal"], "c--b": ["Clients", "Zed"], "c--c": "Clients", "c--d": ["Archive"]}

    items = collect(home, names)["items"]

    assert [i["project_path"] for i in items] == [["Archive"], ["Clients"], ["clients", "Acme", "Portal"], ["Clients", "Zed"]]
    assert [i["project"] for i in items] == ["Archive", "Clients", "Portal", "Zed"]


def test_an_unmatched_folder_is_a_single_segment_trail(home):
    _note(home, "C--Apps-Other", "park-a.md", FULL)

    (item,) = collect(home)["items"]

    assert item["project"] == "Other" and item["project_path"] == ["Other"]
