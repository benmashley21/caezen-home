"""Needs-you and usage alerts for Caezen Home: which background chats need the user, and when a usage bar crosses the chosen lines (the usage_alerts setting).

Watcher, NeedsBoard, UsageWatch and the settings functions are pure. Alerts, at the bottom, wires them to the
live loader (`claude agents --json --all`), the usage reading and the toast, and runs the 30 s poll.

A transition is an event, and each event is raised once. The first look at the background sessions is a baseline:
chats that were already waiting or finished when the app started raise nothing (the Needs board still lists them).
"""
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from caezen_data import FINISHED_STATES, Job
from caezen_settings import DEFAULT_SETTINGS, REOPEN_MODES, STORED, entry, valid  # noqa: F401  (names re-exported)

log = logging.getLogger("caezen_alerts")
NEEDS_STATES = ("blocked", "needs-input")
DAY_SECONDS = 24 * 60 * 60
USAGE_LEVELS = {"off": (), "90": (90,), "80-95": (80, 95), "70-90": (70, 90)}  # usage_alerts value -> percentages
USAGE_THRESHOLDS = USAGE_LEVELS["80-95"]  # what the bars are tracked against while alerts are off (the pulse still shows)


@dataclass(frozen=True)
class Event:
    kind: str  # "needs_input", "finished" or "failed"
    sid: str


@dataclass(frozen=True)
class UsageEvent:
    label: str
    threshold: int
    utilization: float


def job_label(job: Job) -> str:
    """The name a background chat shows under when no chat row gives one: its job name, else its short id."""
    return job.name.strip() or f"Background chat {job.short_id}"


def phase(job: Job) -> str:
    """What a background record means now: working, needs_input, done, failed or stopped."""
    if job.state == "failed":
        return "failed"
    if job.state == "done":
        return "done"
    if job.state in FINISHED_STATES:
        return "stopped"
    if job.state in NEEDS_STATES and job.status == "idle":
        return "needs_input"
    return "working"


class Watcher:
    """Turns successive job listings into events. A session only raises an event when its phase changes."""

    def __init__(self):
        self._phases = {}
        self._baselined = False

    def observe(self, jobs: dict) -> list:
        now = {sid: phase(job) for sid, job in jobs.items()}
        events = []
        if self._baselined:
            for sid, current in now.items():
                previous = self._phases.get(sid)
                if current == previous:
                    continue
                if current == "needs_input":
                    events.append(Event("needs_input", sid))
                elif current == "done" and previous in ("working", "needs_input"):
                    events.append(Event("finished", sid))
                elif current == "failed" and previous != "failed":
                    events.append(Event("failed", sid))
        self._phases = now
        self._baselined = True
        return events


class NeedsBoard:
    """The Needs you row: chats waiting for input now, plus finished or failed chats for a day unless dismissed."""

    def __init__(self):
        self._items = {}  # sid -> {"kind", "title", "at"}; "at" is ms since epoch

    def refresh(self, phases: dict, titles: dict, events: list, now: int) -> None:
        for sid, current in phases.items():
            if current == "needs_input":
                at = self._items.get(sid, {}).get("at", now)
                self._items[sid] = {"kind": "needs_input", "title": titles.get(sid, "Background chat"), "at": at}
        for sid in [s for s, item in self._items.items() if item["kind"] == "needs_input"
                    and phases.get(s) != "needs_input"]:
            del self._items[sid]
        for event in events:
            if event.kind in ("finished", "failed"):
                self._items[event.sid] = {"kind": event.kind, "title": titles.get(event.sid, "Background chat"), "at": now}
        for sid in [s for s, item in self._items.items() if item["kind"] != "needs_input"
                    and now - item["at"] > DAY_SECONDS * 1000]:
            del self._items[sid]

    def dismiss(self, sid: str) -> None:
        item = self._items.get(sid)
        if item is not None and item["kind"] != "needs_input":  # a chat still waiting comes from the live state
            del self._items[sid]

    def list(self) -> list:
        rows = [{"sid": sid, **item} for sid, item in self._items.items()]
        return sorted(rows, key=lambda r: (r["kind"] != "needs_input", -r["at"]))


class UsageWatch:
    """Raises one event per bar per threshold, and again when the bar's reset time changes."""

    def __init__(self):
        self._sent = set()  # (window key, resets_at, threshold)
        self._baselined = False

    def observe(self, windows: list, thresholds=USAGE_THRESHOLDS) -> list:
        events = []
        keys = set()
        for w in windows:
            util = w.get("utilization")
            if not isinstance(util, (int, float)) or isinstance(util, bool):
                continue
            key = (w.get("key"), w.get("resets_at") or "")
            keys.add(key)
            crossed = [t for t in thresholds if util >= t and (*key, t) not in self._sent]
            for t in crossed:
                self._sent.add((*key, t))
            if crossed and self._baselined:
                events.append(UsageEvent(str(w.get("label") or w.get("key")), max(crossed), util))
        self._sent = {s for s in self._sent if (s[0], s[1]) in keys}
        self._baselined = True
        return events


def load_settings(path: Path) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(data, dict):
        for e in STORED:
            if valid(e, data.get(e["key"])):
                settings[e["key"]] = data[e["key"]]
        if not valid(entry("reopen_mode"), data.get("reopen_mode")) and data.get("reopen_offer") is False:
            settings["reopen_mode"] = "off"  # the checkbox this setting replaced: its "off" still means off
        for key, old, on in (("usage_alerts", "usage", "80-95"), ("git_fetch_every", "git_fetch", "15")):
            if not valid(entry(key), data.get(key)) and isinstance(data.get(old), bool):
                settings[key] = on if data[old] else "off"  # the switch this choice replaced: off stays off, on is the old level
    return settings


