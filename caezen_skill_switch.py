"""Turns Claude Code skills and plugins on and off for Caezen Home, using only the controls Claude Code documents.

A personal or project skill is switched with the "skillOverrides" object in a settings file: the key is the skill's
name and the value is "on", "name-only", "user-invocable-only" or "off" (a skill with no entry is on). Yours go in
~/.claude/settings.json, a project's in <project>/.claude/settings.local.json (Claude Code's own git-ignored file).
What a project skill shows is the user file, then the project's settings.json, then settings.local.json, the later
file winning per skill. A value that comes from the project's committed settings.json is shown but never edited.
A plugin's skills can only be switched with the plugin: "enabledPlugins" in ~/.claude/settings.json, key
"<name>@<marketplace>", or "<name>@synced" for a plugin synced from claude.ai.

Every write re-reads the file first and changes only the one key, so anything Claude Code wrote since the page loaded
is kept, as are the other keys and their order. A file that is not valid JSON is never written. The old file is copied
to ~/.claude/caezen/backups/skills first, and the new one is written atomically (a unique temp file in the same
folder, then os.replace). Bridge calls run on separate threads, so one lock covers each read, change, backup and write.
A write normalises the file's formatting: 2-space indent and LF line endings, whatever the file used before.

Plugin ids: "<name>@<marketplace>" for an installed plugin, and "<name>@synced" for one synced from claude.ai, which is
the key Claude Code documents for it (https://code.claude.com/docs/en/plugins/loading.md: `claude plugin disable
<name>@synced` writes "<name>@synced": false).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from caezen_agent_write import _backup_path
from caezen_git import GIT_TIMEOUT, QUIET

OVERRIDE_VALUES = ("on", "name-only", "user-invocable-only", "off")
PARTLY = {"name-only": "Partly on (name only)", "user-invocable-only": "Partly on (you only)"}
LOCKED_NOTE = "Set in this project's .claude/settings.json"
LOCAL_FILE = ".claude/settings.local.json"
REPLACE_TRIES = 5
REPLACE_WAIT = 0.1  # seconds between tries when another program holds the file
_LOCK = threading.RLock()


class SwitchError(Exception):
    """A change was refused before anything was written; the message is user-facing."""


def user_settings(home) -> Path:
    return Path(home) / ".claude" / "settings.json"


def project_settings(project_path, local: bool = False) -> Path:
    return Path(project_path) / ".claude" / ("settings.local.json" if local else "settings.json")


def _backup_dir(home) -> Path:
    return Path(home) / ".claude" / "caezen" / "backups" / "skills"


def _shown(path: Path, home) -> str:
    """The path as the message shows it: ~/.claude/settings.json for the user's file."""
    try:
        return "~/" + path.relative_to(Path(home)).as_posix()
    except ValueError:
        return path.as_posix()


def _read_object(path: Path, home) -> dict:
    """The JSON object in path; {} when the file is missing or empty. Refused when it is not valid JSON."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise SwitchError(f"Couldn't change it: {_shown(path, home)} can't be read ({exc.strerror or exc})")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SwitchError(f"Couldn't change it: {_shown(path, home)} isn't valid UTF-8") from None
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        raise SwitchError(f"Couldn't change it: {_shown(path, home)} isn't valid JSON") from None
    if not isinstance(data, dict):
        raise SwitchError(f"Couldn't change it: {_shown(path, home)} isn't a JSON object")
    return data


def _lenient(path: Path) -> dict:
    """The JSON object in path for display; {} when it can't be read."""
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _overrides_in(path: Path) -> dict:
    block = _lenient(path).get("skillOverrides")
    if not isinstance(block, dict):
        return {}
    return {k: v for k, v in block.items() if isinstance(k, str) and v in OVERRIDE_VALUES}


def effective_overrides(home, project_path=None) -> dict:
    """{skill name: (value, source)} with source "user", "project" or "local"; later files win per skill."""
    out = {name: (value, "user") for name, value in _overrides_in(user_settings(home)).items()}
    if project_path:
        for local in (False, True):
            for name, value in _overrides_in(project_settings(project_path, local)).items():
                out[name] = (value, "local" if local else "project")
    return out


def enabled_plugins(home) -> dict:
    block = _lenient(user_settings(home)).get("enabledPlugins")
    return block if isinstance(block, dict) else {}


def skill_display(overrides: dict, name: str) -> dict:
    """The state fields a skill card carries: state (on, partial or off), label, switch (own or locked), note."""
    value, source = overrides.get(name, ("on", "user"))
    state = "off" if value == "off" else "partial" if value in PARTLY else "on"
    label = {"on": "On", "partial": PARTLY.get(value, "On"), "off": "Off"}[state]
    locked = source == "project"
    return {"state": state, "state_label": label, "switch": "locked" if locked else "own",
            "note": LOCKED_NOTE if locked else ""}


def plugin_display(on: bool) -> dict:
    return {"state": "on" if on else "off", "state_label": "On" if on else "Off", "switch": "plugin",
            "note": "Follows the plugin"}


# ----- writes -----


