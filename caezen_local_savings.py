"""The Local AI savings meter for the usage popover: what the local model handled in a window, and a conservative
estimate of what that would have cost as Claude tokens.

Read-only. The estimate prices the tokens at the cheapest model in caezen_prices (never the lead), so it errs low:
it is the least that reading would have cost, not a claim about the subscription. The ledger is parsed once per change
to its files (cached by size and time), so the popover never waits on it.
"""
import threading

import caezen_local_ledger as ledger
from caezen_prices import cheapest_row

_lock = threading.Lock()
_cache = {"key": None, "rows": []}


def _stamp(data_dir) -> tuple:
    path = ledger.ledger_file(data_dir)
    out = []
    for p in (path.with_name("ledger.1.jsonl"), path):
        try:
            st = p.stat()
            out.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((str(p), 0, 0))
    return tuple(out)


def _rows(data_dir) -> list:
    key = _stamp(data_dir)
    with _lock:
        if _cache["key"] != key:
            _cache["rows"] = ledger.read_lines(data_dir)
            _cache["key"] = key
        return _cache["rows"]


def saved_usd(input_tokens: int, output_tokens: int) -> float:
    _, price = cheapest_row()
    return (input_tokens * price["in"] + output_tokens * price["out"]) / 1_000_000


def meter(start_ms: int, end_ms: int, mode: str, data_dir=None) -> dict:
    """What the popover shows for one window. show is False (the page hides the meter) when the ledger is empty and
    Local AI is off."""
    t = ledger.window_totals(start_ms, end_ms, data_dir, rows=_rows(data_dir))
    return {"ok": True, "message": "", "show": bool(t["any"] or mode != "off"), "mode": mode, "calls": t["calls"],
            "input_tokens": t["input_tokens"], "output_tokens": t["output_tokens"],
            "saved_usd": saved_usd(t["input_tokens"], t["output_tokens"]), "priced_as": cheapest_row()[0]}
