"""Caezen Home opens with the projects in Custom order (the user's own arrangement), whatever was picked last time."""
import re
from pathlib import Path

APP = (Path(__file__).parent / "ui" / "app.js").read_text(encoding="utf-8")


def test_opens_in_custom_order():
    assert re.search(r'const DEFAULT_SORT = "custom";', APP)
    assert re.search(r"let sortMode = DEFAULT_SORT;", APP)
    assert "localStorage.getItem(SORT_KEY)" not in APP
