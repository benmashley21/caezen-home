"""Tests for caezen_agent_write: add, edit and delete an agent file, its tier role and the backups.

Every test works in a throwaway home folder built by test_caezen_agents._home; the real ~/.claude is never touched.
"""
import json

import pytest

from caezen_agent_write import AgentWriteError, delete_agent, save_agent
from caezen_agents import file_stamp, global_dir, scan_agents
from test_caezen_agents import _agent, _home


def _spec(**over) -> dict:
    spec = {"name": "reviewer-two", "description": "Reviews a diff.", "rungs": None, "model": "haiku",
            "effort": "", "tools": None, "body": "Review the diff."}
    spec.update(over)
    return spec


def _backups(home):
    return home / ".claude" / "caezen" / "backups" / "agents"


def _script(home):
    return home / ".claude" / "scripts" / "set-tier.ps1"


def _names(folder):
    return sorted(a["name"] for a in scan_agents(folder))


GLOBAL_NAMES = ["debugger", "implementer", "reviewer", "scout", "test-runner"]


# ----- add -----


def test_a_new_agent_on_a_fixed_model_is_written_and_the_script_is_left_alone(tmp_path):
    home = _home(tmp_path)
    before = _script(home).read_bytes()

    path = save_agent(_spec(), folder=global_dir(home), home=home)

    assert path.endswith("reviewer-two.md")
    assert (global_dir(home) / "reviewer-two.md").read_text(encoding="utf-8") == (
        "---\nname: reviewer-two\ndescription: Reviews a diff.\nmodel: haiku\n---\n\nReview the diff.\n")
    assert _script(home).read_bytes() == before
    assert not _backups(home).exists()  # nothing was there to back up


def test_following_the_tier_writes_the_resolved_model_and_adds_the_role(tmp_path):
    home = _home(tmp_path, lead="opus")
    before = _script(home).read_text(encoding="utf-8")

    save_agent(_spec(rungs=1, model="haiku"), folder=global_dir(home), home=home)

    text = (global_dir(home) / "reviewer-two.md").read_text(encoding="utf-8")
    assert "model: sonnet\n" in text and "haiku" not in text  # opus lead, one rung down
    script = _script(home).read_text(encoding="utf-8")
    assert '"reviewer-two"' in script and script.count("\n") == before.count("\n") + 1
    backup = next(_backups(home).glob("*-set-tier.ps1"))
    assert backup.read_text(encoding="utf-8") == before


def test_a_rung_below_the_bottom_of_the_ladder_floors_at_haiku(tmp_path):
    home = _home(tmp_path, lead="opus")

    save_agent(_spec(rungs=3), folder=global_dir(home), home=home)

    assert "model: haiku\n" in (global_dir(home) / "reviewer-two.md").read_text(encoding="utf-8")


def test_follow_the_tier_without_a_script_is_refused_and_nothing_is_written(tmp_path):
    home = _home(tmp_path)
    _script(home).unlink()

    with pytest.raises(AgentWriteError, match="set-tier.ps1"):
        save_agent(_spec(rungs=1), folder=global_dir(home), home=home)

    assert _names(global_dir(home)) == GLOBAL_NAMES


def test_follow_the_tier_with_a_lead_off_the_ladder_is_refused(tmp_path):
    home = _home(tmp_path)
    (home / ".claude" / "settings.json").write_text(json.dumps({"model": "mystery"}), encoding="utf-8")

    with pytest.raises(AgentWriteError, match="isn't on the ladder"):
        save_agent(_spec(rungs=1), folder=global_dir(home), home=home)

    assert not (global_dir(home) / "reviewer-two.md").exists()


def test_a_project_agent_creates_the_agents_folder_and_cannot_follow_the_tier(tmp_path):
    home = _home(tmp_path)
    project = tmp_path / "GammaApp"
    project.mkdir()
    folder = project / ".claude" / "agents"

    with pytest.raises(AgentWriteError, match="global"):
        save_agent(_spec(rungs=1), folder=folder, home=home)
    assert not folder.exists()

    save_agent(_spec(name="deployer"), folder=folder, home=home)

    assert _names(folder) == ["deployer"]


