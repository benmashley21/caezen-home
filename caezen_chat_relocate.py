"""Moves one chat's Claude history into its project's folder, the way the manual procedure does.

A background chat is keyed to the folder it started in: its transcript sits under the encoded name of that folder.
plan_relocate only reads. apply_relocate backs everything up, copies the transcript and its side folder under the
encoded name of the project folder (rewriting only "cwd" values that equal the old folder, exactly), updates the
chat's job record, then removes the originals. A failure puts every change back; the backup is kept either way.
"""
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from caezen_chats import ChatError
from caezen_memory import encode
from caezen_move_config import _offset, atomic_write
from caezen_move_history import _copy_jsonl, _copy_tree, _undo_created, rewrite_line
from caezen_move_paths import Renames, Undo, clean, long_path, make_dirs, norm_key

log = logging.getLogger("caezen_chat_relocate")
DRIVE_ROOT = re.compile(r"[a-z]:")
PROFILE = re.compile(r"[a-z]:\\users\\[^\\]+")  # any user's profile folder, this machine's or another's


@dataclass
class Plan:
    chat_id: str
    old: str  # the folder the chat started in
    new: str  # the project's folder
    src: Path = None  # the transcript as it is now
    dst: Path = None  # where its copy goes
    job_state: Path = None  # the background job record, when there is one
    blockers: list = field(default_factory=list)
    stoppable: bool = False  # the only blocker is a running chat, which the stop-first flow can stop
    default: bool = False  # whether "also move the chat" is ticked by default
    rewrites: int = 0  # transcript lines whose cwd changes
    noop: bool = False  # the chat already starts in the project's folder


def default_relocate(cwd, home) -> bool:
    """Ticked by default when the chat started in the home folder, a drive root, or any user's profile folder."""
    c = norm_key(cwd or "") if cwd else ""
    if not c:
        return False
    return c == norm_key(home) or bool(DRIVE_ROOT.fullmatch(c)) or bool(PROFILE.fullmatch(c))


def find_transcript(root, sid: str, old: str):
    """The chat's transcript: under the encoded old folder, else the one folder that holds this chat id. None if neither."""
    root = Path(root)
    name = f"{sid}.jsonl"
    first = root / encode(clean(old)) / name
    if os.path.isfile(long_path(first)):
        return first
    if not os.path.isdir(long_path(root)):
        return None
    hits = [root / e.name / name for e in os.scandir(long_path(root))
            if e.is_dir(follow_symlinks=False) and os.path.isfile(long_path(root / e.name / name))]
    return hits[0] if len(hits) == 1 else None


