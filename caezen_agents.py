"""Read-only view of Claude Code's agents for Caezen Home.

An agent is a Markdown file whose frontmatter has name, description, model, effort and tools. Agents live in
~/.claude/agents (global), in <project>/.claude/agents (per project) and in the agents folder of each enabled
plugin. Nothing here writes to them. The model ladder comes from ~/.claude/scripts/set-tier.ps1, the script that
sets each global agent's model, so the drift check compares a file with the tier it should follow.
"""
import hashlib
import json
import re
from pathlib import Path

BODY_MAX = 200 * 1024
BLOCK_MARKS = {">", "|", ">-", "|-", ">+", "|+"}
FENCE = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.DOTALL | re.MULTILINE)
LADDER_LINE = re.compile(r"^\$Ladder\s*=\s*@\((.*?)\)", re.MULTILINE)
ROLES_BLOCK = re.compile(r"\$Roles\s*=\s*\[ordered\]@\{(.*?)^\s*\}", re.MULTILINE | re.DOTALL)
ROLE_LINE = re.compile(r'"([^"]+)"\s*=\s*(\d+)')
QUOTED = re.compile(r'"([^"]+)"')


class AgentFormatError(ValueError):
    """An agent file whose frontmatter cannot be read. The message is shown on the agent's card."""


def _read_text(path) -> str:
    return Path(path).read_bytes().decode("utf-8-sig", errors="replace")


def _json_dict(path) -> dict:
    try:
        data = json.loads(_read_text(path))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_frontmatter(text: str):
    """(fields, extra, body) for a file with a frontmatter block, or None when it has none.

    fields maps each key to its value on the key's own line. extra maps a key to the indented lines under it,
    which hold folded text or a YAML list."""
    if not text.startswith("---"):
        return None
    match = FENCE.match(text)
    if match is None:
        raise AgentFormatError("The frontmatter has no closing --- line.")
    fields, extra = {}, {}
    key = None
    for raw in match.group(1).replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if raw[0] in " \t":
            if key is not None:
                extra.setdefault(key, []).append(line)
            continue
        key = None
        name, sep, value = raw.partition(":")
        if not sep or not name.strip():
            continue
        key = name.strip()
        value = value.strip()
        fields[key] = "" if value in BLOCK_MARKS else _unquote(value)
        extra.setdefault(key, [])
    return fields, extra, text[match.end():]


def _tools(fields: dict, extra: dict):
    """The tool names, or None when the agent does not list any (Claude Code then gives it all tools)."""
    inline = fields.get("tools", "").strip()
    items = inline.strip("[]").split(",") if inline else [
        line[2:] if line.startswith("- ") else line for line in extra.get("tools", [])
    ]
    names = [_unquote(item.strip()) for item in items if item.strip()]
    return names or None


def _card(path, name: str, **values) -> dict:
    card = {"name": name, "description": "", "model": None, "effort": None, "tools": None, "path": str(path),
            "body": "", "expected_model": None, "drift": False, "overrides_global": False, "stamp": ""}
    card.update(values)
    return card


def file_stamp(path) -> str:
    """A SHA-256 of the file's bytes. The editor sends it back so a save can refuse a file changed since the page read it."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def _agent_from_file(path: Path):
    """The card for one Markdown file, or None when it has no frontmatter (so it is not an agent)."""
    card = _parsed_card(path)
    if card is not None:
        card["stamp"] = file_stamp(path)
    return card


def _parsed_card(path: Path):
    try:
        text = _read_text(path)
    except OSError as exc:
        return _card(path, path.stem, error=f"Couldn't read the file: {exc.strerror or exc}")
    try:
        parsed = parse_frontmatter(text)
    except AgentFormatError as exc:
        return _card(path, path.stem, error=str(exc), body=text.strip()[:BODY_MAX])
    if parsed is None:
        return None
    fields, extra, body = parsed
    name = fields.get("name", "").strip()
    card = _card(
        path, name or path.stem,
        description=" ".join([fields.get("description", ""), *extra.get("description", [])]).strip(),
        model=fields.get("model", "").strip() or None,
        effort=fields.get("effort", "").strip() or None,
        tools=_tools(fields, extra),
        body=body.strip()[:BODY_MAX],
    )
    if not name:
        card["error"] = "No name in the frontmatter."
    return card


def scan_agents(folder) -> list:
    """Every agent under a folder (recursively), sorted by name. A missing folder has none."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    try:
        files = sorted(folder.rglob("*.md"))
    except OSError:
        return []
    cards = [card for card in (_agent_from_file(p) for p in files if p.is_file()) if card is not None]
    return sorted(cards, key=lambda card: card["name"].lower())


