"""Naming a new chat: cleaning the typed name and building the `claude --name=<name>` arguments."""
import re

MAX_NAME = 80
# Control characters (tab/newline are whitespace, collapsed below), zero-width and bidi-override characters.
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_CMD_SPECIAL = re.compile('[%^&|<>"]')


def clean_chat_name(name) -> str:
    """Trim, collapse whitespace, drop control characters and cap the length. Nothing else is refused."""
    if not isinstance(name, str):
        return ""
    return " ".join(_CONTROL.sub("", name).split())[:MAX_NAME].strip()


def name_args(name) -> list[str]:
    """['--name=<name>'] for a usable name, [] for none. An argument list, never a shell string; one item, so a name
    starting with "-" is never taken for an option."""
    clean = clean_chat_name(name)
    return ["--name=" + clean] if clean else []


def cmd_safe(name: str) -> str:
    """For a claude.cmd / claude.bat shim, which CreateProcess runs through cmd.exe: drop what cmd would act on."""
    return " ".join(_CMD_SPECIAL.sub("", name).split())


def ps_quote(text: str) -> str:
    """A PowerShell single-quoted literal. PowerShell treats the curly single quotes as quotes too, so they double."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


_LAUNCH_ARG = re.compile(r"--(?:permission-mode|model|effort)=[A-Za-z0-9]+")


def ps_command(name: str, extra=()) -> str:
    """The script a pop-out tab runs: the name sits in a PowerShell literal and reaches claude as one argument. extra
    is the launch arguments (caezen_launch.args_for), appended as plain text; anything that is not exactly one of
    those flags with a bare-word value is dropped, so nothing else can reach the script."""
    tail = "".join(" " + a for a in extra if _LAUNCH_ARG.fullmatch(a))
    clean = clean_chat_name(name)
    return f'$n = {ps_quote(clean)}; claude "--name=$n"{tail}' if clean else "claude" + tail
