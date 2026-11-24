"""Naming a new chat: cleaning the typed name and building the `claude -n <name>` arguments."""
import re

MAX_NAME = 80
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # tab/newline stay out: whitespace is collapsed below


def clean_chat_name(name) -> str:
    """Trim, collapse whitespace, drop control characters and cap the length. Nothing else is refused."""
    if not isinstance(name, str):
        return ""
    return " ".join(_CONTROL.sub("", name).split())[:MAX_NAME].strip()


def name_args(name) -> list[str]:
    """['-n', name] for a usable name, [] for none. An argument list, never a shell string."""
    clean = clean_chat_name(name)
    return ["-n", clean] if clean else []


def ps_quote(text: str) -> str:
    """A PowerShell single-quoted literal. PowerShell treats the curly single quotes as quotes too, so they double."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"
