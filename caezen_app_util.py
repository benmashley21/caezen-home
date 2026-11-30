"""Small helpers shared by the Api: result dicts, a millisecond clock and the project JSON shape."""
import time
from pathlib import Path

from caezen_data import Project


def _now_ms() -> int:
    return int(time.time() * 1000)


def _isdir(path: str) -> bool:
    return bool(path) and Path(path).is_dir()


def _ok(message: str) -> dict:
    return {"ok": True, "message": message}


def _fail(message: str) -> dict:
    return {"ok": False, "message": message}


def _memory_result(message: str) -> dict:
    return {"ok": False, "message": message, "dir": "", "index_md": "", "files": [], "claude_md": []}


def _project_json(p: Project) -> dict:
    return {
        "key": p.key, "name": p.name, "path": p.path, "color": p.color,
        "sub": p.sub, "misc": p.misc, "keywords": list(p.keywords), "archived": p.archived,
        "local_only_own": p.local_only,
    }
