"""Moves a Caezen Home project: its folder on disk, then everything keyed to that path.

plan_move describes the move and changes nothing. apply_move re-plans, refuses any blocker, checks the folders are
not in use, backs up every file it will touch, then carries out the steps in order: create group folders, rename
folders, move Claude chat history, memory links, folder trust, background chats, git worktrees, Windows Terminal
profiles and last projects.json. Each step adds an undo; a failure runs the undos and says what was put back.
"""
import copy
import json
import logging
import ntpath
import os
import shutil
from pathlib import Path

import caezen_move_config as config
import caezen_move_git as gitfix
import caezen_move_history as history
import caezen_move_holders as holders
from caezen_move_plan import build_gather_plan, build_plan
from caezen_move_paths import Undo, as_renames, long_path, rename_retrying
from caezen_move_roots import MoveRoots, default_roots
from caezen_projects import ProjectError
from caezen_projects import _place  # the same placement rule ProjectStore.edit uses

log = logging.getLogger("caezen_move")
PROBE_SUFFIX = ".caezen-move-check"
ALREADY_THERE = "Already there — nothing to move"
RUNNING, INTERRUPTED = "running", "interrupted"


def _rename(roots: MoveRoots, src, dst) -> None:
    """roots.rename, retried while antivirus briefly holds a folder that was just touched."""
    rename_retrying(roots.rename, src, dst)


class MoveRefused(Exception):
    """The folder is in use, so the move stopped before anything changed. The message is user-facing."""


class MoveStuck(RuntimeError):
    """A folder was renamed to its probe name and could not be renamed back. The message tells the user what to do."""


class Journal:
    """The backup folder for one move: copies of what will change, a manifest of every step, and a final move log."""

    def __init__(self, folder: Path, key: str, new_parent: str, gather: bool = False):
        self.folder = Path(folder)
        self.record = {"key": key, "new_parent": new_parent, "gather": gather, "status": RUNNING, "backups": [], "steps": []}

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=False)
        self.write()

    def copy(self, src, name: str) -> None:
        if not Path(src).exists():
            return
        shutil.copy2(src, self.folder / name)
        self.record["backups"].append({"original": str(src), "copy": name})
        self.write()

    def step(self, kind: str, detail: str) -> None:
        self.record["steps"].append({"kind": kind, "detail": detail})
        self.write()

    def write(self) -> None:
        (self.folder / "manifest.json").write_text(json.dumps(self.record, indent=2, ensure_ascii=False), encoding="utf-8")

    def finish(self, status: str, summary: dict) -> None:
        """Records the final status. A folder that never got made (the move stopped before its backup) is logged, not raised."""
        self.record["status"] = status
        try:
            self.write()
            (self.folder / "move_log.json").write_text(
                json.dumps({**summary, "status": status, "steps": self.record["steps"]}, indent=2, ensure_ascii=False),
                encoding="utf-8")
        except OSError:
            log.exception("the move's backup folder could not be updated: %s", self.folder)


def load_rows(path) -> list:
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProjectError(f"projects.json is invalid: {exc}") from exc
    if not isinstance(rows, list) or not all(isinstance(r, dict) and "key" in r for r in rows):
        raise ProjectError("projects.json is invalid: expected a list of projects")
    return rows


def _result(ok: bool, message: str, backup: str = "", warnings=(), steps=()) -> dict:
    return {"ok": ok, "message": message, "backup": backup, "warnings": list(warnings), "steps": list(steps)}


def _plan_result(plan) -> dict:
    stop_only = bool(plan.stoppable) and all(b in plan.running_blockers for b in plan.blockers)
    result = {"ok": not plan.blockers, "steps": plan.steps, "warnings": plan.warnings, "blockers": plan.blockers,
              "stoppable": plan.stoppable, "stop_only": stop_only}
    if plan.gather:
        result["targets"] = _targets(plan)
    return result


def _targets(plan) -> list:
    """The folders a gather moves things into, for the dialog and the message. Empty for a move."""
    if not plan.gather:
        return []
    found = []
    for _, new in plan.renames:
        if ntpath.dirname(new) not in found:
            found.append(ntpath.dirname(new))
    return found


def plan_move(key: str, new_parent: str, roots: MoveRoots = None, rows: list = None) -> dict:
    """What moving key inside new_parent would do. rows replaces projects.json (used to plan an unsaved group)."""
    roots = roots or default_roots()
    rows = load_rows(roots.projects_file) if rows is None else rows
    return _plan_result(build_plan(rows, key, (new_parent or "").strip(), roots))