@pytest.mark.parametrize("name", ["Scout", "1scout", "my_agent", "", "has space", "-lead", "a" * 65, "über"])
def test_a_bad_name_is_refused_with_nothing_written(tmp_path, name):
    home = _home(tmp_path)

    with pytest.raises(AgentWriteError, match="lowercase"):
        save_agent(_spec(name=name), folder=global_dir(home), home=home)

    assert _names(global_dir(home)) == GLOBAL_NAMES


@pytest.mark.parametrize("name", ["a", "a1-b2", "a" * 64])
def test_a_good_name_is_accepted_at_the_edges(tmp_path, name):
    home = _home(tmp_path)

    save_agent(_spec(name=name), folder=global_dir(home), home=home)

    assert (global_dir(home) / f"{name}.md").is_file()


def test_a_name_already_used_in_the_scope_is_refused(tmp_path):
    home = _home(tmp_path)
    before = (global_dir(home) / "debugger.md").read_bytes()

    with pytest.raises(AgentWriteError, match="already exists"):
        save_agent(_spec(name="debugger"), folder=global_dir(home), home=home)

    assert (global_dir(home) / "debugger.md").read_bytes() == before


def test_a_name_taken_by_a_file_whose_frontmatter_says_so_is_refused(tmp_path):
    home = _home(tmp_path)
    _agent(global_dir(home) / "other.md", "scout")  # the file is other.md but its agent is called scout

    with pytest.raises(AgentWriteError, match="already exists"):
        save_agent(_spec(name="scout"), folder=global_dir(home), home=home)


def test_required_fields_are_refused_and_the_description_is_put_on_one_line(tmp_path):
    home = _home(tmp_path)

    with pytest.raises(AgentWriteError, match="description"):
        save_agent(_spec(name="x1", description="  \n "), folder=global_dir(home), home=home)
    with pytest.raises(AgentWriteError, match="instructions"):
        save_agent(_spec(name="x2", body="  \n"), folder=global_dir(home), home=home)

    save_agent(_spec(name="x3", description="First line.\nSecond:  line."), folder=global_dir(home), home=home)

    text = (global_dir(home) / "x3.md").read_text(encoding="utf-8")
    assert 'description: "First line. Second: line."\n' in text


@pytest.mark.parametrize("over, match", [
    ({"model": "claude-opus-5-5"}, "model"),
    ({"effort": "extreme"}, "effort"),
    ({"tools": []}, "at least one tool"),
    ({"tools": ["Read", "Bad,Name"]}, "tool"),
    ({"tools": "Read"}, "tool"),
    ({"rungs": 4}, "tier"),
    ({"rungs": True}, "tier"),
    ({"body": "x" * (200 * 1024 + 1)}, "longer"),
])
def test_bad_choices_are_refused_before_anything_is_written(tmp_path, over, match):
    home = _home(tmp_path)

    with pytest.raises(AgentWriteError, match=match):
        save_agent(_spec(**over), folder=global_dir(home), home=home)

    assert not (global_dir(home) / "reviewer-two.md").exists()


def test_tools_and_effort_are_written_in_order_with_duplicates_dropped(tmp_path):
    home = _home(tmp_path)

    save_agent(_spec(tools=["Read", "Grep", "Read", "Bash(git *)"], effort="low"), folder=global_dir(home), home=home)

    text = (global_dir(home) / "reviewer-two.md").read_text(encoding="utf-8")
    assert "tools: Read, Grep, Bash(git *)\nmodel: haiku\neffort: low\n" in text


def test_new_files_have_no_bom_and_no_temp_file_is_left_behind(tmp_path):
    home = _home(tmp_path)

    save_agent(_spec(), folder=global_dir(home), home=home)

    raw = (global_dir(home) / "reviewer-two.md").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert not list(global_dir(home).glob("*.tmp"))


# ----- edit -----


