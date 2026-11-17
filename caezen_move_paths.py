"""Path helpers for moving project folders: Windows-style prefix checks, junctions and the undo stack.

Paths compare case-insensitively with either slash. Junctions are recreated and removed, never followed, so
a memory folder that links into a git repo is carried over as a link and never copied through.
"""
import os
import subprocess


def clean(path) -> str:
    return str(path).replace("/", "\\").rstrip("\\")


def same_or_under(path, root) -> bool:
    """True when path is root or sits below it. Case-insensitive; the folder boundary must be a backslash."""
    p, r = clean(path).lower(), clean(root).lower()
    return p == r or p.startswith(r + "\\")


def suffix_under(path, root) -> str:
    """The part of path below root, starting with a backslash; empty when path is root."""
    return clean(path)[len(clean(root)):]


def map_under(path, pairs) -> str:
    """path, moved by the (old, new) pair whose old folder holds it (longest old first). Unchanged when none does."""
    for old, new in sorted(pairs, key=lambda pair: -len(clean(pair[0]))):
        if same_or_under(path, old):
            return clean(new) + suffix_under(path, old)
    return path


def norm_key(path) -> str:
    return clean(path).lower()


def junction_target(link) -> str:
    target = os.readlink(link)
    return target[4:] if target.startswith("\\\\?\\") else target


def make_junction(link, target) -> None:
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                          capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise OSError(f"could not link {link} to {target}: {(done.stderr or done.stdout).strip()}")


class Undo:
    """Undo steps, run after a failure. Phase 1 runs first, then phase 2 (folder renames), then phase 3
    (things that need the folders back where they were). Inside a phase, the newest step runs first."""

    def __init__(self):
        self.items = []

    def add(self, label, fn, phase=1) -> None:
        self.items.append((phase, len(self.items), label, fn))

    def run(self) -> tuple:
        """(labels that were undone, problems). A failing undo is reported and the rest still run."""
        done, problems = [], []
        for _, _, label, fn in sorted(self.items, key=lambda item: (item[0], -item[1])):
            try:
                fn()
                done.append(label)
            except Exception as exc:  # keep rolling back whatever else can be put right
                problems.append(f"{label}: {exc}")
        return done, problems
