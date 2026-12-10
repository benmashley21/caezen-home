"""Tests for gathering sub-project folders: plan_gather / apply_gather, the placement rule, and the move rule for repos.

Plans run on a temp home with a git runner that lists no worktrees. The apply tests use a real git repo with a real
worktree. A folder counts as a repository here when it holds a .git, so most tests just make an empty .git folder.
"""
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from caezen_move import apply_gather, plan_gather, plan_move
from caezen_move_home import in_git_repo, placement_facts
from caezen_move_roots import MoveRoots


def _row(key, name, path="", parent="", misc=False):
    row = {"key": key, "name": name, "path": path, "color": "#0062cc", "keywords": [], "archived": False}
    if parent:
        row["parent"] = parent
    if misc:
        row["misc"] = True
    return row


def _no_git(args, cwd):
    return subprocess.CompletedProcess(["git", *args], 0, stdout="", stderr="")


def _real_git(args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False)


def _roots(tmp: Path, rows: list, running=lambda: [], git=_no_git) -> MoveRoots:
    data = tmp / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "projects.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    home = tmp / "home"
    (tmp / "claude").mkdir(exist_ok=True)
    return MoveRoots(
        projects_file=data / "projects.json", apps_root=home / "Apps", claude_projects=tmp / "claude" / "projects",
        memory_projects=tmp / "claude" / "memory.json", claude_config=home / ".claude.json",
        jobs_dir=tmp / "claude" / "jobs", wt_settings=tmp / "wt" / "settings.json",
        backup_root=data / "backups", home=home, running=running, git=git,
        rename=os.rename, sleep=lambda s: None, clock=lambda: datetime(2026, 11, 17, 12, 0, 0),
    )


@pytest.fixture
def apps(short_tmp):
    root = short_tmp / "home" / "Apps"
    root.mkdir(parents=True)
    return root


def _dirs(apps, *names):
    for name in names:
        (apps / name).mkdir(parents=True, exist_ok=True)


def _repo(folder: Path):
    (folder / ".git").mkdir(parents=True)


def _moves(result):
    return [(s["from"], s["to"]) for s in result["steps"] if s["kind"] == "move_folder"]


def test_sub_projects_beside_their_parent_are_gathered_into_its_folder(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha", "Beta")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p"),
            _row("b", "Beta", str(apps / "Beta"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha")),
                              (str(apps / "Beta"), str(apps / "Parent" / "Beta"))]
    assert not any(s["kind"] == "tree" for s in result["steps"])  # the project itself stays where it is in the tree


def test_nested_descendants_follow_their_parent_into_its_new_folder(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha", "Gamma")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p"),
            _row("g", "Gamma", str(apps / "Gamma"), parent="a")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha")),
                              (str(apps / "Gamma"), str(apps / "Parent" / "Alpha" / "Gamma"))]


def test_a_descendant_inside_a_folder_that_moves_goes_with_it(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha/Inner")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p"),
            _row("i", "Inner", str(apps / "Alpha" / "Inner"), parent="a")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha"))]
    assert result["steps"][-1]["detail"] == "Update 2 sub-project paths"