def _write_atomic(path: Path, data: dict, home) -> None:
    """Writes data to a unique temp file beside path, then replaces path with it, trying again a few times while
    another program holds the file. The temp file never outlives the call."""
    text = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            handle.write(text)
        for attempt in range(REPLACE_TRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == REPLACE_TRIES - 1:
                    raise
                time.sleep(REPLACE_WAIT)
    except OSError:
        raise SwitchError(f"Couldn't change it: {_shown(path, home)} is in use or read-only. Try again in a moment.") from None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _update(path: Path, home, backup_name: str, mutate) -> bool:
    """Re-reads path, applies mutate to the fresh object, backs the old file up once and writes it. No change, no
    write. Returns whether the file was created by this call."""
    with _LOCK:
        data = _read_object(path, home)
        before = json.dumps(data, ensure_ascii=False)
        mutate(data)
        if json.dumps(data, ensure_ascii=False) == before:
            return False
        existed = path.exists()
        if existed:
            shutil.copy2(path, _backup_path(_backup_dir(home), backup_name))
        _write_atomic(path, data, home)
        return not existed


def _ensure_ignored(project_path) -> bool:
    """Makes sure git ignores the project's settings.local.json, adding it to .gitignore when it does not. Only a git
    project is touched. Without git to ask, the line is added unless it is already there. Returns whether it added it."""
    root = Path(project_path)
    if not (root / ".git").exists():
        return False
    try:
        if subprocess.run(["git", "check-ignore", "-q", LOCAL_FILE], cwd=root, timeout=GIT_TIMEOUT, **QUIET).returncode == 0:
            return False
    except (OSError, subprocess.SubprocessError):
        pass
    ignore = root / ".gitignore"
    try:
        raw = ignore.read_bytes() if ignore.exists() else b""
        if LOCAL_FILE in raw.decode("utf-8", errors="replace").splitlines():
            return False
        eol = b"\r\n" if b"\r\n" in raw else b"\n"
        with open(ignore, "ab") as handle:
            handle.write((eol if raw and not raw.endswith(b"\n") else b"") + LOCAL_FILE.encode("utf-8") + eol)
    except OSError:
        return False
    return True


def _block(data: dict, key: str, path: Path, home) -> dict:
    block = data.get(key)
    if block is None:
        block = data[key] = {}
    if not isinstance(block, dict):
        raise SwitchError(f"Couldn't change it: {key} in {_shown(path, home)} isn't an object")
    return block


def _folder_tag(project_path) -> str:
    """The project's folder name made safe for a backup file name."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(project_path).name).strip(".-")[:40] or "project"


def set_skill(home, name: str, on: bool, project_path=None) -> dict:
    """Turns a skill on (its entry is removed) or off. Yours go in the user settings, a project's in its local
    settings (created when missing, and added to the project's .gitignore if git would not ignore it). Returns the
    card's new state fields, plus gitignore_added. Refused for a project skill set in the committed settings.json."""
    with _LOCK:
        if project_path:
            value, source = effective_overrides(home, project_path).get(name, ("on", "user"))
            if source == "project":
                raise SwitchError(f"{LOCKED_NOTE}, so it can't be changed here.")
        path = project_settings(project_path, True) if project_path else user_settings(home)
        # A project switched on must stay on when the user file has it partly or fully off: its own entry says "on".
        below = _overrides_in(user_settings(home)).get(name, "on") if project_path else "on"

        def mutate(data: dict):
            block = _block(data, "skillOverrides", path, home)
            if on and below != "on":
                block[name] = "on"
            elif on:
                block.pop(name, None)
            else:
                block[name] = "off"
            if not block:
                data.pop("skillOverrides", None)

        backup = f"{_folder_tag(project_path)}-settings.local.json" if project_path else "user-settings.json"
        created = _update(path, home, backup, mutate)
        added = _ensure_ignored(project_path) if project_path and created else False
        return {**skill_display(effective_overrides(home, project_path), name), "gitignore_added": added}


def set_plugin(home, plugin_id: str, on: bool) -> dict:
    """Writes enabledPlugins[plugin_id] in the user settings. Returns the plugin's new state fields."""
    path = user_settings(home)

    def mutate(data: dict):
        _block(data, "enabledPlugins", path, home)[plugin_id] = on

    _update(path, home, "user-settings.json", mutate)
    return plugin_display(on)


def plugin_note(plugin_id: str, user_on: bool, projects) -> str:
    """"On in A, B and 2 more" / "Off in A" when projects' own settings files say the opposite of the user setting
    for this plugin (a project's enabledPlugins win, key by key; settings.local.json after settings.json)."""
    names = []
    for project in projects:
        if not project.path or project.archived:
            continue
        value = None
        for local in (False, True):
            block = _lenient(project_settings(project.path, local)).get("enabledPlugins")
            if isinstance(block, dict) and isinstance(block.get(plugin_id), bool):
                value = block[plugin_id]
        if value is not None and value != user_on:
            names.append((project.name, value))
    if not names:
        return ""
    shown = ", ".join(n for n, _ in names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
    return f"{'On' if names[0][1] else 'Off'} in {shown}"
