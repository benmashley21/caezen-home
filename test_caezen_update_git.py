"""Tests for the automatic update's decision logic (caezen_update_git): a fake `run` answers every git call, so each
branch is checked without a repository, plus one real-git test with a bare "origin" and a clone."""
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from caezen_update_git import check_for_update

HEAD, REMOTE = "a" * 40, "b" * 40


class FakeGit:
    """Answers git argv lists. `answers` maps a leading-args key ("a|b") to (returncode, stdout, stderr); anything not
    listed succeeds with no output. Records every call (args, kwargs)."""

    def __init__(self, **answers):
        self.base = {
            ("rev-parse", "--show-prefix"): (0, "", ""),
            ("remote", "get-url"): (0, "https://example.invalid/sample/repo.git", ""),
            ("fetch",): (0, "", ""),
            ("rev-parse", "HEAD"): (0, HEAD, ""),
            ("rev-parse", "--verify"): (0, REMOTE, ""),
            ("merge-base", "--is-ancestor", "origin/main"): (1, "", ""),  # origin/main is NOT in HEAD's history
            ("merge-base", "--is-ancestor", "HEAD"): (0, "", ""),  # HEAD is behind origin/main
            ("symbolic-ref",): (0, "main", ""),
            ("status",): (0, "", ""),
            ("merge", "--ff-only"): (0, "", ""),
        }
        for key, value in answers.items():
            self.base[tuple(key.split("|"))] = value
        self.calls = []

    def __call__(self, argv, **kwargs):
        args = tuple(argv[3:])  # drop git -C folder
        self.calls.append((args, kwargs))
        if args[:2] == ("rev-parse", "--git-path"):
            rc, out, err = (0, f".git/{args[2]}", "")
        else:
            best = max((k for k in self.base if args[:len(k)] == k), key=len, default=None)
            rc, out, err = self.base[best] if best else (0, "", "")
        return SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    def verbs(self):
        return [c[0][0] for c in self.calls]

    def mutating(self):
        return [c[0] for c in self.calls if c[0][0] in ("merge", "reset", "stash", "checkout", "switch", "pull", "clean")]


def check(fake, in_progress=()):
    return check_for_update("/app", fake, exists=lambda p: any(str(p).replace("\\", "/").endswith(x) for x in in_progress))


def test_not_a_checkout_does_nothing():
    fake = FakeGit(**{"rev-parse|--show-prefix": (128, "", "fatal: not a git repository")})
    assert check(fake)["state"] == "skipped" and "fetch" not in fake.verbs()


def test_an_app_folder_inside_another_repo_does_nothing():
    fake = FakeGit(**{"rev-parse|--show-prefix": (0, "tools/app/", "")})
    assert check(fake)["state"] == "skipped" and "fetch" not in fake.verbs()


def test_no_origin_remote_does_nothing():
    fake = FakeGit(**{"remote|get-url": (2, "", "error: No such remote 'origin'")})
    assert check(fake)["state"] == "skipped" and "fetch" not in fake.verbs()


def test_missing_git_does_nothing_and_does_not_crash():
    def run(argv, **kw):
        raise FileNotFoundError("git")

    assert check_for_update("/app", run)["state"] == "skipped"


def test_fetch_is_quiet_non_interactive_and_has_a_timeout():
    fake = FakeGit()
    check(fake)
    args, kwargs = next(c for c in fake.calls if c[0][0] == "fetch")
    assert args == ("fetch", "--quiet", "origin", "main")
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0" and kwargs["env"]["GCM_INTERACTIVE"] == "never"
    assert 0 < kwargs["timeout"] <= 60
    assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)  # QUIET: no console window
    assert all(c[1].get("timeout") for c in fake.calls)  # every git call has a timeout


def test_a_failed_fetch_is_a_quiet_could_not_check():
    fake = FakeGit(fetch=(128, "", "fatal: unable to access\nfatal: Could not resolve host: github.com\n"))
    r = check(fake)
    assert r == {"state": "failed", "message": "Couldn't check: fatal: Could not resolve host: github.com"}
    assert fake.mutating() == []


def test_a_fetch_that_times_out_is_a_could_not_check():
    ok = FakeGit()

    def run(argv, **kw):
        if argv[3] == "fetch":
            raise subprocess.TimeoutExpired(argv, 60)
        return ok(argv, **kw)

    r = check_for_update("/app", run)
    assert r["state"] == "failed" and "timed out" in r["message"]


def test_up_to_date_when_head_equals_origin_main():
    fake = FakeGit(**{"rev-parse|--verify": (0, HEAD, "")})
    assert check(fake)["state"] == "uptodate" and fake.mutating() == []


def test_ahead_of_github_is_up_to_date():
    fake = FakeGit(**{"merge-base|--is-ancestor|origin/main": (0, "", "")})  # origin/main is already in HEAD's history
    assert check(fake)["state"] == "uptodate" and fake.mutating() == []


