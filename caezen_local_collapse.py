"""Shrinks repetitive text (logs) before the local model reads it: lines that differ only in timestamps, ids or numbers
are shown once, with a count. Pure; no model, no files."""
import re

MIN_SAVING = 0.30  # only use the collapsed text when it is at least this much shorter

_PATTERNS = (
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    (re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}|\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?"), "<TS>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<ID>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b|\b(?=[0-9a-fA-F]*\d)(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{8,}\b"), "<ID>"),
    (re.compile(r"\d+"), "<N>"),
)


def normalise(line: str) -> str:
    for pattern, token in _PATTERNS:
        line = pattern.sub(token, line)
    return " ".join(line.split())


def collapse_repeats(text: str) -> str:
    """Each distinct line shape once (first original line, in first-seen order), with " (×N)" when it occurred N times.
    Blank lines are dropped. Returns the original text unless the result is at least 30% shorter."""
    groups = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key = normalise(line)
        if key in groups:
            groups[key][1] += 1
        else:
            groups[key] = [line.rstrip(), 1]
    out = "\n".join(first + (f" (×{n})" if n > 1 else "") for first, n in groups.values())
    return out if len(out) <= len(text) * (1 - MIN_SAVING) else text