def plan_gather(key: str, roots: MoveRoots = None, rows: list = None) -> dict:
    """What moving key's sub-project folders inside its own folder (or its nearest non-repository ancestor's) would do."""
    roots = roots or default_roots()
    rows = load_rows(roots.projects_file) if rows is None else rows
    return _plan_result(build_gather_plan(rows, key, roots))


def apply_move(key: str, new_parent: str, roots: MoveRoots) -> dict:
    new_parent = (new_parent or "").strip()
    rows = load_rows(roots.projects_file)
    plan = build_plan(rows, key, new_parent, roots)
    name = next(r.get("name", key) for r in rows if r["key"] == key)
    target = next((r.get("name", r["key"]) for r in rows if r["key"] == new_parent), "")
    where = f"inside {target}" if target else "to the top level"
    return _apply(plan, rows, roots, key, new_parent, f"Moved {name} {where}")


def apply_gather(key: str, roots: MoveRoots) -> dict:
    rows = load_rows(roots.projects_file)
    plan = build_gather_plan(rows, key, roots)
    name = next(r.get("name", key) for r in rows if r["key"] == key)
    return _apply(plan, rows, roots, key, plan.new_parent, f"Moved the sub-project folders of {name} into {', '.join(_targets(plan))}")


def _apply(plan, rows: list, roots: MoveRoots, key: str, new_parent: str, message: str) -> dict:
    if plan.blockers:
        return _result(False, "Nothing was moved: " + "; ".join(plan.blockers), warnings=plan.warnings, steps=plan.steps)
    if not plan.steps:  # the parent is already this one: no folder, chat, config or projects.json line would change
        return _result(True, ALREADY_THERE, warnings=plan.warnings)

    stamp = roots.clock().strftime("%Y%m%d-%H%M%S")
    journal = Journal(_free_folder(Path(roots.backup_root), f"{stamp}-{'gather' if plan.gather else 'move'}-{key}"),
                      key, new_parent, plan.gather)
    undo = Undo()
    warnings = list(plan.warnings)
    try:
        _preflight(plan, roots, _folder_names(rows))
        journal.start()
        _backup(plan, roots, journal)
        _execute(plan, rows, roots, journal, undo, warnings)
    except MoveRefused as exc:
        return _result(False, str(exc), warnings=warnings, steps=plan.steps)
    except BaseException as exc:  # an interrupt also rolls back, then goes on up
        log.exception("move of %s stopped; rolling back", key)
        done, problems = undo.run()
        journal.finish("rolled back" if not problems else "rollback incomplete",
                       {"message": str(exc), "rolled_back": done, "problems": problems, "warnings": warnings})
        folder = str(journal.folder) if journal.folder.is_dir() else ""
        if isinstance(exc, MoveStuck):
            return _result(False, str(exc), backup=folder, warnings=warnings, steps=plan.steps)
        if not isinstance(exc, Exception):
            raise
        return _result(False, _failure_message(exc, done, problems, journal.folder),
                       backup=folder, warnings=warnings, steps=plan.steps)

    journal.finish("done", {"message": message, "warnings": warnings})
    return _result(True, message, backup=str(journal.folder), warnings=warnings, steps=plan.steps)


def interrupted_moves(backup_root) -> list:
    """Moves whose backup manifest still says running: Caezen Home was closed or crashed part-way through them."""
    root = Path(backup_root)
    if not root.is_dir():
        return []
    found = []
    for folder in sorted(root.iterdir()):
        try:
            record = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("status") == RUNNING:
            steps = [s for s in record.get("steps", []) if isinstance(s, dict)]
            found.append({"folder": str(folder), "key": str(record.get("key") or ""),
                          "new_parent": str(record.get("new_parent") or ""), "gather": bool(record.get("gather")), "steps": steps})
    return found


def dismiss_interrupted(folder) -> None:
    """Marks an interrupted move as seen, so it is not offered again. The caller checks folder is a backup folder."""
    manifest = Path(folder) / "manifest.json"
    record = json.loads(manifest.read_text(encoding="utf-8"))
    if record.get("status") == RUNNING:
        record["status"] = INTERRUPTED
        manifest.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")


