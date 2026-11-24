"""Tests for caezen_memory (read-only Claude Code memory) and the Api memory bridge.

Temp folders stand in for ~/.claude/projects and the home folder, so nothing real is read.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from caezen_app import Api
from caezen_data import ConfigError, Project, Snapshot
from caezen_memory import (
    BODY_MAX, claude_md, encode, load, memory_dir_for, memory_dir_for_project, summarise,
)


def make_memory(root: Path, folder: Path) -> Path:
    """Creates <root>/<encoded folder>/memory and returns the memory folder."""
    mem = root / encode(folder) / "memory"
    mem.mkdir(parents=True)
    return mem


def write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))  # bytes, so Windows keeps the fixture text as written


@pytest.fixture
def tmp_path(short_tmp):
    """A short folder: Claude's encoded folder names repeat the whole path, and under pytest-xdist pytest's own
    tmp_path gains a popen-gwN level that pushes them past the 260-character Windows limit."""
    return short_tmp


@pytest.fixture
def root(tmp_path):
    projects = tmp_path / "projects"
    projects.mkdir()
    return projects


# ----- encoding -----


def test_encode_replaces_every_non_alphanumeric_character_with_a_dash():
    assert encode(r"C:\Users\Jane Smith") == "C--Users-Jane-Smith"
    assert encode(r"C:\Users\Jane Smith\ExampleCloud\ExampleCloud - Documents\Studio\Apps\AlphaApp") == (
        "C--Users-Jane-Smith-ExampleCloud-ExampleCloud---Documents-Studio-Apps-AlphaApp")
    assert encode(r"C:\Users\Jane Smith\Documents\my.app") == "C--Users-Jane-Smith-Documents-my-app"


def _java_hash_signed(text: str) -> int:
    """Independent check of the history-name hash: 31*h + c over UTF-16 code units, wrapped to signed 32 bits."""
    units = text.encode("utf-16-le", "surrogatepass")
    h = 0
    for i in range(0, len(units), 2):
        h = (h * 31 + (units[i] | (units[i + 1] << 8))) % (1 << 32)
    return h - (1 << 32) if h >= (1 << 31) else h


def _to_base36(n: int) -> str:
    digits, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if n == 0:
            return out


def test_a_path_of_200_characters_or_fewer_keeps_its_plain_encoded_name():
    path = "C:\\Users\\Jane Smith\\ExampleCloud\\" + "a" * 150
    assert encode(path) == "C--Users-Jane-Smith-ExampleCloud-" + "a" * 150


def test_a_long_path_is_cut_to_200_characters_and_given_a_base36_hash():
    # Vector derived with Node from Claude Code's rule: k = path.replace(/[^a-zA-Z0-9]/g, "-"); when k is longer
    # than 200, k.slice(0, 200) + "-" + Math.abs(hash).toString(36), with the hash taken over the original path.
    path = "C:\\Work\\Apps\\" + "Acorn Farms Horticulture-" * 9 + "Client"
    assert encode(path) == (
        "C--Work-Apps-Acorn-Farms-Horticulture-Acorn-Farms-Horticulture-Acorn-Farms-Horticulture-Acorn-Farms-Horticulture-"
        "Acorn-Farms-Horticulture-Acorn-Farms-Horticulture-Acorn-Farms-Horticulture-Acorn-Farms--7re9f8")


def test_a_long_path_with_an_emoji_hashes_utf16_code_units_as_node_does():
    # Node vector: the emoji is a surrogate pair, so it is two code units in the hash and two dashes in the name.
    path = "C:\\Users\\Jane Smith\\" + "x" * 190 + "\\\u00dcn\u00efcode \U0001F600 " + "y" * 10
    name = encode(path)
    assert len(name) == 200 + len("-z84tkz")
    assert name.endswith("-z84tkz")


@pytest.mark.parametrize("text", ["C:\\Work\\" + "q" * 300, "\U0001F600" * 150, "\u00e9" * 260])
def test_the_hash_suffix_matches_an_independent_32_bit_implementation(text):
    assert encode(text).endswith("-" + _to_base36(abs(_java_hash_signed(text))))


def test_encode_turns_underscores_into_dashes_too():
    path = r"C:\Users\Jane Smith\ExampleCloud\ExampleCloud - Documents\Studio\Apps\ZETA_WORK1_LogicApp"
    assert encode(path) == "C--Users-Jane-Smith-ExampleCloud-ExampleCloud---Documents-Studio-Apps-ZETA-WORK1-LogicApp"


def test_memory_dir_for_matches_an_underscore_folder_by_its_encoded_name(root):
    folder = Path(r"C:\Users\Jane Smith\Apps\ZETA_WORK1_LogicApp")
    mem = make_memory(root, folder)
    assert memory_dir_for(folder, root) == mem


def test_memory_dir_for_matches_the_encoded_name_ignoring_case(root):
    folder = Path(r"C:\Users\Jane Smith\Apps\Foo")
    mem = root / ("c" + encode(folder)[1:]) / "memory"
    mem.mkdir(parents=True)
    assert memory_dir_for(folder, root) == mem


def test_memory_dir_for_is_none_when_there_is_no_memory_folder(root):
    folder = Path(r"C:\Users\Jane Smith\Apps\Empty")
    (root / encode(folder)).mkdir()  # the Claude folder exists, but holds no memory yet
    assert memory_dir_for(folder, root) is None
    assert memory_dir_for("", root) is None


@pytest.mark.skipif(os.name != "nt", reason="junctions are a Windows feature")
def test_memory_folder_that_is_a_junction_is_read_through(root, tmp_path):
    folder = Path(r"C:\Users\Jane Smith\Apps\Linked")
    target = tmp_path / "git-repo-memory"
    target.mkdir()
    write(target / "a.md", "---\nname: a\n---\nBody")
    link = root / encode(folder) / "memory"
    link.parent.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)

    assert memory_dir_for(folder, root) == link
    assert summarise(link, root) == 1
    assert load(link, root)["files"][0]["name"] == "a"


def test_misc_uses_home_memory_when_its_own_folder_has_none(root, tmp_path):
    misc, home = tmp_path / "Misc", tmp_path / "home"
    (root / encode(misc)).mkdir()  # Misc's Claude folder exists, with no memory in it
    home_mem = make_memory(root, home)

    assert memory_dir_for_project(misc, True, root, home) == home_mem
    assert memory_dir_for_project(misc, False, root, home) is None


def test_misc_prefers_its_own_memory_over_home(root, tmp_path):
    misc, home = tmp_path / "Misc", tmp_path / "home"
    own = make_memory(root, misc)
    make_memory(root, home)

    assert memory_dir_for_project(misc, True, root, home) == own


# ----- counting -----


def test_summarise_counts_notes_but_not_the_index_or_other_files(root):
    folder = Path(r"C:\Users\Jane Smith\Apps\Counted")
    mem = make_memory(root, folder)
    write(mem / "MEMORY.md", "- [A](a.md)")
    write(mem / "a.md", "x")
    write(mem / "b.md", "y")
    write(mem / "notes.txt", "z")
    (mem / "folder.md").mkdir()

    assert summarise(mem, root) == 2


def test_summarise_is_zero_for_no_folder(root, tmp_path):
    assert summarise(None, root) == 0
    assert summarise(root / "missing" / "memory", root) == 0


# ----- loading and frontmatter -----


def test_load_reads_type_under_metadata(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Meta"))
    write(mem / "feedback-short.md",
          "---\nname: feedback-short\ndescription: Keep it short\nmetadata:\n  type: feedback\n---\nBody here\n")

    note = load(mem, root)["files"][0]

    assert note["name"] == "feedback-short"
    assert note["slug"] == "feedback-short"
    assert note["description"] == "Keep it short"
    assert note["type"] == "feedback"
    assert note["body"] == "Body here\n"


def test_load_reads_type_at_the_top_level_of_older_files(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Old"))
    write(mem / "old.md", "---\nname: old\ndescription: Old style\ntype: user\n---\nBody")

    note = load(mem, root)["files"][0]

    assert note["type"] == "user"
    assert note["description"] == "Old style"


def test_load_uses_the_filename_when_there_is_no_frontmatter(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Plain"))
    write(mem / "plain-note.md", "Just text\n")

    note = load(mem, root)["files"][0]

    assert note["name"] == "plain-note"
    assert note["slug"] == "plain-note"
    assert note["type"] == ""
    assert note["description"] == ""
    assert note["body"] == "Just text\n"


def test_load_unquotes_values_and_joins_block_descriptions(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Quoted"))
    write(mem / "q.md", '---\nname: "quoted-one"\ndescription: >\n  first part\n  second part\n---\nBody')

    note = load(mem, root)["files"][0]

    assert note["name"] == "quoted-one"
    assert note["description"] == "first part second part"


def test_load_returns_index_and_excludes_it_from_files(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Index"))
    write(mem / "MEMORY.md", "- [A](a.md) — hook")
    write(mem / "a.md", "x")

    data = load(mem, root)

    assert data["index_md"] == "- [A](a.md) — hook"
    assert [f["file"] for f in data["files"]] == ["a.md"]


def test_load_sorts_files_newest_first_and_ignores_non_md(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Sorted"))
    write(mem / "old.md", "x")
    write(mem / "new.md", "y")
    write(mem / "skip.txt", "z")
    os.utime(mem / "old.md", (1_000_000_000, 1_000_000_000))
    os.utime(mem / "new.md", (2_000_000_000, 2_000_000_000))

    files = load(mem, root)["files"]

    assert [f["file"] for f in files] == ["new.md", "old.md"]
    assert files[0]["mtime"] == 2_000_000_000 * 1000


def test_load_caps_a_body_at_200_kb(root):
    mem = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Big"))
    write(mem / "big.md", "a" * (BODY_MAX * 2))
    write(mem / "MEMORY.md", "i" * (BODY_MAX * 2))

    data = load(mem, root)

    assert len(data["files"][0]["body"].encode("utf-8")) <= BODY_MAX
    assert len(data["index_md"].encode("utf-8")) <= BODY_MAX


def test_load_refuses_folders_outside_the_projects_root(root, tmp_path):
    outside = tmp_path / "elsewhere" / "memory"
    outside.mkdir(parents=True)
    write(outside / "secret.md", "x")
    inside = make_memory(root, Path(r"C:\Users\Jane Smith\Apps\Guard"))
    write(inside / "ok.md", "y")

    assert load(outside, root)["files"] == []
    assert load(root / ".." / "elsewhere" / "memory", root)["files"] == []
    assert load(inside / "sub" / "memory", root)["files"] == []
    assert load(None, root) == {"dir": "", "index_md": "", "files": []}
    assert summarise(outside, root) == 0


# ----- CLAUDE.md -----


def test_claude_md_reads_the_project_root_and_dot_claude_files(tmp_path):
    proj = tmp_path / "Proj"
    (proj / ".claude").mkdir(parents=True)
    write(proj / "CLAUDE.md", "root rules")
    write(proj / ".claude" / "CLAUDE.md", "inner rules")

    found = claude_md(str(proj))

    assert [Path(f["path"]).relative_to(proj).as_posix() for f in found] == ["CLAUDE.md", ".claude/CLAUDE.md"]
    assert [f["text"] for f in found] == ["root rules", "inner rules"]


def test_claude_md_is_empty_for_a_missing_or_blank_folder(tmp_path):
    assert claude_md(str(tmp_path / "none")) == []
    assert claude_md("") == []


# ----- Api bridge -----


def make_api(tmp_path, projects, root, home, spawned=None, projects_loader=None):
    spawned = spawned if spawned is not None else []
    api = Api(
        snapshot_loader=lambda: Snapshot(),
        projects_loader=projects_loader or (lambda: projects),
        assign_path=tmp_path / "assign.json",
        spawn=lambda argv, cwd=None: spawned.append(argv),
        apps_root=tmp_path / "Apps",
        memory_root=root,
        home_dir=home,
    )
    return api, spawned


def test_get_data_gives_each_project_memory_count_and_has_claude_md(root, tmp_path):
    app = tmp_path / "Apps" / "AlphaApp"
    app.mkdir(parents=True)
    (app / "CLAUDE.md").write_text("rules", encoding="utf-8")
    mem = make_memory(root, app)
    write(mem / "MEMORY.md", "index")
    write(mem / "one.md", "a")
    write(mem / "two.md", "b")
    home = tmp_path / "home"
    make_memory(root, home)
    misc = tmp_path / "Misc"
    misc.mkdir()
    projects = [
        Project("alphaapp", "AlphaApp", str(app), "#8b7fe0"),
        Project("misc", "Misc", str(misc), "#8a94a6", (), "", True),
    ]
    api, _ = make_api(tmp_path, projects, root, home)

    rows = {p["key"]: p for p in api.get_data()["projects"]}

    assert rows["alphaapp"]["memory_count"] == 2
    assert rows["alphaapp"]["has_claude_md"] is True
    assert rows["misc"]["memory_count"] == 0  # home has one memory dir, but it holds no notes
    assert rows["misc"]["has_claude_md"] is False
    json.dumps(api.get_data())


def test_project_memory_has_the_expected_shape(root, tmp_path):
    app = tmp_path / "Apps" / "Shape"
    app.mkdir(parents=True)
    mem = make_memory(root, app)
    write(mem / "n.md", "---\nname: n\n---\nBody")
    projects = [Project("shape", "Shape", str(app), "#000000")]
    api, _ = make_api(tmp_path, projects, root, tmp_path / "home")

    result = api.project_memory("shape")

    assert set(result) == {"ok", "dir", "index_md", "files", "claude_md"}
    assert result["ok"] is True
    assert result["dir"] == str(mem)
    assert result["files"][0]["name"] == "n"
    assert result["claude_md"] == []


def test_project_memory_never_raises_and_reports_failure(root, tmp_path):
    def broken():
        raise ConfigError("projects.json is invalid")

    api, _ = make_api(tmp_path, [], root, tmp_path / "home", projects_loader=broken)

    result = api.project_memory("anything")

    assert result["ok"] is False
    assert "projects.json" in result["message"]
    assert result["files"] == [] and result["dir"] == ""


def test_project_memory_unknown_key_is_a_failure_not_an_exception(root, tmp_path):
    api, _ = make_api(tmp_path, [], root, tmp_path / "home")

    result = api.project_memory("nope")

    assert result["ok"] is False
    assert set(result) == {"ok", "dir", "index_md", "files", "claude_md", "message"}


def test_open_memory_folder_spawns_explorer_on_the_memory_folder(root, tmp_path):
    app = tmp_path / "Apps" / "Opens"
    app.mkdir(parents=True)
    mem = make_memory(root, app)
    api, spawned = make_api(tmp_path, [Project("opens", "Opens", str(app), "#000000")], root, tmp_path / "home")

    result = api.open_memory_folder("opens")

    assert result["ok"] is True
    assert spawned == [["explorer.exe", str(mem)]]


def test_open_memory_folder_for_misc_opens_the_home_memory(root, tmp_path):
    misc, home = tmp_path / "Misc", tmp_path / "home"
    misc.mkdir()
    home_mem = make_memory(root, home)
    api, spawned = make_api(tmp_path, [Project("misc", "Misc", str(misc), "#000000", (), "", True)],
                            root, home)

    api.open_memory_folder("misc")

    assert spawned == [["explorer.exe", str(home_mem)]]


def test_open_memory_folder_refuses_when_there_is_no_memory(root, tmp_path):
    app = tmp_path / "Apps" / "Bare"
    app.mkdir(parents=True)
    api, spawned = make_api(tmp_path, [Project("bare", "Bare", str(app), "#000000")], root, tmp_path / "home")

    result = api.open_memory_folder("bare")

    assert result["ok"] is False
    assert spawned == []
