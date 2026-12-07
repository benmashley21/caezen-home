"""What the local AI tools may read. Claude passes file paths; this decides whether each one is fair game.

Allowed roots: the Projects folder (only when one is chosen, never the whole home folder), each project's Claude
memory folder, and the Downloads folder. Paths are resolved to their real location before the check, so ".." and
junctions cannot lead outside. Secret-looking files, binary files, big files and wide globs are refused.
"""
import fnmatch
import glob
import os
from pathlib import Path

import caezen_projects

MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 25
SECRET_PATTERNS = (".env", ".env.*", "*.env", "*credentials*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*",
                   "id_ed25519*", "*secret*", ".npmrc", ".pypirc", ".netrc", "*password*", "*passwd*", "*.kdbx",
                   "*.tfstate*", "*.tfvars", "local.settings.json", "*.ppk", "*.jks", "*.keystore", "*kubeconfig*",
                   "*tokens*", "*token*.json", "*token*.txt", "*token*.yaml", "*token*.yml", "*.token", "token",
                   "*_token", "*-token", "*access_token*")  # not a bare *token*: tokenizer.py is ordinary source
SECRET_DIRS = {".git", ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"}


class GuardError(Exception):
    """The message is shown to Claude, so it says what to do instead."""


class OutsideRoots(GuardError):
    pass


def _real(path) -> Path:
    return Path(os.path.realpath(str(path)))


def _key(path) -> str:
    return os.path.normcase(str(path))


def allowed_roots(settings=None, home=None) -> list:
    """The real folders tools may read under on this computer."""
    home = Path(home) if home is not None else Path.home()
    roots = []
    if caezen_projects.folder_configured(settings, home):
        roots.append(caezen_projects.projects_folder(settings, home))
    roots.append(home / "Downloads")
    for memory in sorted((home / ".claude" / "projects").glob("*/memory")):
        roots.append(memory)  # often a junction into claude-memory: its real target is the root
    return [r for r in dict.fromkeys(_real(r) for r in roots) if r.is_dir()]


def is_secret_name(path) -> bool:
    """True for a file whose name looks like it holds secrets, or that sits inside .git, .ssh, .aws and the like."""
    p = Path(str(path))
    if SECRET_DIRS & {part.lower() for part in p.parts}:
        return True
    name = p.name.lower()
    return any(fnmatch.fnmatch(name, pat) for pat in SECRET_PATTERNS)


class Guard:
    def __init__(self, roots, max_bytes: int = MAX_BYTES, max_files: int = MAX_FILES):
        self.roots = [_real(r) for r in roots]
        self.max_bytes = max_bytes
        self.max_files = max_files

    def inside(self, real: Path) -> bool:
        k = _key(real)
        return any(k == _key(r) or k.startswith(_key(r).rstrip("\\/") + os.sep) for r in self.roots)

    def resolve(self, path) -> Path:
        """The real path of something under an allowed root, or GuardError."""
        text = os.path.expanduser(str(path).strip().strip('"'))
        if not text or not os.path.isabs(text):
            raise GuardError(f"Give an absolute path, not '{path}'.")
        real = _real(text)
        if not self.inside(real):
            raise OutsideRoots(f"'{path}' is outside the folders local AI may read (the Projects folder, Claude memory notes "
                             "and Downloads).")
        return real

    def check_file(self, path) -> Path:
        real = self.resolve(path)
        if is_secret_name(real) or is_secret_name(os.path.normpath(os.path.expanduser(str(path)))):
            raise GuardError(f"'{real.name}' looks like it holds secrets, so it is never read. Read it yourself if needed.")
        if not real.is_file():
            raise GuardError(f"'{path}' is not a file that exists.")
        size = real.stat().st_size
        if size > self.max_bytes:
            raise GuardError(f"'{real.name}' is {size // 1024} KB; the limit is {self.max_bytes // 1024} KB. Read part of it yourself.")
        with open(real, "rb") as f:
            if b"\0" in f.read(8192):
                raise GuardError(f"'{real.name}' is a binary file.")
        return real

    def _literal_prefix(self, pattern: str) -> str:
        """The leading folders of a glob pattern that have no wildcard in them."""
        parts = Path(pattern).parts
        keep = []
        for part in parts:
            if any(c in part for c in "*?["):
                break
            keep.append(part)
        return str(Path(*keep)) if keep else ""

    def expand(self, spec) -> tuple:
        """(files, notes) for a path, a list of paths or a glob pattern. A glob must start inside an allowed folder (so
        a pattern starting at a drive root is refused without walking anything); it skips refused files (noted) and stops
        at more than max_files matches. A named path that is refused raises."""
        specs = [spec] if isinstance(spec, str) else list(spec or [])
        if not specs:
            raise GuardError("No path was given.")
        files, notes, outside, seen = [], [], 0, 0
        for item in specs:
            item = os.path.expanduser(str(item).strip().strip('"'))
            if not any(c in item for c in "*?["):
                files.append(self.check_file(item))
            else:
                prefix = self._literal_prefix(item)
                if not prefix or not os.path.isabs(prefix) or not self.inside(_real(prefix)):
                    raise OutsideRoots("That pattern does not start inside the folders local AI may read (the Projects folder, "
                                       "Claude memory notes and Downloads). Start it with a folder inside one of them.")
                matched = False
                for m in glob.iglob(item, recursive=True):
                    if not os.path.isfile(m):
                        continue
                    matched = True
                    seen += 1
                    if seen > self.max_files:
                        raise GuardError(f"That is more than {self.max_files} files. Narrow the pattern or name fewer files.")
                    try:
                        files.append(self.check_file(m))
                    except OutsideRoots:
                        outside += 1
                    except GuardError as err:
                        notes.append(str(err))
                if not matched:
                    raise GuardError(f"Nothing matches '{item}'.")
            if len(files) > self.max_files:
                raise GuardError(f"That is more than {self.max_files} files. Narrow the pattern or name fewer files.")
        files = list(dict.fromkeys(files))
        if outside:
            notes.append(f"{outside} matches outside the allowed folders were skipped.")
        if not files:
            raise GuardError("No readable files: " + " ".join(notes[:3]))
        return files, notes[:5]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")
