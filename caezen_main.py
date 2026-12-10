"""Start-up for the Caezen Home window: picks the variant, claims its single-instance mutex, shares the data with the
claude-memory copy (main window only), then opens the window. `python caezen_app.py [--variant <name>]` runs main().

A variant runs beside the main window on the same data folder. It keeps out of what would clash: no claude-memory
sync, no Windows toasts (the main window raises them), and no Start-with-Windows shortcut. Its log is its own file.
Shared data files are re-read before each write (see the variant tests).
"""
import logging
import os
import secrets
import sys

from caezen_app import UI_PATH, Api, _close_allowed
from caezen_backups_prune import start_in_background as prune_old_backups
from caezen_data import DATA_DIR, PROJECTS_FILE, ensure_data_dir
from caezen_git import GitCache
from caezen_health import HealthCache
from caezen_notify import ToastNotifier
from caezen_projects import CLAUDE_CONFIG, ProjectStore
from caezen_smoke import OFFSCREEN, Smoke, SmokeError, parse_smoke
from caezen_startup import Startup, default_paths
from caezen_sync import default_sync
from caezen_term import TermManager
from caezen_taskbar import set_badge
from caezen_term_server import TermServer
from caezen_variant import VariantError, parse_variant
from caezen_win import (
    ICON_PATH, LOG_PATH, _on_loaded, _on_shown, claim_single_instance, set_app_user_model_id, setup_logging,
    ui_uri, window_background,
)

log = logging.getLogger("caezen_app")


def _no_toast(title: str, body: str) -> bool:
    """A variant does not raise Windows toasts; the main window does."""
    return False


def _no_badge(count: int) -> bool:
    """A variant shows no taskbar badge; the main window does."""
    return False


def main(argv: list = None) -> int:
    ensure_data_dir()  # the log and projects.json live here, so it must exist first
    try:
        variant = parse_variant(sys.argv[1:] if argv is None else argv, os.environ)
    except VariantError as exc:
        print(f"Caezen Home: {exc}", file=sys.stderr)
        return 2
    setup_logging(DATA_DIR / f"caezen_app-{variant.name}.log" if variant.is_variant else LOG_PATH)
    try:
        smoke = parse_smoke(sys.argv[1:] if argv is None else argv, os.environ, variant.name)  # smoke run: check, close
    except SmokeError as exc:
        log.error("%s", exc)
        print(f"Caezen Home: {exc}", file=sys.stderr)
        return 2
    if not claim_single_instance(variant.mutex_name):
        log.info("%s is already running; exiting", variant.title)
        return 0
    sync = None if variant.is_variant else default_sync(DATA_DIR)
    if sync is None:
        log.info("%s: the claude-memory data sync is left to the main window", variant.title)
    else:
        try:
            log.info("Caezen Home data sync: %s", sync.reconcile())  # newer copy wins; before anything reads the data
        except Exception:
            log.exception("Caezen Home data sync failed; using the local data")
    set_app_user_model_id(variant.app_user_model_id)
    import webview  # imported here so the unit tests never load the GUI stack

    terms = TermManager()
    term_server = TermServer(terms, token=secrets.token_urlsafe(32))
    try:
        term_server.start()
    except Exception:
        log.exception("terminal server did not start; terminal tabs will be unavailable")
        term_server = None
    # A variant gets a Startup with no paths, so its Start-with-Windows toggle can't touch the main window's shortcut.
    startup = Startup() if variant.is_variant else Startup(*default_paths())
    api = Api(store=ProjectStore(PROJECTS_FILE, claude_config=CLAUDE_CONFIG), terms=terms, term_server=term_server,
              git=GitCache(), health=HealthCache(), startup=startup, sync=sync, variant=variant.name)
    api._trust_projects_at_start()  # underscore: not published to the page
    api._link_memory = not variant.is_variant  # claude-memory is the main window's alone
    api._register_memory_at_start()  # new projects from another computer or an older version get their memory linked
    api._start_usage_polling()  # underscore: not published to the page
    api._start_sync_watch()  # about every 60 s: picks up what the other computer saved (not in a variant: no sync)
    api._start_update_watch()  # the code version this window runs, for the "was updated" banner
    api._start_local_share()  # the Local AI sharing gatekeeper, if it is switched on (the main window only)
    api._start_auto_update()  # fetches main from GitHub every 15 min and fast-forwards when safe (not in a smoke run)
    api._start_deps_check()  # installs new or changed requirements.txt pins in the background (the main window only)
    api.warm_version()  # git describe for the Settings page, off the UI thread
    api._start_alerts(_no_toast if variant.is_variant else ToastNotifier(ICON_PATH).show,  # 30 s job poll, usage toasts
                      badge=_no_badge if variant.is_variant else set_badge)  # the taskbar dot while a chat needs you
    # a smoke run opens off-screen and never steals focus; the main window opens maximised (1200 x 800 when restored);
    # a variant stays 1200 x 800 so it can sit beside the main window
    where = ({"x": OFFSCREEN[0], "y": OFFSCREEN[1], "focus": False} if smoke
             else {} if variant.is_variant else {"maximized": True})
    theme = api._alert_settings().get("theme", "system")  # applied by ui/theme.js before the first paint
    window = webview.create_window(
        variant.title, ui_uri(UI_PATH.as_uri(), theme), js_api=api,
        width=1200, height=800, min_size=(760, 520), resizable=True,
        background_color=window_background(theme), **where,
    )
    if smoke:
        Smoke(window, smoke[0], smoke[1], api=api)
    api._close_window = window.destroy  # the update banner's Restart closes the window
    api._folder_picker = lambda start: window.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
    window.events.loaded += lambda: _on_loaded(window)
    window.events.shown += lambda: _on_shown(window, variant.title)
    window.events.closing += lambda: _close_allowed(api)  # a False return keeps the window open
    prune_old_backups(DATA_DIR / "backups", variant.is_variant)  # background thread; a variant never prunes
    try:
        webview.start(gui="edgechromium", icon=str(ICON_PATH))
    except Exception:
        log.exception("window stopped with an error")
        return 1
    finally:
        api._shutdown()  # ends every terminal and the socket server
    log.info("window closed")
    return 0
