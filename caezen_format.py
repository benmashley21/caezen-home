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
import os
import re
import subprocess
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
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")

# What scripts/list_chats.py relies on, by transcript key: what it is used for. Edit list_chats.scan and this
# together; test_caezen_format.test_relied_on_fields_are_pinned fails with a message when they drift apart.
RELIED_ON = {
    "type": "entry kind: 'user' for prompts, 'custom-title' / 'ai-title' / 'summary' for titles",
    "message.content": "the prompt text (a string, or a list of text parts) that names and counts a chat",
    "isSidechain": "marks a sub-agent prompt, which is not the chat's own",
    "isMeta": "marks a system prompt, which is not typed by the user",
    "cwd": "the folder a chat ran in, which places it in a project",
    "timestamp": "when an entry was written; the last one is the chat's last active time",
    "customTitle": "a chat's name set by the user",
    "aiTitle": "a chat's name written by Claude",
    "summary": "a chat's summary title",
}
ORPHAN_REASON = "it has messages, but none are typed 'user', so no prompt is found"
ORPHAN_MIN = 3  # this many reply-only files, and a quarter of all chats, reads as a format change
FIELD_LABELS = {"timestamp": "timestamp", "cwd": "folder (cwd)", "sessionId": "session id", "title": "title"}


def _reader():
    """scripts/list_chats.py as a module, so the check uses the reader's own timestamp parser."""
    path = Path(__file__).resolve().parent / "scripts" / "list_chats.py"
    spec = importlib.util.spec_from_file_location("list_chats_for_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lines(path: str) -> tuple:
    """(complete lines from the head and tail of the file, whether the middle was skipped)."""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(HEAD_BYTES)
        tail = b""
        if size > HEAD_BYTES:
            fh.seek(max(HEAD_BYTES, size - TAIL_BYTES))
            tail = fh.read()
    head_lines = head.decode("utf-8", errors="replace").splitlines()
    if size > HEAD_BYTES and head_lines:
        head_lines = head_lines[:-1]  # the last head line is cut off
    tail_lines = tail.decode("utf-8", errors="replace").splitlines()[1:] if tail else []  # the first is cut off
    return head_lines + tail_lines, size > HEAD_BYTES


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
    """One transcript: {"state": "ok" | "failed" | "ignored", "reason", "missing": [...], "title", "version"}."""
    out = {"state": "ignored", "reason": "", "missing": [], "title": False, "version": None, "bad": 0}
    try:
        lines, partial = _lines(path)
    except OSError as exc:
        return dict(out, state="failed", reason=f"couldn't be opened ({exc.__class__.__name__})")
    entries, bad = [], 0
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(obj, dict):
            entries.append(obj)
        else:
            bad += 1
    out["bad"] = bad
    if not entries:
        if bad:
            return dict(out, state="failed", reason=f"none of its {bad} lines could be read as JSON")
        return dict(out, reason="empty" if not partial else "too long to check")
    if bad > len(entries):
        return dict(out, state="failed", reason=f"most of its lines ({bad} of {bad + len(entries)}) could not be read")
    if not any(isinstance(e.get("type"), str) for e in entries):
        return dict(out, state="failed", reason="its entries have no 'type' field")
    out["title"] = any(isinstance(e.get(TITLE_TYPES.get(e.get("type"), "")), str) for e in entries)
    for e in reversed(entries):
        if isinstance(e.get("version"), str):
            out["version"] = e["version"]
            break
    users = [e for e in entries if e.get("type") == "user"]
    if not users:
        roles = [e["message"].get("role") for e in entries if isinstance(e.get("message"), dict)]
        if "user" in roles:  # a prompt stored under another type: the reader can't see it
            return dict(out, state="failed", reason=ORPHAN_REASON)
        if not partial and any(e.get("type") == "assistant" for e in entries):
            return dict(out, reason="no prompts", orphan=True)  # replies with no prompt: a hook, or a format change
        return dict(out, reason="no prompts")
    own = [e for e in users if not e.get("isSidechain") and not e.get("isMeta")]
    if not own:
        return dict(out, reason="sub-agent only")
    if not any(isinstance(_content(e), (str, list)) for e in own):
        return dict(out, state="failed", reason="its prompts have no readable text (message.content)")
    prompts = [e for e in own if _prompt_text(e) is not None]
    if not prompts:
        return dict(out, reason="no typed prompts")
    gaps = {"timestamp": lambda e: to_ms(e.get("timestamp")) is None,
            "cwd": lambda e: not (isinstance(e.get("cwd"), str) and e["cwd"]),
            "sessionId": lambda e: not isinstance(e.get("sessionId"), str)}
    out["missing"] = [name for name, gone in gaps.items() if all(gone(e) for e in prompts)]
    out["state"] = "ok"
    return out


def run_check(root: str, now: float, to_ms=None) -> dict:
    """Checks every <root>/<folder>/<id>.jsonl, the files the reader lists. Returns the numbers and findings."""
    to_ms = to_ms or _reader().to_ms
    files = []
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            continue
        res = check_file(path, to_ms)
        res.update(path=path, name=f"{os.path.basename(os.path.dirname(path))}/{os.path.basename(path)}", mtime=mtime)
        files.append(res)
    ok_count = sum(1 for f in files if f["state"] == "ok")
    orphans = [f for f in files if f.get("orphan")]
    if orphans and (ok_count == 0 or (len(orphans) >= ORPHAN_MIN and len(orphans) * 4 >= ok_count + len(orphans))):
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
        "gaps": [n for n in ("timestamp", "cwd", "sessionId") if ok and all(n in f["missing"] for f in ok)]
                + (["title"] if len(ok) >= MIN_FOR_TITLES and not any(f["title"] for f in ok) else []),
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
    """Runs the check, caches it, and keeps format-check.json. Nothing here imports the UI or the bridge."""

    def __init__(self, root, state_path, run=subprocess.run, claude: str = "claude", clock=time.time):
        self._root, self._path, self._run, self._claude, self._clock = str(root), Path(state_path), run, claude, clock
        self._version_at, self._version, self._cached, self._cached_at = None, None, None, 0.0

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, state: dict) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass  # the notice still shows; it just comes back after a restart

    def installed_version(self, force: bool = False):
        """The installed Claude Code version from `claude --version`, cached; None when it can't be read."""
        now = self._clock()
        if self._version_at is None or force or now - self._version_at > VERSION_SECONDS:
            self._version_at = now
            try:
                proc = self._run([self._claude, "--version"], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=10)
                found = VERSION_RE.search(proc.stdout or "") if proc.returncode == 0 else None
                self._version = found.group(0) if found else None
            except (OSError, subprocess.SubprocessError):
                self._version = None
        return self._version

    def status(self, force: bool = False) -> dict:
        """The format status for the page. Re-checks when forced, when the cache is old, or when Claude Code's
        version has changed since the last check."""
        now = self._clock()
        version = self.installed_version(force)
        stale = (self._cached is None or force or now - self._cached_at > CACHE_SECONDS
                 or self._cached["version"] != version)
        if stale:
            self._cached, self._cached_at = self._build(version, now), now
        return dict(self._cached, dismissed=self._load().get("dismissed") == self._cached["key"])

    def _build(self, version, now: float) -> dict:
        found = run_check(self._root, now)
        status, headline = derive(found, version)
        state = self._load()
        previous = state.get("last_ok_version")
        if status == "ok":
            if version and previous != version:
                self._save(dict(state, last_ok_version=version))  # a new version that still reads fine: no fuss
        elif version and previous and previous != version:
            headline += f" Claude Code was updated from {previous} to {version}."
        return {
            "status": status, "headline": headline, "version": version, "previous_version": previous,
            "transcript_version": found["transcript_version"], "key": f"{status}:{version or ''}",
            "files": found["files"], "ignored": found["ignored"], "parsed": found["parsed"],
            "affected": found["failed"], "recent_affected": found["recent_failed"], "bad_lines": found["bad_lines"],
            "missing_fields": found["gaps"], "examples": found["examples"],
            "checked_at": int(now * 1000),
        }

    def dismiss(self, key: str) -> None:
        self._save(dict(self._load(), dismissed=str(key or "")))
