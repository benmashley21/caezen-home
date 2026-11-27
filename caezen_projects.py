"""Project management for Caezen Home: add, edit, archive, and folder suggestions.

ProjectStore writes projects.json atomically (temp file, then os.replace). The first write of
each session first copies the file to projects.json.bak. Rows stay as raw dicts so fields this
module does not know about survive a round trip. Keys are slugs of the name, fixed at creation.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from caezen_data import PROJECTS_FILE, load_projects
from caezen_sync_scope import SHARE_FIRST, sharing_changes
from caezen_tree import TreeError, check_parent, descendants

log = logging.getLogger("caezen_projects")
AUTO_FOLDER_NAME = "Projects"  # the automatic projects folder, under the home folder, when it exists
MEMORY_APPS_ENV = "CAEZEN_HOME_MEMORY_APPS_DIR"  # what {apps} means in a claude-memory repo (optional)
CLAUDE_CONFIG = Path.home() / ".claude.json"
NAME_MAX = 60
KEYWORD_MAX = 40
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
EDITABLE = ("name", "path", "color", "keywords", "parent", "local_only")
FILE_ATTRIBUTE_HIDDEN = 0x2
FOLDER_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAME = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$", re.IGNORECASE)
GIT_TIMEOUT = 30
GIT_QUIET = {  # a GUI app has no console, so keep git from flashing one up
    "capture_output": True, "text": True, "timeout": GIT_TIMEOUT, "check": False,
    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    "stdin": subprocess.DEVNULL,  # never the app's own: after a terminal tab ends it can be a closed handle (WinError 6)
}


class ProjectError(Exception):
    """A change was refused; the message is user-facing."""


def norm_folder(path: str) -> str:
    return str(path).strip().strip('"').replace("/", "\\").rstrip("\\").casefold()


def slugify(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "project"
    key, n = base, 2
    while key in taken:
        key = f"{base}-{n}"
        n += 1
    return key


def clean_keywords(value) -> list:
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        raise ProjectError("Keywords must be a comma-separated list of words.")
    out = []
    for item in items:
        if not isinstance(item, str):
            raise ProjectError("Keywords must be words.")
        word = " ".join(item.split())[:KEYWORD_MAX]
        if word and word.casefold() not in {w.casefold() for w in out}:
            out.append(word)
    return out


def clean_folder_name(value) -> str:
    """Drop characters Windows forbids, then trailing dots and spaces. Refuse what cannot be used."""
    name = FOLDER_INVALID.sub("", str(value or "")).strip().rstrip(". ")
    if not name:
        raise ProjectError("Give the folder a name.")
    if RESERVED_NAME.match(name.split(".")[0]):
        raise ProjectError(f"{name} is a reserved Windows name, so pick another folder name.")
    return name


def _clean_new_path(value) -> str:
    path = str(value or "").strip().strip('"')
    target = Path(path)
    if not path or not target.is_absolute() or not target.name:
        raise ProjectError("Choose a location for the new folder.")
    if clean_folder_name(target.name) != target.name:
        raise ProjectError("That folder name can't be used on Windows.")
    if target.exists():
        raise ProjectError(f"A folder called {target.name} already exists there. Pick another name, or use it as an existing folder.")
    if not target.parent.is_dir():
        raise ProjectError(f"Location not found: {target.parent}")
    return path


def is_git_repo(path, which=shutil.which, run=subprocess.run) -> bool:
    git = which("git")
    if not git or not Path(path).is_dir():
        return False
    try:
        done = run([git, "-C", str(path), "rev-parse", "--is-inside-work-tree"], **GIT_QUIET)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and done.stdout.strip() == "true"


def _git_init(git: str, folder: str, run) -> None:
    try:
        done = run([git, "init", "-b", "main"], cwd=str(folder), **GIT_QUIET)
    except subprocess.TimeoutExpired as exc:
        raise ProjectError("Git took too long to create the repository.") from exc
    except OSError as exc:
        raise ProjectError(f"Couldn't run Git: {exc}") from exc
    if done.returncode != 0:
        raise ProjectError(f"Couldn't create the Git repository: {(done.stderr or '').strip() or 'git init failed'}")


def _remove_if_empty(folder: str) -> None:
    try:
        Path(folder).rmdir()  # only ever removes an empty folder
    except OSError as exc:
        log.warning("left %s in place after a failed add: %s", folder, exc)


def mark_trusted(config: Path, folder: str) -> bool:
    """Set hasTrustDialogAccepted for folder in Claude Code's config. Never creates the file."""
    config = Path(config)
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("not marking %s as trusted: %s could not be read (%s)", folder, config, exc)
        return False
    projects = data.get("projects") if isinstance(data, dict) else None
    key = Path(folder).as_posix()
    if not isinstance(projects, dict) or not isinstance(projects.get(key, {}), dict):
        log.warning("not marking %s as trusted: %s has no usable projects map", folder, config)
        return False
    projects.setdefault(key, {})["hasTrustDialogAccepted"] = True
    tmp = config.with_name(config.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, config)
    except OSError as exc:
        log.warning("not marking %s as trusted: %s could not be written (%s)", folder, config, exc)
        return False
    return True


