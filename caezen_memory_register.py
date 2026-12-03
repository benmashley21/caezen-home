"""Registers a new project in the claude-memory repo and links its Claude memory folder to it.

claude-memory/projects.json maps a folder name to a project path ({apps}/Name, ~/Name or an absolute path), and each
project's ~/.claude/projects/<key>/memory is a junction to claude-memory/<name>. Caezen Home keeps those paths right when
it moves a project (caezen_move_config); this does the same for a project that is new. The linking follows link.ps1:
nothing is deleted before it has been copied into the repo folder. Every problem is a warning, never an error.
"""
import filecmp
import re
import shutil
from pathlib import Path

from caezen_memory import encode
from caezen_move_config import _dump, _memory_path, _memory_style, _read_json, atomic_write, memory_apps_for
from caezen_move_paths import Undo, junction_target, make_junction, norm_key, same_or_under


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
    return "".join(w[0].upper() + w[1:] for w in words if w) or "Project"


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
    found = _name_for(data, roots, path)
    if found:
        return found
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
            local = dst / f"{item.stem}.local{item.suffix}"
            shutil.copy2(item, local)
            warnings.append(f"memory {item.name} differs from claude-memory; the local copy was saved as {local.name}.")


def _has_links(folder: Path) -> bool:
    return any(_link_target(p) is not None for p in folder.rglob("*"))


def link_memory(roots, folder_name: str, path: str, warnings: list) -> None:
    """Makes ~/.claude/projects/<key>/memory a junction to claude-memory/<folder_name>."""
    repo = Path(roots.memory_projects).parent / folder_name
    repo.mkdir(parents=True, exist_ok=True)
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
        _merge(memory, repo, warnings)
        shutil.rmtree(memory)  # everything in it is in the repo folder now
    elif memory.exists():
        warnings.append(f"memory for {path} is a file, not a folder; left alone.")
        return
    memory.parent.mkdir(parents=True, exist_ok=True)
    make_junction(memory, repo)


def register_memory(roots, name: str, path: str, parent_path=None) -> tuple:
    """Registers a project in claude-memory and links its memory folder. Returns (folder name or None, warnings).
    Never raises: a failure comes back as a warning."""
    warnings: list = []
    try:
        folder = register_project(roots, name, path, parent_path, warnings)
        if folder:
            link_memory(roots, folder, path, warnings)
        return folder, warnings
    except Exception as exc:
        return None, warnings + [f"memory not linked: {exc}"]


def register_missing(roots, projects) -> list:
    """For start-up: registers each active project with a folder that has no claude-memory entry. Returns
    (name, folder, warnings) for each one handled."""
    done = []
    paths = {p.key: p.path for p in projects}
    for p in projects:
        if not p.path or p.archived or is_registered(roots, p.path):
            continue
        folder, warnings = register_memory(roots, p.name, p.path, paths.get(p.parent) or None)
        if folder or warnings:
            done.append((p.name, folder, warnings))
    return done
