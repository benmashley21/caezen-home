"""Early warning for Claude Code changing its chat file format.

Caezen Home lists chats by reading Claude Code's internal transcripts (~/.claude/projects/<folder>/<id>.jsonl, see
scripts/list_chats.py). Claude Code says those files change between versions, so a release can quietly make chats
vanish here. This module looks at what the reader sees and says so in plain English: ok, warning or broken.

The check is cheap: it reads only the first and last chunks of each transcript, never changes anything, and the
result is cached for a few minutes. When the installed Claude Code version changes it re-checks straight away.
The last version seen healthy, and which notice was dismissed, live in format-check.json in the data folder.
RELIED_ON pins the fields the reader uses; tests fail when it and scripts/list_chats.py drift apart.
"""
import glob
import importlib.util
import json
import functools
import os
import re
import subprocess
import threading
import time
from pathlib import Path

HEAD_BYTES = 256 * 1024  # the first prompt, cwd and session id are at the start of a transcript
TAIL_BYTES = 64 * 1024  # titles and the last timestamp are near the end
RECENT_DAYS = 7
CACHE_SECONDS = 300
VERSION_SECONDS = 600
MIN_FOR_TITLES = 5  # fewer chats than this and "no titles" may just mean none were generated yet
EXAMPLES = 5
TITLE_TYPES = {"custom-title": "customTitle", "ai-title": "aiTitle", "summary": "summary"}
TITLE_FALLBACK_TYPES = ("custom-title", "ai-title")  # the reader also takes a plain "title" from these
RAW_USER = '"type":"user"'  # the reader only looks at lines containing this exact text, so spacing matters
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")

# What scripts/list_chats.py reads from a transcript, by key: what it is used for. The reader's own id comes from the
# file name, so sessionId is not here. Edit list_chats.scan and this together: test_relied_on_fields_are_pinned
# parses list_chats.py and fails with a message when the keys, entry types or raw line filters drift apart.
RELIED_ON = {
    "type": "entry kind: 'user' for prompts, 'custom-title' / 'ai-title' / 'summary' for titles",
    "message.content": "the prompt text (a string, or a list of text parts) that names and counts a chat",
    "text": "the text of each part when a prompt is a list of parts",
    "isSidechain": "marks a sub-agent prompt, which is not the chat's own",
    "isMeta": "marks a system prompt, which is not typed by the user",
    "cwd": "the folder a chat ran in, which places it in a project",
    "timestamp": "when an entry was written; the last one is the chat's last active time",
    "customTitle": "a chat's name set by the user",
    "aiTitle": "a chat's name written by Claude",
    "summary": "a chat's summary title",
    "title": "a plain title the reader accepts inside custom-title / ai-title entries",
}
RELIED_TYPES = ("user", "custom-title", "ai-title", "summary", "tool_result", "text")  # entry types, then part types
RAW_FILTERS = (RAW_USER, '"custom-title"', '"ai-title"', '"summary"')  # a line without one of these is never parsed
BAD_SHAPE_REASON = "Claude Code changed how it writes chat entries: its prompts no longer match what Caezen Home looks for"
ORPHAN_REASON = "it has messages, but none are typed 'user', so no prompt is found"
ORPHAN_MIN = 3  # this many reply-only files, and a quarter of all chats, reads as a format change
FIELD_LABELS = {"timestamp": "timestamp", "cwd": "folder (cwd)"}
GAP_FIELDS = ("timestamp", "cwd")  # missing in every prompt: a warning. A missing title is only noted: the reader uses the first prompt


