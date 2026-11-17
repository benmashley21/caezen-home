"""Add, edit and delete memory notes in a project's Claude memory folder.

Every folder is a temp folder shaped like ~/.claude/projects/<encoded>/memory. Junction tests make a real junction
inside the temp tree and check that writes go through it without replacing it.
"""
import subprocess
import sys

import pytest

from caezen_memory import encode, load
from caezen_memory_write import (
    MemoryWriteError, check_slug, delete_note, save_note,
)

PROJECT = "C:\\Apps\\Work1"


@pytest.fixture
def root(short_tmp):
    base = short_tmp / "projects"
    (base / encode(PROJECT) / "memory").mkdir(parents=True)
    return base


@pytest.fixture
def mem(root):
    return root / encode(PROJECT) / "memory"


def _read(path):
    return path.read_text(encoding="utf-8")


def _note(mem, slug="gantt-export", description="Gantt exports keep dates", type_="feedback", body="Use ISO dates.\n"):
    save_note(mem, mem.parents[1], slug=slug, description=description, type_=type_, body=body)
    return mem / f"{slug}.md"


# ----- the format -----


def test_a_new_note_is_written_in_claude_codes_format(mem, root):
    path = _note(mem)
    assert _read(path) == (
        "---\n"
        "name: gantt-export\n"
        "description: Gantt exports keep dates\n"
        "metadata:\n"
        "  type: feedback\n"
        "---\n"
        "\n"
        "Use ISO dates.\n"
    )


def test_the_index_gets_a_header_and_one_line_when_it_was_missing(mem, root):
    _note(mem)
    assert _read(mem / "MEMORY.md") == (
        "# Memory index\n\n"
        "- [gantt-export](gantt-export.md) — Gantt exports keep dates\n"
    )


def test_the_saved_note_reads_back_through_the_memory_reader(mem, root):
    _note(mem, type_="project")
    data = load(mem, root)
    note = data["files"][0]
    assert (note["name"], note["description"], note["type"]) == ("gantt-export", "Gantt exports keep dates", "project")
    assert note["body"].strip() == "Use ISO dates."


def test_an_unknown_type_is_refused(mem, root):
    with pytest.raises(MemoryWriteError):
        _note(mem, type_="notes")


def test_a_description_is_one_line_and_is_required(mem, root):
    path = _note(mem, description="first line\nsecond line")
    assert "description: first line second line\n" in _read(path)
    with pytest.raises(MemoryWriteError):
        _note(mem, slug="other", description="   ")


# ----- editing keeps what it does not know -----


def test_editing_keeps_unknown_frontmatter_keys_and_their_nested_lines(mem, root):
    path = mem / "gantt-export.md"
    path.write_text(
        "---\n"
        "name: gantt-export\n"
        "description: old\n"
        "originSessionId: abc-123\n"
        "metadata:\n"
        "  type: user\n"
        "  source: chat\n"
        "---\n"
        "\n"
        "old body\n", encoding="utf-8")
    save_note(mem, root, slug="gantt-export", description="new", type_="feedback", body="new body",
              original="gantt-export")
    text = _read(path)
    assert "originSessionId: abc-123\n" in text
    assert "  source: chat\n" in text
    assert "  type: feedback\n" in text and "  type: user\n" not in text
    assert "description: new\n" in text and "old body" not in text
    assert text.endswith("---\n\nnew body\n")


def test_editing_a_note_that_had_no_frontmatter_adds_it(mem, root):
    (mem / "bare.md").write_text("just words\n", encoding="utf-8")
    save_note(mem, root, slug="bare", description="now described", type_="reference", body="just words",
              original="bare")
    assert _read(mem / "bare.md").startswith("---\nname: bare\ndescription: now described\nmetadata:\n  type: reference\n---")


# ----- the index -----


def test_editing_updates_the_index_line_in_place_and_keeps_the_others_in_order(mem, root):
    _note(mem, slug="alpha", description="first")
    _note(mem, slug="beta", description="second")
    _note(mem, slug="gamma", description="third")
    save_note(mem, root, slug="beta", description="second, reworded", type_="feedback", body="x", original="beta")
    lines = _read(mem / "MEMORY.md").splitlines()
    assert lines[2:] == [
        "- [alpha](alpha.md) — first",
        "- [beta](beta.md) — second, reworded",
        "- [gamma](gamma.md) — third",
    ]


def test_an_existing_title_in_the_index_is_kept_when_the_note_is_edited(mem, root):
    (mem / "MEMORY.md").write_text("# Memory index\n\n- [Gantt exports](gantt.md) — old\n", encoding="utf-8")
    (mem / "gantt.md").write_text("---\nname: gantt\ndescription: old\n---\n\nbody\n", encoding="utf-8")
    save_note(mem, root, slug="gantt", description="new", type_="reference", body="body", original="gantt")
    assert "- [Gantt exports](gantt.md) — new" in _read(mem / "MEMORY.md")