def _session_of(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("sessionId") if isinstance(data, dict) else None


def find_job_state(jobs_dir, sid: str, short: str):
    """The job record whose sessionId is this chat: the folder named by its short id first, then every record."""
    jobs = Path(jobs_dir)
    candidates = [jobs / short / "state.json"] if short else []
    candidates += sorted(jobs.glob("*/state.json")) if jobs.is_dir() else []
    for path in candidates:
        if os.path.isfile(long_path(path)) and _session_of(path) == sid:
            return path
    return None


def _readable_object(path: Path) -> bool:
    try:
        return isinstance(json.loads(path.read_text(encoding="utf-8")), dict)
    except (OSError, ValueError):
        return False


def _has_link(folder: Path) -> bool:
    for _, dirs, _ in os.walk(long_path(folder)):
        if any(os.path.isjunction(os.path.join(long_path(folder), d)) for d in dirs):
            return True
    return False


def count_rewrites(src: Path, old: str, new: str) -> int:
    count = 0
    renames = Renames([(old, new)])
    with open(long_path(src), "rb") as fh:
        for raw in fh:
            if rewrite_line(raw.decode("utf-8", "surrogateescape"), renames, exact=True)[1]:
                count += 1
    return count


def plan_relocate(chat, project, job, roots) -> Plan:
    """What moving chat into project would do. Reads the folders; changes nothing. Refusals are blockers."""
    plan = Plan(chat.id, clean(chat.cwd or ""), clean(project.path or ""),
                default=default_relocate(chat.cwd, roots.home))
    if not project.path:
        plan.blockers.append("Groups have no folder, so there is nowhere to move the chat's history.")
        return plan
    if not plan.old:
        plan.blockers.append("This chat has no folder on record, so it can't be moved.")
        return plan
    if norm_key(plan.old) == norm_key(plan.new):
        plan.noop = True
        return plan
    if job is not None and job.running:
        plan.blockers.append("It's still running. Stop it first.")
        plan.stoppable = True
    src = find_transcript(roots.claude_projects, chat.id, plan.old)
    if src is None:
        plan.blockers.append("Claude's history for this chat wasn't found, so nothing was moved.")
        return plan
    plan.src = src
    plan.dst = Path(roots.claude_projects) / encode(plan.new) / f"{chat.id}.jsonl"
    if os.path.exists(long_path(plan.dst)):
        plan.blockers.append(f"A copy of this chat is already in {plan.dst.parent.name}, so nothing was moved")
    side = src.parent / chat.id
    if os.path.isdir(long_path(side)) and _has_link(side):
        plan.blockers.append("The chat's folder holds a link, which this move does not copy, so nothing was moved.")
    plan.job_state = find_job_state(roots.jobs_dir, chat.id, job.short_id if job else "")
    if plan.job_state is not None and not _readable_object(plan.job_state):
        plan.blockers.append("The background record for this chat could not be read, so nothing was moved.")
    plan.rewrites = count_rewrites(src, plan.old, plan.new)
    return plan


def _free_dir(root: Path, name: str) -> Path:
    path, n = root / name, 2
    while os.path.exists(long_path(path)):
        path = root / f"{name}-{n}"
        n += 1
    return path


def _manifest(plan: Plan, backup: Path, status: str) -> None:
    data = {"chat": plan.chat_id, "old": plan.old, "new": plan.new, "transcript": str(plan.src),
            "destination": str(plan.dst), "job_state": str(plan.job_state or ""), "status": status}
    Path(long_path(backup / "manifest.json")).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _backup(plan: Plan, backup: Path) -> None:
    """Copies the transcript, the side folder and the job record into the backup, before anything else changes."""
    shutil.copy2(long_path(plan.src), long_path(backup / plan.src.name))
    side = plan.src.parent / plan.chat_id
    if os.path.isdir(long_path(side)):
        shutil.copytree(long_path(side), long_path(backup / plan.chat_id))
    if plan.job_state is not None:
        shutil.copy2(long_path(plan.job_state), long_path(backup / "state.json"))
    _manifest(plan, backup, "running")


def _copy_chat(plan: Plan, renames: list, undo: Undo, created: list, sizes: dict) -> None:
    """Copies the transcript and the side folder under the new name. Every copy is recorded before it is written."""
    undo.add("remove the new copy", lambda: _undo_created(created))
    dst_folder = plan.dst.parent
    if not os.path.isdir(long_path(dst_folder)):
        created.append(dst_folder)
        make_dirs(dst_folder)
    created.append(plan.dst)
    _copy_jsonl(plan.src, plan.dst, renames, exact=True)
    sizes[norm_key(plan.src)] = (os.stat(long_path(plan.src)).st_size, os.stat(long_path(plan.dst)).st_size, plan.dst)
    side_src = plan.src.parent / plan.chat_id
    if os.path.isdir(long_path(side_src)):
        side_dst = plan.dst.parent / plan.chat_id
        created.append(side_dst)
        os.mkdir(long_path(side_dst))
        _copy_tree(side_src, side_dst, renames, created, sizes, exact=True)


def _update_job(plan: Plan, undo: Undo, sizes: dict) -> None:
    """Points the job record at the new folder and transcript, and shifts its read offset to the same place."""
    data = json.loads(plan.job_state.read_text(encoding="utf-8"))
    changed = False
    for key in ("cwd", "originCwd"):
        value = data.get(key)
        if isinstance(value, str) and norm_key(value) == norm_key(plan.old):
            data[key] = plan.new
            changed = True
    link = data.get("linkScanPath")
    if isinstance(link, str) and norm_key(link) == norm_key(plan.src):
        data["linkScanOffset"] = _offset(data.get("linkScanOffset"), sizes.get(norm_key(plan.src)))
        data["linkScanPath"] = str(plan.dst)
        changed = True
    if changed:
        atomic_write(plan.job_state, json.dumps(data, indent=2, ensure_ascii=False), undo)


def _remove_originals(plan: Plan, backup: Path, undo: Undo) -> None:
    """Takes the originals out of the old encoded folder. Each one is in the backup, and a put-back is undone first."""
    kept = backup / plan.src.name
    undo.add("put the original transcript back", lambda: shutil.copy2(long_path(kept), long_path(plan.src)))
    os.unlink(long_path(plan.src))
    side = plan.src.parent / plan.chat_id
    if os.path.isdir(long_path(side)):
        kept_side = backup / plan.chat_id
        undo.add("put the original side folder back", lambda: shutil.copytree(long_path(kept_side), long_path(side)))
        shutil.rmtree(long_path(side))


def apply_relocate(plan: Plan, roots) -> dict:
    """Carries out the plan. Returns {"backup", "moved"}. A failure is undone and raised as ChatError."""
    if plan.blockers:
        raise ChatError("Nothing was moved: " + "; ".join(plan.blockers))
    if plan.noop:
        return {"backup": "", "moved": False}
    stamp = roots.clock().strftime("%Y%m%d-%H%M%S")
    backup = _free_dir(Path(roots.backup_root), f"{stamp}-chat-{plan.chat_id}")
    make_dirs(backup)
    _backup(plan, backup)
    undo, created, sizes = Undo(), [], {}
    renames = Renames([(plan.old, plan.new)])
    try:
        _copy_chat(plan, renames, undo, created, sizes)
        if plan.job_state is not None:
            _update_job(plan, undo, sizes)
        _remove_originals(plan, backup, undo)
    except Exception as exc:
        done, problems = undo.run()
        message = f"The chat was not moved, and the changes were put back: {exc}"
        if problems:
            message = f"The chat was not moved: {exc}. Some changes could not be put back ({'; '.join(problems)}). " \
                      f"The backup is in {backup}."
        log.error("chat move failed: %s", exc)
        raise ChatError(message) from exc
    _manifest(plan, backup, "moved")
    return {"backup": str(backup), "moved": True}