def _free_folder(root: Path, name: str) -> Path:
    """root/name, or name-2, name-3 and so on when an earlier move in the same second already took it."""
    folder, number = root / name, 1
    while os.path.lexists(long_path(folder)):
        number += 1
        folder = root / f"{name}-{number}"
    return folder


def _failure_message(exc, done: list, problems: list, folder: Path) -> str:
    if problems:
        return (f"The move failed: {exc}. Some steps could not be put back ({'; '.join(problems)}). "
                f"The backup is in {folder}.")
    return f"The move failed: {exc}. Rolled back {len(done)} step(s), so nothing was moved."


def _folder_names(rows: list) -> dict:
    """{folder: project name}, so a refusal can name the project and not just its folder."""
    return {os.path.normcase(os.path.normpath(r["path"])): r.get("name") or r["key"] for r in rows if r.get("path")}


def _preflight(plan, roots: MoveRoots, names: dict = None) -> None:
    """Renames each folder to a probe name and back. Files open in an editor or terminal make the rename fail."""
    for old, _ in plan.renames:
        probe = old + PROBE_SUFFIX
        if os.path.lexists(long_path(probe)):
            raise MoveRefused(f"{probe} already exists, so nothing was moved")
        try:
            _rename(roots, old, probe)
        except OSError:
            raise MoveRefused(holders.holders_message(
                (names or {}).get(os.path.normcase(os.path.normpath(old)), Path(old).name), old, holders.find_holders(old))) from None
        try:
            _rename(roots, probe, old)
        except OSError as exc:
            raise MoveStuck(f"{probe} could not be renamed back to {old} ({exc}); rename it back by hand") from exc


def _backup(plan, roots: MoveRoots, journal: Journal) -> None:
    journal.copy(roots.projects_file, "projects.json")
    journal.copy(roots.memory_projects, "claude-memory-projects.json")
    journal.copy(roots.claude_config, ".claude.json")
    journal.copy(roots.wt_settings, "wt-settings.json")
    for path in config.background_files(roots, plan.renames, plan.history):
        journal.copy(path, f"jobs-{path.parent.name}-state.json")


def _execute(plan, rows: list, roots: MoveRoots, journal: Journal, undo: Undo, warnings: list) -> None:
    renames = as_renames(plan.renames)  # resolves 8.3 names while the old folders still exist
    for _, new in plan.creates:
        os.mkdir(long_path(new))
        undo.add(f"remove the new group folder {new}", lambda p=new: os.rmdir(long_path(p)), phase=2)
        journal.step("create_folder", new)
    for old, new in renames:
        _rename(roots, old, new)
        undo.add(f"move {new} back to {old}", lambda o=old, n=new: _rename(roots, n, o), phase=2)
        journal.step("move_folder", f"{old} → {new}")
    renames.forget()  # what a path resolves to changed with the folders
    sizes: dict = {}
    for match in plan.history:
        history.migrate(match, renames, journal.folder, sizes, undo)
        journal.step("chat_history", str(match.dst))
    journal.step("memory_link", str(config.update_memory_links(roots, plan.updates, undo)))
    warnings.extend(config.update_folder_trust(roots, renames, undo))
    journal.step("folder_trust", "updated")
    config.update_background_chats(roots, renames, plan.history, sizes, undo)
    journal.step("background_chat", "updated")
    for repo in plan.repos:
        output = gitfix.repair(roots, repo, renames, undo)
        journal.step("git_worktree", f"{repo.new}: {output or 'repaired'}")
    _, profile_warnings = config.update_terminal_profiles(roots, renames, undo)
    warnings.extend(profile_warnings)
    journal.step("terminal_profile", "updated")
    config.atomic_write(roots.projects_file, json.dumps(rows_after(rows, plan), indent=2, ensure_ascii=False) + "\n", undo)
    journal.step("projects_json", str(roots.projects_file))


def rows_after(rows: list, plan) -> list:
    """projects.json rows with every changed path, the new parent and the placement a move gets."""
    updated = copy.deepcopy(rows)
    byk = {r["key"]: r for r in updated}
    for key, _, new in plan.updates:
        byk[key]["path"] = new
    for key, new in plan.creates:
        byk[key]["path"] = new
    if plan.gather:  # the project stays where it is in the tree
        return updated
    row = byk[plan.key]
    if plan.new_parent:
        row["parent"] = plan.new_parent
    else:
        row.pop("parent", None)
    _place(updated, row, plan.new_parent)
    return updated
