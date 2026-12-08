"""The registry of Caezen Home's settings: one list, read by the loader, the validator and the Settings page.

How to add a setting
    1. Add ONE entry to SETTINGS below: key, section, label, help, type ("bool", "choice" or "folder"), default, and
       for a choice its `choices` [(value, label), ...]. Set variants=False if a --variant window must not change it.
       A "folder" is a plain string, "" meaning automatic; clean_folder checks it (an existing absolute folder) and
       the page draws it with Change... and Use default buttons. The page also shows the folder in effect, which the
       app passes to page_layout as `resolved` (Api._settings_page), so a folder needs a resolver of its own, like
       caezen_projects.projects_folder. A "url" (the Local AI server address, "" meaning the engine's own) is checked by
       check_address when saved; a "model" (a model name, "" meaning none) must match MODEL_NAME. Both are free text
       that the Local AI section draws itself (ui/localai.js), not as generic rows.
    2. Read it in code with `settings.get(key)` on the dict from caezen_alerts.load_settings / Api._alert_settings().
    3. Nothing else. DEFAULT_SETTINGS, validation, saving (settings.json in the data folder, per machine) and the
       Settings page (switch or radio group, search, "Saved" status) all follow from the entry.
Sections are fixed in SECTIONS; put the entry in the one it belongs to. An entry of type "startup" is not stored
here: it is the Start-with-Windows row, which the page draws and the Startup shortcut (caezen_startup) owns.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from caezen_local_config import check_address
from caezen_projects import is_home_or_above

SECTIONS = ("General", "Chats", "Notifications", "Projects & Git", "Local AI", "Shortcuts", "About")

# Every keyboard and mouse shortcut the app has, shown read-only in Settings > Shortcuts (the page sends it as "shortcuts").
# keys are alternatives, each written "Ctrl+K" and drawn as one chip per part. Keep in step with ui/keys.js, ui/tabkeys.js,
# ui/termorder.js, ui/term.js, ui/chatdrag.js and ui/railorder.js: list a shortcut only when it works.
SHORTCUTS = (
    {"keys": ["Ctrl+K"], "what": "Search chats", "where": "Anywhere"},
    {"keys": ["Ctrl+N"], "what": "New chat in the project on screen (or Misc)", "where": "Anywhere"},
    {"keys": ["Ctrl+,"], "what": "Open Settings; again to leave", "where": "Anywhere"},
    {"keys": ["F5"], "what": "Refresh chats and usage", "where": "Anywhere"},
    {"keys": ["Esc"], "what": "Close a menu or popover; clear the search box; leave Settings", "where": "Anywhere"},
    {"keys": ["Up", "Down"], "what": "Move between chat rows, or between items in an open menu", "where": "Chat lists and menus"},
    {"keys": ["Enter"], "what": "Open the chat", "where": "A focused chat row"},
    {"keys": ["Ctrl+Tab", "Ctrl+Shift+Tab"], "what": "Next or previous chat tab", "where": "Chat tabs"},
    {"keys": ["Ctrl+1"], "what": "Jump to the 1st to 8th chat tab (Ctrl+1 to Ctrl+8)", "where": "Chat tabs"},
    {"keys": ["Ctrl+9"], "what": "Jump to the last chat tab", "where": "Chat tabs"},
    {"keys": ["Ctrl+W"], "what": "Close the chat tab in front", "where": "Chat tabs"},
    {"keys": ["F2"], "what": "Rename the chat in front", "where": "Chat tabs"},
    {"keys": ["Ctrl+Shift+Left", "Ctrl+Shift+Right"], "what": "Move the focused tab one place left or right", "where": "Chat tabs"},
    {"keys": ["Middle-click"], "what": "Close the tab", "where": "Chat tabs"},
    {"keys": ["Drag"], "what": "Drag a tab to reorder the tabs (Esc cancels)", "where": "Chat tabs"},
    {"keys": ["Drag"], "what": "Drag a chat onto a project to move it there", "where": "Rail and chat lists"},
    {"keys": ["Drag"], "what": "Drag a project to reorder it among its siblings", "where": "Rail"},
)
TYPES = ("bool", "choice", "folder", "startup", "url", "model")
VARIANT_REASON = "Set by the main Caezen Home window."

SETTINGS = [
    {"key": "theme", "section": "General", "label": "Theme",
     "help": "Light or dark. Match Windows follows your Windows app mode.",
     "type": "choice", "default": "system", "variants": True,  # a theme saved in a --variant window reaches the others on restart
     "choices": [("system", "Match Windows"), ("light", "Light"), ("dark", "Dark")]},
    {"key": "start_with_windows", "section": "General", "label": "Start Caezen Home when I sign in",
     "help": "Adds a shortcut to your Startup folder. Turn it off to remove it.",
     "type": "startup", "default": False, "variants": False},
    {"key": "auto_update", "section": "General", "label": "Update automatically from GitHub",
     "help": "Checks every 15 minutes and pulls new versions of Caezen Home when it's safe. You still choose when to restart.",
     "type": "bool", "default": True, "variants": False},
    {"key": "rail_chats", "section": "General", "label": "Show chats in the sidebar",
     "help": "List each project's chats under it in the sidebar.",
     "type": "bool", "default": False, "variants": True},
    {"key": "reopen_mode", "section": "Chats", "label": "When Caezen Home starts",
     "help": "What to do with the chats that were open when you last closed it.",
     "type": "choice", "default": "auto", "variants": True,
     "choices": [("auto", "Reopen my chats"), ("ask", "Ask me first"), ("off", "Don't reopen")]},
    {"key": "reopen_limit", "section": "Chats", "label": "Reopen automatically up to",
     "help": "With more chats than this, Caezen Home asks first instead of opening them all.",
     "type": "choice", "default": "8", "variants": True,
     "choices": [("4", "4 chats"), ("8", "8 chats"), ("16", "16 chats")]},
    {"key": "ask_chat_name", "section": "Chats", "label": "Ask for a name and options when starting a new chat",
     "help": "Name a chat, and pick its model, effort and mode, before it opens. The name shows everywhere.",
     "type": "bool", "default": True, "variants": True},
    # chat_mode: bypassPermissions is offered, last and labelled, with the risk spelled out in the help text: Claude then
    # runs commands and edits files without asking. dontAsk is deliberately left out. Only these fixed values are ever
    # passed to claude (see caezen_launch.launch_args), whatever settings.json holds. chat_model and chat_effort the same.
    {"key": "chat_mode", "section": "Chats", "label": "Mode for new chats",
     "help": "How new chats start. Chats you reopen keep their own mode. "
             "“Bypass permissions” means Claude runs commands and edits files without asking you first.",
     "type": "choice", "default": "claude", "variants": True,
     "choices": [("claude", "Use my Claude Code setting"), ("manual", "Ask before acting"),
                 ("acceptEdits", "Accept edits"), ("plan", "Plan first"), ("auto", "Auto"),
                 ("bypassPermissions", "Bypass permissions (no checks)")]},
    {"key": "chat_model", "section": "Chats", "label": "Model for new chats",
     "help": "Which model new chats use. Chats you reopen keep their own.",
     "type": "choice", "default": "claude", "variants": True,
     "choices": [("claude", "Use my Claude Code setting"), ("fable", "Fable"), ("opus", "Opus"),
                 ("sonnet", "Sonnet"), ("haiku", "Haiku")]},
    {"key": "chat_effort", "section": "Chats", "label": "Effort for new chats",
     "help": "How hard Claude thinks in new chats. Chats you reopen keep their own. "
             "Ultracode uses far more tokens, and Claude Code only honours it when dynamic workflows are on in /config "
             "and the model supports it.",
     "type": "choice", "default": "claude", "variants": True,
     "choices": [("claude", "Use my Claude Code setting"), ("low", "Low"), ("medium", "Medium"), ("high", "High"),
                 ("xhigh", "Extra high"), ("max", "Max"),
                 ("ultracode", "Ultracode (multi-agent workflows)")]},
    {"key": "needs_input", "section": "Notifications", "label": "When a chat needs you",
     "help": "A desktop notification when a background chat is waiting for your answer.",
     "type": "bool", "default": True, "variants": True},
    {"key": "taskbar_badge", "section": "Notifications", "label": "Taskbar badge when a chat needs you",
     "help": "A small orange dot on the Caezen Home button in the taskbar while a background chat is waiting for you.",
     "type": "bool", "default": True, "variants": True},
    {"key": "finished", "section": "Notifications", "label": "When a background chat finishes",
     "help": "A desktop notification when a background chat is done.",
     "type": "bool", "default": True, "variants": True},
    {"key": "usage_alerts", "section": "Notifications", "label": "Usage alerts",
     "help": "A notification when a usage bar crosses one of these lines.",
     "type": "choice", "default": "80-95", "variants": True,
     "choices": [("off", "No alerts"), ("90", "At 90%"), ("80-95", "At 80% and 95%"), ("70-90", "At 70% and 90%")]},
    {"key": "usage_fetch", "section": "Notifications", "label": "Fetch usage from Anthropic",
     "help": "Reads your Claude sign-in to show plan usage. Uses an unofficial endpoint.",
     "type": "bool", "default": True, "variants": False},
    {"key": "git_fetch_every", "section": "Projects & Git", "label": "Check GitHub for new commits",
     "help": "Fetches your repos in the background so ahead and behind counts stay current.",
     "type": "choice", "default": "15", "variants": True,
     "choices": [("off", "Never"), ("5", "Every 5 minutes"), ("15", "Every 15 minutes"), ("60", "Every hour")]},
    {"key": "projects_folder", "section": "Projects & Git", "label": "Projects folder",
     "help": "Where new projects and groups go, and where Caezen Home looks for folders to suggest. "
             "Each computer has its own. "
             "Projects already in the old folder keep their paths; changing this doesn't move anything.",
     "type": "folder", "default": "", "variants": False},  # "" = automatic: see caezen_projects.projects_folder
    {"key": "sync_projects", "section": "Projects & Git", "label": "Sync projects with my other computers",
     "help": "Shares your project list, assignments and chat names through your claude-memory copy. "
             "Turn it off and this computer keeps its own list: nothing is sent or received until you turn it back on. "
             "To keep single projects off the other computers, untick “Share with my other computers” when you edit one.",
     "type": "bool", "default": True, "variants": False},
]

SETTINGS += [  # Local AI: caezen_local_config reads these same keys; the section and its setup wizard are ui/localai*.js
    {"key": "local_ai_mode", "section": "Local AI", "label": "Local AI",
     "help": "Let Claude hand bulky reading to a free model running on your own computer, or on another one you control.",
     "type": "choice", "default": "off", "variants": False,
     "choices": [("off", "Off"), ("this", "This computer"), ("other", "Another computer")]},
    {"key": "local_ai_engine", "section": "Local AI", "label": "Model server",
     "help": "Ollama, or anything that speaks the OpenAI API (LM Studio, llama.cpp server, vLLM).",
     "type": "choice", "default": "ollama", "variants": False,
     "choices": [("ollama", "Ollama"), ("openai", "OpenAI-compatible server")]},
    {"key": "local_ai_url", "section": "Local AI", "label": "Address",
     "help": "Where the model server is. Blank means the usual address on this computer.",
     "type": "url", "default": "", "variants": False},
] + [
    {"key": "local_ai_model_" + task, "section": "Local AI", "label": f"Model: {label}",
     "help": "The model used for this job. Blank means none chosen, and the job is not offered.",
     "type": "model", "default": "", "variants": False}
    for task, label in (("summarise", "summarise"), ("extract", "extract"), ("classify", "classify"), ("draft", "draft"),
                        ("search", "search (embeddings)"))]

SETTINGS.append(
    {"key": "local_ai_share", "section": "Local AI", "label": "Let other computers use this one",
     "help": "Shares this computer's model server with other computers on your home network or Tailscale. "
             "No password yet: any device there can use your models. They can't download or delete them. Only acts when Local AI is This computer.",
     "type": "bool", "default": False, "variants": False})

_BY_KEY = {e["key"]: e for e in SETTINGS}
STORED = [e for e in SETTINGS if e["type"] in ("bool", "choice", "folder", "url", "model")]  # what settings.json holds
URL_MAX = 500
LOCAL_AI_TEXT = frozenset(e["key"] for e in SETTINGS if e["type"] in ("url", "model"))  # saved only after clean_url / clean_model
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")  # a model name as Ollama and LM Studio write them
DEFAULT_SETTINGS = {e["key"]: e["default"] for e in STORED}
REOPEN_MODES = tuple(v for v, _ in _BY_KEY["reopen_mode"]["choices"])  # reopen chats on start: do it, ask first, or leave them


def entry(key):
    """The registry entry for a key, or None."""
    return _BY_KEY.get(key)


def choice_values(e) -> tuple:
    return tuple(v for v, _ in e.get("choices", ()))


def clean_folder(value):
    """(folder, reason) for a folder value: the text without quotes or spaces round it, as a normalised Windows path,
    or "" to go back to automatic. reason is "" when it is acceptable, else what to tell the user."""
    if not isinstance(value, str):
        return "", "Choose a folder."
    text = value.strip().strip("\"'").strip()
    if not text:
        return "", ""
    path = Path(os.path.normpath(text))
    if not path.is_absolute() or not path.drive:
        return "", "That isn't a full folder path, such as C:\\Users\\you\\Projects."
    if not path.is_dir():
        return "", "That folder doesn't exist."
    if is_home_or_above(path):
        return "", "Choose a folder inside your user folder, or on another drive: not the user folder itself or one above it."
    return str(path), ""


def clean_model(value):
    """(name, reason): the model name without spaces round it, "" for none chosen. reason is "" when acceptable."""
    if not isinstance(value, str):
        return "", "Type a model name."
    text = value.strip()
    if text and not MODEL_NAME.fullmatch(text):
        return "", "A model name can use letters, digits and . : _ / - only (up to 100 characters), and starts with a letter or digit."
    return text, ""


def clean_url(value, resolve=None):
    """(address, reason): the model server's address, "" for the engine's own. check_address decides; it may look the
    name up on the network, so this runs when the user saves an address, never when the page opens."""
    if not isinstance(value, str):
        return "", "Type an address."
    text = value.strip()
    if not text:
        return "", ""
    if len(text) > URL_MAX:
        return "", f"That address is too long (the limit is {URL_MAX} characters)."
    ok, reason = check_address(text) if resolve is None else check_address(text, resolve)
    return (text, "") if ok else ("", reason)


def valid(e, value) -> bool:
    """Whether value is acceptable for this stored entry: a real bool, one of the choices, or a folder string (a folder
    that has since gone missing stays as written and is simply not used; clean_folder checks it on the way in)."""
    if e["type"] == "bool":
        return isinstance(value, bool)
    if e["type"] == "folder":
        return isinstance(value, str)
    if e["type"] == "model":
        return isinstance(value, str) and (value == "" or MODEL_NAME.fullmatch(value) is not None)
    if e["type"] == "url":
        return isinstance(value, str) and len(value) <= URL_MAX  # clean_url, on the way in, is the real check; use checks again
    if e["type"] == "choice":
        return isinstance(value, str) and value in choice_values(e)
    return False


def check(key, value) -> str:
    """"" when (key, value) can be saved, else the reason, for the page."""
    e = _BY_KEY.get(key) if isinstance(key, str) else None
    if e is None or e["type"] == "startup":
        return "That setting doesn't exist." if e is None else "Start with Windows has its own switch."
    if e["type"] == "folder":
        return clean_folder(value)[1]
    if e["type"] == "url":
        return clean_url(value)[1]
    if e["type"] == "model":
        return clean_model(value)[1]
    if not valid(e, value):
        return f"That isn't a valid value for {e['label']}."
    return ""


CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"
_MODE_NAMES = {"default": "Ask before acting", "manual": "Ask before acting", "acceptEdits": "Accept edits", "plan": "Plan first", "auto": "Auto",
               "dontAsk": "Don't ask", "bypassPermissions": "Bypass permissions"}
_EFFORT_NAMES = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,39}")


def _model_name(value):
    if not isinstance(value, str) or not _MODEL_NAME.fullmatch(value):
        return None
    return value.capitalize() if value in ("fable", "opus", "sonnet", "haiku") else value


def claude_labels(path: Path = None) -> dict:
    """{chat_mode|chat_model|chat_effort: {"claude": label}}: "Use my Claude Code setting" with what Claude Code's own
    settings.json says added ("... (Auto)"). Only permissions.defaultMode, model and effortLevel are read; a missing,
    unreadable or odd file gives the plain label for that entry."""
    try:
        data = json.loads((path or CLAUDE_SETTINGS).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    perms = data.get("permissions")
    current = {"chat_mode": _MODE_NAMES.get(perms.get("defaultMode")) if isinstance(perms, dict) else None,
               "chat_model": _model_name(data.get("model")), "chat_effort": _EFFORT_NAMES.get(data.get("effortLevel"))}
    out = {}
    for key, name in current.items():
        base = dict(_BY_KEY[key]["choices"])["claude"]
        out[key] = {"claude": f"{base} ({name})" if isinstance(name, str) else base}
    return out


def app_version(folder: Path, run=subprocess.run) -> str:
    """git describe for the app folder, or "unknown" when it is not a git checkout or git is missing."""
    try:
        done = run(["git", "-C", str(folder), "describe", "--always", "--dirty", "--tags"], capture_output=True,
                   text=True, timeout=5, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = (done.stdout or "").strip()
    return text if done.returncode == 0 and text else "unknown"


SYNC_PAUSED_NOTE = "Project sync between computers is paused until you choose a Projects folder."


def page_layout(values: dict, startup=(False, ""), variant: str = "", about: dict = None,
                labels: dict = None, resolved: dict = None, notes: dict = None) -> dict:
    """What the Settings page shows: every registry entry grouped by section, with its current value.

    values is the stored settings dict; startup is (on, reason it can't be changed or ""). Pure, so the app, the
    browser tests (`python caezen_settings.py --page`) and the unit tests all build the page the same way. labels
    is {key: {choice value: label}} to show a choice's label with something only known at page-build time; resolved
    is {key: folder in effect} for the folder entries (their value "" means automatic); notes is {key: one line shown
    under that row}.
    """
    sections = []
    for name in SECTIONS:
        rows = []
        for e in (e for e in SETTINGS if e["section"] == name):
            row = {"key": e["key"], "label": e["label"], "help": e["help"], "type": e["type"],
                   "choices": [{"value": v, "label": (labels or {}).get(e["key"], {}).get(v, t)}
                           for v, t in e.get("choices", ())]}
            if e["type"] == "folder":
                row["resolved"] = str((resolved or {}).get(e["key"], ""))
            if (notes or {}).get(e["key"]):
                row["note"] = str(notes[e["key"]])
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
    return {"ok": True, "message": "", "sections": sections, "shortcuts": [dict(x) for x in SHORTCUTS],
            "about": about or {"variant": variant}}


if __name__ == "__main__":
    if sys.argv[1:] == ["--page"]:  # the browser tests inject this as CAEZEN_SNAPSHOT.settings_page
        about = {"version": "preview", "data_dir": "(preview) C:/Users/you/.claude/caezen",
                 "log_file": "(preview) caezen_app.log", "variant": ""}
        print(json.dumps(page_layout(DEFAULT_SETTINGS, about=about,
                                     resolved={"projects_folder": "(preview) C:/Users/you/Projects"})))
    else:
        sys.exit("usage: python caezen_settings.py --page")
