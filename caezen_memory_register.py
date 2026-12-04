"""Registers a new project in the claude-memory repo and links its Claude memory folder to it.

claude-memory/projects.json maps a folder name to a project path ({apps}/Name, ~/Name or an absolute path), and each
project's ~/.claude/projects/<key>/memory is a junction to claude-memory/<name>. Caezen Home keeps those paths right when
it moves a project (caezen_move_config); this does the same for a project that is new. The linking follows link.ps1:
nothing is deleted before it has been copied into the repo folder. Every problem is a warning, never an error.
"""
import filecmp
import logging
import re
import shutil
from pathlib import Path

from caezen_memory import encode
from caezen_move_config import _dump, _memory_path, _memory_style, _read_json, atomic_write, memory_apps_for
from caezen_move_paths import Undo, junction_target, long_path, make_junction, norm_key, same_or_under

log = logging.getLogger("caezen_app")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _entries(roots, warnings: list):
    """claude-memory's projects.json as a dict, or None when the repo is not there or cannot be read."""
    if not Path(roots.memory_projects).is_file():
        return None
    data = _read_json(roots.memory_projects, warnings, "Claude memory links")
    return data if isinstance(data, dict) else None


def _resolved(roots, value):
    if not isinstance(value, str) or (value.startswith("{apps}/") and not getattr(roots, "memory_apps_known", True)):
        return None
    return _memory_path(value, memory_apps_for(roots), roots.home)


def _name_for(data: dict, roots, path: str):
    """The folder name whose entry resolves to path, or None."""
    for name, value in data.items():
        resolved = _resolved(roots, value)
        if resolved and norm_key(resolved) == norm_key(path):
            return name
    return None


def _base_name(project_name: str) -> str:
    words = re.split(r"[^A-Za-z0-9]+", project_name)
    name = "".join(w[0].upper() + w[1:] for w in words if w) or "Project"
    return name + "-Project" if name.upper() in RESERVED else name  # Windows cannot make a folder called CON


def _unique(data: dict, roots, wanted: str) -> str:
    taken = {k.lower() for k in data}
    repo = Path(roots.memory_projects).parent
    name, n = wanted, 1
    while name.lower() in taken or (repo / name).exists():
        n += 1
        name = f"{wanted}-{n}"
    return name


def _entry_value(roots, path: str, warnings: list):
    """The path as written in projects.json: {apps}/..., else ~/..., else absolute. None when it cannot be written."""
    apps = memory_apps_for(roots)
    known = getattr(roots, "memory_apps_known", True)
    if known and same_or_under(path, apps):
        return _memory_style("{apps}/", path, apps, roots.home)
    if same_or_under(path, roots.home):
        return _memory_style("~", path, apps, roots.home)
    if not known:
        warnings.append("memory not registered: choose a Projects folder in Settings first.")
        return None
    return str(path)


def _apps_unresolvable(data: dict, roots) -> bool:
    """True when no Projects folder is chosen and projects.json has {apps} entries that cannot be matched, so a project
    looking unregistered may well be registered already."""
    return not getattr(roots, "memory_apps_known", True) and any(
        isinstance(v, str) and v.startswith("{apps}/") for v in data.values())


NOT_KNOWN = "memory not registered: choose a Projects folder in Settings first (claude-memory has {apps} entries)."


def _linked_folder(data: dict, roots, path: str):
    """The existing entry whose repo folder this project's memory junction already points at, or None."""
    target = _link_target(Path(roots.claude_projects) / encode(path) / "memory")
    repo = Path(roots.memory_projects).parent
    if target is None or norm_key(Path(target).parent) != norm_key(repo):
        return None
    return next((k for k in data if k.lower() == Path(target).name.lower()), None)


def is_registered(roots, path: str) -> bool:
    data = _entries(roots, [])
    return data is not None and _name_for(data, roots, path) is not None


def register_project(roots, name: str, path: str, parent_path, warnings: list):
    """Adds the project to claude-memory's projects.json unless a value already points at its folder.
    Returns the folder name (new or existing), or None when nothing applies."""
    if not path:
        return None
    data = _entries(roots, warnings)
    if data is None:
        return None
    linked = _linked_folder(data, roots, path)
    if linked:
        return linked  # already linked to an existing entry, whatever its spelling: leave it alone
    found = _name_for(data, roots, path)
    if found:
        return found
    if _apps_unresolvable(data, roots):
        warnings.append(NOT_KNOWN)
        return None
    value = _entry_value(roots, path, warnings)
    if value is None:
        return None
    wanted = _base_name(name)
    parent = _name_for(data, roots, parent_path) if parent_path else None
    if parent and not parent.startswith("_"):
        wanted = f"{parent}-{wanted}"
    chosen = _unique(data, roots, wanted)
    data[chosen] = value
    atomic_write(roots.memory_projects, _dump(data, 2), Undo())
    return chosen


# ----- the junction, as link.ps1 makes it -----

