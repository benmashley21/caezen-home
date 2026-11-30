"""Read-only view of Claude Code's skills for Caezen Home.

A skill is a folder holding a SKILL.md whose frontmatter has name, description and optional invocation flags.
Skills come from five places: ~/.claude/skills (yours, apart from the synced subtree), ~/.claude/skills/synced
(from claude.ai), each enabled plugin install's skills folder, ~/.claude/plugins/synced (plugins from claude.ai)
and <project>/.claude/skills. Claude Code lists slash-command files beside skills, so the top-level *.md files of
~/.claude/commands, each plugin's commands folder and <project>/.claude/commands are read too, as cards with
kind "command" (sub-folders are ignored; none exist on the machine this was checked on). Nothing here writes to
any of them. Claude Code's built-in skills are not on disk, so they are not listed.

Synced plugins: a folder is named after its plugin, with "~g2", "~g3" for later generations of the same plugin
(.claude-plugin/plugin.json holds the real name). Only the highest generation of each plugin is shown. The
.meta.json beside each folder only says "available", and .last-complete-round names a sync round rather than a
plugin, so neither picks a generation. A plugin that is also installed locally is shown once, from the local install.
"""
import re
from pathlib import Path

from caezen_agents import AgentFormatError, _json_dict, _read_text, parse_frontmatter, plugin_installs

SKILL_FILE = "SKILL.md"
GENERATION = re.compile(r"~g(\d+)$")
FLAGS_OFF = {"false", "no", "0"}
FLAGS_ON = {"true", "yes", "1"}
BAD_FILE = "Couldn't read this skill's details."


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
        parsed = parse_frontmatter(_read_text(path))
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
    found = (_skill_from_folder(d, prefix) for d in _subdirs(Path(folder)) if d.name not in skip)
    return sorted((card for card in found if card is not None), key=lambda card: card["name"].lower())


def _first_line(body: str) -> str:
    for line in body.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return ""


def _command_from_file(path: Path, prefix: str) -> dict:
    """The card for one slash-command file. Its name is the file name; the description is the frontmatter
    description, else the first non-empty line of the text."""
    try:
        text = _read_text(path)
        parsed = parse_frontmatter(text)
    except (OSError, AgentFormatError):
        return _card(path, path.stem, prefix, kind="command", error=BAD_FILE)
    fields, extra, body = parsed if parsed is not None else ({}, {}, text)
    description = " ".join([fields.get("description", ""), *extra.get("description", [])]).strip()
    model_off = fields.get("disable-model-invocation", "").strip().lower() in FLAGS_ON  # a command is always yours to run
    return _card(path, path.stem, prefix, kind="command", description=description or _first_line(body),
                 invocation="you" if model_off else "both")


def scan_commands(folder, prefix: str = "") -> list:
    """Every top-level *.md file in a commands folder, sorted by name. Sub-folders are ignored."""
    try:
        files = [p for p in Path(folder).iterdir() if p.suffix.lower() == ".md" and not p.name.startswith(".") and p.is_file()]
    except OSError:
        return []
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


def plugin_skill_folders(home) -> list:
    """(plugin name, skills folder) for every plugin read: installed ones first, then synced ones whose plugin is
    not already installed."""
    out = [(name, root / "skills") for name, root in plugin_installs(home)]
    have = {name for name, _ in out}
    return out + [(name, folder / "skills") for name, folder in synced_plugins(home) if name not in have]


def plugin_skills(home) -> list:
    """[{plugin, skills}] sorted by plugin, only for plugins that have skills."""
    groups = {}
    for plugin, folder in plugin_skill_folders(home):
        group = groups.setdefault(plugin, [])
        known = {card["path"] for card in group}
        for card in _both(scan_skills(folder, f"{plugin}:"), scan_commands(folder.parent / "commands", f"{plugin}:")):
            card["plugin"] = plugin
            if card["path"] not in known:
                group.append(card)
    return [{"plugin": name, "skills": skills} for name, skills in sorted(groups.items()) if skills]


def project_skill_cards(path: str) -> list:
    if not path:
        return []
    return _both(scan_skills(project_folder(path)), scan_commands(Path(path) / ".claude" / "commands"))


def count_project_skills(path: str) -> int:
    return len(project_skill_cards(path))


def collect(home, projects) -> dict:
    """The Skills page. Archived projects and projects without a folder are left out."""
    project_cards = []
    for project in projects:
        if not project.path or project.archived:
            continue
        skills = project_skill_cards(project.path)
        if skills:
            project_cards.append({"key": project.key, "name": project.name, "color": project.color, "skills": skills})
    return {"yours": your_skills(home), "projects": project_cards, "claude_ai": claude_ai_skills(home),
            "plugins": plugin_skills(home)}


def skill_folders(home, projects) -> list:
    """Every folder the app reads skills from. Open is allowed only inside these."""
    folders = [skills_dir(home)]
    folders += [project_folder(p.path) for p in projects if p.path]
    folders += [folder for _, folder in plugin_skill_folders(home)]
    return folders


def command_folders(home, projects) -> list:
    """Every folder the app reads slash-command files from."""
    folders = [commands_dir(home)]
    folders += [Path(p.path) / ".claude" / "commands" for p in projects if p.path]
    folders += [folder.parent / "commands" for _, folder in plugin_skill_folders(home)]
    return folders


def skill_file_path(path, folders, commands=()):
    """The resolved path when path is a SKILL.md inside one of folders, or a .md file inside one of the commands
    folders, else None."""
    if not isinstance(path, str) or not path.strip():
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
    for folder in allowed:
        try:
            base = Path(folder).resolve()
        except (OSError, RuntimeError):
            continue
        if target.is_relative_to(base):
            return target
    return None
