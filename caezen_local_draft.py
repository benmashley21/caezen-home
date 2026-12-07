"""local_draft: a first-draft commit message, changelog entry or PR description from a diff.

The source is a diff file, or a folder (a git repo) whose staged diff is used, falling back to the unstaged one.
Changes to secret-looking files are dropped from the diff before the model sees it.
"""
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


def strip_secret_files(diff: str) -> str:
    """The diff without the sections for files whose names look like they hold secrets."""
    keep = []
    for block in re.split(r"(?m)^(?=diff --git )", diff):
        m = re.match(r"diff --git a/(.+?) b/(.+)", block)
        if m and (is_secret_name(m.group(2)) or is_secret_name(m.group(1))):
            continue
        keep.append(block)
    return "".join(keep)


def _git(folder: Path, args: list, run) -> str:
    done = run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
               timeout=30, creationflags=caezen_data.NO_WINDOW)
    if done.returncode != 0:
        raise TaskError("git could not read that folder: " + (done.stderr or "").strip()[:150])
    return done.stdout


def read_diff(rt: Runtime, source, run=subprocess.run) -> str:
    real = rt.guard.resolve(source)
    if real.is_dir():
        diff = _git(real, ["diff", "--cached"], run).strip() or _git(real, ["diff"], run).strip()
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
