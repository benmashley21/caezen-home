"""Git worktrees of a moved repo: list them before the move, repair their links after it.

A worktree records its path in the main repo, and its own .git file points back at the main repo. Moving the
folder breaks both, so after the rename `git worktree repair` rewrites them to the new paths. Both directions
are recorded so a rollback can point them back at the old folder.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from caezen_move_paths import as_renames, long_path, same_or_under


class GitRepairError(Exception):
    """git could not repair a moved repo's worktrees; the message is user-facing."""


@dataclass
class RepoWorktrees:
    old: str                                     # the repo's folder before the move
    new: str                                     # its folder after
    worktrees: list = field(default_factory=list)  # linked worktree paths, as they were before the move


def worktrees_under(roots, folder: str, warnings: list) -> list:
    """Linked worktrees of the repo at folder that live inside it. Nothing when folder is not a repo."""
    if not os.path.exists(long_path(Path(folder) / ".git")):
        return []
    try:
        done = roots.git(["worktree", "list", "--porcelain"], folder)
    except (OSError, ValueError) as exc:
        warnings.append(f"git worktrees of {folder} could not be listed ({exc})")
        return []
    if done.returncode != 0:
        warnings.append(f"git worktrees of {folder} could not be listed ({(done.stderr or '').strip()})")
        return []
    paths = [line[len("worktree "):].strip() for line in done.stdout.splitlines() if line.startswith("worktree ")]
    return [p for p in paths[1:] if same_or_under(p, folder)]  # the first entry is the main working tree


def plan_repairs(roots, updates, warnings: list) -> list:
    """RepoWorktrees for every moved folder that is a repo with worktrees inside it."""
    found = []
    for _, old, new in updates:
        listed = worktrees_under(roots, old, warnings)
        if listed:
            found.append(RepoWorktrees(old=str(old), new=str(new), worktrees=listed))
    return found


def repair(roots, repo: RepoWorktrees, renames, undo) -> str:
    """Runs git worktree repair in the moved repo, for its worktrees at their new paths. Returns git's output."""
    renames = as_renames(renames)
    new_paths = [renames.map(path) for path in repo.worktrees]
    output = []
    for args, cwd in ((["worktree", "repair"], repo.new), (["worktree", "repair", *new_paths], repo.new)):
        done = roots.git(args, cwd)
        output.append((done.stdout or "") + (done.stderr or ""))
        if done.returncode != 0:
            raise GitRepairError(f"git worktree repair failed in {repo.new}: {(done.stderr or '').strip()}")
    undo.add(f"point the worktrees of {repo.old} back at the old folder", lambda: _point_back(roots, repo), phase=3)
    return "".join(output).strip()


def _point_back(roots, repo: RepoWorktrees) -> None:
    """The undo for repair: git's own result is checked, so a worktree left pointing at the new folder is reported."""
    done = roots.git(["worktree", "repair", *repo.worktrees], repo.old)
    if done.returncode != 0:
        raise GitRepairError(f"git worktree repair failed in {repo.old}: {(done.stderr or '').strip()}")
