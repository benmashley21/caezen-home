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


def test_move_list_keeps_the_chat_button_for_escape():
    # Escape on the Move list puts focus back on the chat's ⋯ button, so choose("move") re-arms `anchor`
    # after the project list opens (choose() clears it for every other action).
    chats = (UI / "chats.js").read_text(encoding="utf-8")
    move = chats[chats.index('if (act === "move")'):]
    move = move[:move.index("return;")]
    assert "CZ.moveChat(btn, c)" in move and "anchor = btn" in move
    assert move.index("CZ.moveChat(btn, c)") < move.index("anchor = btn")


def test_escape_only_refocuses_the_chat_button_while_a_chat_menu_owns_the_shared_menu():
    # #menu is shared; other menus claim it, so a stale chat anchor can't pull focus after they open.
    chats = (UI / "chats.js").read_text(encoding="utf-8")
    assert 'if ($("menu").dataset.owner === "chat" && back.isConnected) back.focus();' in chats
    assert chats.count('dataset.owner = "chat"') == 2  # the ⋯ menu and its Move list
    assert 'm.dataset.owner = "app";' in (UI / "app.js").read_text(encoding="utf-8")
    assert 'm.dataset.owner = "options";' in (UI / "menus.js").read_text(encoding="utf-8")


def test_move_branch_claims_the_menu_after_the_project_list_opens():
    chats = (UI / "chats.js").read_text(encoding="utf-8")
    move = chats[chats.index('if (act === "move")'):]
    move = move[:move.index("return;")]
    assert move.index("CZ.moveChat(btn, c)") < move.index('dataset.owner = "chat"') < move.index("anchor = btn")


def test_chat_toggle_ignores_a_menu_another_part_of_the_app_opened():
    chats = (UI / "chats.js").read_text(encoding="utf-8")
    assert 'if (!m.hidden && m.dataset.owner === "chat" && anchor === btn)' in chats


def test_every_menu_builder_marks_the_shared_menu_as_a_menu():
    for name in ("app.js", "menus.js", "chats.js"):
        text = (UI / name).read_text(encoding="utf-8")
        assert 'setAttribute("role", "menu")' in text and 'role="menuitem"' in text, name
