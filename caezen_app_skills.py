"""Skills methods for the Caezen Home bridge, mixed into caezen_app.Api: the Skills page, each project's skills and
the on/off switches (the settings work is in caezen_skill_switch).

open_skill_file opens only a SKILL.md that one of the skill folders holds. set_skill_on and set_plugin_on change only
a skill or plugin the scanner lists, and write only the one settings key. Anything refused gets a plain message, so
the page never sees a raised error. Uses Api's _run, _current, _project and _home.
"""
import os
from pathlib import Path

from caezen_skill_switch import SwitchError, set_plugin, set_skill
from caezen_skills import (
    collect, command_folders, count_project_skills, plugin_skill_folders, plugin_sources, project_skill_cards,
    skill_file_path, skill_folders, your_skills,
)

UNREADABLE = "That switch could not be read, so nothing was changed."


def _refused(message: str) -> dict:
    return {"ok": False, "message": message}


class SkillActions:
    def get_skills(self) -> dict:
        return self._run(self._get_skills)

    def project_skills(self, key: str) -> dict:
        return self._run(self._project_skills, key)

    def open_skill_file(self, path: str) -> dict:
        return self._run(self._open_skill_file, path)

    def set_skill_on(self, scope: str, name: str, on: bool) -> dict:
        """Turns a skill of yours (scope "user") or of one project (scope is its key) on or off."""
        return self._run(self._set_skill_on, scope, name, on)

    def set_plugin_on(self, plugin_id: str, on: bool) -> dict:
        """Turns a whole plugin on or off; plugin_id is one the Skills page lists."""
        return self._run(self._set_plugin_on, plugin_id, on)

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
        return {"ok": True, "message": "", "skills": project_skill_cards(project.path, self._skill_home())}

    def _open_skill_file(self, path: str) -> dict:
        projects, _ = self._current()
        home = self._skill_home()
        plugins = plugin_skill_folders(home)
        target = skill_file_path(path, skill_folders(home, projects, plugins), command_folders(home, projects, plugins))
        if target is None:
            return {"ok": False, "message": "That isn't one of your skill files, so it was not opened."}
        os.startfile(str(target))  # Windows: the default editor for .md
        return {"ok": True, "message": f"Opened {target.parent.name}/{target.name}"}

    def _set_skill_on(self, scope, name, on) -> dict:
        if not isinstance(scope, str) or not isinstance(name, str) or not isinstance(on, bool):
            return _refused(UNREADABLE)
        home = self._skill_home()
        project = None
        if scope == "user":
            listed = your_skills(home)
        else:
            project = self._project(scope)
            if project is None or not project.path or project.archived:
                return _refused("Couldn't find that project. Try Refresh.")
            listed = project_skill_cards(project.path)
        if not any(c["kind"] == "skill" and c["name"] == name for c in listed):
            return _refused("That isn't one of the skills listed, so nothing was changed.")
        try:
            state = set_skill(home, name, on, project.path if project else None)
        except SwitchError as exc:
            return _refused(str(exc))
        added = state.pop("gitignore_added", False)
        tail = " The new settings.local.json was added to .gitignore." if added else ""
        return {"ok": True, "message": f"Turned {name} {'on' if on else 'off'}. New Claude Code sessions use this.{tail}", **state}

    def _set_plugin_on(self, plugin_id, on) -> dict:
        if not isinstance(plugin_id, str) or not isinstance(on, bool):
            return _refused(UNREADABLE)
        home = self._skill_home()
        source = next((p for p in plugin_sources(home) if p["id"] == plugin_id), None)
        if source is None:
            return _refused("That isn't one of the plugins listed, so nothing was changed.")
        if source["required"] and not on:
            return _refused(f"{source['name']} is required by your organisation, so it can't be turned off here.")
        try:
            state = set_plugin(home, plugin_id, on)
        except SwitchError as exc:
            return _refused(str(exc))
        return {"ok": True, "message": f"Turned {source['name']} {'on' if on else 'off'}. Open sessions pick this up after /reload-plugins or a new session.", **state}
