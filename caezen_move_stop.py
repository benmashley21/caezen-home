"""Stops the background chats that hold a folder a move needs, and waits until they have really stopped.

stop_and_wait runs `claude stop <short id>` for each chat, closing its in-app tab first, then polls the running
list until none of them is running. Any chat that will not stop raises ChatError before a folder is touched.
"""
from caezen_chats import ChatError, run_claude, stop_argv
from caezen_move_plan import agent_running

WAIT_SECONDS = 15
POLL_SECONDS = 0.5


def _still_running(chats: list, roots) -> list:
    try:
        running = {str(row.get("sessionId") or "") for row in roots.running() if agent_running(row)}
    except Exception as exc:  # if the list cannot be read, nothing is known to have stopped
        raise ChatError(f"Couldn't check whether the chats stopped ({exc}), so nothing was moved.") from exc
    return [chat for chat in chats if chat["session"] in running]


def stop_and_wait(chats: list, run, claude: str, roots, close_terminal,
                  wait_seconds: float = WAIT_SECONDS, poll: float = POLL_SECONDS) -> None:
    """chats: dicts with session (Claude session id), id (short id) and title, as plan_move reports them."""
    for chat in chats:
        close_terminal(chat["session"])
        ok, message = run_claude(run, stop_argv(claude, chat["id"]))
        if not ok:
            raise ChatError(f"“{chat['title']}” didn't stop, so nothing was moved. {message}")
    waited = 0.0
    while True:
        still = _still_running(chats, roots)
        if not still:
            return
        if waited >= wait_seconds:
            raise ChatError(f"“{still[0]['title']}” is still running after {wait_seconds:g} seconds, "
                            "so nothing was moved.")
        roots.sleep(poll)
        waited += poll
