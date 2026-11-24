"""The quick task box: the argv for a background Claude session started in a project's folder.

Nothing here runs a process. The task is one argv element, so quotes and newlines reach claude as typed and no shell
parses them.
"""
GROUP_MESSAGE = "This group has no folder — add one in Edit"
TITLE_WORDS = 6


def clean_task(text) -> str:
    return text.strip() if isinstance(text, str) else ""


def task_title(project_name: str, task: str) -> str:
    """"<Project>: <first six words>", with whitespace collapsed so the name stays on one line."""
    return f"{project_name}: {' '.join(task.split()[:TITLE_WORDS])}"


def bg_argv(claude: str, title: str, task: str, extra=()) -> list:
    """extra (the permission-mode argument) goes before the task, which stays the last element."""
    return [claude, "--bg", "-n", title, *extra, task]