def parse_tier(script) -> tuple:
    """(ladder, roles) from set-tier.ps1: the ladder top to bottom, and each role's rungs below the lead."""
    try:
        text = _read_text(script)
    except OSError:
        return [], {}
    ladder_match, roles_match = LADDER_LINE.search(text), ROLES_BLOCK.search(text)
    if not ladder_match or not roles_match:
        return [], {}
    ladder = [name.lower() for name in QUOTED.findall(ladder_match.group(1))]
    roles = {name: int(rungs) for name, rungs in ROLE_LINE.findall(roles_match.group(1))}
    return ladder, roles


def lead_model(settings) -> str:
    """The top-level model in settings.json, as written. Empty when unset or unreadable."""
    value = _json_dict(settings).get("model")
    return value.strip() if isinstance(value, str) else ""


def normalise_lead(raw: str, ladder: list) -> str:
    """Maps a full model id such as claude-opus-5-5 to its ladder name, as set-tier.ps1 does."""
    low = raw.lower()
    for name in ladder:
        if name in low:
            return name
    return raw


def expected_model(ladder: list, lead: str, rungs: int):
    """The model a role should use: rungs below the lead, floored at the bottom of the ladder. None when the
    lead is not on the ladder."""
    if not ladder or lead not in ladder:
        return None
    return ladder[min(ladder.index(lead) + rungs, len(ladder) - 1)]


def global_dir(home) -> Path:
    return Path(home) / ".claude" / "agents"


def project_folder(path) -> Path:
    return Path(path) / ".claude" / "agents"


def plugin_folders(home) -> list:
    """(plugin name, agents folder) for each enabled plugin install."""
    return [(name, root / "agents") for name, root in plugin_installs(home)]


def plugin_installs(home) -> list:
    """(plugin name, install folder) for each enabled plugin install."""
    claude = Path(home) / ".claude"
    installed = _json_dict(claude / "plugins" / "installed_plugins.json").get("plugins")
    enabled = _json_dict(claude / "settings.json").get("enabledPlugins")
    if not isinstance(installed, dict) or not isinstance(enabled, dict):
        return []
    out = []
    for key, installs in installed.items():
        if enabled.get(key) is not True or not isinstance(installs, list):
            continue
        for install in installs:
            path = install.get("installPath") if isinstance(install, dict) else None
            if isinstance(path, str) and path:
                out.append((key.split("@")[0], Path(path)))
    return out


def project_agent_cards(path: str, global_agents: list) -> list:
    """A project's own agents; one that has the same name as a global agent is marked as overriding it."""
    names = {agent["name"] for agent in global_agents}
    agents = scan_agents(project_folder(path))
    for agent in agents:
        agent["overrides_global"] = agent["name"] in names
    return agents


def count_project_agents(path: str) -> int:
    return len(scan_agents(project_folder(path))) if path else 0


def collect(home, projects) -> dict:
    """The Agents page: lead, ladder, roles, the global agents, each project's own agents and plugin agents.
    Archived projects are left out of the page."""
    claude = Path(home) / ".claude"
    ladder, roles = parse_tier(claude / "scripts" / "set-tier.ps1")
    lead = normalise_lead(lead_model(claude / "settings.json"), ladder)
    global_agents = scan_agents(global_dir(home))
    for agent in global_agents:
        rungs = roles.get(agent["name"])
        if rungs is not None:
            agent["expected_model"] = expected_model(ladder, lead, rungs)
            agent["drift"] = agent["expected_model"] is not None and agent["model"] != agent["expected_model"]
    project_cards = []
    for project in projects:
        if not project.path or project.archived:
            continue
        agents = project_agent_cards(project.path, global_agents)
        if agents:
            project_cards.append({"key": project.key, "name": project.name, "color": project.color, "agents": agents})
    plugin_cards = {}
    for plugin, folder in plugin_folders(home):
        agents = scan_agents(folder)
        if agents:
            plugin_cards.setdefault(plugin, []).extend(agents)
    return {
        "lead": lead, "ladder": ladder, "roles": roles, "global": global_agents, "projects": project_cards,
        "plugins": [{"plugin": name, "agents": agents} for name, agents in sorted(plugin_cards.items())],
    }


def agent_folders(home, projects) -> list:
    """Every folder the app reads agents from. Open is allowed only inside these."""
    folders = [global_dir(home)]
    folders += [project_folder(p.path) for p in projects if p.path]
    folders += [folder for _, folder in plugin_folders(home)]
    return folders


def agent_file_path(path, folders):
    """The resolved path when path is a Markdown file inside one of folders, else None."""
    if not isinstance(path, str) or not path.strip():
        return None
    try:
        target = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if target.suffix.lower() != ".md" or not target.is_file():
        return None
    for folder in folders:
        try:
            base = Path(folder).resolve()
        except (OSError, RuntimeError):
            continue
        if target.is_relative_to(base):
            return target
    return None