def test_a_child_already_inside_the_parent_folder_is_left_alone(short_tmp, apps):
    _dirs(apps, "Parent/Alpha", "Parent/deeper/Beta")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Parent" / "Alpha"), parent="p"),
            _row("b", "Beta", str(apps / "Parent" / "deeper" / "Beta"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert result["ok"] and result["steps"] == []


def test_nothing_out_of_place_is_a_no_op_that_changes_nothing(short_tmp, apps):
    _dirs(apps, "Parent", "Parent/Alpha")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Parent" / "Alpha"), parent="p")]
    roots = _roots(short_tmp, rows)
    before = roots.projects_file.read_text(encoding="utf-8")
    result = apply_gather("p", roots)
    assert result["ok"] and result["message"] == "Already there — nothing to move"
    assert roots.projects_file.read_text(encoding="utf-8") == before and not roots.backup_root.exists()


def test_a_parent_that_is_a_repository_sends_children_to_the_group_folder_above_it(short_tmp, apps):
    _dirs(apps, "Group/Parent", "Alpha")
    _repo(apps / "Group" / "Parent")
    rows = [_row("g", "Group", str(apps / "Group")), _row("p", "Parent", str(apps / "Group" / "Parent"), parent="g"),
            _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Group" / "Alpha"))]


def test_a_child_inside_a_folder_that_sits_in_a_repository_counts_as_in_a_repository(short_tmp, apps):
    _dirs(apps, "Group/Mid/Parent", "Alpha")
    _repo(apps / "Group" / "Mid")
    rows = [_row("g", "Group", str(apps / "Group")), _row("p", "Parent", str(apps / "Group" / "Mid" / "Parent"), parent="g"),
            _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Group" / "Alpha"))]


def test_a_top_level_repository_sends_children_to_the_projects_folder(short_tmp, apps):
    _dirs(apps, "Parent")
    (short_tmp / "Elsewhere" / "Alpha").mkdir(parents=True)
    _repo(apps / "Parent")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(short_tmp / "Elsewhere" / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(short_tmp / "Elsewhere" / "Alpha"), str(apps / "Alpha"))]


def test_a_group_with_no_folder_in_the_chain_is_skipped(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("loose", "Loose", parent="p"),
            _row("a", "Alpha", str(apps / "Alpha"), parent="loose")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha"))]


def test_a_folder_already_at_the_target_name_blocks_instead_of_merging(short_tmp, apps):
    _dirs(apps, "Parent/Alpha", "Alpha")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert result["ok"] is False
    assert any("already exists" in b and str(apps / "Parent" / "Alpha") in b for b in result["blockers"])


def test_a_running_chat_in_a_folder_to_move_blocks_gathering(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha")
    running = lambda: [{"cwd": str(apps / "Alpha"), "status": "busy", "state": "working"}]
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows, running))
    assert result["blockers"] == ["Alpha is running there — stop it first"]


def test_moving_into_a_repository_project_puts_the_folder_in_the_nearest_non_repository_ancestor(short_tmp, apps):
    _dirs(apps, "Group/Repo", "Alpha")
    _repo(apps / "Group" / "Repo")
    rows = [_row("g", "Group", str(apps / "Group")), _row("r", "Repo", str(apps / "Group" / "Repo"), parent="g"),
            _row("a", "Alpha", str(apps / "Alpha"))]
    result = plan_move("a", "r", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Group" / "Alpha"))]
    assert any("Repo is a Git repository" in w for w in result["warnings"])


def test_moving_into_a_group_under_a_repository_makes_the_group_folder_outside_it(short_tmp, apps):
    _dirs(apps, "Group/Repo", "Alpha")
    _repo(apps / "Group" / "Repo")
    rows = [_row("g", "Group", str(apps / "Group")), _row("r", "Repo", str(apps / "Group" / "Repo"), parent="g"),
            _row("sub", "Sub", parent="r"), _row("a", "Alpha", str(apps / "Alpha"))]
    result = plan_move("a", "sub", _roots(short_tmp, rows))
    assert [s["to"] for s in result["steps"] if s["kind"] == "create_folder"] == [str(apps / "Group" / "Sub")]
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Group" / "Sub" / "Alpha"))]


def test_moving_a_project_gathers_its_own_sub_projects_even_when_its_folder_stays(short_tmp, apps):
    _dirs(apps, "Group", "Alpha", "Beta")
    rows = [_row("g", "Group", str(apps / "Group")), _row("a", "Alpha", str(apps / "Alpha")),
            _row("b", "Beta", str(apps / "Beta"), parent="a")]
    result = plan_move("a", "g", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Group" / "Alpha")),
                              (str(apps / "Beta"), str(apps / "Group" / "Alpha" / "Beta"))]


def test_placement_facts_give_each_project_its_child_home_and_out_of_place_count(short_tmp, apps):
    _dirs(apps, "Group/Repo", "Alpha")
    _repo(apps / "Group" / "Repo")
    rows = [_row("g", "Group", str(apps / "Group")), _row("r", "Repo", str(apps / "Group" / "Repo"), parent="g"),
            _row("a", "Alpha", str(apps / "Alpha"), parent="r"), _row("loose", "Loose", parent="r")]
    facts = placement_facts(rows, apps)
    assert facts["g"] == {"child_home": str(apps / "Group"), "gather_count": 1}  # Alpha is two levels down, outside Group
    assert facts["r"] == {"child_home": str(apps / "Group"), "gather_count": 1}
    assert facts["a"] == {"child_home": str(apps / "Alpha"), "gather_count": 0}
    assert facts["loose"] == {"child_home": str(apps / "Group"), "gather_count": 0}  # a group's home is its parent's


def test_in_git_repo_sees_a_git_file_and_stops_above_the_moved_folder(short_tmp):
    inner = short_tmp / "outer" / "inner"
    inner.mkdir(parents=True)
    (short_tmp / "outer" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    assert in_git_repo(str(inner))
    assert not in_git_repo(str(inner), str(short_tmp / "outer"))
    assert not in_git_repo(str(short_tmp / "nowhere"))


# ----- applying -----


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.com", *args],
                          cwd=str(cwd), capture_output=True, text=True, check=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git is needed for the worktree check")
def test_gathering_moves_a_repository_with_its_worktree_and_leaves_the_tree_as_it_was(short_tmp, apps):
    _dirs(apps, "Parent", "Other")
    repo = apps / "Alpha"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    worktree = repo / ".claude" / "worktrees" / "x"
    worktree.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", "-b", "wt-x", str(worktree))
    rows = [_row("o", "Other", str(apps / "Other")), _row("p", "Parent", str(apps / "Parent")),
            _row("a", "Alpha", str(repo), parent="p"), _row("b", "Beta", str(apps / "Other" / "Beta"), parent="o")]
    roots = _roots(short_tmp, rows, git=_real_git)
    result = apply_gather("p", roots)
    assert result["ok"], result["message"]
    new = apps / "Parent" / "Alpha"
    assert new.is_dir() and not repo.exists()
    porcelain = _git(new, "worktree", "list", "--porcelain").stdout.splitlines()
    # realpath gives the long form on both sides: a temp folder can be named in 8.3 form (RUNNER~1) but git prints it long
    listed = {os.path.normcase(os.path.realpath(line[len("worktree "):])) for line in porcelain if line.startswith("worktree ")}
    assert os.path.normcase(os.path.realpath(new / ".claude" / "worktrees" / "x")) in listed
    after = json.loads(roots.projects_file.read_text(encoding="utf-8"))
    assert [r["key"] for r in after] == ["o", "p", "a", "b"]  # the order is untouched
    byk = {r["key"]: r for r in after}
    assert byk["a"]["path"] == str(new) and byk["a"]["parent"] == "p"
    assert byk["b"]["path"] == str(apps / "Other" / "Beta")
    assert result["backup"] and Path(result["backup"], "manifest.json").is_file()


def test_the_bridge_plans_and_applies_a_gather(short_tmp, apps):
    from caezen_app import Api
    from caezen_data import Snapshot, load_projects
    from caezen_projects import ProjectStore

    _dirs(apps, "Parent", "Alpha")
    (short_tmp / "home" / "Misc").mkdir()
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p"),
            _row("misc", "Misc", str(short_tmp / "home" / "Misc"), misc=True)]
    roots = _roots(short_tmp, rows)
    api = Api(store=ProjectStore(roots.projects_file), move_roots=roots,
              projects_loader=lambda: load_projects(roots.projects_file), snapshot_loader=Snapshot,
              home_dir=short_tmp / "home")
    assert api.plan_gather("p")["ok"]
    assert {p["key"]: p["gather_count"] for p in api.get_data()["projects"]}["p"] == 1
    done = api.apply_gather("p")
    assert done["ok"], done["message"]
    assert (apps / "Parent" / "Alpha").is_dir() and not (apps / "Alpha").exists()
    assert {p["key"]: p["gather_count"] for p in done["data"]["projects"]}["p"] == 0
    assert api.apply_gather("p")["message"] == "Already there — nothing to move"


# ----- review follow-ups: duplicates, riders, the repo boundary, in-place rule, wording, missing folders -----


def test_two_folders_that_would_get_the_same_name_block_the_gather_even_when_only_the_case_differs(short_tmp, apps):
    _dirs(apps, "Parent", "x/app", "y/App")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "A", str(apps / "x" / "app"), parent="p"),
            _row("b", "B", str(apps / "y" / "App"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert result["ok"] is False
    assert any(b.startswith("Two folders would both become") for b in result["blockers"])


def test_a_project_outside_the_tree_whose_folder_is_inside_a_moved_folder_gets_its_new_path(short_tmp, apps):
    _dirs(apps, "Parent", "C1/z")
    (short_tmp / "home" / "Misc").mkdir()
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("c", "C1", str(apps / "C1"), parent="p"),
            _row("z", "Zed", str(apps / "C1" / "z")), _row("misc", "Misc", str(short_tmp / "home" / "Misc"), misc=True)]
    roots = _roots(short_tmp, rows)
    result = apply_gather("p", roots)
    assert result["ok"], result["message"]
    byk = {r["key"]: r for r in json.loads(roots.projects_file.read_text(encoding="utf-8"))}
    assert byk["z"]["path"] == str(apps / "Parent" / "C1" / "z") and not byk["z"].get("parent")
    assert (apps / "Parent" / "C1" / "z").is_dir()


def test_a_move_that_also_gathers_says_so_and_updates_riders(short_tmp, apps):
    _dirs(apps, "ZETA/inner", "AlphaApp")
    rows = [_row("grp", "GRP"), _row("zeta", "ZETA", str(apps / "ZETA")),
            _row("ai", "AlphaApp", str(apps / "AlphaApp"), parent="zeta"), _row("in", "Inner", str(apps / "ZETA" / "inner"))]
    result = plan_move("zeta", "grp", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    assert any("Also moves 1 sub-project folder into place: AlphaApp" in w for w in result["warnings"])
    assert [s["detail"] for s in result["steps"] if s["kind"] == "project_paths"] == ["Update 2 sub-project paths"]


def test_a_stray_git_above_the_projects_folder_does_not_make_folders_repositories(short_tmp, apps):
    (short_tmp / "home" / ".git").mkdir()
    _dirs(apps, "Parent", "Alpha")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    assert _moves(plan_gather("p", _roots(short_tmp, rows))) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha"))]
    assert not in_git_repo(str(apps / "Parent"), None, str(apps))
    assert in_git_repo(str(apps / "Parent"))


def test_a_child_inside_a_repository_under_the_home_folder_is_moved_out_of_it(short_tmp, apps):
    _dirs(apps, "Parent/sub/Alpha", "Parent/plain/Beta")
    _repo(apps / "Parent" / "sub")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "Alpha", str(apps / "Parent" / "sub" / "Alpha"), parent="p"),
            _row("b", "Beta", str(apps / "Parent" / "plain" / "Beta"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert _moves(result) == [(str(apps / "Parent" / "sub" / "Alpha"), str(apps / "Parent" / "Alpha"))]


def test_a_child_whose_folder_is_missing_is_skipped_with_a_warning_and_not_counted(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("g", "Gone", str(apps / "Gone"), parent="p"),
            _row("a", "Alpha", str(apps / "Alpha"), parent="p")]
    result = plan_gather("p", _roots(short_tmp, rows))
    assert result["ok"], result["blockers"]
    assert _moves(result) == [(str(apps / "Alpha"), str(apps / "Parent" / "Alpha"))]
    assert "Gone's folder is missing, so it was left alone." in result["warnings"]
    assert placement_facts(rows, apps)["p"]["gather_count"] == 1


def test_the_gather_wording_names_the_target_folders(short_tmp, apps):
    _dirs(apps, "Group/Repo", "X1")
    _repo(apps / "Group" / "Repo")
    rows = [_row("g", "Group", str(apps / "Group")), _row("r", "Repo", str(apps / "Group" / "Repo"), parent="g"),
            _row("x", "X1", str(apps / "X1"), parent="r")]
    roots = _roots(short_tmp, rows)
    assert plan_gather("r", roots)["targets"] == [str(apps / "Group")]
    done = apply_gather("r", roots)
    assert done["message"] == f"Moved the sub-project folders of Repo into {apps / 'Group'}"
    manifest = json.loads(Path(done["backup"], "manifest.json").read_text(encoding="utf-8"))
    assert manifest["gather"] is True and "-gather-" in Path(done["backup"]).name


@pytest.mark.skipif(shutil.which("git") is None, reason="git is needed for the worktree check")
def test_gathering_a_repository_projects_children_puts_them_beside_it_in_its_group_folder(short_tmp, apps):
    _dirs(apps, "Group/Repo", "X1", "X2", "X3")
    repo = apps / "Group" / "Repo"
    _git(repo, "init", "-q")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    worktree = repo / ".claude" / "worktrees" / "w"
    worktree.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", "-b", "wt-w", str(worktree))
    rows = [_row("g", "Group", str(apps / "Group")), _row("r", "Repo", str(repo), parent="g")] + [
        _row(f"x{i}", f"X{i}", str(apps / f"X{i}"), parent="r") for i in (1, 2, 3)]
    roots = _roots(short_tmp, rows, git=_real_git)
    result = apply_gather("r", roots)
    assert result["ok"], result["message"]
    for i in (1, 2, 3):
        assert (apps / "Group" / f"X{i}").is_dir() and not (apps / f"X{i}").exists()
    assert not (repo / "X1").exists()
    listed = _git(repo, "worktree", "list", "--porcelain").stdout
    assert "wt-w" in listed or "worktrees" in listed.replace("/", "\\")


def test_a_gather_that_fails_on_the_second_rename_puts_everything_back(short_tmp, apps):
    _dirs(apps, "Parent", "Alpha", "Beta")
    rows = [_row("p", "Parent", str(apps / "Parent")), _row("a", "ALPHA", str(apps / "Alpha"), parent="p"),
            _row("b", "BETA", str(apps / "Beta"), parent="p")]
    roots = _roots(short_tmp, rows)
    roots.memory_projects.write_text(json.dumps({"_home": "~", "ALPHA": "{apps}/Alpha", "BETA": "{apps}/Beta"}), encoding="utf-8")
    roots.claude_config.parent.mkdir(parents=True, exist_ok=True)
    roots.claude_config.write_text(json.dumps({"projects": {(apps / "Alpha").as_posix(): {"hasTrustDialogAccepted": True},
                                                            (apps / "Beta").as_posix(): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    before = {p: Path(p).read_bytes() for p in (roots.projects_file, roots.memory_projects, roots.claude_config)}
    real = os.rename

    def fail_second(src, dst):
        if str(dst).endswith("Parent\\Beta"):
            raise PermissionError("in use")
        real(src, dst)

    result = apply_gather("p", MoveRoots(**{**roots.__dict__, "rename": fail_second}))
    assert result["ok"] is False
    assert (apps / "Alpha").is_dir() and (apps / "Beta").is_dir() and not (apps / "Parent" / "Alpha").exists()
    assert {p: Path(p).read_bytes() for p in before} == before
