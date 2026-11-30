"""Path helpers for moving project folders: Windows-style prefix checks, junctions and the undo stack.

Paths compare case-insensitively with either slash, and with 8.3 short names (RUNNER~1 for runneradmin) expanded, so a path
in short form and git's long form of it are the same folder. Junctions are recreated and removed, never followed, so
a memory folder that links into a git repo is carried over as a link and never copied through.
"""
import ntpath
import os
import time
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


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    _GetLongPathNameW = ctypes.WinDLL("kernel32", use_last_error=True).GetLongPathNameW
    _GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    _GetLongPathNameW.restype = wintypes.DWORD
    _GetShortPathNameW = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    _GetShortPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    _GetShortPathNameW.restype = wintypes.DWORD
else:  # no 8.3 names to expand
    _GetLongPathNameW = _GetShortPathNameW = None


def _short_name(path: str):
    """Windows' 8.3 form of an existing path, or None when it has none (or does not exist, or this is not Windows)."""
    if os.name != "nt" or _GetShortPathNameW is None:
        return None
    src = long_path(path)
    size = 1024
    for _ in range(2):
        buf = ctypes.create_unicode_buffer(size)
        got = _GetShortPathNameW(src, buf, size)
        if got == 0:
            return None
        if got < size:
            out = buf.value
            out = out[4:] if out.startswith("\\\\?\\") and not out.startswith("\\\\?\\UNC\\") else out
            return None if out.lower() == path.lower() else out
        size = got
    return None


def _long_name(path: str):
    """Windows' long-name form of an existing path (8.3 short names expanded), or None when it does not exist
    or this is not Windows."""
    if os.name != "nt" or _GetLongPathNameW is None:
        return None
    src = long_path(path)
    size = 1024
    for _ in range(2):
        buf = ctypes.create_unicode_buffer(size)
        got = _GetLongPathNameW(src, buf, size)
        if got == 0:
            return None
        if got < size:
            out = buf.value
            return out[4:] if out.startswith("\\\\?\\") and not out.startswith("\\\\?\\UNC\\") else out
        size = got  # too small: got is the size needed, with the terminator
    return None


def _text(path) -> str:
    """path as plain text for comparing: forward slashes and a \\\\?\\ prefix turned into the ordinary form, dots
    resolved, no trailing backslash. The spelling of every name is kept."""
    text = clean(path)
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif text.startswith("\\\\?\\"):
        text = text[4:]
    return ntpath.normpath(text).rstrip("\\") if text else ""


def canonical(path) -> str:
    """path in long-name form with normal separators: 8.3 names expanded for the part that exists (the longest
    existing prefix; the rest is kept as written), then normalised. Case is kept; compare with .lower().
    A path with no drive (relative, or drive-relative) or on a share is returned as plain text, never resolved
    against the current folder."""
    text = _text(path)
    drive, rest = ntpath.splitdrive(text)
    if os.name != "nt" or not text or text.startswith("\\\\") or not drive or (rest and not rest.startswith("\\")):
        return text
    tail = []
    probe = text
    while True:
        found = _long_name(probe + "\\" if len(probe) == 2 else probe)
        if found:
            return ntpath.normpath(ntpath.join(found, *reversed(tail))).rstrip("\\")
        head, name = ntpath.split(probe)
        if not name or head == probe:
            return text
        tail.append(name)
        probe = head


def norm_key(path) -> str:
    """A key that is equal for the same folder however it was written: case, slashes and 8.3 names do not matter.
    Only a path with a "~" in it can be a short name, so every other path is keyed without asking Windows."""
    text = _text(path)
    return (canonical(text) if "~" in text else text).lower()


def _depth(text: str) -> int:
    return len(text.split("\\")) if text else 0


class _Root:
    """A folder to test paths against. The spelling is kept for plain text matching; a root that is written as an
    8.3 name is also resolved to its long name, once, here (so build it while the folder still exists)."""
    __slots__ = ("text", "lower", "depth", "aliased", "key", "key_depth", "shorts", "short_last", "parent_key")

    def __init__(self, path, with_short_names=False):
        self.text = _text(path)
        self.lower = self.text.lower()
        self.depth = _depth(self.text)
        self.aliased = "~" in self.text
        self.key = canonical(self.text).lower() if self.aliased else self.lower
        self.key_depth = _depth(self.key)
        # The folder's own 8.3 spellings, noted while it exists: once it is renamed Windows can no longer expand
        # them, yet a cwd recorded with the short name (C:\Work\MOVED~1\sub) still belongs to it.
        self.shorts, self.short_last, self.parent_key = [], None, None
        short = _short_name(self.text) if with_short_names else None
        if short:
            last = ntpath.split(_text(short))[1]
            self.shorts = [_text(short), ntpath.join(ntpath.split(self.text)[0], last)]  # all short, or only the last name
            if last.lower() != ntpath.split(self.text)[1].lower():
                # any mix of long and short parents with the short last name: parents are resolved when asked
                self.short_last, self.parent_key = last.lower(), ntpath.split(self.key)[0]


