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
import json
import subprocess
import sys
from pathlib import Path

SECTIONS = ("General", "Chats", "Notifications", "Projects & Git", "About")
TYPES = ("bool", "choice", "startup")
VARIANT_REASON = "Set by the main Caezen Home window."

SETTINGS = [
    {"key": "start_with_windows", "section": "General", "label": "Start Caezen Home when I sign in",
     "help": "Adds a shortcut to your Startup folder. Turn it off to remove it.",
     "type": "startup", "default": False, "variants": False},
    {"key": "reopen_mode", "section": "Chats", "label": "When Caezen Home starts",
     "help": "What to do with the chats that were open when you last closed it.",
     "type": "choice", "default": "auto", "variants": True,
     "choices": [("auto", "Reopen my chats"), ("ask", "Ask me first"), ("off", "Don't reopen")]},
    {"key": "reopen_limit", "section": "Chats", "label": "Reopen automatically up to",
     "help": "With more chats than this, Caezen Home asks first instead of opening them all.",
     "type": "choice", "default": "8", "variants": True,
     "choices": [("4", "4 chats"), ("8", "8 chats"), ("16", "16 chats")]},
    {"key": "ask_chat_name", "section": "Chats", "label": "Ask for a name when starting a new chat",
     "help": "Name a chat before it opens, so it shows that name everywhere.",
     "type": "bool", "default": True, "variants": True},
    {"key": "needs_input", "section": "Notifications", "label": "When a chat needs you",
     "help": "A desktop notification when a background chat is waiting for your answer.",
     "type": "bool", "default": True, "variants": True},
    {"key": "finished", "section": "Notifications", "label": "When a background chat finishes",
     "help": "A desktop notification when a background chat is done.",
     "type": "bool", "default": True, "variants": True},
    {"key": "usage_alerts", "section": "Notifications", "label": "Usage alerts",
     "help": "A notification when a usage bar crosses one of these lines.",
     "type": "choice", "default": "80-95", "variants": True,
     "choices": [("off", "No alerts"), ("90", "At 90%"), ("80-95", "At 80% and 95%"), ("70-90", "At 70% and 90%")]},
    {"key": "git_fetch_every", "section": "Projects & Git", "label": "Check GitHub for new commits",
     "help": "Fetches your repos in the background so ahead and behind counts stay current.",
     "type": "choice", "default": "15", "variants": True,
     "choices": [("off", "Never"), ("5", "Every 5 minutes"), ("15", "Every 15 minutes"), ("60", "Every hour")]},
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


def page_layout(values: dict, startup=(False, ""), variant: str = "", about: dict = None) -> dict:
    """What the Settings page shows: every registry entry grouped by section, with its current value.

    values is the stored settings dict; startup is (on, reason it can't be changed or ""). Pure, so the app, the
    browser tests (`python caezen_settings.py --page`) and the unit tests all build the page the same way.
    """
    sections = []
    for name in SECTIONS:
        rows = []
        for e in (e for e in SETTINGS if e["section"] == name):
            row = {"key": e["key"], "label": e["label"], "help": e["help"], "type": e["type"],
                   "choices": [{"value": v, "label": t} for v, t in e.get("choices", ())]}
            if e["type"] == "startup":
                row["value"], reason = bool(startup[0]), startup[1]
            else:
                row["value"], reason = values.get(e["key"], e["default"]), ""
            if variant and not e["variants"]:
                reason = VARIANT_REASON
            if reason:
                row["disabled_reason"] = reason
            rows.append(row)
        sections.append({"name": name, "entries": rows})
    return {"ok": True, "message": "", "sections": sections, "about": about or {"variant": variant}}


if __name__ == "__main__":
    if sys.argv[1:] == ["--page"]:  # the browser tests inject this as CAEZEN_SNAPSHOT.settings_page
        about = {"version": "preview", "data_dir": "(preview) C:/Users/you/.claude/caezen",
                 "log_file": "(preview) caezen_app.log", "variant": ""}
        print(json.dumps(page_layout(DEFAULT_SETTINGS, about=about)))
    else:
        sys.exit("usage: python caezen_settings.py --page")
