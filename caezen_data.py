"""Data layer for Caezen Home: config, chat and live-session loaders, grouping rules.

Nothing here touches the UI. Loaders take an injectable `run` so tests can fake subprocesses.
"""
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from caezen_tree import TreeError, validate

APP_DIR = Path(__file__).resolve().parent  # the code: ui/, scripts/, example config
# Your data (projects, chat assignments, cache, log) lives outside the repo. CAEZEN_HOME_DATA overrides it.
DATA_DIR = Path(os.environ.get("CAEZEN_HOME_DATA") or Path.home() / ".claude" / "caezen")
PROJECTS_FILE = DATA_DIR / "projects.json"
PROJECTS_EXAMPLE = APP_DIR / "projects.example.json"
ASSIGN_FILE = DATA_DIR / "assign.json"
CHAT_STATE_FILE = DATA_DIR / "chat-state.json"  # per-chat pinned and archived flags, see caezen_chats
CHAT_HELPER = APP_DIR / "scripts" / "list_chats.py"
CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
CHAT_CACHE = DATA_DIR / "chats-cache.json"
SELF_TITLE = "Caezen Home"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the app has no console (pythonw): keep the helpers from flashing one
CLAUDE_MISSING = "claude was not found on PATH"


def claude_command() -> str:
    """claude as found on PATH. Windows runs only an .exe from a bare name, so an npm install's claude.cmd needs
    its full path; without one on PATH the bare name is kept, and running it gives the usual FileNotFoundError."""
    return shutil.which("claude") or "claude"
DAY_MS = 24 * 60 * 60 * 1000

Runner = Callable[..., subprocess.CompletedProcess]


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Project:
    key: str
    name: str
    path: str  # "" for a group: an organiser with no folder of its own
    color: str
    keywords: tuple = ()
    sub: str = ""
    misc: bool = False
    archived: bool = False
    parent: str = ""  # key of the project this one is inside; "" for top level
    local_only: bool = False  # kept out of the sync with the other computers (a sub-project follows its parent: see caezen_sync_scope)

    @property
    def is_group(self) -> bool:
        return not self.path


@dataclass(frozen=True)
class Chat:
    id: str
    title: str
    mtime: int  # ms since epoch
    msgs: int
    cwd: str


@dataclass(frozen=True)
class Live:
    short_id: str
    status: str  # "busy" means working; anything else means open


# States that mean a background session has finished, whatever its status says.
FINISHED_STATES = ("done", "stopped", "failed", "exited")


@dataclass(frozen=True)
class Job:
    """A background session's record from `claude agents --json --all`. Finished records have no status."""
    short_id: str
    status: str  # "busy" or "idle" while the session is alive; "" once it has finished
    state: str  # e.g. "working", "blocked", "done"
    name: str = ""  # the job's name, which is its title when the transcript has no prompt
    cwd: str = ""  # the folder the job runs in: where Open resumes or attaches it

    @property
    def running(self) -> bool:
        return self.status in ("busy", "idle") and self.state not in FINISHED_STATES


@dataclass
class Snapshot:
    chats: list = field(default_factory=list)
    live: dict = field(default_factory=dict)  # Claude session id -> Live, running background sessions only
    jobs: dict = field(default_factory=dict)  # Claude session id -> Job, every background record
    errors: list = field(default_factory=list)
    chats_ok: bool = True  # False when the chat list could not be read (its chats are then empty, not "none")
    live_ok: bool = True   # False when `claude agents` failed (live and jobs are then empty, not "none")
    interactive: dict = field(default_factory=dict)  # claude process id -> the session id it is on now, for every interactive claude

    @property
    def scan_failed(self) -> bool:
        """True when this scan could not read something that a later scan may well read (a missing claude never will)."""
        return any(err != CLAUDE_MISSING for err in self.errors)

    def keeping(self, old: "Snapshot") -> "Snapshot":
        """This scan with what a failed half lost put back from `old`, so a helper that timed out does not blank the page.
        A failed chat list keeps the old chats (the live sessions are still read). A failed `claude agents` keeps the whole
        old snapshot: the fresh chats were read without the job records that name background chats."""
        if not self.live_ok:
            return Snapshot(old.chats, old.live, old.jobs, self.errors, old.chats_ok, old.live_ok)  # no process map: the old one is stale
        if not self.chats_ok:
            return Snapshot(old.chats, self.live, self.jobs, self.errors, False, True, self.interactive)
        return self


