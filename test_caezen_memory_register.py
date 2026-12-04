"""Tests for caezen_memory_register: a new project gets a claude-memory entry and a linked memory folder.

Every folder is a temp folder under short_tmp; the real ~/.claude is never read. Junction tests are Windows only.
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_memory import encode
import caezen_memory_register as reg
from caezen_memory_register import link_memory, register_memory, register_missing
from caezen_move_paths import junction_target, make_junction, norm_key
from caezen_move_roots import MoveRoots
from caezen_projects import ProjectStore

windows = pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows")


def make_roots(tmp: Path) -> MoveRoots:
    home = tmp / "home"
    (home / ".claude" / "claude-memory").mkdir(parents=True)
    return MoveRoots(
        projects_file=tmp / "projects.json", apps_root=home / "Apps",
        claude_projects=home / ".claude" / "projects", memory_projects=home / ".claude" / "claude-memory" / "projects.json",
        claude_config=home / ".claude.json", jobs_dir=home / ".claude" / "jobs",
        wt_settings=tmp / "wt.json", backup_root=tmp / "backups", home=home,
        running=lambda: [], git=None, rename=os.rename, clock=lambda: datetime(2026, 1, 1),
    )


def write_links(roots, data) -> None:
    roots.memory_projects.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read_links(roots) -> dict:
    return json.loads(roots.memory_projects.read_text(encoding="utf-8"))


def memory_of(roots, path) -> Path:
    return roots.claude_projects / encode(path) / "memory"


def test_a_new_project_is_registered_in_apps_style_keeping_the_rest(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"_home": "~", "Parnall": "{apps}/Parnall"})
    path = str(roots.apps_root / "People HR")

    folder, warnings = register_memory(roots, "People HR", path)

    assert folder == "PeopleHR" and warnings == []
    assert read_links(roots) == {"_home": "~", "Parnall": "{apps}/Parnall", "PeopleHR": "{apps}/People HR"}
    assert roots.memory_projects.read_text(encoding="utf-8").endswith("}\n")
    assert (roots.memory_projects.parent / "PeopleHR").is_dir()


def test_a_project_outside_apps_is_written_with_a_tilde_or_an_absolute_path(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    register_memory(roots, "Misc", str(roots.home / "Misc"))
    register_memory(roots, "Elsewhere", str(short_tmp / "other" / "Elsewhere"))
    assert read_links(roots) == {"Misc": "~/Misc", "Elsewhere": str(short_tmp / "other" / "Elsewhere")}


def test_a_sub_project_gets_its_parents_folder_name_as_a_prefix(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"Parnall": "{apps}/Parnall", "_x": "{apps}/Underscore"})
    folder, _ = register_memory(roots, "Ash and Elm Horticulture", str(roots.apps_root / "Parnall" / "AE"),
                                str(roots.apps_root / "Parnall"))
    assert folder == "Parnall-AshAndElmHorticulture"
    assert read_links(roots)[folder] == "{apps}/Parnall/AE"
    # a parent that is not registered adds no prefix
    assert register_memory(roots, "Kid", str(roots.apps_root / "K"), str(roots.apps_root / "None"))[0] == "Kid"


def test_a_taken_name_gets_a_number_ignoring_case(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"peoplehr": "{apps}/Old"})
    (roots.memory_projects.parent / "PeopleHR-2").mkdir()
    folder, _ = register_memory(roots, "People HR", str(roots.apps_root / "New"))
    assert folder == "PeopleHR-3"


def test_an_already_mapped_path_is_left_alone(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"Parnall": "{apps}/parnall"})
    before = roots.memory_projects.read_bytes()
    folder, warnings = register_memory(roots, "Whatever", str(roots.apps_root / "PARNALL"))
    assert folder == "Parnall" and warnings == []
    assert roots.memory_projects.read_bytes() == before


def test_no_claude_memory_repo_or_a_group_does_nothing(short_tmp):
    roots = make_roots(short_tmp)  # no projects.json yet
    assert register_memory(roots, "A", str(roots.apps_root / "A")) == (None, [])
    assert not (roots.memory_projects.parent / "A").exists()
    write_links(roots, {})
    assert register_memory(roots, "Group", "") == (None, [])
    assert read_links(roots) == {}


def test_without_a_projects_folder_a_path_outside_home_warns(short_tmp):
    roots = make_roots(short_tmp)
    roots.memory_apps_known = False
    write_links(roots, {})
    folder, warnings = register_memory(roots, "A", str(short_tmp / "elsewhere" / "A"))
    assert folder is None and "Projects folder" in warnings[0]
    assert read_links(roots) == {}


@windows
def test_a_new_project_is_linked_with_a_junction(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    path = str(roots.apps_root / "Tide")
    folder, warnings = register_memory(roots, "Tide", path)
    assert warnings == []
    assert norm_key(junction_target(memory_of(roots, path))) == norm_key(roots.memory_projects.parent / folder)


@windows
def test_a_real_memory_folder_is_copied_into_the_repo_then_replaced_by_a_junction(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    path = str(roots.apps_root / "Tide")
    memory = memory_of(roots, path)
    (memory / "sub").mkdir(parents=True)
    (memory / "new.md").write_text("new")
    (memory / "sub" / "deep.md").write_text("deep")

    folder, warnings = register_memory(roots, "Tide", path)

    repo = roots.memory_projects.parent / folder
    assert warnings == []
    assert (repo / "new.md").read_text() == "new" and (repo / "sub" / "deep.md").read_text() == "deep"
    assert norm_key(junction_target(memory)) == norm_key(repo)


@windows
def test_clashing_files_are_kept_as_local_copies_and_memory_md_keeps_the_repo_copy(short_tmp):
    roots = make_roots(short_tmp)
    path = str(roots.apps_root / "Tide")
    repo = roots.memory_projects.parent / "Tide"
    repo.mkdir()
    (repo / "same.md").write_text("same")
    (repo / "clash.md").write_text("repo")
    (repo / "MEMORY.md").write_text("repo index")
    memory = memory_of(roots, path)
    memory.mkdir(parents=True)
    (memory / "same.md").write_text("same")
    (memory / "clash.md").write_text("local")
    (memory / "MEMORY.md").write_text("local index")
    (memory / "new.md").write_text("new")
    warnings: list = []

    link_memory(roots, "Tide", path, warnings)

    assert (repo / "clash.md").read_text() == "repo" and (repo / "clash.local.md").read_text() == "local"
    assert (repo / "MEMORY.md").read_text() == "repo index" and not (repo / "MEMORY.local.md").exists()
    assert (repo / "new.md").read_text() == "new" and not (repo / "same.local.md").exists()
    assert len(warnings) == 2
    assert norm_key(junction_target(memory)) == norm_key(repo)


@windows
def test_a_correct_junction_is_left_and_a_junction_elsewhere_warns(short_tmp):
    roots = make_roots(short_tmp)
    path = str(roots.apps_root / "Tide")
    repo = roots.memory_projects.parent / "Tide"
    other = short_tmp / "other"
    repo.mkdir()
    other.mkdir()
    memory = memory_of(roots, path)
    memory.parent.mkdir(parents=True)
    make_junction(memory, repo)
    warnings: list = []
    link_memory(roots, "Tide", path, warnings)
    assert warnings == [] and norm_key(junction_target(memory)) == norm_key(repo)

    memory.rmdir()
    make_junction(memory, other)
    link_memory(roots, "Tide", path, warnings)
    assert len(warnings) == 1 and norm_key(junction_target(memory)) == norm_key(other)


def test_register_missing_handles_only_active_unmapped_projects_and_keeps_parent_order(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"Parnall": "{apps}/Parnall"})
    apps = roots.apps_root
    (apps / "Parnall" / "HR").mkdir(parents=True)
    projects = [
        Project(key="parnall", name="Parnall", path=str(apps / "Parnall"), color="#000"),
        Project(key="hr", name="People HR", path=str(apps / "Parnall" / "HR"), color="#000", parent="parnall"),
        Project(key="old", name="Old", path=str(apps / "Old"), color="#000", archived=True),
        Project(key="grp", name="Group", path="", color="#000"),
    ]
    done = register_missing(roots, projects)
    assert [(n, f) for n, f, _ in done] == [("Parnall", "Parnall"), ("People HR", "Parnall-PeopleHR")]
    assert register_missing(roots, projects) == [] if sys.platform == "win32" else True  # all linked the second time


# ----- through the Api -----

def make_api(tmp, roots, projects=()):
    store = ProjectStore(tmp / "projects.json")
    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]),
              projects_loader=lambda: list(projects) or [Project(key="misc", name="Misc", path=str(roots.home), color="#000", misc=True)],
              store=store, move_roots=roots, assign_path=tmp / "assign.json", apps_root=roots.apps_root)
    api._link_memory = True  # the opt-in main() gives the main window
    return api


def seed_projects(tmp, roots):
    (roots.apps_root / "Tide").mkdir(parents=True, exist_ok=True)
    (tmp / "projects.json").write_text(json.dumps([
        {"key": "misc", "name": "Misc", "path": str(roots.home), "color": "#000000", "keywords": [], "misc": True},
    ]), encoding="utf-8")


def test_add_project_registers_memory(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    seed_projects(short_tmp, roots)
    api = make_api(short_tmp, roots)
    api._projects_loader = lambda: __import__("caezen_data").load_projects(short_tmp / "projects.json")

    result = api.add_project("Tide", str(roots.apps_root / "Tide"), "#c9a24a", [])

    assert result["ok"], result
    assert read_links(roots) == {"Tide": "{apps}/Tide"}
    if sys.platform == "win32":
        assert memory_of(roots, str(roots.apps_root / "Tide")).exists()


def test_add_project_still_succeeds_when_registration_fails(short_tmp, monkeypatch):
    import caezen_app_projects
    roots = make_roots(short_tmp)
    write_links(roots, {})
    seed_projects(short_tmp, roots)
    api = make_api(short_tmp, roots)
    api._projects_loader = lambda: __import__("caezen_data").load_projects(short_tmp / "projects.json")

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(caezen_app_projects, "register_memory", boom)
    result = api.add_project("Tide", str(roots.apps_root / "Tide"), "#c9a24a", [])

    assert result["ok"] is True and "memory not linked: disk full" in result["message"]
    assert any(p["name"] == "Tide" for p in result["data"]["projects"])


def test_add_group_skips_memory(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    seed_projects(short_tmp, roots)
    api = make_api(short_tmp, roots)
    api._projects_loader = lambda: __import__("caezen_data").load_projects(short_tmp / "projects.json")
    assert api.add_project("Group", "", "#c9a24a", [])["ok"]
    assert read_links(roots) == {}


def test_startup_registers_missing_projects(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"Misc": "~"})
    (roots.apps_root / "Tide").mkdir(parents=True)
    projects = [Project(key="misc", name="Misc", path=str(roots.home), color="#000", misc=True),
                Project(key="tide", name="Tide", path=str(roots.apps_root / "Tide"), color="#000")]
    api = make_api(short_tmp, roots, projects)
    api._register_memory_at_start()
    assert read_links(roots) == {"Misc": "~", "Tide": "{apps}/Tide"}


def test_nothing_touches_claude_memory_unless_the_api_is_opted_in(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    (roots.apps_root / "Tide").mkdir(parents=True)
    projects = [Project(key="tide", name="Tide", path=str(roots.apps_root / "Tide"), color="#000")]
    api = make_api(short_tmp, roots, projects)
    api._link_memory = Api._link_memory  # the default, which a variant and every test keep
    assert Api._link_memory is False
    api._register_memory_at_start()
    seed_projects(short_tmp, roots)
    api._projects_loader = lambda: __import__("caezen_data").load_projects(short_tmp / "projects.json")
    assert api.add_project("Tide", str(roots.apps_root / "Tide"), "#c9a24a", [])["ok"]
    assert read_links(roots) == {}


def test_a_second_local_copy_never_overwrites_the_first(short_tmp):
    repo, memory = short_tmp / "repo", short_tmp / "mem"
    repo.mkdir()
    memory.mkdir()
    (repo / "a.md").write_text("repo")
    (repo / "a.local.md").write_text("earlier local")
    (memory / "a.md").write_text("newer local")
    reg._merge(memory, repo, [])
    assert (repo / "a.local.md").read_text() == "earlier local"
    assert (repo / "a.local-2.md").read_text() == "newer local"


def test_reserved_windows_names_get_a_suffix_and_an_empty_name_becomes_project():
    assert reg._base_name("con") == "Con-Project" or reg._base_name("CON") == "CON-Project"
    assert reg._base_name("com1") == "Com1-Project" or reg._base_name("COM1") == "COM1-Project"
    assert reg._base_name("!!!") == "Project" and reg._base_name("People HR") == "PeopleHR"


def test_startup_skips_misc_home_and_missing_folders(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    projects = [Project(key="misc", name="Misc", path=str(roots.home), color="#000", misc=True),
                Project(key="me", name="Me", path=str(roots.home), color="#000"),
                Project(key="gone", name="Gone", path=str(roots.apps_root / "Gone"), color="#000")]
    assert register_missing(roots, projects) == []
    assert read_links(roots) == {}
    assert register_memory(roots, "Me", str(roots.home)) == (None, [])


def test_startup_registers_a_parent_before_its_child_whatever_the_order(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    (roots.apps_root / "Parnall" / "HR").mkdir(parents=True)
    projects = [Project(key="hr", name="HR", path=str(roots.apps_root / "Parnall" / "HR"), color="#000", parent="parnall"),
                Project(key="parnall", name="Parnall", path=str(roots.apps_root / "Parnall"), color="#000")]
    register_missing(roots, projects)
    assert list(read_links(roots)) == ["Parnall", "Parnall-HR"]


def test_one_failing_project_does_not_stop_the_rest(short_tmp, monkeypatch):
    roots = make_roots(short_tmp)
    write_links(roots, {})
    for n in ("A", "B"):
        (roots.apps_root / n).mkdir(parents=True)
    projects = [Project(key=n.lower(), name=n, path=str(roots.apps_root / n), color="#000") for n in ("A", "B")]
    real = reg.register_memory

    def flaky(roots_, name, *args):
        if name == "A":
            raise OSError("locked")
        return real(roots_, name, *args)

    monkeypatch.setattr(reg, "register_memory", flaky)
    done = register_missing(roots, projects)
    assert [(n, f) for n, f, _ in done] == [("A", None), ("B", "B")]
    assert read_links(roots) == {"B": "{apps}/B"}


@windows
def test_startup_links_a_project_another_computer_registered(short_tmp):
    roots = make_roots(short_tmp)
    write_links(roots, {"Tide": "{apps}/Tide"})
    (roots.apps_root / "Tide").mkdir(parents=True)
    (roots.memory_projects.parent / "Tide").mkdir()
    path = str(roots.apps_root / "Tide")
    projects = [Project(key="tide", name="Tide", path=path, color="#000")]
    done = register_missing(roots, projects)
    assert [(n, f) for n, f, _ in done] == [("Tide", "Tide")]
    assert norm_key(junction_target(memory_of(roots, path))) == norm_key(roots.memory_projects.parent / "Tide")
    assert register_missing(roots, projects) == []  # already linked: nothing to do


def test_unknown_apps_folder_adds_no_entries_creates_no_folders_and_warns_once(short_tmp, caplog):
    roots = make_roots(short_tmp)
    roots.memory_apps_known = False
    write_links(roots, {"Tide": "{apps}/Tide"})
    before = roots.memory_projects.read_bytes()
    projects = []
    for n in ("Tide", "Reef", "Bay"):
        (roots.apps_root / n).mkdir(parents=True)
        projects.append(Project(key=n.lower(), name=n, path=str(roots.apps_root / n), color="#000"))
    with caplog.at_level("WARNING", logger="caezen_app"):
        done = register_missing(roots, projects)
    assert done == []
    assert roots.memory_projects.read_bytes() == before
    assert sorted(p.name for p in roots.memory_projects.parent.iterdir()) == ["projects.json"]
    assert len([r for r in caplog.records if "Projects folder" in r.getMessage()]) == 1
    folder, warnings = register_memory(roots, "Reef", str(roots.apps_root / "Reef"))
    assert folder is None and "Projects folder" in warnings[0]
    assert roots.memory_projects.read_bytes() == before


@windows
def test_a_junction_to_an_existing_repo_folder_means_already_registered(short_tmp):
    roots = make_roots(short_tmp)
    roots.memory_apps_known = False  # {apps} cannot be resolved, so the path is not found by name
    write_links(roots, {"Tide": "{apps}/Tide", "_home": "~"})
    path = str(roots.apps_root / "Tide")
    (roots.apps_root / "Tide").mkdir(parents=True)
    repo = roots.memory_projects.parent / "Tide"
    repo.mkdir()
    memory_of(roots, path).parent.mkdir(parents=True)
    make_junction(memory_of(roots, path), repo)
    before = roots.memory_projects.read_bytes()
    roots.memory_apps_known = True
    roots.apps_root = short_tmp / "elsewhere"  # {apps} now resolves somewhere else, so the name match fails too
    assert register_memory(roots, "Tide", path) == ("Tide", [])
    assert register_missing(roots, [Project(key="tide", name="Tide", path=path, color="#000")]) == []
    assert roots.memory_projects.read_bytes() == before
    assert sorted(p.name for p in roots.memory_projects.parent.iterdir()) == ["Tide", "projects.json"]


@windows
def test_the_live_scenario_leaves_projects_json_byte_identical(short_tmp):
    roots = make_roots(short_tmp)
    roots.memory_apps_known = False
    write_links(roots, {"_home": "~", "Parnall": "{apps}/Parnall", "Caezen": "{apps}/Caezen"})
    before = roots.memory_projects.read_bytes()
    projects = []
    for n in ("Parnall", "Caezen"):
        path = str(roots.apps_root / n)
        (roots.apps_root / n).mkdir(parents=True)
        (roots.memory_projects.parent / n).mkdir()
        memory_of(roots, path).parent.mkdir(parents=True)
        make_junction(memory_of(roots, path), roots.memory_projects.parent / n)
        projects.append(Project(key=n.lower(), name=n, path=path, color="#000"))
    assert register_missing(roots, projects) == []
    assert register_missing(roots, projects) == []
    assert roots.memory_projects.read_bytes() == before
    assert sorted(p.name for p in roots.memory_projects.parent.iterdir()) == ["Caezen", "Parnall", "projects.json"]


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("spelling", ["apps", "tilde", "absolute"])
def test_an_existing_entry_under_any_spelling_is_never_duplicated(short_tmp, known, spelling):
    roots = make_roots(short_tmp)
    roots.apps_root = roots.home / "Apps"  # under home, so ~/Apps/Tide is the same folder as {apps}/Tide
    roots.memory_apps_known = known
    value = {"apps": "{apps}/Tide", "tilde": "~/Apps/Tide", "absolute": str(roots.apps_root / "Tide")}[spelling]
    write_links(roots, {"Tide": value})
    before = roots.memory_projects.read_bytes()
    path = str(roots.apps_root / "Tide")
    (roots.apps_root / "Tide").mkdir(parents=True)
    projects = [Project(key="tide", name="Tide", path=path, color="#000")]
    register_missing(roots, projects)
    if not (spelling == "apps" and not known):  # that case is the unknown-{apps} test above: nothing resolves it
        register_memory(roots, "Tide", path)
    assert roots.memory_projects.read_bytes() == before
    assert not (roots.memory_projects.parent / "Tide-2").exists()


@windows
@pytest.mark.parametrize("dash2_folders_exist", [True, False])
def test_duplicate_dash_2_entries_do_not_cause_work_when_the_junction_points_at_the_original(short_tmp, dash2_folders_exist):
    roots = make_roots(short_tmp)
    roots.memory_apps_known = False
    write_links(roots, {"Parnall": "{apps}/Parnall", "Parnall-2": "~/Apps/Parnall"})
    path = str(roots.apps_root / "Parnall")
    (roots.apps_root / "Parnall").mkdir(parents=True)
    repo = roots.memory_projects.parent
    (repo / "Parnall").mkdir()
    if dash2_folders_exist:
        (repo / "Parnall-2").mkdir()
    memory_of(roots, path).parent.mkdir(parents=True)
    make_junction(memory_of(roots, path), repo / "Parnall")
    before = roots.memory_projects.read_bytes()
    folders = sorted(p.name for p in repo.iterdir())
    projects = [Project(key="parnall", name="Parnall", path=path, color="#000")]
    assert register_missing(roots, projects) == []
    assert register_missing(roots, projects) == []
    assert register_memory(roots, "Parnall", path) == ("Parnall", [])
    assert roots.memory_projects.read_bytes() == before
    assert sorted(p.name for p in repo.iterdir()) == folders
