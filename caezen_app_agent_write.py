"""Agent write methods for the Caezen Home bridge, mixed into caezen_app.Api: add, edit and delete an agent file and
its tier role. Only the global agents folder and each project's .claude/agents folder can be written; a plugin's
agents are read-only. The file work is in caezen_agent_write.

Every method returns a result dict and never raises into JS. A refusal is ok: false with the reason. A save or a
delete that worked also returns the refreshed Agents page (agents) and the chats data (data), so the page can
re-render. Uses Api's _run, _current, _data_or_failure, _get_agents and _agent_home.
"""
from pathlib import Path

from caezen_agent_write import AgentWriteError, delete_agent, save_agent
from caezen_agents import agent_file_path, global_dir, plugin_folders, project_folder


def _refused(message: str) -> dict:
    return {"ok": False, "message": message}


class AgentWriteActions:
    def save_agent(self, spec: dict) -> dict:
        return self._run(self._save_agent, spec)

    def delete_agent(self, path: str, stamp: str) -> dict:
        return self._run(self._delete_agent, path, stamp)

    def _save_agent(self, spec) -> dict:
        if not isinstance(spec, dict):
            return _refused("The agent could not be read, so nothing was saved.")
        try:
            folder = self._write_folder(spec)
            save_agent(spec, folder=folder, home=self._agent_home(), original=str(spec.get("original") or ""),
                       stamp=str(spec.get("stamp") or ""))
        except AgentWriteError as exc:
            return _refused(str(exc))
        name = str(spec.get("name") or "").strip()
        return {"ok": True, "message": f"Saved {name}. New chats use it straight away.", **self._agents_after()}

    def _delete_agent(self, path, stamp) -> dict:
        try:
            folder = self._folder_holding(str(path or ""))
            delete_agent(str(path), folder=folder, home=self._agent_home(), stamp=str(stamp or ""))
        except AgentWriteError as exc:
            return _refused(str(exc))
        return {"ok": True, "message": f"Moved {Path(str(path)).name} to your backups folder.", **self._agents_after()}

    def _agents_after(self) -> dict:
        return {"agents": self._get_agents(), "data": self._data_or_failure(self._current)}

    def _writable_folders(self) -> list:
        projects, _ = self._current()
        return [global_dir(self._agent_home())] + [project_folder(p.path) for p in projects if p.path and not p.archived]

    def _folder_holding(self, path: str) -> Path:
        """The writable folder that holds the agent file at path. Refused when the file is not one of them."""
        writable = self._writable_folders()
        holder = agent_file_path(path, writable)
        if holder is None:
            plugins = [folder for _, folder in plugin_folders(self._agent_home())]
            if agent_file_path(path, plugins) is not None:
                raise AgentWriteError("Plugin agents are managed by their plugin, so this one can't be changed here.")
            raise AgentWriteError("That isn't one of your agent files, so nothing was changed.")
        holding = [Path(folder).resolve() for folder in writable if holder.is_relative_to(Path(folder).resolve())]
        return max(holding, key=lambda folder: len(str(folder)))  # the innermost folder, if one holds another

    def _write_folder(self, spec: dict) -> Path:
        """The folder a save writes to: the file's own folder when editing, else global or the chosen project."""
        original = str(spec.get("original") or "")
        if original:
            return self._folder_holding(original)
        key = str(spec.get("project_key") or "")
        if not key:
            return global_dir(self._agent_home())
        projects, _ = self._current()
        project = next((p for p in projects if p.key == key and not p.archived), None)
        if project is None or not project.path:
            raise AgentWriteError("Couldn't find that project. Try Refresh.")
        if not Path(project.path).is_dir():
            raise AgentWriteError(f"Folder not found: {project.path}")
        return project_folder(project.path)
