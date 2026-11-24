"""Health methods for the Caezen Home bridge, mixed into caezen_app.Api: the Git health shown on each project
(changes, ahead and behind, open pull requests). The fetch switch is one of the Settings page switches (settings.json).

Uses Api's _health, _git and _alert_settings, so it does not import caezen_app, which would be circular.
"""


from caezen_settings import DEFAULT_SETTINGS


class HealthActions:
    def _health_facts(self, p) -> dict:
        if not p.path:
            return {}  # a group has no folder to check
        return self._health.peek(p.path, self._git.peek(p.path))

    def _git_fetch_every(self) -> int:
        """Seconds between background fetches of one repo, from the Settings page choice; 0 means never."""
        value = self._alert_settings().get("git_fetch_every", DEFAULT_SETTINGS["git_fetch_every"])
        return 0 if value == "off" else int(value) * 60
