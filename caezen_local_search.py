"""local_search: find Claude memory notes by meaning. One embedding per note, cached in the data folder and refreshed
for the notes whose modified time or size changed (or when the embedding model changes).
"""
import json
import math
import os
from pathlib import Path

from caezen_local_guard import GuardError
from caezen_local_tasks import Runtime, TaskError

NOTE_CHARS = 2000  # of each note that is embedded
BATCH = 16
TOP = 5
MIN_SCORE = 0.2
INDEX_VERSION = 1


def index_file(rt: Runtime) -> Path:
    return rt.data_dir / "local-ai" / "search-index.json"


def note_files(home: Path = None) -> list:
    """Every memory note (not the MEMORY.md index) under ~/.claude/projects/*/memory, each real file once."""
    home = Path(home) if home is not None else Path.home()
    seen, out = set(), []
    for p in sorted((home / ".claude" / "projects").glob("*/memory/*.md")):
        real = os.path.normcase(os.path.realpath(p))
        if p.name.lower() != "memory.md" and real not in seen and p.is_file():
            seen.add(real)
            out.append(p)
    return out


def _load(rt: Runtime, model: str) -> dict:
    try:
        data = json.loads(index_file(rt).read_text(encoding="utf-8"))
        if data.get("version") == INDEX_VERSION and data.get("model") == model and isinstance(data.get("notes"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {"version": INDEX_VERSION, "model": model, "notes": {}}


def refresh(rt: Runtime, files: list, model: str) -> dict:
    """The index with every file in `files` embedded and anything else dropped; only changed notes are sent to the model."""
    index = _load(rt, model)
    notes, fresh = {}, []
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        key = str(f)
        old = index["notes"].get(key)
        if old and old.get("mtime") == st.st_mtime_ns and old.get("size") == st.st_size:
            notes[key] = old
            continue
        try:
            text = rt.read(rt.guard.check_file(f))[:NOTE_CHARS]
        except GuardError:
            continue  # a note the guard refuses (a name like "secrets") is left out of the search, not fatal
        fresh.append((key, st, text))
    for i in range(0, len(fresh), BATCH):
        batch = fresh[i:i + BATCH]
        for (key, st, text), vec in zip(batch, rt.embed([t for _, _, t in batch])):
            notes[key] = {"mtime": st.st_mtime_ns, "size": st.st_size, "vec": vec, "text": text}
    changed = bool(fresh) or set(notes) != set(index["notes"])
    index["notes"] = notes
    if changed:
        index_file(rt).parent.mkdir(parents=True, exist_ok=True)
        tmp = index_file(rt).with_suffix(".tmp")
        tmp.write_text(json.dumps(index), encoding="utf-8")
        os.replace(tmp, index_file(rt))  # a crash mid-write must not leave a half index
    return index


def cosine(a: list, b: list) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def snippet(text: str) -> str:
    """The note's description line if it has one, else its first real line."""
    lines = [l.strip() for l in text.splitlines() if l.strip() and l.strip() != "---"]
    pick = next((l[12:].strip() for l in lines[:8] if l.lower().startswith("description:")), "")
    if not pick:
        pick = next((l for l in lines if not l.lower().startswith(("name:", "type:", "#"))), lines[0] if lines else "")
    return pick[:160]


def search(rt: Runtime, query: str, home=None) -> str:
    query = (query or "").strip()
    if not query:
        raise TaskError("give a search query.")
    files = note_files(home)
    if not files:
        raise TaskError("there are no memory notes to search.")
    model = rt.require("search")
    index = refresh(rt, files, model)
    qvec = rt.embed([query[:500]])[0]
    scored = sorted(((cosine(qvec, n["vec"]), p, n) for p, n in index["notes"].items()), key=lambda s: -s[0])
    hits = [s for s in scored[:TOP] if s[0] >= MIN_SCORE]
    if not hits:
        return f"No notes match '{query[:60]}' (searched {len(files)} notes)."
    return f"Closest notes (of {len(files)}):\n" + "\n".join(f"{score:.2f} {path}\n    {snippet(n['text'])}" for score, path, n in hits)