def test_index_lines_that_are_not_about_a_note_are_left_alone(mem, root):
    (mem / "MEMORY.md").write_text("# Memory index\n\nSome note about the index.\n- [other](other.md) — keep me\n",
                                   encoding="utf-8")
    _note(mem, slug="alpha", description="first")
    _note(mem, slug="beta", description="second")
    delete_note(mem, root, "alpha")
    text = _read(mem / "MEMORY.md")
    assert "Some note about the index." in text and "- [other](other.md) — keep me" in text
    assert "alpha" not in text


# ----- rename -----


def test_renaming_moves_the_file_and_updates_its_index_line(mem, root):
    _note(mem, slug="gantt-export", description="dates")
    save_note(mem, root, slug="gantt-dates", description="dates", type_="feedback", body="Use ISO dates.",
              original="gantt-export")
    assert not (mem / "gantt-export.md").exists()
    assert "name: gantt-dates" in _read(mem / "gantt-dates.md")
    assert "- [gantt-dates](gantt-dates.md) — dates" in _read(mem / "MEMORY.md")
    assert "gantt-export" not in _read(mem / "MEMORY.md")


def test_renaming_onto_an_existing_note_is_refused_and_both_stay(mem, root):
    _note(mem, slug="one", description="a")
    _note(mem, slug="two", description="b")
    with pytest.raises(MemoryWriteError):
        save_note(mem, root, slug="two", description="a", type_="feedback", body="x", original="one")
    assert (mem / "one.md").exists() and (mem / "two.md").exists()


# ----- delete -----


def test_delete_removes_the_file_and_its_index_line_only(mem, root):
    _note(mem, slug="alpha", description="first")
    _note(mem, slug="beta", description="second")
    delete_note(mem, root, "alpha")
    assert not (mem / "alpha.md").exists() and (mem / "beta.md").exists()
    assert _read(mem / "MEMORY.md").splitlines()[2:] == ["- [beta](beta.md) — second"]


def test_deleting_a_note_that_is_not_there_is_refused(mem, root):
    with pytest.raises(MemoryWriteError):
        delete_note(mem, root, "missing")


# ----- slugs -----


@pytest.mark.parametrize("slug", ["", "Gantt", "gantt export", "-gantt", "gantt-", "gantt--export", "a" * 61,
                                  "../escape", "gantt/x", "memory"])
def test_bad_slugs_are_refused(slug):
    with pytest.raises(MemoryWriteError):
        check_slug(slug)


def test_good_slugs_pass():
    assert check_slug("gantt-export-2") == "gantt-export-2"


def test_a_new_note_cannot_take_an_existing_slug(mem, root):
    _note(mem)
    with pytest.raises(MemoryWriteError):
        _note(mem, description="again")


# ----- where it may write -----


def test_a_folder_outside_claude_projects_is_refused_for_save_and_delete(short_tmp, root):
    outside = short_tmp / "elsewhere" / "memory"
    outside.mkdir(parents=True)
    with pytest.raises(MemoryWriteError):
        save_note(outside, root, slug="x", description="d", type_="user", body="b")
    with pytest.raises(MemoryWriteError):
        delete_note(outside, root, "x")
    assert list(outside.iterdir()) == []


def test_a_traversal_path_is_refused_even_when_it_looks_inside(root, mem):
    sneaky = root / encode(PROJECT) / ".." / ".." / "memory"
    with pytest.raises(MemoryWriteError):
        save_note(sneaky, root, slug="x", description="d", type_="user", body="b")


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows")
def test_writes_go_through_a_junction_and_leave_the_junction_in_place(short_tmp, root):
    target = short_tmp / "claude-memory" / "work1"
    target.mkdir(parents=True)
    link = root / encode(PROJECT) / "memory"
    link.rmdir()  # the fixture made a plain folder there; the junction takes its place
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    save_note(link, root, slug="gantt-export", description="dates", type_="feedback", body="Use ISO dates.")
    assert (target / "gantt-export.md").is_file()
    assert (target / "MEMORY.md").is_file()
    assert link.exists()
    delete_note(link, root, "gantt-export")
    assert not (target / "gantt-export.md").exists()
    assert link.exists() and (target / "MEMORY.md").exists()
    subprocess.run(["cmd", "/c", "rmdir", str(link)], check=True, capture_output=True)  # removes the link, not the target
    assert target.is_dir()


def test_the_project_folder_is_created_when_it_has_no_memory_yet(short_tmp):
    from caezen_memory_write import ensure_memory_dir

    root = short_tmp / "projects"
    root.mkdir()
    made = ensure_memory_dir(PROJECT, root)
    assert made == root / encode(PROJECT) / "memory"
    assert made.is_dir()
    save_note(made, root, slug="first", description="d", type_="user", body="b")
    assert (made / "first.md").is_file()


def test_empty_name_or_body_only_is_refused_name_is_required(mem, root):
    with pytest.raises(MemoryWriteError):
        save_note(mem, root, slug="", description="d", type_="user", body="b")
