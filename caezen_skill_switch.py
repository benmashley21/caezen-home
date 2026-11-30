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
to ~/.claude/caezen/backups/skills first, and the new one is written atomically (a temp file, then os.replace).
"""
import json
import os
import shutil
from pathlib import Path

from caezen_agent_write import _backup_path

OVERRIDE_VALUES = ("on", "name-only", "user-invocable-only", "off")
PARTLY = {"name-only": "Partly on (name only)", "user-invocable-only": "Partly on (you only)"}
LOCKED_NOTE = "Set in this project's .claude/settings.json"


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
    text = raw.decode("utf-8-sig", errors="replace")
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


def _write_atomic(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _update(path: Path, home, backup_name: str, mutate) -> None:
    """Re-reads path, applies mutate to the fresh object, backs the old file up and writes it. No change, no write."""
    data = _read_object(path, home)
    before = json.dumps(data, ensure_ascii=False)
    mutate(data)
    if json.dumps(data, ensure_ascii=False) == before:
        return
    if path.exists():
        shutil.copy2(path, _backup_path(_backup_dir(home), backup_name))
    _write_atomic(path, data)


def _block(data: dict, key: str, path: Path, home) -> dict:
    block = data.get(key)
    if block is None:
        block = data[key] = {}
    if not isinstance(block, dict):
        raise SwitchError(f"Couldn't change it: {key} in {_shown(path, home)} isn't an object")
    return block


def set_skill(home, name: str, on: bool, project_path=None) -> dict:
    """Turns a skill on (its entry is removed) or off. Yours go in the user settings, a project's in its local
    settings. Returns the card's new state fields. Refused for a project skill set in the committed settings.json."""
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

    _update(path, home, "project-settings.local.json" if project_path else "user-settings.json", mutate)
    return skill_display(effective_overrides(home, project_path), name)


def set_plugin(home, plugin_id: str, on: bool) -> dict:
    """Writes enabledPlugins[plugin_id] in the user settings. Returns the plugin's new state fields."""
    path = user_settings(home)

    def mutate(data: dict):
        _block(data, "enabledPlugins", path, home)[plugin_id] = on

    _update(path, home, "user-settings.json", mutate)
    return plugin_display(on)
