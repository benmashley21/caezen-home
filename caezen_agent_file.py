"""Writes one agent file's frontmatter for Caezen Home: name, description, tools, model and effort.

Only those five keys are rewritten. Every other key (color, memory, hooks, anything unknown), its place in the
block and the body are kept as they were. A new file gets the five keys in that order. Callers pass text with
LF line endings; agent_text returns the eol they ask for.
"""
import json
import re

from caezen_agents import FENCE

MANAGED = ("name", "description", "tools", "model", "effort")  # the order new files use
PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._,()*+/\-]*")  # YAML reads these as themselves in a block
RESERVED = {"true", "false", "yes", "no", "on", "off", "null", "~"}
NUMBERISH = re.compile(r"[-+]?(\d|\.\d)")


def yaml_value(text: str) -> str:
    """The text as a YAML scalar: plain when that reads back unchanged, else a double-quoted string."""
    if (PLAIN.fullmatch(text) and text == text.strip() and text.lower() not in RESERVED
            and not NUMBERISH.match(text)):
        return text
    return json.dumps(text, ensure_ascii=False)  # JSON string escapes are valid YAML double-quoted escapes


def _entries(block: list) -> list:
    """[key, lines] for each top-level key, with the lines under it. Lines before the first key go under None."""
    out = [[None, []]]
    for line in block:
        if line and line[0] not in " \t" and ":" in line and not line.startswith("#"):
            out.append([line.split(":", 1)[0].strip(), [line]])
        else:
            out[-1][1].append(line)
    return out


def _managed_lines(values: dict) -> dict:
    """Each managed key's new lines, or None when the key is to be left out."""
    out = {}
    for key in MANAGED:
        value = values.get(key)
        if not value:
            out[key] = None
        elif key == "tools":
            out[key] = [f"tools: {yaml_value(', '.join(value))}"]
        else:
            out[key] = [f"{key}: {yaml_value(value)}"]
    return out


def _merge(block: list, values: dict) -> list:
    """The frontmatter as [key, lines] entries: kept keys as they were, managed keys replaced or dropped, and
    managed keys the file lacked placed after the last managed key that comes before them."""
    managed = _managed_lines(values)
    out, seen = [], set()
    for key, lines in _entries(block):
        if key in MANAGED:
            seen.add(key)
            if managed[key] is not None:
                out.append((key, managed[key]))
        else:
            out.append((key, lines))
    for key in MANAGED:
        if key in seen or managed[key] is None:
            continue
        before = MANAGED[:MANAGED.index(key)]
        at = 0
        for i, (existing, _) in enumerate(out):
            if existing in before:
                at = i + 1
        out.insert(at, (key, managed[key]))
    return out


def split_block(text: str):
    """The frontmatter lines of a file (None when it has no frontmatter block)."""
    match = FENCE.match(text)
    return match.group(1).splitlines() if match else None


def agent_text(values: dict, body: str, original: str = None, eol: str = "\n") -> str:
    """The whole file. values maps each managed key to its value: text, a list of tool names (tools), or None to
    leave the key out. original is the file's current text, LF endings, or None for a new file."""
    block = split_block(original) if original else None
    lines = [line for _, kept in _merge(block or [], values) for line in kept]
    head = "---\n" + "".join(line + "\n" for line in lines) + "---\n"
    text = head + "\n" + body.strip() + "\n"
    return text.replace("\n", eol) if eol != "\n" else text
