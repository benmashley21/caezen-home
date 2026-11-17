"""Tests for the Add project folder choices in caezen_projects: new folders, git init, trust.

The projects.json fixture and the real-git tests come from test_caezen_projects. Git is faked
wherever the test does not need a real repository.
"""
import json
import logging
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from caezen_projects import ProjectError, ProjectStore, clean_folder_name, is_git_repo, mark_trusted
from test_caezen_app import pm, project_by_key  # noqa: F401  (pm is the Api over a temp projects.json)
from test_caezen_projects import env, read  # noqa: F401  (env is the shared projects.json fixture)

GIT = "C:/Git/cmd/git.exe"


# ----- folder names -----


def test_clean_folder_name_strips_invalid_characters_and_keeps_spaces_and_case():
    assert clean_folder_name('WORK1 · Beta: "v2"?') == "WORK1 · Beta v2"
    assert clean_folder_name("a<b>c|d*e\\f/g") == "abcdefg"


def test_clean_folder_name_strips_trailing_dots_and_spaces():
    assert clean_folder_name("Acorn Farms. . ") == "Acorn Farms"
    assert clean_folder_name("  WLM  ") == "WLM"


@pytest.mark.parametrize("value", ["", " <> ", ". . ."])
def test_clean_folder_name_refuses_a_name_that_is_empty_after_cleaning(value):
    with pytest.raises(ProjectError, match="Give the folder"):
        clean_folder_name(value)


@pytest.mark.parametrize("value", ["CON", "prn", "Aux", "nul", "COM1", "lpt9", "con.txt"])
def test_clean_folder_name_refuses_reserved_windows_names(value):
    with pytest.raises(ProjectError, match="reserved"):
        clean_folder_name(value)


def test_clean_folder_name_allows_names_that_only_look_reserved():
    assert clean_folder_name("COM10") == "COM10"
    assert clean_folder_name("CONSOLE") == "CONSOLE"


# ----- create a new folder -----


def test_add_with_create_folder_makes_the_folder_and_saves_the_project(env):
    tmp, path, store = env
    target = tmp / "Apps" / "Brand New"
    row = store.add("Brand New", str(target), "#3fa58a", [], create_folder=True)

    assert target.is_dir()
    assert row["path"] == str(target)
    assert next(r for r in read(path) if r["key"] == "brand-new")["path"] == str(target)
    assert list(target.iterdir()) == []  # nothing is added to the folder


def test_create_refuses_a_folder_that_already_exists_and_creates_nothing(env):
    tmp, path, store = env
    with pytest.raises(ProjectError, match="already exists"):
        store.add("WLM", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], create_folder=True)
    assert len(read(path)) == 3


def test_create_refuses_a_missing_parent_folder(env):
    tmp, _, store = env
    with pytest.raises(ProjectError, match="Location not found"):
        store.add("Deep", str(tmp / "Nope" / "Deep"), "#3d8bfd", [], create_folder=True)
    assert not (tmp / "Nope").exists()


def test_create_refuses_a_relative_path(env):
    _, _, store = env
    with pytest.raises(ProjectError, match="location"):
        store.add("Deep", "Deep", "#3d8bfd", [], create_folder=True)


def test_create_refuses_a_final_folder_name_windows_cannot_use(env):
    tmp, path, store = env
    with pytest.raises(ProjectError, match="can't be used"):
        store.add("Bad", str(tmp / "Apps" / "bad:name"), "#3d8bfd", [], create_folder=True)
    assert not (tmp / "Apps" / "bad:name").exists()
    assert len(read(path)) == 3


# ----- git repository -----


class FakeGit:
    """Stands in for shutil.which and subprocess.run, so no real git runs."""

    def __init__(self, present=True, inside=False, init_code=0, init_stderr="", on_init=None):
        self.present = present
        self.inside = inside
        self.init_code = init_code
        self.init_stderr = init_stderr
        self.on_init = on_init
        self.calls = []

    def which(self, name):
        return GIT if self.present else None

    def run(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if argv[1] == "-C":  # rev-parse --is-inside-work-tree
            return SimpleNamespace(returncode=0 if self.inside else 128,
                                   stdout="true\n" if self.inside else "", stderr="")
        if self.on_init:
            self.on_init(kwargs["cwd"])
        return SimpleNamespace(returncode=self.init_code, stdout="", stderr=self.init_stderr)

    def inits(self):
        return [(argv, kw) for argv, kw in self.calls if argv[1] == "init"]


def fake_store(env, git: FakeGit) -> ProjectStore:
    _, path, _ = env
    return ProjectStore(path, which=git.which, run=git.run)


def test_create_with_git_runs_git_init_main_in_the_new_folder(env):
    tmp, _, _ = env
    git = FakeGit()
    target = tmp / "Apps" / "Brand New"
    fake_store(env, git).add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)

    (argv, kwargs), = git.inits()
    assert argv == [GIT, "init", "-b", "main"]
    assert kwargs["cwd"] == str(target)


