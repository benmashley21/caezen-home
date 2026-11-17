"""Search inside Claude Code chats: the words in the user's and Claude's text, across every project.

Only text the people wrote or Claude said is searched: user and assistant text blocks. Tool results, thinking and tool
inputs are skipped, and so are subagent (sidechain) messages. A message matches when it holds every word of the query,
case-insensitively. Each hit has a snippet of about SNIPPET characters around the first match, split into
{"text", "hit"} segments, so the page highlights it without any HTML from here.

ChatSearch runs search_chats on a thread so the window stays responsive; cancel() stops it at the next line.
"""
import glob
import json
import logging
import os
import re
import threading

from caezen_move_paths import long_path

log = logging.getLogger("caezen_search")
MAX_HITS = 50
SNIPPET = 160
LEAD = 60  # characters of context before the first match


def terms_of(query: str) -> list:
    """The query's words, lowercased, in order, without repeats."""
    seen = []
    for word in (query or "").lower().split():
        if word not in seen:
            seen.append(word)
    return seen


def _transcripts(root) -> dict:
    """chat id -> transcript path, for every <folder>/<id>.jsonl under root."""
    found = {}
    for path in glob.glob(os.path.join(str(root), "*", "*.jsonl")):
        found[os.path.splitext(os.path.basename(path))[0]] = path
    return found


def _message_text(obj):
    """The words a person or Claude wrote in one transcript line, or None when it is not such a message."""
    if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant") or obj.get("isSidechain"):
        return None
    content = (obj.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [x["text"] for x in content
                 if isinstance(x, dict) and x.get("type") == "text" and isinstance(x.get("text"), str)]
        return "\n".join(parts) if parts else None
    return None


def _snippet(flat: str, terms: list) -> list:
    low = flat.lower()
    first = min(low.find(t) for t in terms)  # every term is in the message, so none is -1
    start = max(0, first - LEAD)
    end = min(len(flat), start + SNIPPET)
    window = flat[start:end]
    pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.IGNORECASE)
    segments, pos = [], 0
    for match in pattern.finditer(window):
        if match.start() > pos:
            segments.append({"text": window[pos:match.start()], "hit": False})
        segments.append({"text": match.group(0), "hit": True})
        pos = match.end()
    if pos < len(window):
        segments.append({"text": window[pos:], "hit": False})
    if start > 0:
        segments.insert(0, {"text": "…", "hit": False})
    if end < len(flat):
        segments.append({"text": "…", "hit": False})
    return segments


def _first_hit(path: str, terms: list, cancelled):
    """The snippet of the first message in the transcript holding every term, or None."""
    try:
        fh = open(long_path(path), encoding="utf-8", errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            if cancelled():
                return None
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            text = _message_text(obj)
            if not text:
                continue
            flat = " ".join(text.split())
            low = flat.lower()
            if all(term in low for term in terms):
                return _snippet(flat, terms)
    return None


def search_chats(rows: list, root, query: str, cancelled=lambda: False, on_scan=None, on_hit=None) -> dict:
    """rows: chat rows (id, title, project, mtime, archived) in the order to search. Returns hits, scanned,
    truncated (the cap was reached) and cancelled. on_scan(n) runs after each chat; on_hit(hit) for each hit."""
    result = {"hits": [], "scanned": 0, "truncated": False, "cancelled": False}
    terms = terms_of(query)
    if not terms:
        return result
    paths = _transcripts(root)
    for row in rows:
        if cancelled():
            break
        snippet = _first_hit(paths[row["id"]], terms, cancelled) if row["id"] in paths else None
        result["scanned"] += 1
        if on_scan is not None:
            on_scan(result["scanned"])
        if snippet is not None:
            hit = {"id": row["id"], "title": row["title"], "project": row["project"], "mtime": row["mtime"],
                   "snippet": snippet}
            result["hits"].append(hit)
            if on_hit is not None:
                on_hit(hit)
            if len(result["hits"]) >= MAX_HITS:
                result["truncated"] = True
                break
    result["cancelled"] = cancelled()
    return result


class ChatSearch:
    """One search on its own thread. A newer search cancels it; snapshot() is what the page polls."""

    def __init__(self, search_id: int, query: str, rows: list, root):
        self.id = search_id
        self._query, self._rows, self._root = query, rows, root
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._state = {"done": False, "cancelled": False, "scanned": 0, "hits": [], "truncated": False}
        self._thread = threading.Thread(target=self._run, name=f"caezen-search-{search_id}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {**self._state, "hits": list(self._state["hits"]), "total": len(self._rows)}

    def _run(self) -> None:
        try:
            result = search_chats(self._rows, self._root, self._query, cancelled=self._cancel.is_set,
                                  on_scan=self._on_scan, on_hit=self._on_hit)
        except Exception:
            log.exception("chat search failed")
            result = {"hits": [], "scanned": 0, "truncated": False, "cancelled": self._cancel.is_set()}
        with self._lock:
            self._state.update(hits=result["hits"], scanned=result["scanned"], truncated=result["truncated"],
                               cancelled=result["cancelled"], done=True)

    def _on_scan(self, n: int) -> None:
        with self._lock:
            self._state["scanned"] = n

    def _on_hit(self, hit: dict) -> None:
        with self._lock:
            self._state["hits"].append(hit)
