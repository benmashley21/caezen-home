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


def _worst(windows):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    fn = re.search(r"  function worst\(s\) \{.*?\n  \}\n", USAGE, re.S).group(0)
    script = ('const SHORT = { five_hour: "Session", seven_day: "Week" };\n' + fn +
              "console.log(JSON.stringify(worst({ windows: %s })));" % json.dumps(windows, ensure_ascii=True))
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def test_worst_window_sets_level_percent_and_label():
    r = _worst([{"key": "five_hour", "utilization": 22}, {"key": "seven_day", "utilization": 15},
                {"key": "model:fable", "label": "Week · Fable", "utilization": 95}])
    assert (r["level"], r["pct"]) == ("hot", 95)
    assert r["label"] == "Usage: Week · Fable 95%, Session 22%, Week 15%"


def test_worst_window_thresholds_match_the_meters():
    assert _worst([{"key": "seven_day", "utilization": 69.4}])["level"] == "ok"
    assert _worst([{"key": "seven_day", "utilization": 70}])["level"] == "warn"
    assert _worst([{"key": "five_hour", "utilization": 90}])["level"] == "hot"
    assert _worst([]) is None


def test_banner_publishes_level_pct_and_name_on_the_button():
    assert 'btn.dataset.level =' in USAGE and '"--pct"' in USAGE and 'btn.setAttribute("aria-label"' in USAGE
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
