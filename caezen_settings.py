"""The registry of Caezen Home's settings: one list, read by the loader, the validator and the Settings page.

How to add a setting
    1. Add ONE entry to SETTINGS below: key, section, label, help, type ("bool" or "choice"), default, and for a
       choice its `choices` [(value, label), ...]. Set variants=False if a --variant window must not change it.
    2. Read it in code with `settings.get(key)` on the dict from caezen_alerts.load_settings / Api._alert_settings().
    3. Nothing else. DEFAULT_SETTINGS, validation, saving (settings.json in the data folder, per machine) and the
       Settings page (switch or radio group, search, "Saved" status) all follow from the entry.
Sections are fixed in SECTIONS; put the entry in the one it belongs to. An entry of type "startup" is not stored
here: it is the Start-with-Windows row, which the page draws and the Startup shortcut (caezen_startup) owns.
"""
import subprocess
from pathlib import Path

SECTIONS = ("General", "Chats", "Notifications", "Projects & Git", "About")
TYPES = ("bool", "choice", "startup")

SETTINGS = [
    {"key": "start_with_windows", "section": "General", "label": "Start Caezen Home when I sign in",
     "help": "Adds a shortcut to your Startup folder. Turn it off to remove it.",
     "type": "startup", "default": False, "variants": False},
    {"key": "reopen_mode", "section": "Chats", "label": "When Caezen Home starts",
     "help": "What to do with the chats that were open when you last closed it.",
     "type": "choice", "default": "auto", "variants": True,
     "choices": [("auto", "Reopen my chats"), ("ask", "Ask me first"), ("off", "Don't reopen")]},
    {"key": "needs_input", "section": "Notifications", "label": "When a chat needs you",
     "help": "A desktop notification when a background chat is waiting for your answer.",
     "type": "bool", "default": True, "variants": True},
    {"key": "finished", "section": "Notifications", "label": "When a background chat finishes",
     "help": "A desktop notification when a background chat is done.",
     "type": "bool", "default": True, "variants": True},
    {"key": "usage", "section": "Notifications", "label": "Usage alerts at 80% and 95%",
     "help": "A notification when a usage bar crosses either line.",
     "type": "bool", "default": True, "variants": True},
    {"key": "git_fetch", "section": "Projects & Git", "label": "Check GitHub for new commits in the background",
     "help": "Fetches your repos every 15 minutes so ahead and behind counts stay current.",
     "type": "bool", "default": True, "variants": True},
]

_BY_KEY = {e["key"]: e for e in SETTINGS}
STORED = [e for e in SETTINGS if e["type"] in ("bool", "choice")]  # what settings.json holds
DEFAULT_SETTINGS = {e["key"]: e["default"] for e in STORED}
REOPEN_MODES = tuple(v for v, _ in _BY_KEY["reopen_mode"]["choices"])  # reopen chats on start: do it, ask first, or leave them


def entry(key):
    """The registry entry for a key, or None."""
    return _BY_KEY.get(key)


def choice_values(e) -> tuple:
    return tuple(v for v, _ in e.get("choices", ()))


def valid(e, value) -> bool:
    """Whether value is acceptable for this stored entry: a real bool, or one of the choices."""
    if e["type"] == "bool":
        return isinstance(value, bool)
    if e["type"] == "choice":
        return isinstance(value, str) and value in choice_values(e)
    return False


def check(key, value) -> str:
    """"" when (key, value) can be saved, else the reason, for the page."""
    e = _BY_KEY.get(key) if isinstance(key, str) else None
    if e is None or e["type"] == "startup":
        return "That setting doesn't exist." if e is None else "Start with Windows has its own switch."
    if not valid(e, value):
        return f"That isn't a valid value for {e['label']}."
    return ""


def app_version(folder: Path, run=subprocess.run) -> str:
    """git describe for the app folder, or "unknown" when it is not a git checkout or git is missing."""
    try:
        done = run(["git", "-C", str(folder), "describe", "--always", "--dirty", "--tags"], capture_output=True,
                   text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = (done.stdout or "").strip()
    return text if done.returncode == 0 and text else "unknown"