def _link_target(link: Path):
    """Where a junction or link points, or None when link is not one."""
    try:
        return junction_target(link)
    except OSError:
        return None


def _free_local(dst: Path, item: Path) -> Path:
    """<stem>.local<ext>, or .local-2, .local-3 ... when that name is taken: nothing in the repo folder is overwritten."""
    n = 1
    while True:
        tag = ".local" if n == 1 else f".local-{n}"
        candidate = dst / f"{item.stem}{tag}{item.suffix}"
        if not candidate.exists():
            return candidate
        n += 1


def _merge(src: Path, dst: Path, warnings: list) -> None:
    """Copies src into dst without overwriting: a different file already there is kept and the local one is saved
    as <stem>.local<ext>, except MEMORY.md, where the repo copy wins."""
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir()):
        target = dst / item.name
        if item.is_dir():
            _merge(item, target, warnings)
        elif not target.exists():
            shutil.copy2(item, target)
        elif not filecmp.cmp(item, target, shallow=False):
            if item.name == "MEMORY.md":
                warnings.append("memory MEMORY.md differs from the one in claude-memory; the claude-memory copy was kept.")
                continue
            local = _free_local(dst, item)
            shutil.copy2(item, local)
            warnings.append(f"memory {item.name} differs from claude-memory; the local copy was saved as {local.name}.")


def _has_links(folder: Path) -> bool:
    return any(_link_target(p) is not None for p in folder.rglob("*"))


def link_memory(roots, folder_name: str, path: str, warnings: list) -> None:
    """Makes ~/.claude/projects/<key>/memory a junction to claude-memory/<folder_name>."""
    repo = Path(roots.memory_projects).parent / folder_name
    Path(long_path(repo)).mkdir(parents=True, exist_ok=True)
    memory = Path(roots.claude_projects) / encode(path) / "memory"
    target = _link_target(memory)
    if target is not None:
        if norm_key(target) != norm_key(repo):
            warnings.append(f"memory for {path} is already linked to {target}; left alone.")
        return
    if memory.is_dir():
        if _has_links(memory):
            warnings.append(f"memory for {path} holds links, so it was left as it is.")
            return
        _merge(Path(long_path(memory)), Path(long_path(repo)), warnings)
        shutil.rmtree(long_path(memory))  # everything in it is in the repo folder now
    elif memory.exists():
        warnings.append(f"memory for {path} is a file, not a folder; left alone.")
        return
    memory.parent.mkdir(parents=True, exist_ok=True)
    make_junction(memory, repo)


def register_memory(roots, name: str, path: str, parent_path=None) -> tuple:
    """Registers a project in claude-memory and links its memory folder. Returns (folder name or None, warnings).
    Never raises: a failure comes back as a warning."""
    warnings: list = []
    if not path or norm_key(path) == norm_key(roots.home):
        return None, warnings  # a group has no folder, and the home folder is not a project to link
    try:
        folder = register_project(roots, name, path, parent_path, warnings)
        if folder:
            link_memory(roots, folder, path, warnings)
        return folder, warnings
    except Exception as exc:
        return None, warnings + [f"memory not linked: {exc}"]


def _depth(project, by_key: dict) -> int:
    depth, seen = 0, {project.key}
    while project.parent in by_key and project.parent not in seen:
        project = by_key[project.parent]
        seen.add(project.key)
        depth += 1
    return depth


def _linked(roots, folder: str, path: str) -> bool:
    target = _link_target(Path(roots.claude_projects) / encode(path) / "memory")
    return target is not None and norm_key(target) == norm_key(Path(roots.memory_projects).parent / folder)


def register_missing(roots, projects) -> list:
    """For start-up: each active project with a folder gets a claude-memory entry (parents first, so a sub-project gets
    the prefix) and a memory link here. A project another computer registered is only linked. Returns
    (name, folder, warnings) for each one that needed work; one failing never stops the rest."""
    done, blocked_logged = [], False
    by_key = {p.key: p for p in projects}
    for p in sorted(projects, key=lambda p: _depth(p, by_key)):
        if not p.path or p.archived or p.misc or not Path(p.path).is_dir() or norm_key(p.path) == norm_key(roots.home):
            continue
        try:
            data = _entries(roots, [])
            existing = _name_for(data, roots, p.path) if data is not None else None
            if existing and _linked(roots, existing, p.path):
                continue
            if data is not None:
                if _linked_folder(data, roots, p.path):
                    continue  # its junction already points at an entry, whatever the spelling
                if not existing and _apps_unresolvable(data, roots):
                    if not blocked_logged:
                        log.warning("memory at start: %s", NOT_KNOWN)
                        blocked_logged = True
                    continue
            parent = by_key.get(p.parent)
            folder, warnings = register_memory(roots, p.name, p.path, parent.path if parent and parent.path else None)
        except Exception as exc:
            log.exception("memory at start: %s failed", p.name)
            folder, warnings = None, [f"memory not linked: {exc}"]
        if folder or warnings:
            done.append((p.name, folder, warnings))
    return done
