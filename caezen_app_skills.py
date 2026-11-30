"""Skills methods for the Caezen Home bridge, mixed into caezen_app.Api: the Skills page and each project's skills.

Read-only. open_skill_file opens only a SKILL.md that one of the skill folders holds; anything else gets a plain
message, so the page never sees a raised error. Uses Api's _run, _current, _project and _home.
"""
import os
from pathlib import Path

from caezen_skills import (
    collect, command_folders, count_project_skills, plugin_skill_folders, project_skill_cards, skill_file_path,
    skill_folders,
)


class SkillActions:
    def get_skills(self) -> dict:
        return self._run(self._get_skills)

    def project_skills(self, key: str) -> dict:
        return self._run(self._project_skills, key)

    def open_skill_file(self, path: str) -> dict:
        return self._run(self._open_skill_file, path)

    def _skill_home(self) -> Path:
        return self._home or Path.home()

    def _skill_count(self, project) -> int:  # the project page shows a Skills tab only when this is above 0
        return count_project_skills(project.path)

    def _get_skills(self) -> dict:
        projects, _ = self._current()
        return {"ok": True, "message": "", **collect(self._skill_home(), projects)}

    def _project_skills(self, key: str) -> dict:
        project = self._project(key)
        if project is None:
            return {"ok": False, "message": "Couldn't find that project. Try Refresh.", "skills": []}
        return {"ok": True, "message": "", "skills": project_skill_cards(project.path)}

    def _open_skill_file(self, path: str) -> dict:
        projects, _ = self._current()
        home = self._skill_home()
        plugins = plugin_skill_folders(home)
        target = skill_file_path(path, skill_folders(home, projects, plugins), command_folders(home, projects, plugins))
        if target is None:
            return {"ok": False, "message": "That isn't one of your skill files, so it was not opened."}
        os.startfile(str(target))  # Windows: the default editor for .md
        return {"ok": True, "message": f"Opened {target.parent.name}/{target.name}"}
