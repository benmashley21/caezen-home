"""Config files that key data to a project's folder path: Claude memory links, folder trust, background chats and
Windows Terminal profiles.

Each reader returns what it would change, so the plan can count it. Each writer replaces its file atomically and
adds an undo that puts back the bytes it found. A file that cannot be read is skipped with a warning, never guessed at.
"""
import json
import os
import re
from pathlib import Path

from caezen_move_paths import as_renames, clean, norm_key, same_or_under, suffix_under

TRUST_RECHECK_SECONDS = 2  # Claude Code can rewrite ~/.claude.json from memory while it runs; check again after this


def _read_json(path, warnings: list, label: str):
    path = Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warnings.append(f"{label} could not be read, so it was not updated ({exc})")
        return None


def _replace(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".caezen-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write(path, text: str, undo) -> None:
    """Replaces path with text. The undo puts back the old bytes, or removes the file if there was none."""
    path = Path(path)
    original = path.read_bytes() if path.exists() else None

    def restore():
        if original is None:
            if path.exists():
                path.unlink()
        else:
            _replace(path, original)

    undo.add(f"restore {path.name}", restore)
    _replace(path, text.encode("utf-8"))


def _dump(data, indent: int) -> str:
    return json.dumps(data, indent=indent, ensure_ascii=False) + "\n"


# ----- Claude memory links: claude-memory projects.json, values like {apps}/Name or ~/Name -----

def _memory_path(value: str, apps, home):
    if value.startswith("{apps}/"):
        return clean(str(apps) + "\\" + value[len("{apps}/"):].replace("/", "\\"))
    if value == "~" or value.startswith("~/"):
        return clean(str(home) + value[1:].replace("/", "\\"))
    return clean(value) if os.path.isabs(value) else None


def _memory_style(old_value: str, new_path: str, apps, home) -> str:
    """The new path written the way the old value was: {apps}/ or ~/ when it still sits under that folder."""
    if old_value.startswith("{apps}/") and same_or_under(new_path, apps):
        return "{apps}/" + suffix_under(new_path, apps).lstrip("\\").replace("\\", "/")
    if old_value.startswith("~") and same_or_under(new_path, home):
        return "~/" + suffix_under(new_path, home).lstrip("\\").replace("\\", "/")
    return new_path


def memory_apps_for(roots):
    """What {apps} means in claude-memory: roots.memory_apps (CAEZEN_HOME_MEMORY_APPS_DIR), else the Projects folder.
    Never the home folder or above it (it would swallow every ~ path); %USERPROFILE%\\Projects then."""
    apps = roots.memory_apps or roots.apps_root
    if same_or_under(roots.home, apps):
        return Path(roots.home) / "Projects"
    return apps


def memory_changes(roots, updates, warnings: list = None) -> list:
    """(name, old value, new value) for each memory link that points at a moved folder exactly."""
    data = _read_json(roots.memory_projects, warnings if warnings is not None else [], "Claude memory links")
    if not isinstance(data, dict):
        return []
    changes = []
    unresolved = not getattr(roots, "memory_apps_known", True)  # no Projects folder: {apps} means nothing here
    if unresolved and warnings is not None and any(isinstance(v, str) and v.startswith("{apps}/") for v in data.values()):
        warnings.append("claude-memory links that use {apps} weren't updated: choose a Projects folder in Settings.")
    for name, value in data.items():
        if not isinstance(value, str) or (unresolved and value.startswith("{apps}/")):
            continue
        memory_apps = memory_apps_for(roots)
        resolved = _memory_path(value, memory_apps, roots.home)
        for _, old, new in updates:
            if resolved and norm_key(resolved) == norm_key(old):
                changes.append((name, value, _memory_style(value, new, memory_apps, roots.home)))
                break
    return changes


def update_memory_links(roots, updates, undo) -> int:
    changes = memory_changes(roots, updates)
    if not changes:
        return 0
    data = json.loads(roots.memory_projects.read_text(encoding="utf-8"))
    for name, _, new_value in changes:
        data[name] = new_value
    atomic_write(roots.memory_projects, _dump(data, 2), undo)
    return len(changes)


# ----- folder trust: ~/.claude.json projects, keyed by forward-slash paths -----

def _fwd(path: str) -> str:
    return str(path).replace("\\", "/")


def _trust_pairs(projects: dict, renames) -> list:
    renames = as_renames(renames)
    pairs = []
    for key in projects:
        mapped = renames.map(key)
        if mapped != key:
            pairs.append((key, _fwd(mapped)))
    return pairs


def trust_changes(roots, renames, warnings: list = None) -> list:
    """(old key, new key) for each trust entry at or under a moved folder."""
    data = _read_json(roots.claude_config, warnings if warnings is not None else [], "Folder trust in ~/.claude.json")
    projects = data.get("projects") if isinstance(data, dict) else None
    return _trust_pairs(projects, renames) if isinstance(projects, dict) else []


_MISSING = object()  # a new key that held nothing before the move


def _rewrite_trust(roots, renames, undo, warnings: list) -> list:
    """Renames the trust keys in the file as it is now, then writes it atomically. The undo reverses only those
    keys, so anything Claude Code wrote to the file in the meantime survives."""
    data = _read_json(roots.claude_config, warnings, "Folder trust in ~/.claude.json")
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return []
    pairs = _trust_pairs(projects, renames)
    if not pairs:
        return []
    taken = []  # (old key, new key, the old entry, what the new key held or _MISSING)
    for old_key, new_key in pairs:
        moved = projects.pop(old_key)
        before = projects.get(new_key, _MISSING)
        merged = dict(moved) if isinstance(moved, dict) else {}
        if isinstance(before, dict):
            merged.update(before)  # where both exist, the new key's fields win
        projects[new_key] = merged
        taken.append((old_key, new_key, moved, before))
    _write_json(roots.claude_config, data)
    undo.add("put the folder trust back in ~/.claude.json", lambda: _put_trust_back(roots.claude_config, taken))
    return pairs


def _put_trust_back(path: Path, taken: list) -> None:
    data = _read_json(path, [], "Folder trust in ~/.claude.json")
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        raise OSError("~/.claude.json no longer has a projects map")
    for old_key, new_key, moved, before in reversed(taken):
        if before is _MISSING:
            projects.pop(new_key, None)
        else:
            projects[new_key] = before
        projects[old_key] = moved
    _write_json(path, data)


def _write_json(path: Path, data) -> None:
    _replace(Path(path), _dump(data, 2).encode("utf-8"))


def _trust_landed(roots, pairs: list) -> bool:
    data = _read_json(roots.claude_config, [], "Folder trust in ~/.claude.json")
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return False
    return all(old not in projects and new in projects for old, new in pairs)


def update_folder_trust(roots, renames, undo) -> list:
    """Moves the trust entries, then checks after a pause that Claude Code has not put the old keys back.
    Re-applies once if it has; returns warnings for anything that still does not stick."""
    warnings: list = []
    pairs = _rewrite_trust(roots, renames, undo, warnings)
    if not pairs:
        return warnings
    roots.sleep(TRUST_RECHECK_SECONDS)
    if _trust_landed(roots, pairs):
        return warnings
    warnings.append("Claude Code rewrote ~/.claude.json while the move ran, so folder trust was re-applied.")
    _rewrite_trust(roots, renames, undo, warnings)
    roots.sleep(TRUST_RECHECK_SECONDS)
    if not _trust_landed(roots, pairs):
        warnings.append("Folder trust did not stick after re-applying it. Check ~/.claude.json no longer lists the old folder.")
    return warnings


# ----- background chats: ~/.claude/jobs/*/state.json -----

def _state_files(roots) -> list:
    jobs = Path(roots.jobs_dir)
    return sorted(jobs.glob("*/state.json")) if jobs.is_dir() else []


def _touches(data: dict, renames, matches) -> bool:
    for field in ("cwd", "originCwd"):
        value = data.get(field)
        if isinstance(value, str) and any(same_or_under(value, old) for old, _ in renames):
            return True
    link = data.get("linkScanPath")
    return isinstance(link, str) and any(same_or_under(link, m.src) for m in matches)


def background_files(roots, renames, matches, warnings: list = None) -> list:
    """The background chat records that point at a moved folder or at a chat history that is being moved."""
    warnings = warnings if warnings is not None else []
    found = []
    for path in _state_files(roots):
        data = _read_json(path, warnings, f"Background chat {path.parent.name}")
        if isinstance(data, dict) and _touches(data, renames, matches):
            found.append(path)
    return found


def _offset(old_value, entry):
    """The read offset moved to the same place in the rewritten transcript: the bytes after it stay the same."""
    if entry is None or old_value is None:
        return old_value
    try:
        old_offset = int(old_value)
    except (TypeError, ValueError):
        return old_value
    old_size, new_size, _ = entry
    new_offset = max(0, min(new_size, new_size - (old_size - old_offset)))
    return str(new_offset) if isinstance(old_value, str) else new_offset


def update_background_chats(roots, renames, matches, sizes: dict, undo) -> int:
    count = 0
    renames = as_renames(renames)
    for path in background_files(roots, renames, matches):
        data = _read_json(path, [], f"Background chat {path.parent.name}")
        changed = False
        for field in ("cwd", "originCwd"):
            value = data.get(field)
            if isinstance(value, str) and renames.map(value) != value:
                data[field] = renames.map(value)
                changed = True
        link = data.get("linkScanPath")
        if isinstance(link, str):
            for m in matches:
                if same_or_under(link, m.src):
                    data["linkScanOffset"] = _offset(data.get("linkScanOffset"), sizes.get(norm_key(link)))
                    data["linkScanPath"] = clean(m.dst) + suffix_under(link, m.src)
                    changed = True
                    break
        if changed:
            atomic_write(path, _dump(data, 2), undo)
            count += 1
    return count


# ----- Windows Terminal profiles: startingDirectory, which may use %USERPROFILE% -----

def _profile_items(data) -> list:
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if isinstance(profiles, list):
        return profiles
    if not isinstance(profiles, dict):
        return []
    items = profiles.get("list")
    found = [profiles["defaults"]] if isinstance(profiles.get("defaults"), dict) else []
    return found + (items if isinstance(items, list) else [])


def _terminal_moves(data, renames, home) -> list:
    """(profile, new startingDirectory) for each profile whose folder moved. Keeps %USERPROFILE% when it had it."""
    moves = []
    renames = as_renames(renames)
    for profile in _profile_items(data):
        if not isinstance(profile, dict) or not isinstance(profile.get("startingDirectory"), str):
            continue
        start = profile["startingDirectory"]
        expanded = re.sub(r"%USERPROFILE%", lambda _m: str(home), start, flags=re.IGNORECASE)
        mapped = renames.map(expanded)
        if mapped == expanded:
            continue
        if re.match(r"%USERPROFILE%", start, re.IGNORECASE) and same_or_under(mapped, home):
            moves.append((profile, "%USERPROFILE%" + suffix_under(mapped, home)))
        else:
            moves.append((profile, mapped))
    return moves


def terminal_changes(roots, renames, warnings: list = None) -> list:
    data = _read_json(roots.wt_settings, warnings if warnings is not None else [], "Windows Terminal settings")
    return [(p.get("name"), p.get("startingDirectory"), new) for p, new in _terminal_moves(data, renames, roots.home)]


def update_terminal_profiles(roots, renames, undo) -> tuple:
    """(profiles changed, warnings). A settings file that is not plain JSON is left alone."""
    warnings: list = []
    data = _read_json(roots.wt_settings, warnings, "Windows Terminal settings")
    if not isinstance(data, dict):
        return 0, warnings
    moves = _terminal_moves(data, renames, roots.home)
    for profile, new_value in moves:
        profile["startingDirectory"] = new_value
    if moves:
        atomic_write(roots.wt_settings, _dump(data, 4), undo)
    return len(moves), warnings
