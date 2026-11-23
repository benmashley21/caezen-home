"""The click-outside rule must not close a menu that a menu item has just replaced.

Choosing Move… swaps the chat's ⋯ menu for the project list on the same click. Checking e.target.closest("#menu")
then fails, because the clicked item is no longer in the page, so the project list closed straight away. The rule
uses e.composedPath(), fixed when the click starts."""
import re
from pathlib import Path

UI = Path(__file__).parent / "ui"


def test_outside_click_rule_uses_the_click_path():
    app = (UI / "app.js").read_text(encoding="utf-8")
    assert re.search(r"composedPath\(\)\.includes\(", app)


def test_no_module_tests_menu_membership_with_closest():
    offenders = [js.name for js in UI.glob("*.js") if re.search(r"""closest\(\s*["'][^"']*#menu""", js.read_text(encoding="utf-8"))]
    assert not offenders, f"use e.composedPath() instead of closest(\"#menu\") in {offenders}"
