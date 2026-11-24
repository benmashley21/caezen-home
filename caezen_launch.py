"""What a new chat or quick task is started with: `--permission-mode=`, `--model=` and `--effort=` arguments.

Each is one argv item and only ever a value from its registry entry's fixed choices (caezen_settings: chat_mode,
chat_model, chat_effort), so nothing typed or stored elsewhere reaches claude. "claude" means "use my Claude Code
setting" and adds nothing. Never used for `--resume`: a reopened chat keeps its own.
"""
from caezen_settings import entry, valid

# (option name, registry key, flag), in the order the flags are added
OPTIONS = (("mode", "chat_mode", "--permission-mode"), ("model", "chat_model", "--model"),
           ("effort", "chat_effort", "--effort"))
_FLAG = {name: flag for name, _, flag in OPTIONS}
_KEY = {name: key for name, key, _ in OPTIONS}


def _ok(name, value) -> bool:
    return isinstance(value, str) and valid(entry(_KEY[name]), value)


def launch_args(mode="claude", model="claude", effort="claude") -> list:
    """['--permission-mode=x', '--model=y', '--effort=z'] for the values that are real choices other than "claude"."""
    given = {"mode": mode, "model": model, "effort": effort}
    return [f"{_FLAG[n]}={v}" for n, v in given.items() if v != "claude" and _ok(n, v)]


def clean_options(options) -> dict:
    """The per-chat choices from the New chat dialog: only known names with valid values ("claude" included, which
    means "use my Claude Code setting" for that chat); everything else is dropped."""
    if not isinstance(options, dict):
        return {}
    return {n: options[n] for n in _FLAG if _ok(n, options.get(n))}


def effective_options(settings: dict, options=None) -> dict:
    """{mode, model, effort}: the stored settings with the chat's own clean options on top, an invalid value as
    "claude". What the chat actually starts with, so a later pop-out or restart can repeat it."""
    settings = settings if isinstance(settings, dict) else {}
    chosen = {n: settings.get(key) for n, key, _ in OPTIONS}
    chosen.update(clean_options(options))
    return {n: v if _ok(n, v) else "claude" for n, v in chosen.items()}


def args_for(settings: dict, options=None) -> list:
    """launch_args for effective_options."""
    return launch_args(**effective_options(settings, options))
