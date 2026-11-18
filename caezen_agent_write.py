"""Adds, edits and deletes Claude Code agent files for Caezen Home, and keeps their tier role in set-tier.ps1.

Every check runs before anything is written: the spec, the name (unique in its folder), the file's stamp (refused
when the file changed since the page read it), and the path (inside the folder, Markdown). Then the previous
file and set-tier.ps1 are copied to ~/.claude/caezen/backups/agents, and each file is written atomically (a temp
file, then os.replace). If the script write fails, the agent file is put back as it was.
"""
import os
import re
import shutil
import time
from pathlib import Path

from caezen_agent_file import agent_text
from caezen_agent_tier_write import set_role_text
from caezen_agents import (
    BODY_MAX, AgentFormatError, expected_model, file_stamp, global_dir, lead_model, normalise_lead,
    parse_frontmatter, parse_tier, scan_agents,
)

MODELS = ("fable", "opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME = re.compile(r"[a-z][a-z0-9-]*")
TOOL = re.compile(r"[A-Za-z0-9_*()\- .]+")  # no commas or colons: a tool name never needs quoting in the file
TOOL_MAX = 120
STALE = "This agent was changed elsewhere — reload and try again."
NOT_AGENT_FILE = "That isn't one of this folder's agent files, so nothing was changed."


class AgentWriteError(Exception):
    """A change was refused before anything was written; the message is user-facing."""


def _refuse(message: str):
    raise AgentWriteError(message)


# ----- what the page sent -----


def _tools(raw):
    if raw is None:
        return None
    if not isinstance(raw, list):
        _refuse("Pick the tools as a list, or choose All tools.")
    names = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        if len(text) > TOOL_MAX or not TOOL.fullmatch(text):
            _refuse(f"“{text}” isn't a tool name Claude Code accepts.")
        if text not in names:
            names.append(text)
    if not names:
        _refuse("Pick at least one tool, or choose All tools.")
    return names


def check_spec(spec, is_global: bool) -> dict:
    """The spec with each field checked and tidied. Raises AgentWriteError on the first problem."""
    if not isinstance(spec, dict):
        _refuse("The agent could not be read, so nothing was saved.")
    name = str(spec.get("name") or "")
    if not NAME.fullmatch(name) or len(name) > 64:
        _refuse("A name is lowercase letters, digits and hyphens, starts with a letter, and is at most 64 characters.")
    description = " ".join(str(spec.get("description") or "").split())
    if not description:
        _refuse("Add a description, so Claude knows when to use this agent.")
    body = str(spec.get("body") or "").strip()
    if not body:
        _refuse("Add the instructions: the prompt the agent follows.")
    if len(body.encode("utf-8")) > BODY_MAX:
        _refuse("The instructions are longer than 200 KB, so nothing was saved.")
    model = str(spec.get("model") or "")
    if model and model not in MODELS:
        _refuse("The model must be inherit (blank), fable, opus, sonnet or haiku.")
    effort = str(spec.get("effort") or "")
    if effort and effort not in EFFORTS:
        _refuse("The effort must be default (blank), low, medium, high, xhigh or max.")
    rungs = spec.get("rungs")
    if rungs is not None:
        if isinstance(rungs, bool) or not isinstance(rungs, int) or not 0 <= rungs <= 3:
            _refuse("Follow the tier needs a rung from 0 to 3.")
        if not is_global:
            _refuse("Only your global agents can follow the tier. Pick a fixed model.")
    return {"name": name, "description": description, "body": body, "model": model, "effort": effort,
            "tools": _tools(spec.get("tools")), "rungs": rungs}


# ----- paths and reads -----


def _script_path(home) -> Path:
    return Path(home) / ".claude" / "scripts" / "set-tier.ps1"


def _backup_dir(home) -> Path:
    return Path(home) / ".claude" / "caezen" / "backups" / "agents"


def _is_global(folder, home) -> bool:
    return Path(folder).resolve() == global_dir(home).resolve()


def _own_file(path, folder) -> Path:
    """The resolved path when path is a Markdown file inside folder; refused otherwise."""
    try:
        target = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        _refuse(NOT_AGENT_FILE)
    if target.suffix.lower() != ".md" or not target.is_file() or not target.is_relative_to(Path(folder).resolve()):
        _refuse(NOT_AGENT_FILE)
    return target


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig", errors="replace")


def _name_of(path: Path) -> str:
    """The name the page shows for a file: its frontmatter name, else its file name."""
    try:
        parsed = parse_frontmatter(_text(path).replace("\r\n", "\n"))
    except AgentFormatError:
        parsed = None
    fields = parsed[0] if parsed else {}
    return fields.get("name", "").strip() or path.stem


def _values(spec: dict, model) -> dict:
    return {"name": spec["name"], "description": spec["description"], "tools": spec["tools"], "model": model,
            "effort": spec["effort"]}


def _model_for(home, spec: dict):
    """The model the file gets: the fixed choice, or the one the tier resolves to right now."""
    if spec["rungs"] is None:
        return spec["model"] or None
    ladder, _ = parse_tier(_script_path(home))
    if not ladder:
        _refuse("Follow the tier needs scripts/set-tier.ps1 with its $Roles block, which couldn't be read. "
                "Pick a fixed model.")
    claude = Path(home) / ".claude"
    lead = normalise_lead(lead_model(claude / "settings.json"), ladder)
    model = expected_model(ladder, lead, spec["rungs"])
    if model is None:
        _refuse("Your lead model isn't on the ladder (fable, opus, sonnet, haiku), so the tier can't be followed. "
                "Pick a fixed model.")
    return model


def _role_change(home, is_global: bool, old, new, rungs):
    """(script path, old bytes, new bytes) when the role changes, else None. Global agents only."""
    script = _script_path(home)
    if not is_global or not script.is_file():
        return None
    raw = script.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _refuse("set-tier.ps1 isn't UTF-8, so nothing was saved.")
    updated = set_role_text(text, old=old, new=new, rungs=rungs)
    return None if updated == text else (script, raw, updated.encode("utf-8"))


# ----- writes -----


def _backup_path(backup_dir: Path, name: str) -> Path:
    """<timestamp>-<name> in the backup folder; a second copy in the same second gets a number."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate, n = backup_dir / f"{stamp}-{name}", 2
    while candidate.exists():
        candidate = backup_dir / f"{stamp}-{n}-{name}"
        n += 1
    return candidate


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _commit(role, home, write_agent) -> None:
    """Backs up set-tier.ps1, writes the role, then the agent. If the agent write fails, the script is put back."""
    if role is None:
        write_agent()
        return
    script, raw, updated = role
    shutil.copy2(script, _backup_path(_backup_dir(home), "set-tier.ps1"))
    _write(script, updated)
    try:
        write_agent()
    except Exception:
        _write(script, raw)
        raise


def save_agent(spec, *, folder, home, original: str = None, stamp: str = "") -> str:
    """Adds an agent to folder, or edits the agent file original in it. Returns the file's path."""
    folder = Path(folder)
    is_global = _is_global(folder, home)
    clean = check_spec(spec, is_global)
    model = _model_for(home, clean)
    if original:
        return _edit(clean, model, folder, home, is_global, original, stamp)
    return _create(clean, model, folder, home, is_global)


def _create(spec: dict, model, folder: Path, home, is_global: bool) -> str:
    name = spec["name"]
    target = folder / f"{name}.md"
    if target.exists() or any(a["name"] == name for a in scan_agents(folder)):
        _refuse(f"An agent called {name} already exists here, so nothing was saved.")
    data = agent_text(_values(spec, model), spec["body"]).encode("utf-8")
    role = _role_change(home, is_global, None, name, spec["rungs"])

    def write_agent():
        folder.mkdir(parents=True, exist_ok=True)
        _write(target, data)

    _commit(role, home, write_agent)
    return str(target)


def _edit(spec: dict, model, folder: Path, home, is_global: bool, original: str, stamp: str) -> str:
    source = _own_file(original, folder)
    raw = source.read_bytes()
    if file_stamp(source) != stamp:
        _refuse(STALE)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    eol = "\r\n" if b"\r\n" in raw else "\n"
    try:
        parsed = parse_frontmatter(text)
    except AgentFormatError:
        parsed = None
    if parsed is None:
        _refuse("This agent's details (its frontmatter) can't be read, so it was not changed. Open the file to fix it.")
    _, _, body = parsed
    if len(body.strip().encode("utf-8")) > BODY_MAX:
        _refuse("This agent's instructions are longer than the editor shows, so it was not changed. "
                "Open the file to edit it.")
    target = source.with_name(f"{spec['name']}.md")
    others = {a["name"] for a in scan_agents(folder) if Path(a["path"]).resolve() != source}
    if spec["name"] in others or (target != source and target.exists()):
        _refuse(f"An agent called {spec['name']} already exists here, so nothing was saved.")
    data = agent_text(_values(spec, model), spec["body"], original=text, eol=eol).encode("utf-8")
    role = _role_change(home, is_global, _name_of(source), spec["name"], spec["rungs"])
    shutil.copy2(source, _backup_path(_backup_dir(home), source.name))

    def write_agent():
        _write(target, data)
        if target != source:
            os.remove(source)

    _commit(role, home, write_agent)
    return str(target)


def delete_agent(path, *, folder, home, stamp: str) -> str:
    """Moves an agent file to the backup folder and takes its role out of set-tier.ps1. Returns the backup path."""
    folder = Path(folder)
    source = _own_file(path, folder)
    if file_stamp(source) != stamp:
        _refuse(STALE)
    role = _role_change(home, _is_global(folder, home), _name_of(source), None, None)
    moved = _backup_path(_backup_dir(home), source.name)
    _commit(role, home, lambda: shutil.move(str(source), str(moved)))
    return str(moved)