def is_trusted(config: Path, folder: str) -> bool:
    """True when Claude Code's config marks folder trusted. A missing or unreadable config is not trusted."""
    try:
        data = json.loads(Path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return False
    wanted = Path(folder).as_posix().casefold()
    row = next((v for k, v in projects.items() if str(k).casefold() == wanted), None)
    return isinstance(row, dict) and row.get("hasTrustDialogAccepted") is True


def ensure_trusted(config: Path, folder: str, home: Path) -> bool:
    """Marks folder trusted, so a chat there does not ask. Returns True when it is trusted afterwards.

    The home folder is never marked: Claude Code does not keep trust for it. Nothing is written when the folder
    is already trusted. The written flag is read back, so a rewrite by Claude Code that drops it is logged.
    """
    if not folder or norm_folder(folder) == norm_folder(str(home)):
        return False
    if is_trusted(config, folder):
        return True
    if not mark_trusted(config, folder):
        return False
    if not is_trusted(config, folder):
        log.warning("folder trust for %s did not stick in %s", folder, config)
        return False
    return True


def _clean_field(field: str, value):
    if field == "name":
        name = " ".join(str(value or "").split())
        if not name:
            raise ProjectError("Give the project a name.")
        if len(name) > NAME_MAX:
            raise ProjectError(f"Keep the name under {NAME_MAX} characters.")
        return name
    if field == "path":
        path = str(value or "").strip().strip('"')
        if not path:
            return ""  # no folder: a group
        if not Path(path).is_dir():
            raise ProjectError(f"Folder not found: {path}")
        return path
    if field == "parent":
        return str(value or "").strip()
    if field == "local_only":
        if not isinstance(value, bool):
            raise ProjectError("Share with my other computers is on or off.")
        return value
    if field == "color":
        colour = str(value or "").strip()
        if not HEX_COLOUR.match(colour):
            raise ProjectError("Pick a colour, or type a hex code like #0062cc.")
        return colour.lower()
    return clean_keywords(value)


def _ensure_folder_free(rows: list, path: str, own_key: str | None) -> None:
    if not path:  # groups have no folder, so they never clash
        return
    for row in rows:
        if row["key"] != own_key and row.get("path") and norm_folder(row["path"]) == norm_folder(path):
            raise ProjectError(f"That folder already belongs to {row['name']}.")


def _parents(rows: list) -> dict:
    return {r["key"]: str(r.get("parent") or "") for r in rows}


def _check_parent(rows: list, key: str, parent: str) -> None:
    try:
        check_parent(_parents(rows), {r["key"] for r in rows if r.get("misc")}, key, parent)
    except TreeError as exc:
        raise ProjectError(str(exc)) from exc


def _place(rows: list, row: dict, parent: str) -> None:
    """Puts row after the whole block of its last sibling; with no siblings, under its parent, or before Misc."""
    rows[:] = [r for r in rows if r is not row]
    siblings = [r["key"] for r in rows if str(r.get("parent") or "") == parent and not r.get("misc")]
    if siblings:
        inside = descendants(_parents(rows), siblings[-1]) | {siblings[-1]}
        at = max(i for i, r in enumerate(rows) if r["key"] in inside) + 1
    elif parent:
        at = next(i for i, r in enumerate(rows) if r["key"] == parent) + 1
    else:
        at = next((i for i, r in enumerate(rows) if r.get("misc")), len(rows))
    rows.insert(at, row)


def automatic_folder(home=None) -> Path:
    """The projects folder when none is chosen: %USERPROFILE%\\Projects if it exists, else the home folder itself."""
    home = Path(home) if home is not None else Path.home()
    auto = home / AUTO_FOLDER_NAME
    return auto if auto.is_dir() else home


def is_home_or_above(path, home=None) -> bool:
    """True when path is the home folder or a folder above it (C:\\Users, C:\\): too wide to be a projects folder."""
    home = os.path.normcase(os.path.normpath(str(home if home is not None else Path.home())))
    folder = os.path.normcase(os.path.normpath(str(path)))
    return home == folder or home.startswith(folder.rstrip("\\/") + os.sep)


def custom_folder(settings=None, home=None):
    """The Projects folder setting as a Path when it is an absolute path to an existing folder that is not the home
    folder or above it, else None (unset)."""
    custom = (settings or {}).get("projects_folder")
    if isinstance(custom, str) and custom.strip():
        path = Path(custom)
        if path.is_absolute() and path.drive and path.is_dir() and not is_home_or_above(path, home):
            return path
    return None


def memory_apps_override(environ=None):
    """The folder named by CAEZEN_HOME_MEMORY_APPS_DIR as a Path when it is an absolute path, else None. It need not
    exist, so a fresh computer still maps {apps} to it and back."""
    value = (environ if environ is not None else os.environ).get(MEMORY_APPS_ENV, "").strip()
    path = Path(value) if value else None
    return path if path is not None and path.is_absolute() and path.drive else None


def folder_configured(settings=None, home=None) -> bool:
    """True when the Projects folder is known: the setting names an existing folder, or %USERPROFILE%\\Projects exists.
    When it is not, the projects folder falls back to the home folder, and anything that would treat that as a
    place to look in or write to (folder suggestions, project sync, claude-memory {apps} links) stays out."""
    home = Path(home) if home is not None else Path.home()
    return custom_folder(settings, home) is not None or (home / AUTO_FOLDER_NAME).is_dir()


def projects_folder(settings=None, home=None) -> Path:
    """Where projects live on this computer: the Projects folder setting when it names an existing folder, else the
    automatic folder. `settings` is the settings dict (load_settings); read live, so a change needs no restart."""
    return custom_folder(settings, home) or automatic_folder(home)


def suggestions(apps_root: Path, projects: list) -> list:
    """Immediate subfolders of apps_root that no project uses. Hidden and dot folders are skipped."""
    if not Path(apps_root).is_dir():
        return []
    taken = {norm_folder(p.path) for p in projects}
    found = []
    for child in Path(apps_root).iterdir():
        if child.name.startswith(".") or not child.is_dir():
            continue
        if getattr(child.stat(), "st_file_attributes", 0) & FILE_ATTRIBUTE_HIDDEN:
            continue
        if norm_folder(str(child)) in taken:
            continue
        found.append({"name": child.name, "path": str(child)})
    return sorted(found, key=lambda s: s["name"].casefold())


class ProjectStore:
    def __init__(self, path: Path = PROJECTS_FILE, *, claude_config: Path = None,
                 which=shutil.which, run=subprocess.run):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._backed_up = False
        self._claude_config = Path(claude_config) if claude_config else None  # None: leave trust alone
        self._which = which
        self._run = run

    @property
    def claude_config(self) -> Path | None:
        """Claude Code's config, where folder trust is kept; None when this session leaves trust alone."""
        return self._claude_config

    def rows_as_projects(self) -> list:
        return load_projects(self.path)

    def wants_git(self, path, create_folder, init_git) -> bool:
        """True when add() would run git init: asked for, there is a folder, and it is not already a repo."""
        return bool(path) and bool(init_git) and (bool(create_folder) or not is_git_repo(path, self._which, self._run))

    def add(self, name, path, color, keywords, create_folder=False, init_git=False, parent="") -> dict:
        row = {
            "key": "", "name": _clean_field("name", name),
            "path": _clean_new_path(path) if create_folder else _clean_field("path", path),
            "color": _clean_field("color", color), "keywords": _clean_field("keywords", keywords),
            "archived": False,
        }
        parent = _clean_field("parent", parent)
        with self._lock:
            rows = self._read()
            _check_parent(rows, "", parent)
            _ensure_folder_free(rows, row["path"], None)
            git = self._git_for_init(row["path"], create_folder, init_git)
            row["key"] = slugify(row["name"], {r["key"] for r in rows})
            if parent:
                row["parent"] = parent
            _place(rows, row, parent)
            if create_folder:
                try:
                    Path(row["path"]).mkdir()
                except OSError as exc:
                    raise ProjectError(f"Couldn't create the folder: {exc}") from exc
            try:
                if git:
                    _git_init(git, row["path"], self._run)
                self._write(rows)
            except Exception:
                if create_folder:
                    _remove_if_empty(row["path"])
                raise
        if self._claude_config is not None and row["path"]:
            mark_trusted(self._claude_config, row["path"])
        return row

    def edit(self, key: str, fields: dict) -> dict:
        if not isinstance(fields, dict):
            raise ProjectError("Those fields were not understood.")
        unknown = sorted(set(fields) - set(EDITABLE))
        if unknown:
            raise ProjectError(f"Unknown field: {unknown[0]}")
        cleaned = {f: _clean_field(f, v) for f, v in fields.items()}
        with self._lock:
            rows = self._read()
            row = self._find(rows, key)
            if "path" in cleaned:
                if not cleaned["path"] and row.get("misc"):
                    raise ProjectError("Misc needs a folder, so it can't become a group.")
                _ensure_folder_free(rows, cleaned["path"], key)
            parent = cleaned.pop("parent", None)
            if parent is not None:
                _check_parent(rows, key, parent)
            local_only = cleaned.pop("local_only", None)
            if local_only:
                if row.get("misc"):
                    raise ProjectError("Misc is always shared, so it can't be kept on this computer only.")
                if (row.get("parent") if parent is None else parent):
                    raise ProjectError("A sub-project follows the project above it. Change it there.")
            moved = parent is not None and parent != str(row.get("parent") or "")
            if moved and sharing_changes(rows, key, parent, local_only):
                raise ProjectError(SHARE_FIRST)
            row.update(cleaned)
            if local_only is not None:  # absent means shared, so turning it back on removes the field
                if local_only:
                    row["local_only"] = True
                else:
                    row.pop("local_only", None)
            if parent is not None:
                if parent:
                    row["parent"] = parent
                else:
                    row.pop("parent", None)
            if moved:
                _place(rows, row, parent)
            self._write(rows)
        return row

    def set_archived(self, key: str, archived: bool) -> dict:
        with self._lock:
            rows = self._read()
            row = self._find(rows, key)
            if archived and row.get("misc"):
                raise ProjectError("Misc can't be archived.")
            row["archived"] = bool(archived)
            self._write(rows)
        return row

    def reorder(self, key: str, before: str | None) -> None:
        """Moves key among its siblings: before the sibling named, or to the end of them when before is None.

        Only the order of rows changes. A project's parent and fields never do, and its sub-projects move with it.
        Misc never moves, and nothing crosses into another parent: that is a move, through Edit → Inside.
        """
        before = before or None
        with self._lock:
            rows = self._read()
            row = self._find(rows, key)
            if row.get("misc"):
                raise ProjectError("Misc stays last, so it can't be reordered.")
            if before == key:
                return
            parent = str(row.get("parent") or "")
            if before is not None:
                target = self._find(rows, before)
                if target.get("misc") or str(target.get("parent") or "") != parent:
                    raise ProjectError("Reorder within the same level only. To move a project under another, use Edit → Inside.")
            parents = _parents(rows)
            block = descendants(parents, key) | {key}
            moving = [r for r in rows if r["key"] in block]
            rest = [r for r in rows if r["key"] not in block]
            if before is not None:
                at = next(i for i, r in enumerate(rest) if r["key"] == before)
            else:
                siblings = [r["key"] for r in rest if str(r.get("parent") or "") == parent and not r.get("misc")]
                if not siblings:
                    return  # no other siblings, so there is nowhere to move to
                last = siblings[-1]
                inside = descendants(parents, last) | {last}
                at = max(i for i, r in enumerate(rest) if r["key"] in inside) + 1
            rows[:] = rest[:at] + moving + rest[at:]
            self._write(rows)

    # ----- file handling (callers hold the lock) -----

    def _git_for_init(self, path: str, create_folder, init_git):
        """The git executable when add() must run git init, None when it must not. Refuses if git is missing."""
        if not self.wants_git(path, create_folder, init_git):
            return None
        git = self._which("git")
        if not git:
            raise ProjectError("Git isn't installed or isn't on PATH, so nothing was added.")
        return git

    def _find(self, rows: list, key: str) -> dict:
        row = next((r for r in rows if r["key"] == key), None)
        if row is None:
            raise ProjectError("Couldn't find that project. Try Refresh.")
        return row

    def _read(self) -> list:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectError(f"projects.json is invalid: {exc}") from exc
        if not isinstance(rows, list) or not all(isinstance(r, dict) and "key" in r for r in rows):
            raise ProjectError("projects.json is invalid: expected a list of projects")
        return rows

    def _write(self, rows: list) -> None:
        if not self._backed_up and self.path.exists():
            shutil.copyfile(self.path, self.path.with_name(self.path.name + ".bak"))
        self._backed_up = True
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