def _key_of(text: str, memo=None) -> str:
    """text's lowercase long-name form, remembered in memo."""
    key = memo.get(text) if memo is not None else None
    if key is None:
        key = canonical(text).lower() if "~" in text else text.lower()
        if memo is not None:
            memo[text] = key
    return key


def _below(text: str, root: _Root, memo=None):
    """What follows root in text (a backslash and the rest, or "" when they are the same folder), taken from text
    as written (separators, doubled or trailing slashes and dots are normalised by _text; the spelling of names is not
    touched); None when text is not under root. text comes from _text. The same spelling is compared as
    plain text. Otherwise, when either may be an 8.3 name, both are resolved to long names and the remainder is the
    same number of trailing names of text (expanding a short name never changes how many names a path has)."""
    n = len(root.text)
    if not n:
        return "" if not text else None
    if text[:n].lower() == root.lower and (len(text) == n or text[n] == "\\"):
        return text[n:]
    for alt in root.shorts:
        m = len(alt)
        if text[:m].lower() == alt.lower() and (len(text) == m or text[m] == "\\"):
            return text[m:]
    if "~" not in text and not root.aliased:
        return None
    if root.short_last:
        parts = text.split('\\')
        if len(parts) >= root.depth and parts[root.depth - 1].lower() == root.short_last:
            head = '\\'.join(parts[:root.depth - 1])
            if _key_of(head, memo) == root.parent_key:
                return ('\\' + '\\'.join(parts[root.depth:])) if len(parts) > root.depth else ""
    key = _key_of(text, memo)
    if key == root.key:
        return ""
    if key.startswith(root.key.rstrip("\\") + "\\"):
        extra = _depth(key) - root.key_depth
        return "\\" + "\\".join(text.split("\\")[-extra:])
    return None


class Renames(list):
    """The (old, new) pairs of a move, prepared for many lookups: each old folder is resolved once (build this before
    the folders are renamed), and the long names of the paths tested are remembered. forget() drops those once the
    folders have moved, because what a path resolves to changes when its folder does. Still a plain list of pairs."""

    def __init__(self, pairs=()):
        super().__init__(pairs)
        self._roots = sorted(((_Root(old, with_short_names=True), clean(new)) for old, new in self), key=lambda pair: -pair[0].depth)
        self._memo = {}

    def forget(self) -> None:
        self._memo.clear()

    def _find(self, path, exact=False):
        text = _text(path)
        for root, new in self._roots:
            rest = _below(text, root, self._memo)
            if rest is not None and (rest == "" or not exact):
                return new, rest
        return None

    def map(self, path) -> str:
        """path moved by the pair whose old folder holds it (longest old first), with the part below it kept exactly
        as written. Unchanged when none does."""
        hit = self._find(path)
        return path if hit is None else hit[0] + hit[1]

    def map_exact(self, path) -> str:
        """path moved only when it is exactly one of the old folders; a folder below one is left alone."""
        hit = self._find(path, exact=True)
        return path if hit is None else hit[0]


def as_renames(pairs) -> Renames:
    return pairs if isinstance(pairs, Renames) else Renames(pairs)


def same_or_under(path, root) -> bool:
    """True when path is root or sits below it. Case-insensitive; the folder boundary must be a backslash."""
    return _below(_text(path), _Root(root)) is not None


def suffix_under(path, root) -> str:
    """The part of path below root, as path writes it, starting with a backslash; empty when path is root (or is
    not under root: test with same_or_under first)."""
    return _below(_text(path), _Root(root)) or ""


def map_under(path, pairs) -> str:
    """path, moved by the (old, new) pair whose old folder holds it (longest old first). Unchanged when none does.
    Pass a Renames when mapping many paths."""
    return as_renames(pairs).map(path)


def rename_path(src, dst) -> None:
    os.rename(long_path(src), long_path(dst))


# Antivirus can hold a folder for a moment after it was renamed or written to ([WinError 5]): with Defender on, a
# folder holding a .git is denied for ~50 ms. Each pause is tried in turn, about 3 s in all, so a folder really in
# use is still refused. The pause is real time even in tests (whose roots.sleep is a no-op), because the lock is real.
LOCK_RETRY_SECONDS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.5)
_lock_pause = time.sleep


def rename_retrying(rename, src, dst) -> None:
    """rename(src, dst), tried again after each pause while Windows briefly denies access to the folder."""
    for pause in LOCK_RETRY_SECONDS:
        try:
            return rename(src, dst)
        except PermissionError:
            _lock_pause(pause)
    rename(src, dst)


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