def test_existing_folder_without_git_gets_git_init(env):
    tmp, _, _ = env
    git = FakeGit(inside=False)
    fake_store(env, git).add("WLM", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], init_git=True)

    (argv, kwargs), = git.inits()
    assert argv == [GIT, "init", "-b", "main"]
    assert kwargs["cwd"] == str(tmp / "Apps" / "WLM")


def test_existing_folder_already_in_a_git_repo_ignores_init_git(env):
    tmp, path, _ = env
    git = FakeGit(inside=True)
    fake_store(env, git).add("WLM", str(tmp / "Apps" / "WLM"), "#3d8bfd", [], init_git=True)

    assert git.inits() == []
    assert any(r["key"] == "wlm" for r in read(path))


def test_git_init_failure_removes_the_empty_folder_it_made_and_reports_why(env):
    tmp, path, _ = env
    git = FakeGit(init_code=1, init_stderr="fatal: boom")
    target = tmp / "Apps" / "Brand New"
    with pytest.raises(ProjectError, match="fatal: boom"):
        fake_store(env, git).add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)

    assert not target.exists()
    assert len(read(path)) == 3


def test_git_init_timeout_also_removes_the_empty_folder(env):
    tmp, _, _ = env

    def hang(argv, **kwargs):
        if argv[1] == "init":
            raise subprocess.TimeoutExpired(argv, 30)
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    store = ProjectStore(env[1], which=lambda n: GIT, run=hang)
    target = tmp / "Apps" / "Brand New"
    with pytest.raises(ProjectError, match="took too long"):
        store.add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)
    assert not target.exists()


def test_a_folder_that_is_no_longer_empty_is_left_alone_after_a_failure(env):
    tmp, _, _ = env

    def half_done(cwd):
        (Path(cwd) / ".git").mkdir()

    git = FakeGit(init_code=1, init_stderr="fatal: half", on_init=half_done)
    target = tmp / "Apps" / "Brand New"
    with pytest.raises(ProjectError):
        fake_store(env, git).add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)

    assert (target / ".git").is_dir()


def test_git_missing_is_refused_before_anything_is_created(env):
    tmp, path, _ = env
    git = FakeGit(present=False)
    target = tmp / "Apps" / "Brand New"
    with pytest.raises(ProjectError, match="Git isn't installed"):
        fake_store(env, git).add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)

    assert not target.exists()
    assert len(read(path)) == 3


def test_a_save_failure_after_the_folder_is_made_removes_the_empty_folder(env, monkeypatch):
    tmp, _, store = env

    def broken(rows):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_write", broken)
    target = tmp / "Apps" / "Brand New"
    with pytest.raises(OSError, match="disk full"):
        store.add("Brand New", str(target), "#3fa58a", [], create_folder=True)
    assert not target.exists()


def test_real_git_init_makes_a_repository_on_branch_main_and_adds_no_files(env):
    tmp, _, store = env
    target = tmp / "Apps" / "Brand New"
    store.add("Brand New", str(target), "#3fa58a", [], create_folder=True, init_git=True)

    assert (target / ".git").is_dir()
    assert sorted(p.name for p in target.iterdir()) == [".git"]
    head = subprocess.run(["git", "-C", str(target), "symbolic-ref", "--short", "HEAD"],
                          capture_output=True, text=True, check=True)
    assert head.stdout.strip() == "main"


def test_is_git_repo_is_false_for_a_plain_folder_and_true_after_git_init(env):
    tmp, _, _ = env
    plain = tmp / "Apps" / "WLM"
    assert is_git_repo(plain) is False

    subprocess.run(["git", "init", "-q", str(plain)], check=True)
    assert is_git_repo(plain) is True


def test_is_git_repo_is_false_when_git_is_missing(env):
    tmp, _, _ = env
    assert is_git_repo(tmp / "Apps" / "WLM", which=lambda n: None) is False


