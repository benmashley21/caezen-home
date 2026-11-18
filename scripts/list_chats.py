"""List Claude Code chats for the Caezen Home pane.

Usage: python -I list_chats.py <projects dir> <cache file>
Prints a JSON array, newest first: {id, title, mtime, msgs, cwd}. Rows with no real prompt and no title are
included too; caezen_data decides which of them to list (a background chat keeps its job name).
Titles are cached by file size + mtime, so only changed transcripts are re-read. CACHE_VERSION is part of the
cache key: bump it whenever scan() changes, so every cached title is read again.
"""
import glob
import json
import os
import sys

TITLE_KEYS = ('"custom-title"', '"ai-title"', '"summary"')
CACHE_VERSION = "2"
OBSERVER_FOLDER = ".claude-mem"  # the app's own observer sessions run here; they are never listed


def is_observer(cwd, home):
    """True when cwd is the observer folder under home, or inside it. A sibling such as .claude-memory is not."""
    if not cwd:
        return False
    def norm(path):
        return path.replace("/", "\\").rstrip("\\").casefold()
    target = norm(os.path.join(home, OBSERVER_FOLDER))
    here = norm(cwd)
    return here == target or here.startswith(target + "\\")


def scan(path):
    custom = ai = summary = first = cwd = None
    msgs = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            is_user = '"type":"user"' in line
            if not is_user and not any(k in line for k in TITLE_KEYS):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            t = o.get("type")
            if t == "custom-title":
                custom = o.get("customTitle") or o.get("title") or custom
            elif t == "ai-title":
                ai = o.get("aiTitle") or o.get("title") or ai
            elif t == "summary":
                summary = o.get("summary") or summary
            elif t == "user" and not o.get("isSidechain") and not o.get("isMeta"):
                content = (o.get("message") or {}).get("content")
                if isinstance(content, list):
                    if all(isinstance(x, dict) and x.get("type") == "tool_result" for x in content):
                        continue
                    content = " ".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
                if not isinstance(content, str) or not content.strip() or content.lstrip().startswith("<"):
                    continue
                msgs += 1
                cwd = cwd or o.get("cwd")
                if first is None:
                    first = " ".join(content.split())[:80]
    title = (custom or ai or summary or first or "").strip()
    return {"title": title[:120], "msgs": msgs, "cwd": cwd or ""}


def main():
    root, cache_path = sys.argv[1], sys.argv[2]
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    home = os.path.expanduser("~")
    fresh, out = {}, []
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = f"{CACHE_VERSION}:{st.st_size}:{int(st.st_mtime)}"
        hit = cache.get(path)
        data = hit["data"] if hit and hit.get("key") == key else None
        if data is None:
            try:
                data = scan(path)
            except OSError:
                continue
        fresh[path] = {"key": key, "data": data}
        if is_observer(data["cwd"], home):
            continue
        sid = os.path.splitext(os.path.basename(path))[0]
        out.append({"id": sid, "title": data["title"], "mtime": int(st.st_mtime * 1000), "msgs": data["msgs"], "cwd": data["cwd"]})
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(fresh, fh)
        os.replace(tmp, cache_path)
    except OSError:
        pass
    out.sort(key=lambda c: c["mtime"], reverse=True)
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
