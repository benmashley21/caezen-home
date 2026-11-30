"""Read-only view of Claude Code's skills for Caezen Home.

A skill is a folder holding a SKILL.md whose frontmatter has name, description and optional invocation flags.
Skills come from five places: ~/.claude/skills (yours, apart from the synced subtree), ~/.claude/skills/synced
(from claude.ai), each installed plugin's skills folder, ~/.claude/plugins/synced (plugins from claude.ai)
and <project>/.claude/skills. Claude Code lists slash-command files beside skills, so the top-level *.md files of
~/.claude/commands, each plugin's commands folder and <project>/.claude/commands are read too, as cards with
kind "command" (sub-folders are ignored; none exist on the machine this was checked on). Nothing here writes to
any of them (caezen_skill_switch does the switching). Claude Code's built-in skills are not on disk, so they are not listed.

Synced plugins: a folder is named after its plugin, with "~g2", "~g3" for later generations of the same plugin
(.claude-plugin/plugin.json holds the real name). Only the highest generation of each plugin is shown. The
.meta.json beside each folder only says "available", and .last-complete-round names a sync round rather than a
plugin, so neither picks a generation. A plugin that is also installed locally is shown once, from the local install.
"""
import os
import re
from pathlib import Path

from caezen_agents import AgentFormatError, _json_dict, parse_frontmatter
from caezen_skill_switch import effective_overrides, enabled_plugins, plugin_display, plugin_note, skill_display

SKILL_FILE = "SKILL.md"
GENERATION = re.compile(r"~g(\d+)$")
FLAGS_OFF = {"false", "no", "0"}
FLAGS_ON = {"true", "yes", "1"}
BAD_FILE = "Couldn't read this skill's details."
READ_MAX = 64 * 1024  # the frontmatter and the first lines are all the page needs; a huge file is not read whole


def _read_head(path) -> str:
    """The first 64 KB of a SKILL.md or command file as text."""
    with open(path, "rb") as handle:
        return handle.read(READ_MAX).decode("utf-8-sig", errors="replace")


def skills_dir(home) -> Path:
    return Path(home) / ".claude" / "skills"


def project_folder(path) -> Path:
    return Path(path) / ".claude" / "skills"


def _subdirs(folder: Path) -> list:
    """The visible (not dot-named) folders directly inside a folder, sorted. A missing folder has none."""
    try:
        return sorted(p for p in folder.iterdir() if not p.name.startswith(".") and p.is_dir())
    except OSError:
        return []


def _invocation(fields: dict) -> str:
    """both, claude (the model only), you (slash command only) or none (neither can use it)."""
    claude_only = fields.get("user-invocable", "").strip().lower() in FLAGS_OFF
    you_only = fields.get("disable-model-invocation", "").strip().lower() in FLAGS_ON
    return "none" if claude_only and you_only else "claude" if claude_only else "you" if you_only else "both"


def _card(path: Path, name: str, prefix: str, **values) -> dict:
    """prefix is "plugin:" for a namespaced skill, or "" for one run as /name. kind is skill or command."""
    card = {"name": name, "invoke": "", "description": "", "invocation": "both", "plugin": "", "kind": "skill",
            "path": str(path)}
    card.update(values)
    card["invoke"] = f"{prefix}{card['name']}" if prefix else f"/{card['name']}"
    return card


def _skill_from_folder(folder: Path, prefix: str):
    """The card for one skill folder, or None when it has no SKILL.md."""
    path = folder / SKILL_FILE
    if not path.is_file():
        return None
    try:
        parsed = parse_frontmatter(_read_head(path))
    except (OSError, AgentFormatError):
        return _card(path, folder.name, prefix, error=BAD_FILE)
    if parsed is None:
        return _card(path, folder.name, prefix)
    fields, extra, _ = parsed
    return _card(
        path, fields.get("name", "").strip() or folder.name, prefix,
        description=" ".join([fields.get("description", ""), *extra.get("description", [])]).strip(),
        invocation=_invocation(fields),
    )


def scan_skills(folder, prefix: str = "", skip=()) -> list:
    """Every skill in a folder's visible sub-folders, sorted by name. skip is folder names to leave out."""
    skip = {name.lower() for name in skip}
    found = (_skill_from_folder(d, prefix) for d in _subdirs(Path(folder)) if d.name.lower() not in skip)
    return sorted((card for card in found if card is not None), key=lambda card: card["name"].lower())


def _first_line(body: str) -> str:
    for line in body.splitlines():
        line = line.strip().lstrip("#").strip()
        if line and set(line) - set("-=*_ "):  # a line of only dashes or the like is a rule, not text
            return line
    return ""