def save_settings(path: Path, settings: dict) -> dict:
    clean = {}
    for e in STORED:
        value = settings.get(e["key"])
        if e["type"] == "bool" and e["key"] in settings:
            clean[e["key"]] = bool(value)
        elif valid(e, value):
            clean[e["key"]] = value
    path = Path(path)
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        existing = {}
    unknown = {k: v for k, v in existing.items() if k not in DEFAULT_SETTINGS} if isinstance(existing, dict) else {}
    merged = {**unknown, **DEFAULT_SETTINGS, **clean}  # keys another build wrote are kept, not dropped
    # An older build (or a --variant window still running one) knows only the two switches these choices replaced:
    # keep them in step so it sees "off" as off. The choices are read first, so the switches never override them.
    merged["usage"] = merged["usage_alerts"] != "off"
    merged["git_fetch"] = merged["git_fetch_every"] != "off"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    tmp.replace(path)
    return merged


class Alerts:
    """Polls the background sessions and the usage reading, and toasts the new events. Each loader is injected.

    load_live() returns (live, jobs, error) as caezen_data.load_live does. usage_windows() returns the last usage
    windows. titles() maps a session id to its chat title. notify(title, body) shows one toast. focused_chat()
    returns the chat id of the terminal tab in front, which is not toasted. badge(count) is told how many chats
    need you after every poll (0 clears it), unless the taskbar_badge setting is off; it must not raise, but a
    failure is caught and logged here all the same.
    """

    def __init__(self, *, load_live, usage_windows, titles, notify, settings_path: Path, focused_chat,
                 now_ms, interval: int = 30, badge=None):
        self._load_live = load_live
        self._usage_windows = usage_windows
        self._titles = titles
        self._notify = notify
        self._settings_path = Path(settings_path)
        self._focused_chat = focused_chat
        self._now = now_ms
        self._interval = interval
        self._badge = badge
        self._badge_lock = threading.Lock()  # not the data lock: held while the count is read AND delivered
        self._watch = Watcher()
        self._usage = UsageWatch()        # always against USAGE_THRESHOLDS: it drives the pill pulse
        self._usage_toasts = UsageWatch()  # against the chosen levels: it drives the toasts
        self._toast_levels = None
        self._board = NeedsBoard()
        self._usage_at = 0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None

    def settings(self) -> dict:
        return load_settings(self._settings_path)

    def save(self, changes: dict) -> dict:
        with self._lock:
            saved = save_settings(self._settings_path, {**self.settings(), **changes})
        self.update_badge()  # switching the badge off (or on) shows at once, not at the next poll
        return saved

    def tick(self) -> None:
        self._tick_usage()
        self._tick_jobs()
        self.update_badge()

    def update_badge(self) -> None:
        """Tells the badge how many chats need you now: none when the taskbar_badge setting is off."""
        if self._badge is None:
            return
        try:
            with self._badge_lock:  # so the last count delivered is the newest one, whichever thread got here
                with self._lock:
                    count = sum(1 for r in self._board.list() if r["kind"] == "needs_input")
                    if not self.settings()["taskbar_badge"]:
                        count = 0
                self._badge(count)
        except Exception:
            log.exception("could not update the taskbar badge")

    # The loaders run outside the lock: `claude agents` can take a while, and the page reads needs() meanwhile.

    def _tick_jobs(self) -> None:
        _, jobs, err = self._load_live()
        if err:
            return
        titles = self._titles()
        for sid, job in jobs.items():  # a background chat with no chat row is still named by its job
            titles.setdefault(sid, job_label(job))
        focused = self._focused_chat()
        with self._lock:
            now = self._now()
            events = self._watch.observe(jobs)
            self._board.refresh({sid: phase(j) for sid, j in jobs.items()}, titles, events, now)
            settings = self.settings()
        for event in events:
            if event.sid == focused:
                continue  # the user is already looking at this chat
            switch = "needs_input" if event.kind == "needs_input" else "finished"
            if not settings[switch]:
                continue
            verb = {"needs_input": "needs you", "finished": "finished", "failed": "failed"}[event.kind]
            self._notify(f"Caezen Home · {titles[event.sid]} {verb}", "")

    def _tick_usage(self) -> None:
        windows = self._usage_windows()
        with self._lock:
            if not windows:  # nothing to show (usage fetching off, or no reading yet): old marks must not count when it returns
                self._usage, self._usage_toasts, self._toast_levels = UsageWatch(), UsageWatch(), None
                return
            if self._usage.observe(windows):
                self._usage_at = self._now()
            levels = USAGE_LEVELS[self.settings()["usage_alerts"]]  # read live: a change applies at the next poll
            if levels != self._toast_levels:  # a new choice: mark the lines the bars are already over, toast none of them
                self._usage_toasts, self._toast_levels = UsageWatch(), levels
            events = self._usage_toasts.observe(windows, levels)  # a fresh watcher's first look is a baseline: no events
        if not events or not levels:
            return
        for event in events:
            self._notify(f"Caezen Home · Usage {event.threshold}%",
                         f"{event.label} is at {round(event.utilization)}%")

    def needs(self) -> list:
        with self._lock:
            return self._board.list()

    def dismiss(self, sid: str) -> None:
        with self._lock:
            self._board.dismiss(sid)
        self.update_badge()

    def usage_alert_at(self) -> int:
        with self._lock:
            return self._usage_at

    def start(self) -> None:
        """Ticks now, then every interval seconds on a daemon thread. A second call does nothing."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="caezen-alerts", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("alert check failed")
            self._stop.wait(self._interval)
