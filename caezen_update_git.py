"""The git side of the automatic update: fetch main from GitHub, then fast-forward the app folder when that is safe.

`check_for_update` is the whole decision, with git reached only through an injectable `run` (subprocess.run's shape) so
tests can fake every answer. It never touches untracked files, never stashes, resets, switches branches or forces
anything: the only change it can make is `git merge --ff-only origin/main`. Fetch never prompts (no credential window).
Result: {"state": ..., "message": ...} where state is one of
  skipped   not a git checkout, or no origin remote: nothing to do, no banner
  uptodate  nothing new
  updated   fast-forwarded; the code on disk changed, so the restart banner takes over
  blocked   there is an update but it can't be applied automatically; message says why (plain words, no final stop)
  failed    couldn't check (network or sign-in); message says what git said
"""
import logging
import os
import subprocess
from pathlib import Path

from caezen_git import QUIET

log = logging.getLogger("caezen_app")

FETCH_TIMEOUT = 60
GIT_TIMEOUT = 15
BRANCH = "main"
REMOTE_REF = "origin/main"
OLD_HISTORY = ("this copy has the old history from before the repo was replaced — re-point it: "
               "git fetch origin && git checkout main && git reset --hard origin/main")


def quiet_env() -> dict:
    """The environment for a git call that must never ask anything: no terminal prompt, no credential-manager window."""
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


def _last_line(text: str) -> str:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return lines[-1][:200] if lines else ""


def _git(run, folder, args, timeout=GIT_TIMEOUT, env=None):
    """(returncode, stdout stripped, last line of stderr). A missing git or a timeout is returncode -1."""
    extra = {"env": env} if env is not None else {}
    try:
        done = run(["git", "-C", str(folder), *args], timeout=timeout, **QUIET, **extra)
    except subprocess.TimeoutExpired:
        return -1, "", "timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)
    return done.returncode, (done.stdout or "").strip(), _last_line(done.stderr)


def _in_progress(run, folder, exists) -> bool:
    """A merge, rebase, cherry-pick or revert is half-way."""
    for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        rc, out, _ = _git(run, folder, ["rev-parse", "--git-path", name])
        if rc == 0 and out and exists(Path(folder) / out):
            return True
    return False


def check_for_update(folder, run=subprocess.run, exists=os.path.exists) -> dict:
    """Fetch, then fast-forward when it is safe. Never raises."""
    try:
        return _check(folder, run, exists)
    except Exception as exc:  # a failed check must not stop the app
        log.exception("update check crashed")
        return {"state": "failed", "message": f"Couldn't check: {exc}"}


def _result(state, message=""):
    return {"state": state, "message": message}


def _check(folder, run, exists) -> dict:
    rc, prefix, _ = _git(run, folder, ["rev-parse", "--show-prefix"])
    if rc != 0 or prefix:  # not a checkout, or the app folder is only a sub-folder of some other repo
        return _result("skipped", "This copy isn't a git checkout.")
    if _git(run, folder, ["remote", "get-url", "origin"])[0] != 0:
        return _result("skipped", "This copy has no GitHub remote.")
    rc, _, err = _git(run, folder, ["fetch", "--quiet", "origin", BRANCH], FETCH_TIMEOUT, quiet_env())
    if rc != 0:
        log.info("update check: fetch failed: %s", err)
        return _result("failed", f"Couldn't check: {err or 'git fetch failed'}")
    rc, head, _ = _git(run, folder, ["rev-parse", "HEAD"])
    rc2, remote, _ = _git(run, folder, ["rev-parse", "--verify", f"refs/remotes/{REMOTE_REF}"])
    if rc != 0 or rc2 != 0:
        return _result("failed", "Couldn't check: the fetched version wasn't readable.")
    if head == remote or _git(run, folder, ["merge-base", "--is-ancestor", REMOTE_REF, "HEAD"])[0] == 0:
        return _result("uptodate", "Up to date")  # level, or ahead of GitHub (a dev machine)
    reason = _why_not(run, folder, exists)
    if reason:
        return _result("blocked", reason)
    rc, _, err = _git(run, folder, ["merge", "--ff-only", REMOTE_REF], FETCH_TIMEOUT)
    if rc != 0:
        log.warning("update: fast-forward failed: %s", err)
        return _result("blocked", f"the fast-forward failed ({err or 'git gave no reason'})")
    log.info("update: fast-forwarded to %s", remote)
    return _result("updated", "Updated — restart to use it")


def _why_not(run, folder, exists) -> str:
    """"" when HEAD can be fast-forwarded to origin/main, else the plain reason it can't."""
    if _in_progress(run, folder, exists):
        return "a merge or rebase is in progress"
    _, branch, _ = _git(run, folder, ["symbolic-ref", "--short", "-q", "HEAD"])
    if branch != BRANCH:
        return f"this copy is on the {branch} branch, not main" if branch else "this copy isn't on the main branch"
    rc, dirty, _ = _git(run, folder, ["status", "--porcelain", "--untracked-files=no"])
    if rc != 0 or dirty:
        return "there are local changes to the app's files"
    if _git(run, folder, ["merge-base", "--is-ancestor", "HEAD", REMOTE_REF])[0] == 0:
        return ""
    if _git(run, folder, ["merge-base", "HEAD", REMOTE_REF])[0] != 0:
        return OLD_HISTORY
    return "the branches have diverged (this copy has commits that aren't on GitHub)"