def _command_from_file(path: Path, prefix: str) -> dict:
    """The card for one slash-command file. Its name is the file name; the description is the frontmatter
    description, else the first non-empty line of the text. A command whose frontmatter does not parse is treated
    as all body, since a command file need not have frontmatter at all."""
    try:
        text = _read_head(path)
    except OSError:
        return _card(path, path.stem, prefix, kind="command", error=BAD_FILE)
    try:
        parsed = parse_frontmatter(text)
    except AgentFormatError:
        parsed = None
    fields, extra, body = parsed if parsed is not None else ({}, {}, text)
    description = " ".join([fields.get("description", ""), *extra.get("description", [])]).strip()
    model_off = fields.get("disable-model-invocation", "").strip().lower() in FLAGS_ON  # a command is always yours to run
    return _card(path, path.stem, prefix, kind="command", description=description or _first_line(body),
                 invocation="you" if model_off else "both")


def _command_files(folder: Path) -> list:
    try:
        return [p for p in folder.iterdir() if p.suffix.lower() == ".md" and not p.name.startswith(".") and p.is_file()]
    except OSError:
        return []


def scan_commands(folder, prefix: str = "") -> list:
    """Every top-level *.md file in a commands folder, sorted by name. Sub-folders are ignored."""
    files = _command_files(Path(folder))
    return sorted((_command_from_file(p, prefix) for p in files), key=lambda card: card["name"].lower())


def _both(skills: list, commands: list) -> list:
    return sorted(skills + commands, key=lambda card: (card["name"].lower(), card["kind"] != "skill"))


def commands_dir(home) -> Path:
    return Path(home) / ".claude" / "commands"


def your_skills(home) -> list:
    return _both(scan_skills(skills_dir(home), skip={"synced"}), scan_commands(commands_dir(home)))


def claude_ai_skills(home) -> list:
    """Skills synced from claude.ai: ~/.claude/skills/synced/<bucket>/<skill>. A skill in two buckets shows once."""
    seen, out = set(), []
    for bucket in _subdirs(skills_dir(home) / "synced"):
        for card in scan_skills(bucket, "anthropic-skills:"):
            if card["invoke"] not in seen:
                seen.add(card["invoke"])
                out.append(card)
    return sorted(out, key=lambda card: card["name"].lower())


def synced_plugins(home) -> list:
    """(plugin name, folder) for the newest generation of each plugin synced from claude.ai."""
    best = {}
    for bucket in _subdirs(Path(home) / ".claude" / "plugins" / "synced"):
        for folder in _subdirs(bucket):
            name = _json_dict(folder / ".claude-plugin" / "plugin.json").get("name")
            name = name.strip() if isinstance(name, str) and name.strip() else GENERATION.sub("", folder.name)
            match = GENERATION.search(folder.name)
            rank = (int(match.group(1)) if match else 1, folder.name)
            if name not in best or rank > best[name][0]:
                best[name] = (rank, folder)
    return sorted((name, folder) for name, (_, folder) in best.items())


def _meta_required(folder: Path) -> bool:
    """Whether the .meta.json beside a synced plugin's folder marks it as required by the organisation."""
    meta = _json_dict(folder.with_name(folder.name + ".meta.json"))
    return str(meta.get("installation_preference", "")).strip().lower() == "required" or meta.get("required") is True


def installed_plugins(home) -> list:
    """(id, name, install folder) for each install in installed_plugins.json, switched on or not."""
    installed = _json_dict(Path(home) / ".claude" / "plugins" / "installed_plugins.json").get("plugins")
    out = []
    for key, installs in (installed.items() if isinstance(installed, dict) else ()):
        for install in installs if isinstance(installs, list) else ():
            path = install.get("installPath") if isinstance(install, dict) else None
            if isinstance(path, str) and path:
                out.append((key, key.split("@")[0], Path(path)))
    return out


def plugin_sources(home) -> list:
    """[{id, name, folder, on, required}] for every plugin read, folder being its skills folder. An installed plugin is
    on only when enabledPlugins says true. A synced plugin ("<name>@synced") is on unless that says false, and is read
    only when the plugin is not installed and on; an installed plugin that is off gives way to its synced copy."""
    enabled = enabled_plugins(home)
    synced = synced_plugins(home)
    synced_names = {name for name, _ in synced}
    out, live = [], set()
    for key, name, root in installed_plugins(home):
        on = enabled.get(key) is True
        if not on and name in synced_names:
            continue
        if on:
            live.add(name)
        out.append({"id": key, "name": name, "folder": root / "skills", "on": on, "required": False})
    for name, folder in synced:
        if name not in live:
            key = f"{name}@synced"
            out.append({"id": key, "name": name, "folder": folder / "skills", "on": enabled.get(key) is not False,
                        "required": _meta_required(folder)})
    return out


def plugin_skill_folders(home) -> list:
    """(plugin name, skills folder) for every plugin read; see plugin_sources."""
    return [(p["name"], p["folder"]) for p in plugin_sources(home)]


