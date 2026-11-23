"""Title bar: the usage ring below 760px reflects the fullest limit, and warn/hot meters are never the ones hidden."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).parent / "ui"
CSS = (UI / "styles.css").read_text(encoding="utf-8")
USAGE = (UI / "usage.js").read_text(encoding="utf-8")


def _node(expr):
    """Runs the usage.js helpers (pure functions pulled out of the module) under node and returns the JSON result."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    # each helper is one `const` line, or a function whose body lines are indented four spaces and closes with "  }"
    src = "".join(re.search(rf"^  (?:function|const) {name}\b[^\n]*\n(?:(?:    [^\n]*|  \}})\n)*", USAGE, re.M).group(0)
                  for name in ("clamp", "worst", "stateTextOf", "ringState", "hiOrder"))
    script = 'const SHORT = { five_hour: "Session", seven_day: "Week" };\n' + src + "console.log(JSON.stringify(" + expr + "));"
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def _ring(status="ok", windows=(), **extra):
    snap = {"status": status, "updated_at": extra.pop("updated_at", 1), "windows": list(windows), **extra}
    return _node(f"ringState({json.dumps(snap)})")


W = lambda key, u, label=None: {"key": key, "utilization": u, **({"label": label} if label else {})}  # noqa: E731


def test_ring_takes_the_fullest_window_and_names_it_first():
    r = _ring(windows=[W("five_hour", 22), W("seven_day", 15), W("model:fable", 95, "Week · Fable")])
    assert (r["level"], r["pct"], r["stale"]) == ("hot", 95, False)
    assert r["label"] == "Usage: Week · Fable 95%, Session 22%, Week 15%"


def test_ring_thresholds_use_the_unrounded_figure():
    assert _ring(windows=[W("seven_day", 69.6)])["level"] == "ok"      # rounds to 70 for display, still below 70
    assert _ring(windows=[W("seven_day", 70)])["level"] == "warn"
    assert _ring(windows=[W("five_hour", 89.5)])["level"] == "warn"
    assert _ring(windows=[W("five_hour", 90)])["level"] == "hot"
    assert _ring(windows=[W("five_hour", 140)])["pct"] == 100


def test_ring_marks_old_or_failed_readings_out_of_date():
    assert _ring(windows=[W("five_hour", 50)], stale=True)["label"].endswith("(out of date)")
    r = _ring("unavailable", windows=[W("five_hour", 50)])
    assert r["stale"] and r["level"] == "ok" and "out of date" in r["label"]
    assert not _ring(windows=[W("five_hour", 50)])["stale"]


def test_signin_wins_over_an_older_reading():
    r = _ring("signin", windows=[W("five_hour", 95)])
    assert (r["level"], r["pct"]) == ("signin", 0)
    assert r["label"].startswith("Sign in to Claude Code to see usage")


def test_ring_without_figures_still_has_a_real_name():
    assert _ring(windows=[])["label"] == "Usage: no limits reported"
    assert _ring("unavailable", updated_at=0)["label"] == "Usage unavailable"
    assert _ring("checking", updated_at=0)["level"] == "checking"


def test_near_limit_meters_sort_fullest_first():
    o = _node('hiOrder([{key:"five_hour",utilization:75},{key:"seven_day",utilization:99},{key:"model:x",utilization:40},{key:"model:y",utilization:80}])')
    assert o["seven_day"] < o["model:y"] < o["five_hour"] < 0 and "model:x" not in o


def test_banner_publishes_level_pct_and_name_on_the_button():
    assert 'btn.dataset.level = ring.level' in USAGE and '"--pct"' in USAGE and 'btn.setAttribute("aria-label", ring.label)' in USAGE
    assert 'data-level="checking"' in (UI / "index.html").read_text(encoding="utf-8")
    assert 'pct >= 70 ? " hi" : ""' in USAGE


def test_meters_near_the_limit_are_never_hidden_by_position():
    hides = re.findall(r"\.uwrap \.upill:nth-child\([^)]*\)([^{]*)\{ display: none", CSS)
    assert len(hides) == 2 and all(":not(.hi)" in h for h in hides)


def test_narrow_ring_is_driven_by_the_data_attribute():
    assert "conic-gradient(var(--ring-c) 0 calc(var(--pct, 0) * 1%)" in CSS
    for lvl in ("warn", "hot", "checking", "signin", "unavailable"):
        assert f'data-level="{lvl}"' in CSS


def test_scope_dropdown_is_anchored_to_the_search_box():
    assert re.search(r"@media \(max-width: 1100px\) \{\n  \.search \{ position: relative;", CSS)


def test_escape_in_the_search_box_blurs_it():
    assert '$("q").blur()' in (UI / "keys.js").read_text(encoding="utf-8")


def test_fade_only_where_the_meters_are_clipped():
    assert ".uwrap.clip {" in CSS and "mask-image" not in CSS.split(".uwrap.clip")[0].split("@media (max-width: 1280px)")[-1]
    assert "wrap.scrollWidth > wrap.clientWidth" in USAGE
