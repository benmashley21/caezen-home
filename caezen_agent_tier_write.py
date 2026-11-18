"""Edits the $Roles block of ~/.claude/scripts/set-tier.ps1 for one global agent: add a role, change its rungs,
rename it, or remove it (an agent on a fixed model has no role). Only lines inside the block change; the rest of
the script comes back byte-for-byte the same, and the new line uses the script's own line ending.

set_role_text works on the script's text and returns it. It does nothing when the block cannot be found.
"""
import re

BLOCK_HEAD = re.compile(r"\$Roles\s*=\s*\[ordered\]@\{")
BLOCK_CLOSE = re.compile(r"^[ \t]*\}", re.MULTILINE)
ROLE_LINE = re.compile(r'([ \t]*)"([^"\r\n]+)"([ \t]*)=([ \t]*)(\d+)([ \t]*)')
DEFAULT_INDENT = "    "


def _key(line: str):
    """The role name on a block line, or None for a line that is not a role."""
    match = ROLE_LINE.fullmatch(line.rstrip("\r\n"))
    return match.group(2) if match else None


def _find(lines: list, name):
    for i, line in enumerate(lines):
        if name is not None and _key(line) == name:
            return i
    return None


def _renamed(line: str, name: str, rungs: int) -> str:
    """The same line with a new name and rungs. The = stays in the column it was in, so the block stays aligned."""
    body, ending = line.rstrip("\r\n"), line[len(line.rstrip("\r\n")):]
    m = ROLE_LINE.fullmatch(body)
    equals_at = len(m.group(1)) + len(f'"{m.group(2)}"') + len(m.group(3))
    pad = max(1, equals_at - len(m.group(1)) - len(f'"{name}"'))
    return f'{m.group(1)}"{name}"{" " * pad}={m.group(4)}{rungs}{m.group(6)}{ending}'


def _new_line(lines: list, name: str, rungs: int, eol: str) -> str:
    """A new role line, indented like the others, with its = under the longest existing name."""
    indent = next((m.group(1) for m in (ROLE_LINE.fullmatch(l.rstrip("\r\n")) for l in lines) if m), DEFAULT_INDENT)
    quoted = f'"{name}"'
    widths = [len(f'"{_key(l)}"') for l in lines if _key(l) is not None]
    return f"{indent}{quoted.ljust(max(widths + [len(quoted)]))} = {rungs}{eol}"


def set_role_text(text: str, *, old, new, rungs) -> str:
    """The script with the role for an agent changed.

    old is the role's name before the change (None for a new agent), new its name after (None when the agent is
    removed). rungs is 0 to 3 for a role on the tier, or None to take the role out (a fixed model or a removed
    agent). Renaming a role keeps its line in place; when the new name already has a line, that line is updated
    and the old one removed.
    """
    head = BLOCK_HEAD.search(text)
    close = BLOCK_CLOSE.search(text, head.end()) if head else None
    if head is None or close is None:
        return text
    start, end = head.end(), close.start()
    lines = text[start:end].splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    if rungs is None:
        for name in dict.fromkeys(n for n in (old, new) if n is not None):
            while (i := _find(lines, name)) is not None:
                del lines[i]
    else:
        target = _find(lines, new)
        source = _find(lines, old) if old is not None and old != new else None
        if target is not None:
            lines[target] = _renamed(lines[target], new, rungs)
            if source is not None:
                del lines[source]
        elif source is not None:
            lines[source] = _renamed(lines[source], new, rungs)
        else:
            lines.append(_new_line(lines, new, rungs, eol))
    return text[:start] + "".join(lines) + text[end:]
