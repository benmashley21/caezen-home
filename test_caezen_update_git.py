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
        while args[:1] == ("-c",):  # and any leading -c key=value pairs
            args = args[2:]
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


def short(result):
    return {"state": result["state"], "message": result["message"]}


def full(fake, in_progress=()):
    return check_for_update("/app", fake, exists=lambda p: any(str(p).replace("\\", "/").endswith(x) for x in in_progress))


def check(fake, in_progress=()):
    """{state, message} only; full() also has banner and command."""
    r = full(fake, in_progress)
    return {"state": r["state"], "message": r["message"]}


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


def test_fetch_gives_up_on_a_stalled_connection_and_never_asks_for_ssh_input():
    fake = FakeGit()
    check(fake)
    argv = None

    def spy(a, **kw):
        nonlocal argv
        if "fetch" in a:
            argv = (a, kw)
        return fake(a, **kw)

    check_for_update("/app", spy, exists=lambda p: False)
    a, kw = argv
    assert a[3:7] == ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30"]
    assert kw["env"]["GIT_SSH_COMMAND"].endswith("BatchMode=yes") or "BatchMode=yes" in kw["env"]["GIT_SSH_COMMAND"]


def test_every_call_is_non_interactive_and_the_read_only_ones_take_no_optional_lock():
    fake = FakeGit()
    check(fake)
    for args, kw in fake.calls:
        assert kw["env"]["GIT_TERMINAL_PROMPT"] == "0" and kw["env"]["GCM_INTERACTIVE"] == "never", args
        assert (kw["env"].get("GIT_OPTIONAL_LOCKS") == "0") == (args[0] not in ("fetch", "merge")), args
    status = next(kw for args, kw in fake.calls if args[0] == "status")
    assert status["env"]["GIT_OPTIONAL_LOCKS"] == "0"


