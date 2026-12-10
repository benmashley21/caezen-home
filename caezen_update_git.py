"""The git side of the automatic update: fetch main from GitHub, then fast-forward the app folder when that is safe.

`check_for_update` is the whole decision, with git reached only through an injectable `run` (subprocess.run's shape) so
tests can fake every answer. It never touches untracked files, never stashes, resets, switches branches or forces
anything: the only change it can make is `git merge --ff-only origin/main` (which, like any merge, runs the checkout's
own post-merge hook). No git call can ask a question (no terminal or credential prompt, ssh in batch mode), and the
read-only ones take no optional lock, so a check never gets in the way of the person's own `git add` or `git commit`.
Result: {"state": ..., "message": ..., "banner": ..., "command": ...} where state is one of
  skipped   not a git checkout, or no origin remote: nothing to do, no banner
  uptodate  nothing new
  updated   fast-forwarded; the code on disk changed, so the restart banner takes over
  blocked   there is an update but it can't be applied automatically; message says why (plain words, no final stop).
            banner False when that is the person's normal state (on another branch): shown by Check now, not as a banner.
            command, when set, is what the person can run to fix it (shown apart so the page can offer Copy)
  failed    couldn't check, or git was busy or errored: transient, quiet, tried again next time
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
OLD_HISTORY = "this copy has the old history from before the repo was replaced; re-point it by running this in the app folder"
OLD_HISTORY_COMMAND = "git fetch origin && git checkout main && git reset --hard origin/main"
BUSY = "another git command is running; will retry"
# A fetch that stalls: give up on a connection slower than 1000 B/s for 30 s, whatever the process-level timeout does.
FETCH_ARGS = ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30", "fetch", "--quiet", "origin", BRANCH]


def quiet_env(read_only: bool = False) -> dict:
    """The environment for a git call that must never ask anything: no terminal prompt, no credential-manager window,
    ssh in batch mode. read_only also keeps git from taking the optional index lock (status would otherwise refresh the index)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    if read_only:
        env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def run_killing_tree(argv, timeout=None, on_start=None, **kw):
    """subprocess.run, except that on a timeout the whole process tree is killed before the pipes are read. On Windows
    git.exe is a shim whose children can keep the pipes open, and plain subprocess.run would then wait on them forever."""
    kw.pop("capture_output", None)
    kw.pop("check", None)
    kw.pop("stdin", None)  # always the null device, never the app's own handle
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    if on_start:
        on_start(proc)  # lets the caller kill the tree from another thread (the window is closing)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdin=subprocess.DEVNULL, check=False)
        proc.kill()
        try:
            proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass
        raise subprocess.TimeoutExpired(argv, timeout)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _last_line(text: str) -> str:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return lines[-1][:200] if lines else ""


def _git(run, folder, args, timeout=GIT_TIMEOUT, write=False):
    """(returncode, stdout stripped, all of stderr stripped). A missing git or a timeout is returncode -1."""
    try:
        done = run(["git", "-C", str(folder), *args], timeout=timeout, env=quiet_env(read_only=not write), **QUIET)
    except subprocess.TimeoutExpired:
        return -1, "", "timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)
    return done.returncode, (done.stdout or "").strip(), (done.stderr or "").strip()


def _git_path_exists(run, folder, name, exists) -> bool:
    rc, out, _ = _git(run, folder, ["rev-parse", "--git-path", name])
    return rc == 0 and bool(out) and exists(Path(folder) / out)


