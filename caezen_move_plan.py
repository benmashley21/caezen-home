"""Plan for moving a project: which folders rename, which group folders are created, what blocks, and the steps.

build_plan only reads. It works out the folders (the moved project, its sub-projects inside or outside its folder,
and a group that gains a folder), checks every move, and counts what the chat history and config updates will touch.
caezen_move carries the plan out.
"""
import ntpath
import os
from dataclasses import dataclass, field

import caezen_move_config as config
import caezen_move_git as gitfix
import caezen_move_history as history
from caezen_chats import safe_id
from caezen_data import Job
from caezen_move_home import Placement, add_riders, place_children
from caezen_move_paths import clean, long_path, norm_key, same_or_under
from caezen_projects import ProjectError, clean_folder_name
from caezen_sync_scope import SHARE_FIRST, sharing_changes
from caezen_tree import TreeError, check_parent, children_of


@dataclass
class Plan:
    key: str
    new_parent: str
    renames: list = field(default_factory=list)   # (old, new) folders renamed on disk; the moved project's comes first
    creates: list = field(default_factory=list)   # (key, new) group folders made before any rename
    updates: list = field(default_factory=list)   # (key, old, new) every project whose folder path changes
    history: list = field(default_factory=list)   # HistoryMatch for each encoded folder of chat history
    repos: list = field(default_factory=list)     # RepoWorktrees to repair once the folders are renamed
    blockers: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    stoppable: list = field(default_factory=list)      # {session, id, title} for each running chat that could be stopped
    running_blockers: list = field(default_factory=list)  # the blocker messages that come from running chats
    gather: bool = False   # the project itself stays and only its sub-projects' folders move


def _path(row: dict) -> str:
    return clean(row.get("path") or "")


def _parent(row: dict) -> str:
    return str(row.get("parent") or "")


def _name(row: dict) -> str:
    return row.get("name") or row["key"]


def _step(kind: str, frm: str, to: str, detail: str) -> dict:
    return {"kind": kind, "from": frm, "to": to, "detail": detail}


