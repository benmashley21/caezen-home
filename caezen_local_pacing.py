"""Keeps a local AI job inside its time budget: an up-front estimate from the ledger's measured reading speed, and a
per-call check while the job runs. `rt` is duck-typed (config, data_dir), so this does not import the tasks module.

The job exceptions live here so the tasks module can use them without a circular import; it re-exports them."""
import time
from urllib.parse import urlsplit

import caezen_local_ledger as ledger

TIME_BUDGET = 300  # seconds a job may take in all: about the longest Claude should wait
DEFAULT_SPEED = 60  # tokens read per second when the ledger has no history for the model (a conservative guess)
PACE_MARGIN = 1.2  # a call is only started if it should end this much (times its estimate) before the deadline


class Unavailable(Exception):
    """The local model cannot be used right now; the message says why."""


class TaskError(Exception):
    """The job could not be done; the message says why."""


class TimeUp(TaskError):
    """The time budget would be exceeded by the next model call."""


def host_of(rt) -> str:
    """The server's host name only (no port, path or token), for the ledger."""
    try:
        return urlsplit(rt.config.base_url).hostname or ""
    except ValueError:
        return ""


def reading_speed(rt, task: str):
    """(tokens per second, measured): from the ledger, or DEFAULT_SPEED when there is no history."""
    speed = ledger.reading_speed(rt.config.engine, rt.config.model(task), rt.data_dir, host=host_of(rt))
    return (speed, True) if speed else (DEFAULT_SPEED, False)


def check_time(rt, task: str, chars: int, margin: float = 1.0) -> None:
    """Unavailable, before any model call, when reading `chars` characters (chars / 3 tokens, times `margin`) would take
    longer than TIME_BUDGET."""
    speed, measured = reading_speed(rt, task)
    seconds = (chars / 3) * margin / speed
    if seconds > TIME_BUDGET:
        minutes = max(1, round(seconds / 60))
        raise Unavailable(f"this would take about {minutes} minute{'' if minutes == 1 else 's'} on the local model "
                          f"({rt.config.model(task)})" + ("" if measured else " (speed not measured yet; a smaller job first will measure it)")
                          + "; do it yourself, or narrow it down.")


class Pacer:
    """Before each model call, `allow(chars)` says whether it should finish in time: PACE_MARGIN x the larger of the
    last call's measured wall time and chars / 3 tokens at the ledger speed."""

    def __init__(self, rt, task: str):
        self.deadline = time.monotonic() + TIME_BUDGET
        self.speed = reading_speed(rt, task)[0]
        self.last = 0.0

    def allow(self, chars: int) -> bool:
        return time.monotonic() + PACE_MARGIN * max(self.last, chars / 3 / self.speed) <= self.deadline

    def run(self, fn):
        started = time.monotonic()
        try:
            return fn()
        finally:
            self.last = time.monotonic() - started
