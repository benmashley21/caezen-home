"""Git and link methods for the Caezen Home bridge, mixed into caezen_app.Api.

They use Api's _guarded, _project, _git and _browser, so the behaviour is the same as when they
lived in Api itself.
"""
from caezen_git import open_web_link, project_git_reply


class GitActions:
    def project_git(self, key: str) -> dict:
        return self._guarded(lambda: project_git_reply(self._git, self._project(key)))

    def open_url(self, url: str) -> dict:
        return self._guarded(open_web_link, url, self._browser)
