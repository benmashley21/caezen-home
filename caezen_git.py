"""Git facts for Caezen Home projects: whether a folder is a repo, its branch, and where its remote points.

`inspect` runs git (list argv, short timeouts) and `visibility` asks gh, both through injectable
`which` and `run` so tests can fake them. GitCache keeps the answers per folder and fills them in
on a small thread pool, so the home page never waits for git. Remote URLs are reduced to a
display form with any user:password removed, and nothing here logs the raw URL.
"""
import concurrent.futures
import os
import re
import shutil
import subprocess
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

GIT_TIMEOUT = 6
GH_TIMEOUT = 6
WORKERS = 4
NOT_REPO = {"is_repo": False}
SCP_LIKE = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]+):(?!//)(.+)$")  # git@github.com:OWNER/REPO.git
DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")
FULL_LINK_HOSTS = ("github.com", "gitlab.com")
AZURE_HOSTS = ("dev.azure.com", "ssh.dev.azure.com")
QUIET = {  # a GUI app has no console, so keep git and gh from flashing one up
    "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "check": False,
    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    "stdin": subprocess.DEVNULL,  # never the app's own: after a terminal tab ends it can be a closed handle (WinError 6)
}


def _display(url: str) -> str:
    """The URL without any user or password; a local path is returned as it is."""
    if "://" not in url:
        return url
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", "")).rstrip("/")


def _azure(host: str, segs: list):
    """(org, project, repo) for dev.azure.com/ORG/PROJECT/_git/REPO or ssh.dev.azure.com:v3/ORG/PROJECT/REPO."""
    if host == "dev.azure.com" and len(segs) >= 4 and segs[2] == "_git":
        return segs[0], segs[1], segs[3]
    if host == "ssh.dev.azure.com" and len(segs) == 4 and segs[0] == "v3":
        return segs[1], segs[2], segs[3]
    return None


def parse_remote(url: str):
    """Splits a git remote into host, owner, repo, web_url and remote_display. None for local paths."""
    raw = (url or "").strip()
    if not raw or DRIVE_PATH.match(raw):
        return None
    try:
        if "://" in raw:
            parts = urlsplit(raw)
            host, path = parts.hostname or "", parts.path
        else:
            found = SCP_LIKE.match(raw)
            if not found:
                return None
            host, path = found.group(1), found.group(2)
    except ValueError:
        return None
    host = host.lower()
    segs = [s for s in path.strip("/").split("/") if s]
    if segs and segs[-1].endswith(".git"):
        segs[-1] = segs[-1][:-4]
    if not host or len(segs) < 2 or not segs[-1]:
        return None
    azure = _azure(host, segs) if host in AZURE_HOSTS else None
    if azure:
        owner, project, repo = azure
        web = f"https://dev.azure.com/{owner}/{project}/_git/{repo}"
    else:
        owner, repo = "/".join(segs[:-1]), segs[-1]
        web = f"https://{host}/{owner}/{repo}" if host in FULL_LINK_HOSTS else None
    return {"host": host, "owner": owner, "repo": repo, "web_url": web, "remote_display": _display(raw)}


def _run_git(git: str, folder: str, args: list, run):
    try:
        done = run([git, "-C", str(folder), *args], timeout=GIT_TIMEOUT, **QUIET)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _remote_url(git: str, folder: str, run):
    url = _run_git(git, folder, ["remote", "get-url", "origin"], run)
    if url:
        return url
    for line in (_run_git(git, folder, ["remote", "-v"], run) or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and line.rstrip().endswith("(fetch)"):
            return parts[1]
    return None


def inspect(folder: str, which=shutil.which, run=subprocess.run) -> dict:
    """Git facts for one folder, without visibility (see GitCache.get for that)."""
    git = which("git")
    if not git or not folder or not Path(folder).is_dir():  # an empty folder is a group, never the current directory
        return dict(NOT_REPO)
    top = _run_git(git, folder, ["rev-parse", "--show-toplevel"], run)
    if not top:
        return dict(NOT_REPO)
    url = _remote_url(git, folder, run)
    info = {
        "is_repo": True, "toplevel": str(Path(top)),
        "branch": _run_git(git, folder, ["branch", "--show-current"], run) or "",
        "host": None, "owner": None, "repo": None, "web_url": None, "visibility": None,
        "remote_display": _display(url) if url else None,
    }
    info.update(parse_remote(url) or {})
    return info


def visibility(owner: str, repo: str, which=shutil.which, run=subprocess.run):
    """PRIVATE, PUBLIC or INTERNAL from gh, or None when gh is missing or fails."""
    gh = which("gh")
    if not gh:
        return None
    try:
        done = run([gh, "repo", "view", f"{owner}/{repo}", "--json", "visibility,isPrivate", "--jq", ".visibility"],
                   timeout=GH_TIMEOUT, **QUIET)
    except (OSError, subprocess.SubprocessError):
        return None
    value = done.stdout.strip().upper() if done.returncode == 0 else ""
    return value if value in ("PRIVATE", "PUBLIC", "INTERNAL") else None


def _stamp(folder: str) -> tuple:
    """Changes when the repo's HEAD or config changes, which is the cue to check again."""
    stamps = []
    for name in ("HEAD", "config"):
        try:
            stamps.append(os.stat(Path(folder) / ".git" / name).st_mtime_ns)
        except OSError:
            stamps.append(0)
    return tuple(stamps)


class GitCache:
    """Git facts per project folder. Background checks fill it in; forget() starts over."""

    def __init__(self, which=shutil.which, run=subprocess.run):
        self._which, self._run = which, run
        self._lock = threading.Lock()
        self._info = {}     # folder -> (stamp, info)
        self._vis = {}      # "owner/repo" -> visibility or None, kept for the app session
        self._jobs = set()  # folders with a background check queued or running
        self._futures = set()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="caezen-git")

    def peek(self, folder: str) -> dict:
        """What is known about a folder now, or {"pending": True}. Queues a check if it is missing or stale."""
        with self._lock:
            entry = self._info.get(folder)
            if (entry is None or entry[0] != _stamp(folder)) and folder not in self._jobs:
                self._jobs.add(folder)
                self._futures.add(self._pool.submit(self._job, folder))
            return entry[1] if entry else {"pending": True}

    def get(self, folder: str) -> dict:
        """Checks a folder now, on this thread, and stores the answer."""
        stamp = _stamp(folder)
        info = inspect(folder, self._which, self._run)
        if info.get("host") == "github.com":
            info["visibility"] = self._visibility(info["owner"], info["repo"])
        with self._lock:
            self._info[folder] = (stamp, info)
        return info

    def forget(self) -> None:
        with self._lock:
            self._info.clear()

    def refresh(self, reload, current) -> dict:
        """Forgets every answer, reloads the data, waits for the checks, then reads the data again."""
        self.forget()
        reload()
        self.wait()
        return current()

    def wait(self, timeout: float = 20) -> None:
        """Blocks until the queued checks finish, or the timeout passes."""
        with self._lock:
            futures = set(self._futures)
            self._futures.clear()
        concurrent.futures.wait(futures, timeout=timeout)

    def _job(self, folder: str) -> None:
        try:
            self.get(folder)
        finally:
            with self._lock:
                self._jobs.discard(folder)

    def _visibility(self, owner: str, repo: str):
        key = f"{owner}/{repo}"
        with self._lock:
            if key in self._vis:
                return self._vis[key]
        value = visibility(owner, repo, self._which, self._run)
        if value is not None:  # a failed lookup is asked again on the next check or refresh
            with self._lock:
                self._vis[key] = value
        return value


def project_git_reply(cache: "GitCache", project) -> dict:
    if project is None:
        return {"ok": False, "message": "Couldn't find that project. Try Refresh."}
    if not project.path:  # a group has no folder, so there is no repository to report
        return {"ok": True, "message": "", "git": dict(NOT_REPO)}
    return {"ok": True, "message": "", "git": cache.get(project.path)}


def safe_web_url(url) -> bool:
    """Only https links to a real host, with no spaces or control characters."""
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2000:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        return False
    return bool(urlsplit(url).hostname)


def open_web_link(url, browser=None) -> dict:
    if not safe_web_url(url):
        return {"ok": False, "message": "Only https links can be opened from here."}
    (browser or webbrowser.open)(url)
    return {"ok": True, "message": "Opened in your browser"}
