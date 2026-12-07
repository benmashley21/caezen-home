"""local_draft: a first-draft commit message, changelog entry or PR description from a diff.

The source is a diff file, or a folder (a git repo) whose staged diff is used, falling back to the unstaged one.
Changes to secret-looking files are dropped from the diff before the model sees it.
"""
import os
import re
import subprocess
from pathlib import Path

import caezen_data
from caezen_local_guard import is_secret_name
from caezen_local_tasks import CHUNK_CHARS, Runtime, TaskError

KINDS = {
    "commit": "a git commit message: a subject line of at most 60 characters in the imperative mood, a blank line, then a "
              "short body saying what changed and why",
    "changelog": "a changelog entry: 2 to 5 short bullet points, each saying what a user would notice",
    "pr": "a pull request description: a one-paragraph summary, then a 'Changes' bullet list, then a 'Testing' line saying what "
          "the diff shows was tested (say 'not shown in the diff' if nothing)",
}
SYSTEM = ("You write text about a code change for a developer to review. Describe only what the diff shows; never invent "
          "reasons, ticket numbers or tests. Answer with the text only.")
MAX_DIFF = CHUNK_CHARS


def _unquote(text: str) -> str:
    """git's C-style quoting of a path (octal escapes for non-ASCII bytes), undone; unquoted text is returned as is."""
    if not (len(text) >= 2 and text.startswith('"') and text.endswith('"')):
        return text
    out, body, i = bytearray(), text[1:-1], 0
    simple = {"n": 10, "t": 9, "r": 13, "a": 7, "b": 8, "f": 12, "v": 11, '"': 34, "\\": 92}
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            m = re.match(r"[0-7]{1,3}", body[i + 1:])
            if m:
                out.append(int(m.group(), 8) & 255)
                i += 1 + len(m.group())
                continue
            out.append(simple.get(body[i + 1], ord(body[i + 1])))
            i += 2
            continue
        out += c.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def _header_is_secret(rest: str) -> bool:
    """Whether a "diff --git" header names a secret-looking file. Names with spaces make the two paths ambiguous, so
    every quoted token and every piece between spaces and slashes is tested: it may drop a harmless file, never keep a secret."""
    tokens = [_unquote(t) for t in re.findall(r'"(?:[^"\\]|\\.)*"|\S+', rest)]
    pieces = {p for t in tokens + [_unquote(rest.strip())] for p in re.split(r"[\\/ ]+", t) if p}
    return any(is_secret_name(p) for p in pieces) or any(is_secret_name(t) for t in tokens)


def strip_secret_files(diff: str) -> str:
    """The diff without the sections for files whose names look like they hold secrets."""
    keep = []
    for block in re.split(r"(?m)^(?=diff --git )", diff):
        if block.startswith("diff --git ") and _header_is_secret(block.splitlines()[0][len("diff --git "):]):
            continue
        keep.append(block)
    return "".join(keep)


SAFE_GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", "-c", "diff.external="]


def _git(folder: Path, args: list, run) -> str:
    """git with the repository's own hooks into other programs switched off (diff.external, textconv, fsmonitor)."""
    env = {k: v for k, v in os.environ.items() if k != "GIT_EXTERNAL_DIFF"}
    done = run([*SAFE_GIT, "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
               timeout=30, creationflags=caezen_data.NO_WINDOW, env=env)
    if done.returncode != 0:
        raise TaskError("git could not read that folder: " + (done.stderr or "").strip()[:150])
    return done.stdout


def read_diff(rt: Runtime, source, run=subprocess.run) -> str:
    real = rt.guard.resolve(source)
    if real.is_dir():
        top = _git(real, ["rev-parse", "--show-toplevel"], run).strip()
        rt.guard.resolve(top)  # a folder inside a repository whose root is elsewhere is refused
        flags = ["--no-ext-diff", "--no-textconv"]
        diff = _git(real, ["diff", *flags, "--cached"], run).strip() or _git(real, ["diff", *flags], run).strip()
        rt.bytes_read += len(diff.encode("utf-8", "replace"))
        if not diff:
            raise TaskError("there are no changes (nothing staged and nothing modified).")
    else:
        diff = rt.read(rt.guard.check_file(source))
    diff = strip_secret_files(diff).strip()
    if not diff:
        raise TaskError("the diff holds nothing the model may read.")
    return diff


def draft(rt: Runtime, source, kind: str = "commit", run=subprocess.run) -> str:
    kind = (kind or "commit").strip().lower()
    if kind not in KINDS:
        raise TaskError("kind must be commit, changelog or pr.")
    try:
        diff = read_diff(rt, source, run)
    except (OSError, subprocess.SubprocessError) as err:
        raise TaskError(f"git could not be run ({err}).") from None
    cut = len(diff) > MAX_DIFF
    text = rt.chat("draft", SYSTEM, f"Write {KINDS[kind]}.\n\nDiff{' (cut short)' if cut else ''}:\n{diff[:MAX_DIFF]}")
    text = text.strip()
    if not text:
        raise TaskError("the model returned nothing.")
    return text + ("\n(the diff was long; only the start was read)" if cut else "")
