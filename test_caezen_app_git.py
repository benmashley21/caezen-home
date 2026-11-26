"""Tests for the Git parts of the Caezen Home bridge: get_data's git field, project_git, open_url, refresh.

Git is faked with the same FakeProcess as test_caezen_git, answering only for the project folder,
and the browser is a list.
"""
from datetime import datetime

from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_git import GitCache
from test_caezen_git import FakeProcess, repo_answers

NOW = int(datetime(2026, 11, 16, 15, 0).timestamp() * 1000)


def make_api(tmp, fake, browser=None, with_git=True):
    repo = tmp / "repo"
    misc = tmp / "misc"
    repo.mkdir()
    misc.mkdir()
    (repo / ".git").mkdir()
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    fake.folder = str(repo)  # only the repo folder is a repo for this fake
    fake.answers = repo_answers(repo) if not fake.answers else fake.answers
    projects = [
        Project("repo", "Repo", str(repo), "#0062cc"),
        Project("misc", "Misc", str(misc), "#8a94a6", (), "", True),
    ]
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        now_ms=lambda: NOW,
        apps_root=tmp,
        memory_root=tmp / "claude-projects",
        home_dir=tmp,
        git=GitCache(which=fake.which, run=fake.run) if with_git else None,
        browser=browser,
    )
    return api, repo


def rows_by_key(data):
    return {p["key"]: p for p in data["projects"]}


def test_get_data_is_pending_then_cached(tmp_path):
    api, _ = make_api(tmp_path, FakeProcess())
    assert rows_by_key(api.get_data())["repo"]["git"] == {"pending": True}
    api._git.wait()
    rows = rows_by_key(api.get_data())
    assert rows["repo"]["git"]["owner"] == "example-owner"
    assert rows["repo"]["git"]["branch"] == "main"
    assert rows["misc"]["git"] == {"is_repo": False}


def test_get_data_without_git_tools_says_not_a_repo(tmp_path):
    api, _ = make_api(tmp_path, FakeProcess(), with_git=False)
    api.get_data()
    api._git.wait()
    assert rows_by_key(api.get_data())["repo"]["git"] == {"is_repo": False}


def test_project_git_is_synchronous_and_fresh(tmp_path):
    fake = FakeProcess()
    api, repo = make_api(tmp_path, fake)
    fake.answers = repo_answers(repo, branch="feature/fresh")
    reply = api.project_git("repo")
    assert reply["ok"] is True
    assert reply["git"]["branch"] == "feature/fresh"
    assert reply["git"]["web_url"] == "https://github.com/example-owner/caezen-home"


def test_project_git_unknown_project_fails_quietly(tmp_path):
    api, _ = make_api(tmp_path, FakeProcess())
    reply = api.project_git("nope")
    assert reply["ok"] is False and reply["message"]


def test_project_git_without_git_tools_says_not_a_repo(tmp_path):
    api, _ = make_api(tmp_path, FakeProcess(), with_git=False)
    assert api.project_git("repo") == {"ok": True, "message": "", "git": {"is_repo": False}}


def test_refresh_recomputes_git(tmp_path):
    fake = FakeProcess()
    api, repo = make_api(tmp_path, fake)
    api.refresh()
    fake.answers = repo_answers(repo, branch="after-refresh")
    assert rows_by_key(api.refresh())["repo"]["git"]["branch"] == "after-refresh"


def test_open_url_opens_https_only(tmp_path):
    opened = []
    api, _ = make_api(tmp_path, FakeProcess(), browser=opened.append)
    assert api.open_url("https://github.com/example-owner/caezen-home")["ok"] is True
    assert api.open_url("http://github.com/example-owner/caezen-home")["ok"] is False
    assert api.open_url("javascript:alert(1)")["ok"] is False
    assert api.open_url("file:///C:/Windows/notepad.exe")["ok"] is False
    assert opened == ["https://github.com/example-owner/caezen-home"]
