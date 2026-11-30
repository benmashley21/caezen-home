"""Read-only view of Claude Code's skills for Caezen Home.

A skill is a folder holding a SKILL.md whose frontmatter has name, description and optional invocation flags.
Skills come from five places: ~/.claude/skills (yours, apart from the synced subtree), ~/.claude/skills/synced
(from claude.ai), each enabled plugin install's skills folder, ~/.claude/plugins/synced (plugins from claude.ai)
and <project>/.claude/skills. Nothing here writes to them. Claude Code's built-in skills are not on disk, so they
are not listed.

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


def _card(folder: Path, prefix: str, **values) -> dict:
    """prefix is "plugin:" for a namespaced skill, or "" for one run as /name."""
    card = {"name": folder.name, "invoke": "", "description": "", "invocation": "both", "plugin": "",
            "path": str(folder / SKILL_FILE)}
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
        return _card(folder, prefix, error=BAD_FILE)
    if parsed is None:
        return _card(folder, prefix)
    fields, extra, _ = parsed
    return _card(
        folder, prefix, name=fields.get("name", "").strip() or folder.name,
        description=" ".join([fields.get("description", ""), *extra.get("description", [])]).strip(),
        invocation=_invocation(fields),
    )


def scan_skills(folder, prefix: str = "", skip=()) -> list:
    """Every skill in a folder's visible sub-folders, sorted by name. skip is folder names to leave out."""
    found = (_skill_from_folder(d, prefix) for d in _subdirs(Path(folder)) if d.name not in skip)
    return sorted((card for card in found if card is not None), key=lambda card: card["name"].lower())


def your_skills(home) -> list:
    return scan_skills(skills_dir(home), skip={"synced"})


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
        for card in scan_skills(folder, f"{plugin}:"):
            card["plugin"] = plugin
            if card["path"] not in known:
                group.append(card)
    return [{"plugin": name, "skills": skills} for name, skills in sorted(groups.items()) if skills]


def project_skill_cards(path: str) -> list:
    return scan_skills(project_folder(path)) if path else []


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


def skill_file_path(path, folders):
    """The resolved path when path is a SKILL.md inside one of folders, else None."""
    if not isinstance(path, str) or not path.strip():
        return None
    try:
        target = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if target.name.lower() != SKILL_FILE.lower() or not target.is_file():
        return None
    for folder in folders:
        try:
            base = Path(folder).resolve()
        except (OSError, RuntimeError):
            continue
        if target.is_relative_to(base):
            return target
    return None
