"""Window state that is not a setting but should survive a restart: which rail projects are folded and the usage
meter style. WebView2 forgets its own storage between runs, so the page keeps these here (ui-state.json in the data
folder, per machine) and falls back to localStorage only in a browser preview.

Only the keys in FIELDS are accepted, and each value is checked: a bad key or value changes nothing.
"""
import json
import re
import threading
from pathlib import Path

MAX_COLLAPSED = 500   # folded projects remembered; a longer list keeps its latest 500
MAX_KEY_LEN = 200
_KEY = re.compile(r"[^\x00-\x1f\x7f]{1,%d}" % MAX_KEY_LEN)  # a project key: any printable text, no control characters
METRICS = ("share", "raw")


def _collapsed(value):
    """The cleaned list of folded project keys (deduplicated, order kept), or None when the value is not acceptable."""
    if not isinstance(value, list) or not all(isinstance(k, str) and _KEY.fullmatch(k) for k in value):
        return None
    return list(dict.fromkeys(value))[-MAX_COLLAPSED:]  # too many: the most recent folds win, nothing is refused


def _metric(value):
    return value if isinstance(value, str) and value in METRICS else None


LAYOUTS = ("companies", "orgchart", "cards")


def _layout(value):
    return value if isinstance(value, str) and value in LAYOUTS else None


# key -> (cleaner returning the value or None when invalid, default)
# people_open: the People page's explicit toggles, "+id" opened and "-id" closed (the tree's defaults apply to the rest)
FIELDS = {"collapsed": (_collapsed, []), "usage_metric": (_metric, "share"), "people_layout": (_layout, "companies"),
          "people_open": (_collapsed, [])}


def path_for(data_dir: Path, variant: str = "") -> Path:
    """A --variant window keeps its own file, so two windows never overwrite each other's folds."""
    return Path(data_dir) / (f"ui-state-{variant}.json" if variant else "ui-state.json")


class UiState:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.Lock()

    def _raw(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def read(self) -> dict:
        """Every known key, each with its stored value when valid and its default otherwise."""
        with self._lock:
            raw = self._raw()
        out = {}
        for key, (clean, default) in FIELDS.items():
            value = clean(raw[key]) if key in raw else None
            out[key] = default if value is None else value
        return out

    def check(self, key, value):
        """(ok, cleaned value): ok is False for an unknown key or a bad value."""
        if not isinstance(key, str) or key not in FIELDS:
            return False, None
        cleaned = FIELDS[key][0](value)
        return cleaned is not None, cleaned

    def set(self, key, value) -> bool:
        ok, cleaned = self.check(key, value)
        if not ok:
            return False
        with self._lock:
            merged = {**self._raw(), key: cleaned}  # keys another build wrote are kept
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
            tmp.replace(self._path)
        return True