# ----- Claude Code trust -----


def write_config(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def test_mark_trusted_sets_the_flag_and_keeps_every_other_key(tmp_path):
    cfg = tmp_path / ".claude.json"
    write_config(cfg, {
        "numStartups": 4,
        "projects": {
            "C:/Users/Jane Smith/Apps/Old": {"allowedTools": ["Bash"], "hasTrustDialogAccepted": False},
            "C:/Other": {"history": [1]},
        },
    })
    folder = tmp_path / "New"
    assert mark_trusted(cfg, str(folder)) is True

    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["numStartups"] == 4
    assert data["projects"]["C:/Other"] == {"history": [1]}
    assert data["projects"]["C:/Users/Jane Smith/Apps/Old"]["allowedTools"] == ["Bash"]
    assert data["projects"][folder.as_posix()] == {"hasTrustDialogAccepted": True}
    assert not cfg.with_name(".claude.json.tmp").exists()


def test_mark_trusted_flips_an_existing_entry_to_true(tmp_path):
    cfg = tmp_path / ".claude.json"
    folder = tmp_path / "Seen"
    write_config(cfg, {"projects": {folder.as_posix(): {"hasTrustDialogAccepted": False}}})

    mark_trusted(cfg, str(folder))

    assert json.loads(cfg.read_text(encoding="utf-8"))["projects"][folder.as_posix()]["hasTrustDialogAccepted"] is True


def test_mark_trusted_never_creates_a_missing_config(tmp_path, caplog):
    cfg = tmp_path / ".claude.json"
    with caplog.at_level(logging.WARNING, logger="caezen_projects"):
        assert mark_trusted(cfg, str(tmp_path / "New")) is False

    assert not cfg.exists()
    assert "claude.json" in caplog.text


def test_mark_trusted_leaves_invalid_json_untouched(tmp_path, caplog):
    cfg = tmp_path / ".claude.json"
    cfg.write_text("{oops", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="caezen_projects"):
        assert mark_trusted(cfg, str(tmp_path / "New")) is False

    assert cfg.read_text(encoding="utf-8") == "{oops"
    assert "claude.json" in caplog.text


def test_add_marks_new_and_existing_folders_trusted_when_the_config_is_known(env):
    tmp, path, _ = env
    cfg = tmp / ".claude.json"
    write_config(cfg, {"projects": {}})
    store = ProjectStore(path, claude_config=cfg, which=lambda n: None)

    store.add("Brand New", str(tmp / "Apps" / "Brand New"), "#3fa58a", [], create_folder=True)
    store.add("WLM", str(tmp / "Apps" / "WLM"), "#3d8bfd", [])

    projects = json.loads(cfg.read_text(encoding="utf-8"))["projects"]
    assert projects[(tmp / "Apps" / "Brand New").as_posix()]["hasTrustDialogAccepted"] is True
    assert projects[(tmp / "Apps" / "WLM").as_posix()]["hasTrustDialogAccepted"] is True


# ----- the Api bridge for the new options -----


def test_folder_info_reports_existence_and_git_state(pm):
    plain = pm.tmp / "Apps" / "WLM"
    assert pm.api.folder_info(str(pm.tmp / "Apps" / "Nope")) == {"ok": True, "exists": False, "is_git": False}
    assert pm.api.folder_info(str(plain)) == {"ok": True, "exists": True, "is_git": False}

    subprocess.run(["git", "init", "-q", str(plain)], check=True)
    assert pm.api.folder_info(str(plain))["is_git"] is True


def test_add_project_creates_a_folder_with_git_and_says_so(pm):
    target = pm.tmp / "Apps" / "Brand New"
    result = pm.api.add_project("Brand New", str(target), "#c9a24a", [], create_folder=True, init_git=True)

    assert result["ok"] is True
    assert result["message"] == "Created Brand New project with a new folder and Git repository"
    assert (target / ".git").is_dir()
    assert project_by_key(result["data"], "brand-new")["path"] == str(target)


def test_add_project_on_an_existing_folder_with_init_off_adds_no_git(pm):
    result = pm.api.add_project("WLM", str(pm.tmp / "Apps" / "WLM"), "#c9a24a", [], init_git=False)

    assert result["message"] == "Added WLM"
    assert not (pm.tmp / "Apps" / "WLM" / ".git").exists()