@dataclass
class Group:
    project: Project
    chats: list


@dataclass
class Grouping:
    active: list  # PROJECTS: Groups with chats, newest chat first
    empty: list  # NO CHATS YET: Projects with no chats
    other: list  # EVERYTHING ELSE: misc Groups, always present


def default_projects(home: Path = None) -> list:
    """What a fresh install starts with: only the Misc bucket (every chat that fits no project), on the home folder.
    projects.example.json shows the file format with sample projects; it is documentation and is never copied."""
    return [{"key": "misc", "name": "Misc", "sub": "ad-hoc chats", "path": str(home if home is not None else Path.home()),
             "color": "#8a94a6", "keywords": [], "misc": True}]


def ensure_data_dir(data_dir: Path = DATA_DIR, home: Path = None) -> None:
    """Creates the data folder. On first run, writes a projects.json with just Misc; never touches an existing one."""
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / PROJECTS_FILE.name
    if not target.exists():
        target.write_text(json.dumps(default_projects(home), indent=2) + "\n", encoding="utf-8")


def load_projects(path: Path = PROJECTS_FILE) -> list:
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        projects = [
            Project(
                key=str(item["key"]),
                name=str(item["name"]),
                path=str(item.get("path") or ""),
                color=str(item["color"]),
                keywords=tuple(str(k) for k in item.get("keywords", [])),
                sub=str(item.get("sub", "")),
                misc=bool(item.get("misc", False)),
                archived=bool(item.get("archived", False)),
                parent=str(item.get("parent") or ""),
                local_only=item.get("local_only") is True,
            )
            for item in raw
        ]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ConfigError(f"projects.json is invalid: {exc}") from exc
    if sum(p.misc for p in projects) != 1:
        raise ConfigError("projects.json must have exactly one misc project")
    try:
        validate({p.key: p.parent for p in projects}, {p.key for p in projects if p.misc})
    except TreeError as exc:
        raise ConfigError(f"projects.json is invalid: {exc}") from exc
    return projects


def _norm(path: str) -> str:
    return path.replace("/", "\\").rstrip("\\").casefold()


def _is_under(cwd: str, root: str) -> bool:
    c, r = _norm(cwd), _norm(root)
    return c == r or c.startswith(r + "\\")


def assign_project(chat: Chat, projects: list, overrides: dict) -> Project:
    """Manual override, then first keyword match in list order, then the deepest folder holding the cwd, then Misc."""
    forced = {p.key: p for p in projects}.get(overrides.get(chat.id, ""))
    if forced is not None:
        return forced
    title = chat.title.casefold()
    for p in projects:
        if any(k and k.casefold() in title for k in p.keywords):
            return p
    if chat.cwd:
        holders = [p for p in projects if not p.misc and p.path and _is_under(chat.cwd, p.path)]
        if holders:  # the longest folder is the most specific, so a sub-project beats its parent
            return max(holders, key=lambda p: len(_norm(p.path)))
    return next(p for p in projects if p.misc)


def group_chats(chats: list, projects: list, overrides: dict) -> Grouping:
    buckets = {p.key: [] for p in projects}
    for c in chats:
        buckets[assign_project(c, projects, overrides).key].append(c)
    active, empty, other = [], [], []
    for p in projects:
        found = sorted(buckets[p.key], key=lambda c: c.mtime, reverse=True)
        if p.misc:
            other.append(Group(p, found))
        elif found:
            active.append(Group(p, found))
        else:
            empty.append(p)
    active.sort(key=lambda g: g.chats[0].mtime, reverse=True)
    return Grouping(active, empty, other)


