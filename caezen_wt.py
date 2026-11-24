"""Helpers for the Windows Terminal (wt.exe) path: the pwsh arguments for a script and a safe tab title."""
import base64

TAB_TITLE_MAX = 40


def command_args(command: str) -> list:
    """pwsh arguments for a script. Only the plain `claude` goes as text: any script (it may carry a chat name) is sent as
    -EncodedCommand, base64 of UTF-16, so wt.exe never sees a `;` or `"` of it."""
    if command == "claude" or command.startswith("claude "):
        return ["-Command", command]
    return ["-EncodedCommand", base64.b64encode(command.encode("utf-16-le")).decode("ascii")]


def tab_title(title: str) -> str:
    # wt.exe reads ';' as a command separator, so it never reaches the command line.
    clean = " ".join(title.replace(";", "").split())
    return clean if len(clean) <= TAB_TITLE_MAX else clean[: TAB_TITLE_MAX - 1] + "…"