@functools.lru_cache(maxsize=1)
def _reader():
    """scripts/list_chats.py as a module, so the check uses the reader's own timestamp parser."""
    path = Path(__file__).resolve().parent / "scripts" / "list_chats.py"
    spec = importlib.util.spec_from_file_location("list_chats_for_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _split(data: bytes) -> list:
    """Lines as the reader sees them: its text-mode file read treats \r\n and a lone \r as newlines too."""
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _lines(path: str) -> tuple:
    """(complete lines from the head and tail of the file, whether the middle was skipped, whether the last line
    has no newline yet, i.e. the file may be caught mid-write). Splits on "\n" only, as the reader does: Claude Code
    writes U+2028 and friends raw inside prompts."""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(HEAD_BYTES)
        tail = b""
        if size > HEAD_BYTES:
            fh.seek(max(HEAD_BYTES, size - TAIL_BYTES))
            tail = fh.read()
    head_lines = _split(head)
    if size > HEAD_BYTES:
        head_lines = head_lines[:-1]  # the last head line is cut off
        tail_lines = _split(tail)[1:]  # the first is cut off
        end = tail_lines
    else:
        tail_lines, end = [], head_lines
    open_end = bool(end) and end[-1] != ""
    return head_lines + tail_lines, size > HEAD_BYTES, open_end


def _content(entry: dict):
    msg = entry.get("message")
    return msg.get("content") if isinstance(msg, dict) else None


def _prompt_text(entry: dict):
    """The prompt text the reader would count, or None when the entry is a tool result or a system message."""
    content = _content(entry)
    if isinstance(content, list):
        if all(isinstance(x, dict) and x.get("type") == "tool_result" for x in content):
            return None
        content = " ".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
    if not isinstance(content, str) or not content.strip() or content.lstrip().startswith("<"):
        return None
    return content


def check_file(path: str, to_ms) -> dict:
    """One transcript, judged the way scripts/list_chats.py reads it: {"state": "ok" | "failed" | "ignored",
    "reason", "missing": [...], "title", "version", "bad", "cwd"}."""
    out = {"state": "ignored", "reason": "", "missing": [], "title": False, "version": None, "bad": 0, "cwd": ""}
    try:
        lines, partial, open_end = _lines(path)
    except OSError as exc:
        return dict(out, state="failed", reason=f"couldn't be opened ({exc.__class__.__name__})")
    entries, bad = [], 0  # entries are (raw line, parsed object)
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            if not (open_end and i == len(lines) - 1):  # a last line still being written is not a fault
                bad += 1
            continue
        if isinstance(obj, dict):
            entries.append((line, obj))
        else:
            bad += 1
    out["bad"] = bad
    if not entries:
        if bad:
            return dict(out, state="failed", reason=f"none of its {bad} lines could be read as JSON")
        return dict(out, reason="empty" if not partial else "too long to check")
    if bad > len(entries):
        return dict(out, state="failed", reason=f"most of its lines ({bad} of {bad + len(entries)}) could not be read")
    objs = [o for _, o in entries]
    if not any(isinstance(o.get("type"), str) for o in objs):
        return dict(out, state="failed", reason="its entries have no 'type' field")
    out["cwd"] = next((o["cwd"] for o in objs if isinstance(o.get("cwd"), str) and o["cwd"]), "")
    for line, o in entries:  # a title counts only where the reader's raw line filter would let it through
        key = TITLE_TYPES.get(o.get("type"))
        if key and f'"{o.get("type")}"' in line and (
                o.get(key) or (o.get("type") in TITLE_FALLBACK_TYPES and o.get("title"))):  # truthy, as the reader takes it
            out["title"] = True
    for o in reversed(objs):
        if isinstance(o.get("version"), str):
            out["version"] = o["version"]
            break
    users = [(line, o) for line, o in entries if o.get("type") == "user"]
    if not users:
        roles = [o["message"].get("role") for o in objs if isinstance(o.get("message"), dict)]
        if "user" in roles:  # a prompt stored under another type: the reader can't see it
            return dict(out, state="failed", reason=ORPHAN_REASON)
        if not partial and any(o.get("type") == "assistant" for o in objs):
            return dict(out, reason="no prompts", orphan=True)  # replies with no prompt: a hook, or a format change
        return dict(out, reason="no prompts")
    seen = [o for line, o in users if any(k in line for k in RAW_FILTERS)]  # the reader parses a line with any of these
    if not seen:  # entries are 'user', but the reader's raw text filter would skip every one of them
        return dict(out, state="failed", reason=BAD_SHAPE_REASON)
    own = [o for o in seen if not o.get("isSidechain") and not o.get("isMeta")]
    if not own:
        return dict(out, reason="sub-agent only")
    if not any(isinstance(_content(o), (str, list)) for o in own):
        return dict(out, state="failed", reason="its prompts have no readable text (message.content)")
    prompts = [o for o in own if _prompt_text(o) is not None]
    if not prompts:
        return dict(out, reason="no typed prompts")
    out["cwd"] = next((o["cwd"] for o in prompts if o.get("cwd")), out["cwd"])
    gaps = {"timestamp": lambda e: to_ms(e.get("timestamp")) is None,
            "cwd": lambda e: not (isinstance(e.get("cwd"), str) and e["cwd"])}
    out["missing"] = [name for name, gone in gaps.items() if all(gone(e) for e in prompts)]
    out["state"] = "ok"
    return out


def run_check(root: str, now: float, to_ms=None, cache=None, home=None, fresh: bool = False) -> dict:
    """Checks every <root>/<folder>/<id>.jsonl, the files the reader lists. Returns the numbers and findings.
    cache maps path -> (size, mtime_ns, result) so a repeat check reads only files that changed; fresh=True
    ignores what it holds (the Refresh button, where a stale hit would be wrong) and refills it."""
    reader = _reader()
    to_ms = to_ms or reader.to_ms
    home = home if home is not None else os.path.expanduser("~")
    files, live = [], set()
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            st = os.stat(path)
        except OSError:
            continue
        live.add(path)
        stamp = (st.st_size, st.st_mtime_ns)
        hit = cache.get(path) if cache is not None else None
        if hit and hit[:2] == stamp and not fresh:
            res = dict(hit[2])
        else:
            res = check_file(path, to_ms)
            if cache is not None:
                cache[path] = (*stamp, dict(res))
        res.update(path=path, name=f"{os.path.basename(os.path.dirname(path))}/{os.path.basename(path)}",
                   mtime=st.st_mtime)
        if reader.is_observer(res.get("cwd"), home):  # the reader hides these, so they can't be missing
            res.update(state="ignored", reason="observer chat", orphan=False)
        files.append(res)
    if cache is not None:
        for gone in set(cache) - live:
            del cache[gone]
    ok_count = sum(1 for f in files if f["state"] == "ok")
    orphans = [f for f in files if f.get("orphan")]
    if len(orphans) >= ORPHAN_MIN and (ok_count == 0 or len(orphans) * 4 >= ok_count + len(orphans)):
        for f in orphans:  # chats that have replies but no prompts: likely the prompt entries changed shape
            f.update(state="failed", reason=ORPHAN_REASON)
    ok = [f for f in files if f["state"] == "ok"]
    failed = [f for f in files if f["state"] == "failed"]
    recent_cut = now - RECENT_DAYS * 86400
    newest = max(ok + failed, key=lambda f: f["mtime"], default=None)
    return {
        "files": len(files), "ignored": len(files) - len(ok) - len(failed), "parsed": len(ok), "failed": len(failed),
        "recent_failed": sum(1 for f in failed if f["mtime"] >= recent_cut),
        "bad_lines": sum(f["bad"] for f in files),
        "gaps": [n for n in GAP_FIELDS if ok and all(n in f["missing"] for f in ok)],
        "info": ["title"] if len(ok) >= MIN_FOR_TITLES and not any(f["title"] for f in ok) else [],
        "examples": [{"file": f["name"], "reason": f["reason"]}
                     for f in sorted(failed, key=lambda f: -f["mtime"])[:EXAMPLES]],
        "transcript_version": (newest or {}).get("version"),
    }


def derive(found: dict, version) -> tuple:
    """(status, headline) from run_check's numbers. broken: most files fail, or none parse. warning: a recent
    file fails, or a field the app relies on is missing everywhere."""
    who = f"Claude Code {version}" if version else "Claude Code"
    checked = found["parsed"] + found["failed"]
    if checked and (found["parsed"] == 0 or found["failed"] * 2 > checked):
        return "broken", (f"{who} changed its chat files: {found['failed']} of {checked} chats couldn't be read, "
                          "so they're missing here.")
    if found["recent_failed"]:
        n = found["recent_failed"]
        return "warning", (f"{who} may have changed its chat files: {n} recent chat{'s' if n != 1 else ''} "
                           f"couldn't be read, so {'they' if n != 1 else 'it'} may be missing here.")
    if found["gaps"]:
        names = ", ".join(FIELD_LABELS[g] for g in found["gaps"])
        return "warning", (f"{who} may have changed its chat files: none of your chats has a {names} any more, "
                           "so that detail is missing here.")
    return "ok", ""


class FormatCheck:
    """Runs the check, caches it, and keeps format-check.json. Nothing here imports the UI or the bridge.
    One lock covers the cache, the per-file results and the state file, so two refreshes never scan twice.
    claude is the executable to ask for its version; None turns version detection off."""

    def __init__(self, root, state_path, run=subprocess.run, claude="claude", clock=time.time):
        self._root, self._path, self._run, self._claude, self._clock = str(root), Path(state_path), run, claude, clock
        self._version_at, self._version, self._cached, self._cached_at = None, None, None, 0.0
        self._files = {}
        self._lock = threading.RLock()

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, state: dict) -> None:
        tmp = self._path.with_name(f"{self._path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass  # the notice still shows; it just comes back after a restart

    def installed_version(self, force: bool = False):
        """The installed Claude Code version from `claude --version`, cached. When it can't be read the last known
        version is kept (None if there never was one)."""
        with self._lock:
            now = self._clock()
            if self._version_at is None or force or now - self._version_at > VERSION_SECONDS:
                self._version_at = now
                if not self._claude:
                    return self._version
                try:
                    proc = self._run([self._claude, "--version"], capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=10, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    found = VERSION_RE.search(proc.stdout or "") if proc.returncode == 0 else None
                    if found:
                        self._version = found.group(0)
                except (OSError, subprocess.SubprocessError):
                    pass
            return self._version

    def status(self, force: bool = False) -> dict:
        """The format status for the page. Re-checks when forced, when the cache is old, or when Claude Code's
        version has changed since the last check."""
        with self._lock:
            now = self._clock()
            version = self.installed_version(force)
            stale = (self._cached is None or force or now - self._cached_at > CACHE_SECONDS
                     or self._cached["version"] != version)
            if stale:
                self._cached, self._cached_at = self._build(version, now, fresh=force), now
            return dict(self._cached, dismissed=self._load().get("dismissed") == self._cached["key"])

    def _build(self, version, now: float, fresh: bool = False) -> dict:
        found = run_check(self._root, now, cache=self._files, fresh=fresh)
        status, headline = derive(found, version)
        state = self._load()
        previous = state.get("last_ok_version")
        if status == "ok":
            fresh = {k: v for k, v in state.items() if k != "dismissed"}  # healthy again: the next problem is news
            if version and previous != version:
                fresh["last_ok_version"] = version  # a new version that still reads fine: no fuss
            if fresh != state:
                self._save(fresh)
        elif version and previous and previous != version:
            headline += f" Claude Code was updated from {previous} to {version}."
        return {
            "status": status, "headline": headline, "version": version, "previous_version": previous,
            "transcript_version": found["transcript_version"], "key": f"{status}:{version or ''}",
            "files": found["files"], "ignored": found["ignored"], "parsed": found["parsed"],
            "affected": found["failed"], "total": found["parsed"] + found["failed"],
            "recent_affected": found["recent_failed"], "bad_lines": found["bad_lines"],
            "missing_fields": found["gaps"], "info_fields": found["info"], "examples": found["examples"],
            "checked_at": int(now * 1000),
        }

    def dismiss(self, key: str) -> None:
        with self._lock:
            self._save(dict(self._load(), dismissed=str(key or "")))