def ago(mtime_ms: int, now_ms: int) -> str:
    minutes = max(0, (now_ms - mtime_ms) // 60_000)
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    if days < 14:
        return f"{days}d"
    when = datetime.fromtimestamp(mtime_ms / 1000)
    return f"{when.day} {when:%b}"


def load_chats(run: Runner = subprocess.run, jobs: dict = None) -> tuple:
    """Returns (chats newest first, error or None). Runs the existing list_chats.py helper. jobs (session id -> Job)
    names a background chat that has no prompt, and gives its folder when the helper has none."""
    cmd = [sys.executable, "-I", str(CHAT_HELPER), str(CLAUDE_PROJECTS), str(CHAT_CACHE)]
    try:
        proc = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                   stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"Chat list failed: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip()[-200:] or f"exit {proc.returncode}"
        return [], f"Chat list failed: {detail}"
    try:
        rows = json.loads(proc.stdout)
    except ValueError:
        return [], "Chat list was not valid JSON"
    if not isinstance(rows, list):
        return [], "Chat list was not a JSON array"
    jobs = jobs or {}
    chats = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("id") or "")
        job = jobs.get(cid)
        try:
            mtime, msgs = int(row.get("mtime") or 0), int(row.get("msgs") or 0)
        except (TypeError, ValueError):
            continue
        # A chat counts with a real prompt. With none, only a background job's record can list it, under its name.
        if not cid or (msgs < 1 and job is None):
            continue
        title = str(row.get("title") or "").strip() or (job.name.strip() if job else "")
        if not title or title.casefold() == SELF_TITLE.casefold():
            continue
        cwd = str(row.get("cwd") or "") or (job.cwd if job else "")
        chats.append(Chat(cid, title, mtime, msgs, cwd))
    return chats, None


class Agents(tuple):
    """What load_live returns: the (live, jobs, error) triple, plus `interactive` ({claude pid: session id} for each
    interactive claude, from the same `claude agents` call). A plain triple (a test's fake) reads as having none."""
    interactive: dict = {}


def load_live(run: Runner = subprocess.run) -> tuple:
    """Returns ({session id: Live} for running background sessions, {session id: Job} for every background
    record, error or None). --all includes the finished ones, so a stopped chat can be removed from the list.
    An interactive claude's row carries its pid and its CURRENT session id (it follows /clear and /resume)."""
    try:
        proc = run([claude_command(), "agents", "--json", "--all"], capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=30, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except FileNotFoundError:
        return {}, {}, CLAUDE_MISSING
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, {}, f"Live sessions unavailable: {exc}"
    if proc.returncode != 0:
        return {}, {}, "claude agents --json failed"
    try:
        rows = json.loads(proc.stdout)
    except ValueError:
        return {}, {}, "claude agents --json returned invalid JSON"
    live, jobs, interactive = {}, {}, {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("kind") == "interactive" and row.get("sessionId") and isinstance(row.get("pid"), int):
            interactive[row["pid"]] = str(row["sessionId"])
        if isinstance(row, dict) and row.get("kind") == "background" and row.get("sessionId"):
            sid = str(row["sessionId"])
            job = Job(str(row.get("id") or ""), str(row.get("status") or ""), str(row.get("state") or ""),
                      name=str(row.get("name") or ""), cwd=str(row.get("cwd") or ""))
            jobs[sid] = job
            if job.running:
                live[sid] = Live(job.short_id, job.status)
    result = Agents((live, jobs, None))
    result.interactive = interactive
    return result


def load_snapshot() -> Snapshot:
    agents = load_live()
    live, jobs, live_err = agents
    chats, chat_err = load_chats(jobs=jobs)  # the job records name the background chats with no prompt
    return Snapshot(chats=chats, live=live, jobs=jobs, errors=[e for e in (chat_err, live_err) if e],
                    chats_ok=chat_err is None, live_ok=live_err in (None, CLAUDE_MISSING),
                    interactive=dict(getattr(agents, "interactive", {})))


def load_overrides(path: Path = ASSIGN_FILE) -> tuple:
    """Returns (chat id -> project key, error or None). A missing file is simply empty."""
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return {}, "assign.json could not be read; ignoring it"
    return {str(k): str(v) for k, v in data.items()}, None


def save_overrides(overrides: dict, path: Path = ASSIGN_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
    os.replace(tmp, path)