def test_a_clean_main_behind_origin_is_fast_forwarded_and_only_that():
    fake = FakeGit()
    r = check(fake)
    assert r == {"state": "updated", "message": "Updated — restart to use it"}
    assert fake.mutating() == [("merge", "--ff-only", "origin/main")]


def test_untracked_files_do_not_block_and_are_not_asked_about():
    fake = FakeGit()  # with --untracked-files=no git prints nothing for an untracked file
    assert check(fake)["state"] == "updated"
    status = next(c[0] for c in fake.calls if c[0][0] == "status")
    assert "--untracked-files=no" in status and "--porcelain" in status


def test_not_on_main_is_blocked_and_names_the_branch():
    fake = FakeGit(**{"symbolic-ref": (0, "feature/x", "")})
    r = check(fake)
    assert r["state"] == "blocked" and r["message"] == "this copy is on the feature/x branch, not main"
    assert fake.mutating() == []


def test_a_detached_head_is_blocked():
    fake = FakeGit(**{"symbolic-ref": (1, "", "")})
    r = check(fake)
    assert r["state"] == "blocked" and "isn't on the main branch" in r["message"] and fake.mutating() == []


def test_local_changes_to_tracked_files_block():
    fake = FakeGit(status=(0, " M caezen_app.py", ""))
    r = check(fake)
    assert r == {"state": "blocked", "message": "there are local changes to the app's files"}
    assert fake.mutating() == []


def test_no_common_commit_gives_the_re_point_instructions():
    fake = FakeGit(**{"merge-base|--is-ancestor|HEAD": (1, "", ""), "merge-base|HEAD": (1, "", "")})
    r = check(fake)
    assert r["state"] == "blocked"
    assert "old history from before the repo was replaced" in r["message"]
    assert "git fetch origin && git checkout main && git reset --hard origin/main" in r["message"]
    assert fake.mutating() == []


def test_diverged_branches_block():
    fake = FakeGit(**{"merge-base|--is-ancestor|HEAD": (1, "", ""), "merge-base|HEAD": (0, "c" * 40, "")})
    r = check(fake)
    assert r["state"] == "blocked" and "diverged" in r["message"] and "aren't on GitHub" in r["message"]
    assert fake.mutating() == []


@pytest.mark.parametrize("marker", ["MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD"])
def test_a_merge_or_rebase_in_progress_blocks(marker):
    fake = FakeGit()
    r = check(fake, in_progress=(marker,))
    assert r == {"state": "blocked", "message": "a merge or rebase is in progress"}
    assert fake.mutating() == []


def test_a_failed_fast_forward_says_gits_last_line():
    fake = FakeGit(**{"merge|--ff-only": (1, "", "error: Your local changes would be overwritten\n  fatal: Not possible to fast-forward, aborting.  \n")})
    r = check(fake)
    assert r == {"state": "blocked", "message": "the fast-forward failed (fatal: Not possible to fast-forward, aborting.)"}


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
class TestRealGit:
    def git(self, folder, *args):
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        done = subprocess.run(["git", "-C", str(folder), "-c", "commit.gpgsign=false", *args], capture_output=True, text=True,
                              env={**os.environ, **env})
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def setup_pair(self, tmp_path):
        origin, work, app = tmp_path / "origin.git", tmp_path / "work", tmp_path / "app"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
        self.git(work, "checkout", "-q", "-B", "main")
        (work / "a.txt").write_text("one\n")
        self.git(work, "add", ".")
        self.git(work, "commit", "-q", "-m", "first")
        self.git(work, "push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "-q", str(origin), str(app)], check=True, capture_output=True)
        return work, app

    def push_edit(self, work, text):
        (work / "a.txt").write_text(text)
        self.git(work, "commit", "-q", "-am", text.strip())
        self.git(work, "push", "-q", "origin", "main")

    def test_a_clean_clone_pulls_and_a_dirty_one_refuses(self, tmp_path):
        work, app = self.setup_pair(tmp_path)
        assert check_for_update(app)["state"] == "uptodate"
        self.push_edit(work, "two\n")
        (app / "untracked.txt").write_text("mine\n")  # untracked files never stop a pull
        before = self.git(app, "rev-parse", "HEAD")
        assert check_for_update(app) == {"state": "updated", "message": "Updated — restart to use it"}
        assert self.git(app, "rev-parse", "HEAD") != before and (app / "a.txt").read_text() == "two\n"
        assert (app / "untracked.txt").read_text() == "mine\n"
        assert check_for_update(app)["state"] == "uptodate"

        self.push_edit(work, "three\n")
        (app / "a.txt").write_text("my edit\n")
        r = check_for_update(app)
        assert r == {"state": "blocked", "message": "there are local changes to the app's files"}
        assert (app / "a.txt").read_text() == "my edit\n"  # nothing was touched