def _in_progress(run, folder, exists) -> bool:
    """A merge, rebase, cherry-pick or revert is half-way."""
    return any(_git_path_exists(run, folder, n, exists)
               for n in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"))


def check_for_update(folder, run=run_killing_tree, exists=os.path.exists) -> dict:
    """Fetch, then fast-forward when it is safe. Never raises."""
    try:
        return _check(folder, run, exists)
    except Exception as exc:  # a failed check must not stop the app
        log.exception("update check crashed")
        return _result("failed", f"Couldn't check: {exc}")


def _result(state, message="", banner=True, command=""):
    return {"state": state, "message": message, "banner": banner, "command": command}


def _failed(why):
    log.info("update check: %s", why)
    return _result("failed", f"Couldn't check: {why}")


def _check(folder, run, exists) -> dict:
    rc, prefix, _ = _git(run, folder, ["rev-parse", "--show-prefix"])
    if rc != 0 or prefix:  # not a checkout, or the app folder is only a sub-folder of some other repo
        return _result("skipped", "This copy isn't a git checkout.")
    if _git(run, folder, ["remote", "get-url", "origin"])[0] != 0:
        return _result("skipped", "This copy has no GitHub remote.")
    rc, _, err = _git(run, folder, FETCH_ARGS, FETCH_TIMEOUT, write=True)
    if rc != 0:
        return _failed(_last_line(err) or "git fetch failed")
    rc, head, _ = _git(run, folder, ["rev-parse", "HEAD"])
    rc2, remote, _ = _git(run, folder, ["rev-parse", "--verify", f"refs/remotes/{REMOTE_REF}"])
    if rc != 0 or rc2 != 0:
        return _failed("the fetched version wasn't readable")
    if head == remote:
        return _result("uptodate", "Up to date")
    behind = _git(run, folder, ["merge-base", "--is-ancestor", REMOTE_REF, "HEAD"])[0]
    if behind == 0:
        return _result("uptodate", "Up to date")  # ahead of GitHub (a dev machine)
    if behind != 1:  # 1 is "no"; anything else is git failing
        return _failed("git couldn't compare the versions")
    stop = _why_not(run, folder, exists)
    if stop:
        return stop
    if _git_path_exists(run, folder, "index.lock", exists):
        return _failed(BUSY)
    rc, _, err = _git(run, folder, ["merge", "--ff-only", REMOTE_REF], FETCH_TIMEOUT, write=True)
    if rc != 0:
        return _merge_failed(err)
    log.info("update: fast-forwarded to %s", remote)
    return _result("updated", "Updated — restart to use it")


def _merge_failed(err: str) -> dict:
    log.warning("update: fast-forward failed: %s", _last_line(err))
    if "index.lock" in err:
        return _failed(BUSY)
    lines = [x.rstrip() for x in err.splitlines()]
    if any("untracked working tree file" in x for x in lines):
        paths = []
        for x in lines[1:]:
            if not x.startswith(("\t", " ")):
                break
            if x.strip():
                paths.append(x.strip())
        if paths:
            shown = ", ".join(paths[:2]) + (f" and {len(paths) - 2} more" if len(paths) > 2 else "")
            return _result("blocked", f"{'an untracked file is' if len(paths) == 1 else 'untracked files are'} in the way: {shown}")
    first = next((x.strip() for x in lines if x.strip().startswith(("error:", "fatal:"))), "") or _last_line(err)
    return _result("blocked", f"the fast-forward failed ({first[:200] or 'git gave no reason'})")


def _why_not(run, folder, exists):
    """None when HEAD can be fast-forwarded to origin/main, else the result to give instead."""
    if _in_progress(run, folder, exists):
        return _result("blocked", "a merge or rebase is in progress")
    rc, branch, _ = _git(run, folder, ["symbolic-ref", "--short", "-q", "HEAD"])
    if rc not in (0, 1):
        return _failed("git couldn't read the branch")
    if branch != BRANCH:  # the normal state of a development copy: reported by Check now, never as a banner
        text = f"this copy is on the {branch} branch, not main" if branch else "this copy isn't on the main branch"
        return _result("blocked", text, banner=False)
    rc, dirty, _ = _git(run, folder, ["status", "--porcelain", "--untracked-files=no"])
    if rc != 0:
        return _failed("git couldn't read the status of the app's files")
    if dirty:
        return _result("blocked", "there are local changes to the app's files")
    rc = _git(run, folder, ["merge-base", "--is-ancestor", "HEAD", REMOTE_REF])[0]
    if rc == 0:
        return None
    if rc != 1:
        return _failed("git couldn't compare the versions")
    rc = _git(run, folder, ["merge-base", "HEAD", REMOTE_REF])[0]
    if rc == 1:  # exactly 1: no common ancestor. Anything else is git failing, which must never suggest a reset
        return _result("blocked", OLD_HISTORY, command=OLD_HISTORY_COMMAND)
    if rc != 0:
        return _failed("git couldn't compare the versions")
    return _result("blocked", "the branches have diverged (this copy has commits that aren't on GitHub)")