def plugin_skills(home, projects=()) -> list:
    """[{plugin, id, on, required, note, skills}] sorted by plugin, only for plugins that have skills. on is the user
    setting; note says where a project's own settings files say the opposite."""
    groups = {}
    for source in plugin_sources(home):
        group = groups.setdefault(source["id"], {"plugin": source["name"], "id": source["id"], "on": source["on"],
                                                 "required": source["required"], "skills": [],
                                                 "note": plugin_note(source["id"], source["on"], projects)})
        known = {card["path"] for card in group["skills"]}
        folder, name = source["folder"], source["name"]
        for card in _both(scan_skills(folder, f"{name}:"), scan_commands(folder.parent / "commands", f"{name}:")):
            card["plugin"] = name
            card.update(plugin_display(source["on"]))
            if card["path"] not in known:
                group["skills"].append(card)
    return sorted((g for g in groups.values() if g["skills"]), key=lambda g: (g["plugin"], g["id"]))


def with_state(cards: list, overrides: dict) -> list:
    """Adds the on/off fields to the cards of your skills or a project's: a command has no switch."""
    for card in cards:
        if card["kind"] == "command":
            card.update(state="on", state_label="On", switch="command", note="Command files can't be switched off here")
        else:
            card.update(skill_display(overrides, card["name"]))
    return cards


def project_skill_cards(path: str, home=None) -> list:
    """A project's skills. With home, each card also carries its on/off state (user, then project, then local settings)."""
    if not path:
        return []
    cards = _both(scan_skills(project_folder(path)), scan_commands(Path(path) / ".claude" / "commands"))
    return cards if home is None else with_state(cards, effective_overrides(home, path))


def count_project_skills(path: str) -> int:
    """How many cards project_skill_cards would give, without opening any file (this runs on every data poll)."""
    if not path:
        return 0
    skills = sum(1 for d in _subdirs(project_folder(path)) if (d / SKILL_FILE).is_file())
    return skills + len(_command_files(Path(path) / ".claude" / "commands"))


def collect(home, projects) -> dict:
    """The Skills page. Archived projects and projects without a folder are left out."""
    project_cards = []
    for project in projects:
        if not project.path or project.archived:
            continue
        skills = project_skill_cards(project.path, home)
        if skills:
            project_cards.append({"key": project.key, "name": project.name, "color": project.color, "skills": skills})
    claude_ai = claude_ai_skills(home)
    for card in claude_ai:  # synced because they are on there, and managed there
        card.update(state="on", state_label="On", switch="claude_ai", note="Managed on claude.ai")
    return {"yours": with_state(your_skills(home), effective_overrides(home)), "projects": project_cards,
            "claude_ai": claude_ai, "plugins": plugin_skills(home, projects)}


def skill_folders(home, projects, plugins=None) -> list:
    """Every folder the app reads skills from. Open is allowed only inside these. plugins is the result of
    plugin_skill_folders, when the caller already has it."""
    plugins = plugin_skill_folders(home) if plugins is None else plugins
    folders = [skills_dir(home)]
    folders += [bucket for bucket in _subdirs(skills_dir(home) / "synced")]
    folders += [project_folder(p.path) for p in projects if p.path]
    folders += [folder for _, folder in plugins]
    return folders


def command_folders(home, projects, plugins=None) -> list:
    """Every folder the app reads slash-command files from."""
    plugins = plugin_skill_folders(home) if plugins is None else plugins
    folders = [commands_dir(home)]
    folders += [Path(p.path) / ".claude" / "commands" for p in projects if p.path]
    folders += [folder.parent / "commands" for _, folder in plugins]
    return folders


def _lexical(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _holds(file: str, folder: str) -> bool:
    """Whether file sits directly in folder, or in one of its sub-folders when the name is SKILL.md (a skill folder
    holds <skill>/SKILL.md, a commands folder holds <name>.md)."""
    parent = os.path.dirname(file)
    if os.path.basename(file).lower() == SKILL_FILE.lower():
        return os.path.dirname(parent) == folder
    return parent == folder


def skill_file_path(path, folders, commands=()):
    """The resolved path when path is a SKILL.md at <folder>/<skill>/SKILL.md for one of folders, or a top-level .md
    file in one of the commands folders, else None.

    The file must exist and be a file. It is accepted when its resolved location is inside a resolved folder, or
    when the path as written is inside the folder as written: a skill folder that is a link or junction to
    somewhere else still opens, as does a home whose .claude folder is a junction. A path with a .. part, a
    \\\\ prefix (UNC or \\\\?\\ forms) or a NUL is refused."""
    if not isinstance(path, str) or not path.strip() or "\0" in path or path.startswith("\\\\"):
        return None
    if ".." in Path(path).parts:
        return None
    try:
        target = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if not target.is_file():
        return None
    if target.name.lower() == SKILL_FILE.lower():
        allowed = folders
    elif target.suffix.lower() == ".md":
        allowed = commands
    else:
        return None
    written = _lexical(path)
    for folder in allowed:
        try:
            resolved = _lexical(Path(folder).resolve())
        except (OSError, RuntimeError):
            resolved = None
        if (resolved and _holds(_lexical(target), resolved)) or _holds(written, _lexical(folder)):
            return target
    return None
