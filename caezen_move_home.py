"""Where a project's sub-projects belong on disk: the placement rule, and the walk that finds folders out of place.

The home folder for a sub-project is its parent's folder, unless that folder is a Git working tree (it holds a .git,
or sits inside a folder that does). A project inside another project's repository shows up there as untracked files,
and Claude Code shares the repository's auto-memory with it. So the home is the nearest ancestor project whose folder
is not in a repository, or else the Projects folder. A group with no folder is skipped while walking up.

Moves and gathers both use Placement, and place_children walks a project's descendants with it.
"""
import ntpath
import os

from caezen_move_paths import clean, long_path, norm_key, same_or_under, suffix_under
from caezen_tree import children_of


def path_of(row: dict) -> str:
    return clean(row.get("path") or "")


def in_git_repo(folder: str, stop_above: str = None) -> bool:
    """True when folder holds a .git (a directory, or the file of a linked worktree) or sits inside a folder that does.
    The walk ends before stop_above, so a folder that is being moved is judged by what moves with it."""
    stop = norm_key(stop_above) if stop_above else None
    cur = clean(folder)
    while cur:
        if stop and norm_key(cur) == stop:
            return False
        if os.path.lexists(long_path(ntpath.join(cur, ".git"))):
            return True
        up = ntpath.dirname(cur)
        if not up or up == cur:
            return False
        cur = up
    return False


class Placement:
    """Home folders for the sub-projects of each project, with the folders that a move or gather has already planned."""

    def __init__(self, byk: dict, apps_root, repo=in_git_repo):
        self.byk = byk
        self.apps = str(apps_root)
        self.parents = {k: str(r.get("parent") or "") for k, r in byk.items()}  # a move overrides the moved project's
        self.paths = {}    # key -> the folder it will have, for each project that moves or is carried along
        self.origin = {}   # key -> (its folder now, the folder above which it is no longer judged), for those same projects
        self.repo = repo
        self._memo = {}

    def folder(self, key: str) -> str:
        return self.paths.get(key) or path_of(self.byk[key])

    def in_repo(self, key: str) -> bool:
        now, stop = self.origin.get(key) or (path_of(self.byk[key]), None)
        if (now, stop) not in self._memo:
            self._memo[(now, stop)] = self.repo(now, stop)
        return self._memo[(now, stop)]

    def home(self, key: str) -> str:
        """The folder for key's sub-projects: its own folder, else the nearest ancestor's that is not in a repository."""
        seen = set()
        while key and key in self.byk and key not in seen:
            seen.add(key)
            if self.folder(key) and not self.in_repo(key):
                return self.folder(key)
            key = self.parents.get(key, "")
        return self.apps

    def carry(self, key: str, old: str, new: str, moved_root: str) -> None:
        """key's folder goes from old to new, as part of moving moved_root; what is under moved_root moves with it."""
        self.paths[key] = new
        self.origin[key] = (old, ntpath.dirname(clean(moved_root)))


def place_children(plan, pl: Placement, start: str, moved: list) -> None:
    """Moves every descendant of start whose folder is not inside its home folder to home\\<its folder name>.

    moved holds (old, new) for folders already moving; a descendant inside one moves with it. plan gets renames and
    updates. A group with no folder has nothing to move and is walked through."""
    kids_of = children_of(pl.parents)
    queue = [start]
    while queue:
        current = queue.pop(0)
        kids = sorted(kids_of.get(current, []), key=lambda k: path_of(pl.byk[k]).count("\\"))  # outer folders first
        for child in kids:
            queue.append(child)
            fd = path_of(pl.byk[child])
            if not fd:
                continue
            ride = next(((o, n) for o, n in moved if same_or_under(fd, o)), None)
            if ride:
                new = clean(ride[1]) + suffix_under(fd, ride[0])
                pl.carry(child, fd, new, ride[0])
                plan.updates.append((child, fd, new))
                continue
            home = pl.home(current)
            if same_or_under(fd, home):
                continue
            new = ntpath.join(home, ntpath.basename(fd))
            moved.append((fd, new))
            pl.carry(child, fd, new, fd)
            plan.renames.append((fd, new))
            plan.updates.append((child, fd, new))


class _Found:
    def __init__(self):
        self.renames, self.updates = [], []


def placement_facts(projects: list, apps_root) -> dict:
    """For each project key: child_home (the folder a new sub-project goes in) and gather_count (how many sub-project
    folders are out of place). projects are rows or objects with key, path and parent."""
    byk = {}
    for p in projects:
        row = p if isinstance(p, dict) else {"key": p.key, "path": p.path, "parent": p.parent}
        byk[row["key"]] = row
    seen = {}

    def repo(folder, stop):
        if (folder, stop) not in seen:
            seen[(folder, stop)] = in_git_repo(folder, stop)
        return seen[(folder, stop)]

    facts = {}
    for key in byk:
        pl = Placement(byk, apps_root, repo)
        found = _Found()
        place_children(found, pl, key, [])
        facts[key] = {"child_home": pl.home(key), "gather_count": len(found.renames)}
    return facts


def with_placement(tree: dict, projects: list, apps_root) -> dict:
    """The tree facts with each project's placement facts added."""
    facts = placement_facts(projects, apps_root)
    return {key: {**fields, **facts.get(key, {})} for key, fields in tree.items()}
