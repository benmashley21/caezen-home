"""Project health for Caezen Home: uncommitted changes, ahead and behind the upstream, and open GitHub pull requests.

caezen_git says whether a folder is a repo and where its remote points; this module adds the live state. git and gh
run through injectable which/run, with list argv and short timeouts, so tests can fake them. HealthCache answers at
once from what it has, or {"pending": True}, and checks in the background on a small thread pool. A folder is checked
again after STALE seconds, and `git fetch --quiet` runs at most every fetch_every() seconds (the Settings choice, FETCH_EVERY by default; 0 = never).
"""
import concurrent.futures
import json
import os
import shutil
import subprocess
import threading
import time

from caezen_git import GH_TIMEOUT, QUIET, _run_git, safe_web_url

FETCH_EVERY = 15 * 60  # seconds between background fetches of one repo
FETCH_TIMEOUT = 20
STALE = 120  # seconds before a folder's answer is checked again
PR_LIMIT = 20
WORKERS = 2


def _fetch_env() -> dict:
    """A credential prompt would wait for a console that does not exist, so git is told not to ask."""
    return dict(os.environ, GIT_TERMINAL_PROMPT="0")


def status_facts(folder: str, which=shutil.which, run=subprocess.run) -> dict:
    """Changes, ahead and behind for one repo. None means unknown; a missing upstream means no ahead or behind."""
    facts = {"changes": None, "ahead": None, "behind": None, "upstream": ""}
    git = which("git")
    if not git:
        return facts
    status = _run_git(git, folder, ["status", "--porcelain"], run)
    if status is not None:
        facts["changes"] = len([line for line in status.splitlines() if line.strip()])
    upstream = _run_git(git, folder, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], run)
    if upstream:
        facts["upstream"] = upstream
        counts = (_run_git(git, folder, ["rev-list", "--left-right", "--count", "@{u}...HEAD"], run) or "").split()
        if len(counts) == 2 and all(c.isdigit() for c in counts):
            facts["behind"], facts["ahead"] = int(counts[0]), int(counts[1])  # left: upstream only; right: HEAD only
    return facts


def fetch(folder: str, which=shutil.which, run=subprocess.run) -> bool:
    git = which("git")
    if not git:
        return False
    try:
        done = run([git, "-C", str(folder), "fetch", "--quiet"], timeout=FETCH_TIMEOUT, env=_fetch_env(), **QUIET)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def open_prs(owner: str, repo: str, which=shutil.which, run=subprocess.run):
    """Open pull requests on GitHub through gh, or None when gh is missing or its answer is not usable."""
    gh = which("gh")
    if not gh:
        return None
    argv = [gh, "pr", "list", "--repo", f"{owner}/{repo}", "--state", "open",
            "--json", "number,title,url,isDraft", "--limit", str(PR_LIMIT)]
    try:
        done = run(argv, timeout=GH_TIMEOUT, **QUIET)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        rows = json.loads(done.stdout)
    except ValueError:
        return None
    if not isinstance(rows, list):
        return None
    prs = []
    for row in rows:
        if isinstance(row, dict) and safe_web_url(row.get("url")):
            number = row.get("number") if isinstance(row.get("number"), int) else 0
            prs.append({"number": number, "title": str(row.get("title") or ""), "url": row["url"],
                        "draft": bool(row.get("isDraft"))})
    return prs


class HealthCache:
    """Health per repo folder. peek never waits; forget starts the answers over; the next peek checks again."""

    def __init__(self, which=shutil.which, run=subprocess.run, clock=time.monotonic):
        self._which, self._run, self._clock = which, run, clock
        self.fetch_every = lambda: FETCH_EVERY  # seconds, 0 = never; the app points this at the Settings page choice
        self._lock = threading.Lock()
        self._facts = {}    # folder -> (checked at, facts)
        self._fetched = {}  # folder -> when a fetch was last tried, kept across forget()
        self._jobs = set()
        self._futures = set()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="caezen-health")

    def peek(self, folder: str, git: dict) -> dict:
        """What is known about a repo folder now. git is the caezen_git answer for the same folder."""
        if git.get("pending"):
            return {"pending": True}
        if not git.get("is_repo"):
            return {}
        with self._lock:
            entry = self._facts.get(folder)
            stale = entry is None or self._clock() - entry[0] >= STALE
            if stale and folder not in self._jobs:
                self._jobs.add(folder)
                self._futures.add(self._pool.submit(self._job, folder, git))
            return entry[1] if entry else {"pending": True}

    def forget(self) -> None:
        with self._lock:
            self._facts.clear()

    def wait(self, timeout: float = 20) -> None:
        with self._lock:
            futures = set(self._futures)
            self._futures.clear()
        concurrent.futures.wait(futures, timeout=timeout)

    def _job(self, folder: str, git: dict) -> None:
        try:
            if self._fetch_due(folder):
                with self._lock:
                    self._fetched[folder] = self._clock()  # counted even when the fetch fails
                fetch(folder, self._which, self._run)
            facts = status_facts(folder, self._which, self._run)
            on_github = git.get("host") == "github.com" and git.get("owner") and git.get("repo")
            facts["prs"] = open_prs(git["owner"], git["repo"], self._which, self._run) if on_github else None
            with self._lock:
                self._facts[folder] = (self._clock(), facts)
        finally:
            with self._lock:
                self._jobs.discard(folder)

    def _fetch_due(self, folder: str) -> bool:
        with self._lock:
            last = self._fetched.get(folder)
        every = self.fetch_every()
        return every > 0 and (last is None or self._clock() - last >= every)
