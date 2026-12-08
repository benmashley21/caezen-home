"""Agent methods for the Caezen Home bridge, mixed into caezen_app.Api: the Agents page and each project's agents.

Read-only. open_agent_file opens only a Markdown file that one of the agent folders holds; anything else gets a
plain message, so the page never sees a raised error. Uses Api's _run, _current and _project.
"""
import os
from pathlib import Path

import caezen_local_config as cfg
from caezen_agents import (
    agent_file_path, agent_folders, collect, count_project_agents, global_dir, project_agent_cards, scan_agents,
)


class AgentActions:
    def get_agents(self) -> dict:
        return self._run(self._get_agents)

    def project_agents(self, key: str) -> dict:
        return self._run(self._project_agents, key)

    def open_agent_file(self, path: str) -> dict:
        return self._run(self._open_agent_file, path)

    def _agent_home(self) -> Path:
        return self._home or Path.home()

    def _agent_count(self, project) -> int:  # the project page shows an Agents tab only when this is above 0
        return count_project_agents(project.path)

    def _get_agents(self) -> dict:
        projects, _ = self._current()
        return {"ok": True, "message": "", **collect(self._agent_home(), projects), "local": self._local_tier()}

    def _local_tier(self) -> dict:
        """The Local (free) row: the last known Local AI state. registered is None until the user checked it in
        Settings, and nothing here runs `claude` or touches the network."""
        config = self._lai_config()
        return {"mode": config.mode, "engine": config.engine, "address": cfg.display_url(config.base_url),
                "models": {t: config.model(t) for t in cfg.TASKS}, "registered": self._lai_registered}

    def _project_agents(self, key: str) -> dict:
        project = self._project(key)
        if project is None:
            return {"ok": False, "message": "Couldn't find that project. Try Refresh.", "agents": [], "global_count": 0}
        global_agents = scan_agents(global_dir(self._agent_home()))
        agents = project_agent_cards(project.path, global_agents) if project.path else []
        return {"ok": True, "message": "", "agents": agents, "global_count": len(global_agents)}

    def _open_agent_file(self, path: str) -> dict:
        projects, _ = self._current()
        target = agent_file_path(path, agent_folders(self._agent_home(), projects))
        if target is None:
            return {"ok": False, "message": "That isn't one of your agent files, so it was not opened."}
        os.startfile(str(target))  # Windows: the default editor for .md
        return {"ok": True, "message": f"Opened {target.name}"}
