"""Tests for caezen_git: remote URL parsing, the git checks, the cache and safe links.

Git and gh are faked with FakeProcess, so no real process starts. Project folders are temp
folders, and the cache's staleness check reads a fake .git/HEAD file there.
"""
import os
import subprocess
from pathlib import Path

import pytest

from caezen_git import GitCache, inspect, open_web_link, parse_remote, safe_web_url, visibility

GITHUB = "https://github.com/example-owner/caezen-home.git"


class FakeProcess:
    """Stands in for subprocess.run for both git (argv: git -C <folder> <args>) and gh."""

    def __init__(self, answers=None, gh=None, git_present=True, gh_present=True, folder=None):
        self.answers = dict(answers or {})  # git args -> stdout; any other git call fails like git does
        self.gh = gh                        # (returncode, stdout), or an exception to raise
        self.git_present = git_present
        self.gh_present = gh_present
        self.folder = folder                # when set, git only answers for this folder
        self.calls = []

    def which(self, name):
        if name == "git":
            return "git" if self.git_present else None
        if name == "gh":
            return "gh" if self.gh_present else None
        return None

    def run(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv[0] == "gh":
            if isinstance(self.gh, Exception):
                raise self.gh
            rc, out = self.gh if self.gh else (1, "")
            return subprocess.CompletedProcess(argv, rc, out, "")
        key = tuple(argv[3:])
        if key in self.answers and (self.folder is None or argv[2] == self.folder):
            return subprocess.CompletedProcess(argv, 0, self.answers[key], "")
        return subprocess.CompletedProcess(argv, 128, "", "fatal: not a git repository")

    def git_calls(self, *args):
        return sum(1 for c in self.calls if c[0] == "git" and tuple(c[3:]) == args)

    def gh_calls(self):
        return sum(1 for c in self.calls if c[0] == "gh")


def repo_answers(top, branch="main", remote=GITHUB):
    answers = {("rev-parse", "--show-toplevel"): f"{top}\n", ("branch", "--show-current"): f"{branch}\n"}
    if remote:
        answers[("remote", "get-url", "origin")] = f"{remote}\n"
    return answers


# ----- remote URL parsing -----

@pytest.mark.parametrize("url, host, owner, repo, web", [
    ("https://github.com/example-owner/caezen-home.git", "github.com", "example-owner", "caezen-home",
     "https://github.com/example-owner/caezen-home"),
    ("https://github.com/example-owner/caezen-home", "github.com", "example-owner", "caezen-home",
     "https://github.com/example-owner/caezen-home"),
    ("https://github.com/example-owner/caezen-home/", "github.com", "example-owner", "caezen-home",
     "https://github.com/example-owner/caezen-home"),
    ("https://example-owner@github.com/example-owner/caezen-home.git", "github.com", "example-owner",
     "caezen-home", "https://github.com/example-owner/caezen-home"),
    ("git@github.com:example-owner/caezen-home.git", "github.com", "example-owner", "caezen-home",
     "https://github.com/example-owner/caezen-home"),
    ("ssh://git@github.com/example-owner/caezen-home.git", "github.com", "example-owner", "caezen-home",
     "https://github.com/example-owner/caezen-home"),
    ("https://dev.azure.com/example-org/ExampleProject/_git/example-repo", "dev.azure.com", "example-org", "example-repo",
     "https://dev.azure.com/example-org/ExampleProject/_git/example-repo"),
    ("https://example-org@dev.azure.com/example-org/ExampleProject/_git/example-repo", "dev.azure.com", "example-org", "example-repo",
     "https://dev.azure.com/example-org/ExampleProject/_git/example-repo"),
    ("git@ssh.dev.azure.com:v3/example-org/ExampleProject/example-repo", "ssh.dev.azure.com", "example-org", "example-repo",
     "https://dev.azure.com/example-org/ExampleProject/_git/example-repo"),
    ("https://gitlab.com/group/project.git", "gitlab.com", "group", "project",
     "https://gitlab.com/group/project"),
    ("https://git.example.com/team/tool.git", "git.example.com", "team", "tool", None),
])
def test_parse_remote_forms(url, host, owner, repo, web):
    info = parse_remote(url)
    assert info["host"] == host
    assert info["owner"] == owner
    assert info["repo"] == repo
    assert info["web_url"] == web


@pytest.mark.parametrize("url, shown", [
    ("https://me:tok123@github.com/example-owner/caezen-home.git", "https://github.com/example-owner/caezen-home.git"),
    ("https://tok-secret@github.com/example-owner/caezen-home.git", "https://github.com/example-owner/caezen-home.git"),
    ("https://user:pw@dev.azure.com/example-org/ExampleProject/_git/example-repo", "https://dev.azure.com/example-org/ExampleProject/_git/example-repo"),
])
def test_credentials_are_stripped_from_everything_returned(url, shown):
    info = parse_remote(url)
    assert info["remote_display"] == shown
    assert "tok123" not in repr(info) and "tok-secret" not in repr(info) and "pw@" not in repr(info)


@pytest.mark.parametrize("url", ["", "   ", "C:\\repos\\tool", "/srv/git/repo.git", "not a url"])
def test_local_or_empty_remotes_are_not_parsed(url):
    assert parse_remote(url) is None


# ----- the git checks -----

def test_folder_that_is_not_a_repo(tmp_path):
    fake = FakeProcess()
    assert inspect(str(tmp_path), fake.which, fake.run) == {"is_repo": False}


def test_missing_folder_runs_nothing(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path))
    assert inspect(str(tmp_path / "nope"), fake.which, fake.run) == {"is_repo": False}
    assert fake.calls == []