def _count(n: int, word: str, plural: str = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def _group_folder(byk: dict, key: str, apps_root) -> str:
    """The folder a folder-less group gets: inside its nearest ancestor folder that is not in a repository, or else in the Projects folder."""
    return ntpath.join(Placement(byk, apps_root).home(_parent(byk[key])), clean_folder_name(_name(byk[key])))


def build_plan(rows: list, key: str, new_parent: str, roots) -> Plan:
    byk = {r["key"]: r for r in rows}
    if key not in byk:
        raise ProjectError("Couldn't find that project. Try Refresh.")
    row = byk[key]
    plan = Plan(key=key, new_parent=new_parent)
    if row.get("misc"):
        plan.blockers.append("Misc stays at the top level, so it can't move.")
        return plan
    if new_parent == _parent(row):
        return plan
    parents = {r["key"]: _parent(r) for r in rows}
    misc = {r["key"] for r in rows if r.get("misc")}
    try:
        check_parent(parents, misc, key, new_parent)
    except TreeError as exc:
        plan.blockers.append(str(exc))
        return plan
    if sharing_changes(rows, key, new_parent):
        plan.blockers.append(SHARE_FIRST)
        return plan
    _folder_moves(plan, rows, byk, roots)
    if not plan.blockers:
        _check_folders(plan, byk, roots)
    _steps(plan, byk, roots)
    return plan


def _folder_moves(plan: Plan, rows: list, byk: dict, roots) -> None:
    row = byk[plan.key]
    old = _path(row)
    pl = Placement(byk, roots.apps_root)
    pl.parents[plan.key] = plan.new_parent  # judged from where it is going
    anchor = None
    try:
        anchor = _anchor(plan, rows, byk, roots, pl)
    except ProjectError as exc:
        plan.blockers.append(str(exc))
        return
    moved = []
    if anchor and norm_key(anchor) != norm_key(old):
        plan.renames.append((old, anchor))
        plan.updates.append((plan.key, old, anchor))
        pl.carry(plan.key, old, anchor, old)
        moved.append((old, anchor))
    if old:  # a group has no folder of its own, so there is nothing to carry or gather yet
        place_children(plan, pl, plan.key, moved)
    add_riders(plan, byk)
    subs = [_name(byk[k]) for k, o, _ in plan.updates
            if k != plan.key and any(norm_key(o) == norm_key(ro) for ro, _ in plan.renames)]
    if subs:
        plan.warnings.append(f"Also moves {_count(len(subs), 'sub-project folder')} into place: {', '.join(subs)}.")


def _anchor(plan: Plan, rows: list, byk: dict, roots, pl: Placement):
    """The folder the moved project's own folder ends up in, or None when it has no folder or none to move to."""
    row = byk[plan.key]
    old = _path(row)
    old_parent = byk.get(_parent(row))
    if plan.new_parent:
        target = byk[plan.new_parent]
        base = _path(target)
        if not base and old:  # a folder-less group gets a folder the moment a folder moves into it
            base = _group_folder(byk, plan.new_parent, roots.apps_root)
            plan.creates.append((plan.new_parent, base))
            kids = [k for k in children_of({r["key"]: _parent(r) for r in rows}).get(plan.new_parent, [])
                    if _path(byk[k])]
            if kids:
                plan.warnings.append(f"{_name(target)} now has a folder, and its existing sub-projects keep their own folders.")
        elif base and old:
            home = pl.home(plan.new_parent)
            if norm_key(home) != norm_key(base):
                plan.warnings.append(f"{_name(target)} is a Git repository (or sits inside one), so {_name(row)} goes in {home} "
                                     "instead: a project inside a repository shows up there as untracked files.")
                base = home
        return ntpath.join(base, ntpath.basename(old)) if old and base else None
    if old and old_parent and _path(old_parent) and same_or_under(old, _path(old_parent)):
        return ntpath.join(str(roots.apps_root), ntpath.basename(old))  # out of its old parent: the Projects folder
    return None


def build_gather_plan(rows: list, key: str, roots) -> Plan:
    """What gathering key's sub-projects would do: key stays, and each descendant out of place moves into its home."""
    byk = {r["key"]: r for r in rows}
    if key not in byk:
        raise ProjectError("Couldn't find that project. Try Refresh.")
    plan = Plan(key=key, new_parent=_parent(byk[key]), gather=True)
    pl = Placement(byk, roots.apps_root)
    place_children(plan, pl, key, [], skip_missing=True)
    add_riders(plan, byk)
    if not plan.blockers:
        _check_folders(plan, byk, roots)
    _steps(plan, byk, roots)
    return plan


def _check_folders(plan: Plan, byk: dict, roots) -> None:
    # a folder can land inside a group folder or a folder that this same move creates or renames
    planned = {norm_key(new) for _, new in plan.creates} | {norm_key(new) for _, new in plan.renames}
    seen = set()
    for _, new in [*plan.creates, *plan.renames]:
        if norm_key(new) in seen:
            plan.blockers.append(f"Two folders would both become {new}, so nothing was moved")
        seen.add(norm_key(new))
    for old, new in plan.renames:
        if not os.path.isdir(long_path(old)):
            plan.blockers.append(f"Folder not found: {old}")
        parent = ntpath.dirname(new)
        if not os.path.isdir(long_path(parent)) and norm_key(parent) not in planned:
            plan.blockers.append(f"Location not found: {parent}")
        if os.path.lexists(long_path(new)):
            plan.blockers.append(f"A folder already exists at {new}, so nothing was moved")
        if same_or_under(new, old):
            plan.blockers.append(f"A folder can't be moved inside itself ({old})")
        if old[:2].lower() != new[:2].lower():
            plan.blockers.append(f"{new} is on another drive, so the folder can't be moved in one step")
        for other, _ in plan.renames:
            if norm_key(other) != norm_key(old) and same_or_under(other, old):
                plan.blockers.append(f"{old} holds {other}, which also moves, so move those folders separately")
    for _, new in plan.creates:
        if not os.path.isdir(long_path(ntpath.dirname(new))):
            plan.blockers.append(f"Location not found: {ntpath.dirname(new)}")
        if os.path.lexists(long_path(new)):
            plan.blockers.append(f"A folder already exists at {new}, so nothing was moved")
    moving = {key for key, _, _ in plan.updates}
    for key, _, new in plan.updates:
        for other in byk.values():
            if other["key"] not in moving and _path(other) and norm_key(_path(other)) == norm_key(new):
                plan.blockers.append(f"That folder already belongs to {_name(other)}.")
    if plan.renames:
        _check_running(plan, byk, roots)


def agent_running(agent: dict) -> bool:
    """The chat list's rule (Job.running): a background chat holds its folder while busy or idle and not finished."""
    return Job(str(agent.get("id") or ""), str(agent.get("status") or ""), str(agent.get("state") or "")).running


def _offer_stop(plan: Plan, agent: dict) -> None:
    """A running chat whose id is safe to pass to claude stop can be stopped from the move dialog."""
    session, short = str(agent.get("sessionId") or ""), str(agent.get("id") or "")
    if not session or not safe_id(short) or any(c["session"] == session for c in plan.stoppable):
        return
    title = str(agent.get("name") or "").strip() or "a background chat"
    plan.stoppable.append({"session": session, "id": short, "title": title})


def _check_running(plan: Plan, byk: dict, roots) -> None:
    try:
        agents = roots.running()
    except Exception as exc:  # if the chats cannot be asked about, nothing is moved
        plan.blockers.append(f"Couldn't check for running chats ({exc}), so nothing was moved.")
        return
    owners = {_path(r): r for r in byk.values() if _path(r)}
    for agent in agents:
        cwd = agent.get("cwd")
        if not agent_running(agent) or not isinstance(cwd, str):
            continue
        for old, _ in plan.renames:
            if same_or_under(cwd, old):
                owner = owners.get(clean(old))
                name = _name(owner) if owner else ntpath.basename(old)
                message = f"{name} is running there — stop it first"
                if message not in plan.blockers:
                    plan.blockers.append(message)
                    plan.running_blockers.append(message)
                _offer_stop(plan, agent)


def _steps(plan: Plan, byk: dict, roots) -> None:
    row = byk[plan.key]
    if plan.new_parent != _parent(row):
        target = _name(byk[plan.new_parent]) if plan.new_parent else ""
        detail = f"Put {_name(row)} inside {target}" if target else f"Move {_name(row)} to the top level"
        plan.steps.append(_step("tree", _parent(row), plan.new_parent, detail))
    for key, new in plan.creates:
        plan.steps.append(_step("create_folder", "", new, f"Create group folder {new}"))
    for old, new in plan.renames:
        plan.steps.append(_step("move_folder", old, new, f"Move folder {old} → {new}"))
    if plan.renames:
        plan.history = history.find_matches(roots.claude_projects, plan.renames, [_path(r) for r in byk.values()])
        for match in plan.history:
            clashes = history.conflicts(match)
            if clashes:
                plan.blockers.append(f"Claude chat history for {match.new} already has {', '.join(clashes)}, so nothing was moved")
        if plan.history:
            chats = sum(history.chat_count(m) for m in plan.history)
            plan.steps.append(_step("chat_history", "", "", f"Move {_count(len(plan.history), 'chat history', 'chat histories')} "
                                                           f"({_count(chats, 'chat')})"))
    memory = config.memory_changes(roots, plan.updates, plan.warnings)
    if memory:
        plan.steps.append(_step("memory_link", "", "", f"Update {_count(len(memory), 'Claude memory link')}"))
    trust = config.trust_changes(roots, plan.renames, plan.warnings)
    if trust:
        plan.steps.append(_step("folder_trust", "", "", f"Update folder trust ({len(trust)})"))
    if plan.renames:
        background = config.background_files(roots, plan.renames, plan.history, plan.warnings)
        if background:
            plan.steps.append(_step("background_chat", "", "", f"Update {_count(len(background), 'background chat')}"))
    plan.repos = gitfix.plan_repairs(roots, plan.updates, plan.warnings)
    worktrees = sum(len(r.worktrees) for r in plan.repos)
    if worktrees:
        plan.steps.append(_step("git_worktree", "", "", f"Repair {_count(worktrees, 'git worktree')}"))
    profiles = config.terminal_changes(roots, plan.renames, plan.warnings)
    if profiles:
        plan.steps.append(_step("terminal_profile", "", "", f"Update {_count(len(profiles), 'Windows Terminal profile')}"))
    subs = [u for u in plan.updates if u[0] != plan.key]
    if subs:
        plan.steps.append(_step("project_paths", "", "", f"Update {_count(len(subs), 'sub-project path')}"))