def test_an_edit_changes_only_the_managed_fields_and_backs_up_the_old_file(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "reviewer.md"
    original.write_bytes(b"---\nname: reviewer\ndescription: Old.\ntools: Read\ncolor: blue\nmodel: sonnet\n"
                         b"effort: high\n---\n\nPrompt body.\n")
    stamp = file_stamp(original)

    save_agent(_spec(name="reviewer", description="New words.", rungs=None, model="sonnet", effort="high",
                     tools=["Read", "Grep"], body="Prompt body."),
               folder=global_dir(home), home=home, original=str(original), stamp=stamp)

    assert original.read_text(encoding="utf-8") == (
        "---\nname: reviewer\ndescription: New words.\ntools: Read, Grep\ncolor: blue\nmodel: sonnet\n"
        "effort: high\n---\n\nPrompt body.\n")
    backup = next(_backups(home).glob("*-reviewer.md"))
    assert "description: Old." in backup.read_text(encoding="utf-8")


def test_an_edit_that_renames_moves_the_file_and_renames_the_role(tmp_path):
    home = _home(tmp_path, lead="opus")
    before = _script(home).read_text(encoding="utf-8")
    original = global_dir(home) / "reviewer.md"

    save_agent(_spec(name="reviewer-x", rungs=2), folder=global_dir(home), home=home, original=str(original),
               stamp=file_stamp(original))

    assert not original.exists() and (global_dir(home) / "reviewer-x.md").is_file()
    script = _script(home).read_text(encoding="utf-8")
    assert '"reviewer-x"  = 2' in script and '"reviewer"' not in script
    start = before.index("$Roles")
    end = before.index("\n}", start)
    assert script[:start] == before[:start] and script[script.index("\n}", start):] == before[end:]


def test_an_edit_on_a_stale_file_is_refused_and_nothing_changes(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "reviewer.md"
    before = original.read_bytes()

    with pytest.raises(AgentWriteError, match="changed elsewhere"):
        save_agent(_spec(name="reviewer", description="Mine."), folder=global_dir(home), home=home,
                   original=str(original), stamp="0" * 64)

    assert original.read_bytes() == before
    assert not _backups(home).exists()


@pytest.mark.parametrize("make", [
    lambda home: home / ".claude" / "settings.json",
    lambda home: global_dir(home) / ".." / "settings.json",
    lambda home: global_dir(home) / "notes.txt",
])
def test_an_edit_outside_the_folder_or_not_markdown_is_refused(tmp_path, make):
    home = _home(tmp_path)
    (global_dir(home) / "notes.txt").write_text("x", encoding="utf-8")
    target = make(home)
    before = target.read_bytes()

    with pytest.raises(AgentWriteError, match="nothing was changed"):
        save_agent(_spec(name="reviewer"), folder=global_dir(home), home=home, original=str(target),
                   stamp=file_stamp(target))

    assert target.read_bytes() == before


def test_an_edit_of_a_file_whose_frontmatter_cannot_be_read_is_refused(tmp_path):
    home = _home(tmp_path)
    broken = global_dir(home) / "broken.md"
    broken.write_text("---\nname: broken\n", encoding="utf-8")

    with pytest.raises(AgentWriteError, match="can't be read"):
        save_agent(_spec(name="broken"), folder=global_dir(home), home=home, original=str(broken),
                   stamp=file_stamp(broken))

    assert broken.read_text(encoding="utf-8") == "---\nname: broken\n"


def test_an_edit_of_an_agent_whose_body_is_longer_than_the_editor_shows_is_refused(tmp_path):
    home = _home(tmp_path)
    big = global_dir(home) / "big.md"
    big.write_bytes(("---\nname: big\ndescription: d\n---\n\n" + "x" * (200 * 1024 + 10)).encode("utf-8"))
    before = big.read_bytes()

    with pytest.raises(AgentWriteError, match="longer than the editor"):
        save_agent(_spec(name="big", body="short"), folder=global_dir(home), home=home, original=str(big),
                   stamp=file_stamp(big))

    assert big.read_bytes() == before


def test_switching_a_role_to_a_fixed_model_removes_its_line(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "reviewer.md"

    save_agent(_spec(name="reviewer", rungs=None, model="opus", tools=None), folder=global_dir(home), home=home,
               original=str(original), stamp=file_stamp(original))

    assert '"reviewer"' not in _script(home).read_text(encoding="utf-8")
    assert "model: opus\n" in original.read_text(encoding="utf-8")


def test_inherit_leaves_the_model_line_out(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "scout.md"

    save_agent(_spec(name="scout", rungs=None, model=""), folder=global_dir(home), home=home,
               original=str(original), stamp=file_stamp(original))

    text = original.read_text(encoding="utf-8")
    assert "model:" not in text and "tools:" not in text  # inherit and all tools both leave their keys out


def test_a_failed_agent_write_puts_the_script_back_as_it_was(tmp_path, monkeypatch):
    import caezen_agent_write
    home = _home(tmp_path)
    before = _script(home).read_bytes()
    real_write = caezen_agent_write._write

    def fail_for_the_agent(path, data):
        if path.name == "reviewer-two.md":
            raise OSError("disk full")
        real_write(path, data)

    monkeypatch.setattr(caezen_agent_write, "_write", fail_for_the_agent)

    with pytest.raises(OSError):
        save_agent(_spec(rungs=1), folder=global_dir(home), home=home)

    assert _script(home).read_bytes() == before
    assert not (global_dir(home) / "reviewer-two.md").exists()


def test_a_project_agent_edit_never_touches_the_script(tmp_path):
    home = _home(tmp_path)
    project = tmp_path / "GammaApp" / ".claude" / "agents"
    _agent(project / "deployer.md", "deployer", "haiku")
    before = _script(home).read_bytes()

    save_agent(_spec(name="deployer", model="opus"), folder=project, home=home,
               original=str(project / "deployer.md"), stamp=file_stamp(project / "deployer.md"))

    assert _script(home).read_bytes() == before
    assert "model: opus\n" in (project / "deployer.md").read_text(encoding="utf-8")


# ----- delete -----


def test_delete_moves_the_file_to_backups_and_removes_the_role(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "reviewer.md"
    content = original.read_bytes()

    delete_agent(str(original), folder=global_dir(home), home=home, stamp=file_stamp(original))

    assert not original.exists()
    assert next(_backups(home).glob("*-reviewer.md")).read_bytes() == content
    assert '"reviewer"' not in _script(home).read_text(encoding="utf-8")
    assert next(_backups(home).glob("*-set-tier.ps1"))  # the script's old text is kept too


def test_delete_of_a_changed_file_is_refused(tmp_path):
    home = _home(tmp_path)
    original = global_dir(home) / "reviewer.md"

    with pytest.raises(AgentWriteError, match="changed elsewhere"):
        delete_agent(str(original), folder=global_dir(home), home=home, stamp="0" * 64)

    assert original.is_file()


def test_delete_of_a_project_agent_leaves_the_script_alone(tmp_path):
    home = _home(tmp_path)
    project = tmp_path / "GammaApp" / ".claude" / "agents"
    _agent(project / "deployer.md", "deployer")
    before = _script(home).read_bytes()

    delete_agent(str(project / "deployer.md"), folder=project, home=home,
                 stamp=file_stamp(project / "deployer.md"))

    assert not (project / "deployer.md").exists()
    assert _script(home).read_bytes() == before
    assert next(_backups(home).glob("*-deployer.md"))


def test_two_deletes_in_the_same_second_keep_both_backups(tmp_path):
    home = _home(tmp_path)
    folder = tmp_path / "GammaApp" / ".claude" / "agents"
    for n in range(2):
        _agent(folder / "same.md", "same", body=f"Version {n}.")
        delete_agent(str(folder / "same.md"), folder=folder, home=home, stamp=file_stamp(folder / "same.md"))

    kept = [p.read_text(encoding="utf-8") for p in _backups(home).glob("*-same.md")]
    assert len(kept) == 2 and any("Version 0." in t for t in kept) and any("Version 1." in t for t in kept)