def test_an_empty_folder_is_a_group_and_never_the_current_directory(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path))  # would answer for the cwd if it were asked
    assert inspect("", fake.which, fake.run) == {"is_repo": False}
    assert fake.calls == []


def test_git_not_installed(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path), git_present=False)
    assert inspect(str(tmp_path), fake.which, fake.run) == {"is_repo": False}


def test_repo_with_origin_on_github(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path, branch="feature/x"))
    info = inspect(str(tmp_path), fake.which, fake.run)
    assert info["is_repo"] is True
    assert info["toplevel"] == str(Path(tmp_path))
    assert info["branch"] == "feature/x"
    assert (info["host"], info["owner"], info["repo"]) == ("github.com", "example-owner", "caezen-home")
    assert info["web_url"] == "https://github.com/example-owner/caezen-home"
    assert info["remote_display"] == GITHUB


def test_toplevel_of_a_folder_inside_a_parent_repo(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    fake = FakeProcess(repo_answers(tmp_path))
    assert inspect(str(sub), fake.which, fake.run)["toplevel"] == str(Path(tmp_path))


def test_detached_head_has_empty_branch(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path, branch=""))
    assert inspect(str(tmp_path), fake.which, fake.run)["branch"] == ""


def test_no_origin_uses_first_remote_from_remote_v(tmp_path):
    answers = {
        ("rev-parse", "--show-toplevel"): f"{tmp_path}\n",
        ("branch", "--show-current"): "main\n",
        ("remote", "-v"): ("upstream\thttps://gitlab.com/group/project.git (fetch)\n"
                           "upstream\thttps://gitlab.com/group/project.git (push)\n"),
    }
    fake = FakeProcess(answers)
    info = inspect(str(tmp_path), fake.which, fake.run)
    assert (info["host"], info["owner"], info["repo"]) == ("gitlab.com", "group", "project")


def test_repo_with_no_remote(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path, remote=None))
    info = inspect(str(tmp_path), fake.which, fake.run)
    assert info["is_repo"] is True
    assert info["branch"] == "main"
    assert info["owner"] is None and info["web_url"] is None and info["remote_display"] is None


# ----- gh visibility -----

def test_visibility_needs_gh_on_path(tmp_path):
    fake = FakeProcess(gh_present=False)
    assert visibility("example-owner", "caezen-home", fake.which, fake.run) is None
    assert fake.gh_calls() == 0


@pytest.mark.parametrize("gh, expected", [
    ((0, "PRIVATE\n"), "PRIVATE"),
    ((0, "PUBLIC\n"), "PUBLIC"),
    ((0, "internal\n"), "INTERNAL"),
    ((1, "could not resolve"), None),
    ((0, "something unexpected"), None),
    (subprocess.TimeoutExpired("gh", 6), None),
    (OSError("gone"), None),
])
def test_visibility_failures_leave_it_null(gh, expected):
    fake = FakeProcess(gh=gh)
    assert visibility("example-owner", "caezen-home", fake.which, fake.run) == expected


def test_visibility_call_uses_owner_and_repo_as_argv(tmp_path):
    fake = FakeProcess(gh=(0, "PRIVATE\n"))
    visibility("example-owner", "caezen-home", fake.which, fake.run)
    assert fake.calls[0][:4] == ["gh", "repo", "view", "example-owner/caezen-home"]


# ----- the cache -----

def make_cache(fake):
    return GitCache(which=fake.which, run=fake.run)


