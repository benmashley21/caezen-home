"""Quick task methods for the Caezen Home bridge, mixed into caezen_app.Api: `claude --bg` in a project's folder.

The start is the same `run_claude` call the chat actions use, with the project folder as its working directory.
Every refusal is a dict with ok False and no data, so the page only refreshes after a session has started.
"""
import shutil
from pathlib import Path

from caezen_chats import run_claude
from caezen_launch import args_for
from caezen_tasks import GROUP_MESSAGE, bg_argv, clean_task, task_title


def _refused(message: str) -> dict:
    return {"ok": False, "message": message, "data": None}


class TaskActions:
    def quick_task(self, project_key: str, task) -> dict:
        return self._guarded(self._quick_task, str(project_key), task)

    def _quick_task(self, project_key: str, task) -> dict:
        text = clean_task(task)
        if not text:
            return _refused("Type a task first.")
        project = self._project(project_key)
        if project is None:
            return _refused("Couldn't find that project. Try Refresh.")
        if not project.path:
            return _refused(GROUP_MESSAGE)
        if not Path(project.path).is_dir():
            return _refused(f"Folder not found: {project.path}")
        claude = self._claude_path or shutil.which("claude")
        if not claude:
            return _refused("claude was not found on PATH.")
        title = task_title(project.name, text)
        ok, message = run_claude(self._claude_run, bg_argv(claude, title, text, args_for(self._alert_settings())), cwd=self._trusted(project.path))
        if not ok:
            return _refused(message)
        return {"ok": True, "message": f"Started “{title}” — it'll show here and in Claude's ← list",
                "data": self._data_or_failure(self._reload)}
