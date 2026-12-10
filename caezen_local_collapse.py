"""Shrinks repetitive text (logs) before the local model reads it: lines of the same shape are shown once, with a count.
Pure; no model, no files.

Timestamps, UUIDs, hex ids and numbers of 5 or more digits are always blanked. Short numbers (status codes, ports, exit
codes) stay literal, and split a group, unless the same slot takes more than MAX_LITERAL different values in the shape
(durations, counts): then it is blanked and the output line says "numbers vary"."""
import re

MIN_SAVING = 0.30  # only use the collapsed text when it is at least this much shorter
MAX_LITERAL = 5  # a number slot with more distinct values than this is blanked

_ALWAYS = (
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    (re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}|\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?"), "<TS>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<ID>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b|\b(?=[0-9a-fA-F]*\d)(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{8,}\b"), "<ID>"),
    (re.compile(r"\d{5,}"), "<#>"),
)
_NUMBER = re.compile(r"\d+")


def normalise(line: str):
    """(shape, numbers): the line with the always-blanked parts replaced, every short number blanked, and those numbers."""
    for pattern, token in _ALWAYS:
        line = pattern.sub(token, line)
    line = " ".join(line.split())
    return _NUMBER.sub("<N>", line), _NUMBER.findall(line)


def collapse_repeats(text: str) -> str:
    """Each distinct line (first original line, in first-seen order), with " (×N)" when it occurred N times, or
    " (×N; numbers vary)" when numbers that differed were merged. Blank lines are dropped. Returns the original text
    unless the result is at least 30% shorter."""
    rows = []
    values = {}  # shape -> one set of distinct values per number slot
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        shape, nums = normalise(line)
        rows.append((line, shape, nums))
        slots = values.setdefault(shape, [set() for _ in nums])
        for slot, n in zip(slots, nums):
            slot.add(n)
    groups = {}
    for line, shape, nums in rows:
        slots = values[shape]
        key = (shape, tuple(n if len(s) <= MAX_LITERAL else None for n, s in zip(nums, slots)))
        if key in groups:
            groups[key][1] += 1
        else:
            groups[key] = [line, 1, any(len(s) > MAX_LITERAL for s in slots)]
    out = "\n".join(first + ((f" (×{n}; numbers vary)" if varies else f" (×{n})") if n > 1 else "")
                    for first, n, varies in groups.values())
    return out if len(out) <= len(text) * (1 - MIN_SAVING) else text
