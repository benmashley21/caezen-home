"""Path helpers for moving project folders: Windows-style prefix checks, junctions and the undo stack.

Paths compare case-insensitively with either slash. Junctions are recreated and removed, never followed, so
a memory folder that links into a git repo is carried over as a link and never copied through.
"""
import ntpath
import os
from pathlib import Path


def long_path(path) -> str:
    """The extended-length form of path on Windows (\\\\?\\ prefix, or \\\\?\\UNC\\ for a share), so Win32 calls accept
    more than 260 characters. Normalised first, because the prefix turns off Windows' own normalising. Unchanged
    elsewhere, and when already prefixed."""
    text = str(path)
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return text
    if not ntpath.isabs(text):
        text = ntpath.join(os.getcwd(), text)
    full = ntpath.normpath(text)
    if full.startswith("\\\\"):
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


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


def rename_path(src, dst) -> None:
    os.rename(long_path(src), long_path(dst))


def make_dirs(path) -> None:
    """os.makedirs for the extended form: each missing level is made in turn, from the top down."""
    path = Path(path)
    missing = [p for p in [path, *path.parents] if not os.path.isdir(long_path(p))]
    for p in reversed(missing):
        os.mkdir(long_path(p))


def junction_target(link) -> str:
    target = os.readlink(long_path(link))
    return target[4:] if target.startswith("\\\\?\\") else target


def make_junction(link, target) -> None:
    """A junction at link to target, always through the Windows API (never mklink, which cannot take a long path).
    The target stays a plain path: the API would double a prefixed one."""
    import _winapi  # Windows only; junctions are only made on Windows
    try:
        _winapi.CreateJunction(clean(target), long_path(link))
    except OSError as exc:
        raise OSError(f"could not link {link} to {target}: {exc}") from exc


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
