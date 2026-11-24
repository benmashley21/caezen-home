"""Per-chat app state for Caezen Home: pinned and archived chats, the rows get_data sends, and the
`claude stop` / `claude rm` calls.

State lives in chat-state.json in the data folder, as {chat id: {"pinned", "archived", "pinned_at", "archived_at"}}.
An entry with neither flag set and no title_override (the name Caezen Home shows, set by Rename) is dropped.
Nothing here imports the UI or the bridge.
"""
import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from caezen_data import CHAT_STATE_FILE, assign_project

log = logging.getLogger("caezen_chats")
CLAUDE_TIMEOUT = 30  # seconds for `claude stop` or `claude rm`
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")  # a short session id is passed to claude as an argument
TITLE_MAX = 120  # characters in a name set with Rename


class ChatError(Exception):
    """A chat action was refused before anything changed; the message is user-facing."""


def safe_id(value: str) -> bool:
    return bool(SAFE_ID.match(value or ""))


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ----- the state file -----


def load_state(path: Path = CHAT_STATE_FILE) -> tuple:
    """Returns (state dict, error or None). A missing file is empty; an unreadable one is empty with a message."""
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return {}, f"{path.name} could not be read; ignoring it"
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}, None


def _backup_path(path: Path) -> Path:
    """The first free name of chat-state.json.corrupt, chat-state.json.corrupt-2, ... so no backup is overwritten."""
    first = path.with_name(path.name + ".corrupt")
    if not first.exists():
        return first
    n = 2
    while True:
        candidate = path.with_name(f"{path.name}.corrupt-{n}")
        if not candidate.exists():
            return candidate
        n += 1


def save_state(state: dict, path: Path = CHAT_STATE_FILE) -> None:
    """Writes the state atomically. An unreadable file is copied aside first; if that copy fails, nothing is written."""
    _, err = load_state(path)
    if err:
        backup = _backup_path(path)
        shutil.copyfile(path, backup)  # raises OSError, so the caller refuses the save and the file stays as it was
        log.warning("%s was unreadable; copied it to %s before saving", path.name, backup.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def clean_title(title) -> str:
    return " ".join(str(title or "").split())


def set_title(state: dict, chat_id: str, title: str) -> dict:
    """Sets the name Caezen Home shows for a chat. An empty name removes it, so the chat's own title shows again."""
    row = dict(state.get(chat_id, {}))
    if title:
        row["title_override"] = title
    else:
        row.pop("title_override", None)
    return _tidy(state, chat_id, row)


def shown_title(state: dict, chat_id: str, title: str) -> str:
    override = state.get(chat_id, {}).get("title_override")
    return override if isinstance(override, str) and override else title


def _tidy(state: dict, chat_id: str, row: dict) -> dict:
    out = {k: v for k, v in state.items() if k != chat_id}
    if row.get("pinned") or row.get("archived") or row.get("title_override"):
        out[chat_id] = row
    return out


def set_pinned(state: dict, chat_id: str, pinned: bool, at: str) -> dict:
    row = dict(state.get(chat_id, {}))
    row["pinned"] = bool(pinned)
    if pinned:
        row["pinned_at"] = at
    else:
        row.pop("pinned_at", None)
    return _tidy(state, chat_id, row)


def set_archived(state: dict, chat_id: str, archived: bool, at: str) -> dict:
    row = dict(state.get(chat_id, {}))
    row["archived"] = bool(archived)
    if archived:
        row.pop("pinned", None)  # an archived chat is never pinned
        row.pop("pinned_at", None)
        row["archived_at"] = at
    else:
        row.pop("archived_at", None)
    return _tidy(state, chat_id, row)


def flags(state: dict, chat_id: str) -> tuple:
    row = state.get(chat_id, {})
    return bool(row.get("pinned")), bool(row.get("archived"))


# ----- rows for get_data -----


def chat_rows(chats: list, projects: list, overrides: dict, state: dict, jobs: dict) -> list:
    """The chats as the page gets them: project, flags and background record, pinned first, then newest.

    Archived chats stay in the list (flagged) so the Archived view can show them; counts leave them out."""
    rows = []
    for c in chats:
        pinned, archived = flags(state, c.id)
        job = jobs.get(c.id)
        rows.append({
            "id": c.id, "title": shown_title(state, c.id, c.title), "mtime": c.mtime, "msgs": c.msgs, "cwd": c.cwd,
            "project": assign_project(c, projects, overrides).key,
            "pinned": pinned, "archived": archived,
            "job": {"id": job.short_id, "status": job.status, "state": job.state} if job else None,
        })
    rows.sort(key=lambda r: (not r["pinned"], -r["mtime"]))
    return rows


# ----- claude stop / rm -----


def stop_argv(claude: str, short_id: str) -> list:
    return [claude, "stop", short_id]


def rm_argv(claude: str, short_id: str) -> list:
    return [claude, "rm", short_id]


def run_claude(run, argv: list, cwd: str = None) -> tuple:
    """Runs one claude command, in cwd when given. Returns (ok, message); the message is the reason when it is not ok."""
    verb = argv[1]
    extra = {"cwd": cwd} if cwd else {}
    try:
        proc = run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CLAUDE_TIMEOUT,
                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **extra)
    except subprocess.TimeoutExpired:
        return False, f"claude {verb} timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"claude {verb} failed: {exc}"
    if proc.returncode != 0:
        detail = ((proc.stderr or "") or (proc.stdout or "")).strip()[-200:] or f"exit {proc.returncode}"
        return False, f"claude {verb} failed: {detail}"
    return True, ""
