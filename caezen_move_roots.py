"""Every location a project move reads or writes, as one injectable object, plus the real defaults.

Tests build a MoveRoots over temp folders. Nothing in the move code reads Path.home() or the real folders
directly, so a test run can never touch the real Claude, terminal or Caezen Home data.
"""
import json
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from caezen_data import CLAUDE_PROJECTS, DATA_DIR, PROJECTS_FILE, claude_command
from caezen_move_paths import rename_path
from caezen_projects import CLAUDE_CONFIG, GIT_QUIET, memory_apps_override, projects_folder

WT_SETTINGS = "Microsoft.WindowsTerminal_8wekyb3d8bbwe"


@dataclass
class MoveRoots:
    projects_file: Path        # Caezen Home projects.json
    apps_root: Path            # the Projects folder: default place for folders and groups
    claude_projects: Path      # ~/.claude/projects: chat history by encoded folder
    memory_projects: Path      # claude-memory projects.json: memory links by project name
    claude_config: Path        # ~/.claude.json: folder trust by forward-slash path
    jobs_dir: Path             # ~/.claude/jobs: background chat records
    wt_settings: Path          # Windows Terminal settings.json
    backup_root: Path          # where each move keeps its backup folder
    home: Path                 # the user's profile folder (%USERPROFILE%)
    running: Callable[[], list]          # rows of `claude agents --json`; raises if it cannot be read
    git: Callable[[list, str], object]   # git(args, cwd) -> CompletedProcess
    rename: Callable[[str, str], None] = rename_path
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], datetime] = datetime.now
    memory_apps_known: bool = True  # False: no Projects folder is chosen, so {apps} links in claude-memory are left alone
    memory_apps: Path = None   # what {apps} means in claude-memory's projects.json; None means apps_root


def claude_agent_rows() -> list:
    done = subprocess.run([claude_command(), "agents", "--json"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30, check=False,
                          stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise RuntimeError("claude agents --json failed")
    rows = json.loads(done.stdout)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def run_git(args: list, cwd: str):
    return subprocess.run(["git", *args], cwd=cwd, **GIT_QUIET)


def default_roots(projects_file: Path = PROJECTS_FILE, apps_root: Path = None, apps_known: bool = True) -> MoveRoots:
    """The real folders. apps_root is the projects folder in effect (the Api passes its live one); None means automatic.
    apps_known says a Projects folder is chosen (see caezen_projects.folder_configured); CAEZEN_HOME_MEMORY_APPS_DIR also counts."""
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    return MoveRoots(
        projects_file=Path(projects_file),
        apps_root=Path(apps_root) if apps_root is not None else projects_folder({}, home),
        claude_projects=CLAUDE_PROJECTS,
        memory_projects=home / ".claude" / "claude-memory" / "projects.json",
        claude_config=CLAUDE_CONFIG,
        jobs_dir=home / ".claude" / "jobs",
        wt_settings=local / "Packages" / WT_SETTINGS / "LocalState" / "settings.json",
        backup_root=DATA_DIR / "backups",
        home=home,
        running=claude_agent_rows,
        git=run_git,
        memory_apps_known=apps_known or memory_apps_override() is not None,
        memory_apps=memory_apps_override(),  # CAEZEN_HOME_MEMORY_APPS_DIR, else the Projects folder in effect
    )