def test_peek_is_pending_then_cached(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    fake = FakeProcess(repo_answers(tmp_path))
    cache = make_cache(fake)
    assert cache.peek(str(tmp_path)) == {"pending": True}
    cache.wait()
    first = cache.peek(str(tmp_path))
    assert first["owner"] == "example-owner"
    for _ in range(3):
        cache.peek(str(tmp_path))
    cache.wait()
    assert fake.git_calls("rev-parse", "--show-toplevel") == 1


def test_stale_value_is_kept_while_a_recheck_runs(tmp_path):
    (tmp_path / ".git").mkdir()
    head = tmp_path / ".git" / "HEAD"
    head.write_text("ref: refs/heads/main\n")
    fake = FakeProcess(repo_answers(tmp_path, branch="main"))
    cache = make_cache(fake)
    cache.peek(str(tmp_path))
    cache.wait()
    fake.answers = repo_answers(tmp_path, branch="feature/new")
    os.utime(head, (head.stat().st_atime + 100, head.stat().st_mtime + 100))  # HEAD changed on disk
    assert cache.peek(str(tmp_path))["branch"] == "main"  # still the old answer while it rechecks
    cache.wait()
    assert cache.peek(str(tmp_path))["branch"] == "feature/new"


def test_forget_drops_the_answers_and_the_next_peek_checks_again(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    fake = FakeProcess(repo_answers(tmp_path))
    cache = make_cache(fake)
    cache.peek(str(tmp_path))
    cache.wait()
    cache.forget()
    assert cache.peek(str(tmp_path)) == {"pending": True}
    cache.wait()
    assert fake.git_calls("rev-parse", "--show-toplevel") == 2


def test_refresh_forgets_reloads_waits_then_reads_again(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    fake = FakeProcess(repo_answers(tmp_path))
    cache = make_cache(fake)
    cache.peek(str(tmp_path))
    cache.wait()
    seen = []
    result = cache.refresh(lambda: seen.append(cache.peek(str(tmp_path))), lambda: cache.peek(str(tmp_path)))
    assert seen == [{"pending": True}]  # the reload only queued the check
    assert result["owner"] == "example-owner"  # the second read has the fresh answer


def test_visibility_is_asked_once_per_repo_for_the_session(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    fake = FakeProcess(gh=(0, "PRIVATE\n"))
    cache = make_cache(fake)
    fake.answers = repo_answers(a)  # both folders are clones of the same GitHub repo
    first = cache.get(str(a))
    fake.answers = repo_answers(b)
    second = cache.get(str(b))
    assert first["visibility"] == "PRIVATE" and second["visibility"] == "PRIVATE"
    assert fake.gh_calls() == 1


def test_gh_failure_keeps_the_rest_of_the_info(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path), gh=OSError("gh broke"))
    info = make_cache(fake).get(str(tmp_path))
    assert info["visibility"] is None
    assert info["owner"] == "example-owner" and info["branch"] == "main"


def test_failed_visibility_is_asked_again_on_refresh_but_success_is_kept(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    fake = FakeProcess(repo_answers(tmp_path), gh=(1, "could not resolve"))
    cache = make_cache(fake)
    cache.get(str(tmp_path))
    assert cache.get(str(tmp_path))["visibility"] is None
    assert fake.gh_calls() == 2  # a failed lookup is not remembered
    fake.gh = (0, "PRIVATE\n")
    cache.refresh(lambda: None, lambda: None)
    assert cache.get(str(tmp_path))["visibility"] == "PRIVATE"
    assert cache.get(str(tmp_path))["visibility"] == "PRIVATE"
    assert fake.gh_calls() == 3  # the answer that worked is kept for the session


def test_gh_is_not_called_for_other_hosts(tmp_path):
    fake = FakeProcess(repo_answers(tmp_path, remote="https://dev.azure.com/example-org/ExampleProject/_git/example-repo"),
                       gh=(0, "PRIVATE\n"))
    info = make_cache(fake).get(str(tmp_path))
    assert info["visibility"] is None
    assert fake.gh_calls() == 0


# ----- links -----

@pytest.mark.parametrize("url", [
    "https://github.com/example-owner/caezen-home", "https://dev.azure.com/example-org/ExampleProject/_git/example-repo",
])
def test_safe_web_url_accepts_https(url):
    assert safe_web_url(url) is True


@pytest.mark.parametrize("url", [
    "http://github.com/x/y", "javascript:alert(1)", "file:///C:/Windows/notepad.exe", "https://",
    "https://exa mple.com", "https://github.com/x\n", "", None, 42,
])
def test_safe_web_url_rejects_everything_else(url):
    assert safe_web_url(url) is False


def test_open_web_link_only_opens_https():
    opened = []
    assert open_web_link("https://github.com/o/r", opened.append)["ok"] is True
    assert opened == ["https://github.com/o/r"]
    refused = open_web_link("http://github.com/o/r", opened.append)
    assert refused["ok"] is False and opened == ["https://github.com/o/r"]