def test_a_stalled_git_is_killed_with_its_children_at_the_timeout():
    import sys
    import time
    from caezen_update_git import run_killing_tree
    begun = time.monotonic()
    try:
        run_killing_tree([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1, capture_output=True, text=True)
        raise AssertionError("expected a timeout")
    except subprocess.TimeoutExpired:
        pass
    assert time.monotonic() - begun < 15
    done = run_killing_tree([sys.executable, "-c", "print('hi')"], timeout=20, capture_output=True, text=True, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "hi"


def test_a_failed_fetch_is_a_quiet_could_not_check():
    fake = FakeGit(fetch=(128, "", "fatal: unable to access\nfatal: Could not resolve host: github.com\n"))
    r = check(fake)
    assert r == {"state": "failed", "message": "Couldn't check: fatal: Could not resolve host: github.com"}
    assert fake.mutating() == []


def test_a_fetch_that_times_out_is_a_could_not_check():
    ok = FakeGit()

    def run(argv, **kw):
        if "fetch" in argv:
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


def test_not_on_main_is_reported_but_never_raises_the_banner():
    for answer in ((0, "feature/x", ""), (1, "", "")):  # a branch, and a detached HEAD
        r = full(FakeGit(**{"symbolic-ref": answer}))
        assert r["state"] == "blocked" and r["banner"] is False
    assert full(FakeGit(status=(0, " M x", "")))["banner"] is True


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
    r = full(fake)
    assert r["state"] == "blocked" and r["banner"] is True
    assert "old history from before the repo was replaced" in r["message"]
    assert r["command"] == "git fetch origin && git checkout main && git reset --hard origin/main"
    assert "reset" not in r["message"]  # the command is kept apart, for the page to show on its own line
    assert fake.mutating() == []


def test_a_git_error_is_never_taken_for_no_common_history_or_local_changes():
    cases = {
        "status rc 128": {"status": (128, "", "fatal: bad index")},
        "merge-base rc 128": {"merge-base|--is-ancestor|HEAD": (1, "", ""), "merge-base|HEAD": (128, "", "fatal: bad object")},
        "ancestor check rc 128": {"merge-base|--is-ancestor|HEAD": (128, "", "fatal: bad object")},
        "newer-than-remote check rc 128": {"merge-base|--is-ancestor|origin/main": (128, "", "fatal: bad object")},
        "branch rc 128": {"symbolic-ref": (128, "", "fatal: bad")},
    }
    for name, answers in cases.items():
        fake = FakeGit(**answers)
        r = full(fake)
        assert r["state"] == "failed" and r["banner"] is True and r["command"] == "", name
        assert "reset" not in r["message"] and fake.mutating() == [], name


def test_busy_index_lock_is_a_quiet_retry_not_a_block():
    fake = FakeGit()
    r = check(fake, in_progress=("index.lock",))
    assert r["state"] == "failed" and "another git command is running" in r["message"]
    assert fake.mutating() == []


def test_a_merge_that_reports_index_lock_is_a_quiet_retry():
    fake = FakeGit(**{"merge|--ff-only": (128, "", "fatal: Unable to create '/x/.git/index.lock': File exists.\n\nAnother git process seems to be running")})
    assert check(fake)["state"] == "failed"


def test_untracked_files_in_the_way_are_named_trimmed_to_two():
    err = ("error: The following untracked working tree files would be overwritten by merge:\n\tone.txt\n\ttwo.txt\n"
           "\tthree.txt\n\tfour.txt\nPlease move or remove them before you merge.\nAborting\n")
    r = check(FakeGit(**{"merge|--ff-only": (1, "", err)}))
    assert r == {"state": "blocked", "message": "untracked files are in the way: one.txt, two.txt and 2 more"}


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


def test_a_failed_fast_forward_says_gits_first_error_line_not_just_aborting():
    fake = FakeGit(**{"merge|--ff-only": (1, "", "error: Your local changes would be overwritten by merge\nPlease commit your changes.\nAborting\n")})
    r = check(fake)
    assert r == {"state": "blocked", "message": "the fast-forward failed (error: Your local changes would be overwritten by merge)"}
    r = check(FakeGit(**{"merge|--ff-only": (1, "", "something odd\nAborting\n")}))
    assert r["message"] == "the fast-forward failed (Aborting)"  # no error line: git's last line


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
        assert short(check_for_update(app)) == {"state": "updated", "message": "Updated — restart to use it"}
        assert self.git(app, "rev-parse", "HEAD") != before and (app / "a.txt").read_text() == "two\n"
        assert (app / "untracked.txt").read_text() == "mine\n"
        assert check_for_update(app)["state"] == "uptodate"

        self.push_edit(work, "three\n")
        (app / "a.txt").write_text("my edit\n")
        r = short(check_for_update(app))
        assert r == {"state": "blocked", "message": "there are local changes to the app's files"}
        assert (app / "a.txt").read_text() == "my edit\n"  # nothing was touched

    def test_an_untracked_file_in_the_way_is_named_and_left_alone(self, tmp_path):
        work, app = self.setup_pair(tmp_path)
        (work / "new.txt").write_text("from github\n")
        self.git(work, "add", "new.txt")
        self.git(work, "commit", "-q", "-m", "adds new.txt")
        self.git(work, "push", "-q", "origin", "main")
        (app / "new.txt").write_text("mine, untracked\n")
        before = self.git(app, "rev-parse", "HEAD")
        r = short(check_for_update(app))
        assert r["state"] == "blocked" and r["message"] == "an untracked file is in the way: new.txt"
        assert (app / "new.txt").read_text() == "mine, untracked\n" and self.git(app, "rev-parse", "HEAD") == before

    def test_a_busy_index_lock_is_transient_and_changes_nothing(self, tmp_path):
        work, app = self.setup_pair(tmp_path)
        self.push_edit(work, "two\n")
        before = self.git(app, "rev-parse", "HEAD")
        (app / ".git" / "index.lock").write_text("")
        r = check_for_update(app)
        assert r["state"] == "failed" and "another git command is running" in r["message"]
        assert self.git(app, "rev-parse", "HEAD") == before and (app / "a.txt").read_text() == "one\n"
        (app / ".git" / "index.lock").unlink()
        assert check_for_update(app)["state"] == "updated"  # and the next round gets on with it
