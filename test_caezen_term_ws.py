"""Tests for the terminal WebSocket server (caezen_term_server) against the real server on a random port.

The fake pty from test_caezen_term is used except in the two @integration tests at the bottom, which
run real ConPTY processes (cmd.exe and claude). Run them once and report: pytest -m integration -s
"""
import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from caezen_term import TermManager
from caezen_term_server import TermServer
from test_caezen_term import CLAUDE, FakeSpawner, wait_for

TOKEN = "per-launch-token"


@pytest.fixture
def server(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    srv = TermServer(manager, token=TOKEN)
    srv.start()
    yield srv, manager, spawner
    srv.stop()
    manager.close_all()


def url(srv, sid, token=TOKEN) -> str:
    query = f"?token={token}" if token is not None else ""
    return f"ws://127.0.0.1:{srv.port}/term/{sid}{query}"


def open_session(manager, tmp_path, title="t"):
    return manager.start("new", title, [CLAUDE], str(tmp_path))


def run(coro):
    return asyncio.run(coro)


async def connect_to(uri):
    return await connect(uri, proxy=None)


def test_the_server_listens_on_loopback_on_a_free_port(server):
    srv, _, _ = server

    assert srv.host == "127.0.0.1"
    assert srv.port and srv.port > 0


def test_a_wrong_token_is_refused_with_403(server, tmp_path):
    srv, manager, _ = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id, token="nope")) as ws:
            await ws.recv()

    with pytest.raises(InvalidStatus) as caught:
        run(attempt())
    assert caught.value.response.status_code == 403


def test_a_missing_token_is_refused(server, tmp_path):
    srv, manager, _ = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id, token=None)) as ws:
            await ws.recv()

    with pytest.raises(InvalidStatus) as caught:
        run(attempt())
    assert caught.value.response.status_code == 403


def test_an_unknown_session_is_refused_with_404(server):
    srv, _, _ = server

    async def attempt():
        async with await connect_to(url(srv, "does-not-exist")) as ws:
            await ws.recv()

    with pytest.raises(InvalidStatus) as caught:
        run(attempt())
    assert caught.value.response.status_code == 404


def test_pty_output_arrives_as_text_frames(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)
    spawner.procs[0].emit("hello from the pty")

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            return await asyncio.wait_for(ws.recv(), 3)

    assert run(attempt()) == "hello from the pty"


def test_quick_successive_output_is_all_delivered_in_order(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            spawner.procs[0].emit("a")
            spawner.procs[0].emit("b")
            spawner.procs[0].emit("c")
            text = ""
            while text != "abc":
                text += await asyncio.wait_for(ws.recv(), 3)
            return text

    assert run(attempt()) == "abc"


def test_input_messages_are_written_to_the_pty(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            await ws.send(json.dumps({"type": "input", "data": "dir\r"}))

    run(attempt())
    assert wait_for(lambda: spawner.procs[0].writes == ["dir\r"])


def test_resize_messages_resize_the_pty_rows_then_cols(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            await ws.send(json.dumps({"type": "resize", "cols": 120, "rows": 40}))

    run(attempt())
    assert wait_for(lambda: spawner.procs[0].sizes == [(40, 120)])


def test_malformed_or_unknown_messages_are_ignored_and_the_socket_stays_up(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            await ws.send("not json at all")
            await ws.send(json.dumps({"type": "mystery"}))
            await ws.send(json.dumps({"type": "resize", "cols": "wide", "rows": 9}))
            await ws.send(json.dumps({"type": "input", "data": "still here"}))

    run(attempt())
    assert wait_for(lambda: spawner.procs[0].writes == ["still here"])
    assert spawner.procs[0].sizes == []


def test_when_the_process_exits_the_socket_closes_4000_with_the_exit_code(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            spawner.procs[0].finish(7)
            try:
                while True:
                    await asyncio.wait_for(ws.recv(), 3)
            except ConnectionClosed as closed:
                return closed.rcvd.code, closed.rcvd.reason

    assert run(attempt()) == (4000, json.dumps({"exit": 7}))


def test_a_tab_opened_after_the_process_ended_is_told_straight_away(server, tmp_path):
    srv, manager, spawner = server
    session = open_session(manager, tmp_path)
    spawner.procs[0].finish(0)
    assert wait_for(lambda: session.status == "ended")

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            try:
                while True:
                    await asyncio.wait_for(ws.recv(), 3)
            except ConnectionClosed as closed:
                return closed.rcvd.code

    assert run(attempt()) == 4000


def test_closing_the_session_from_the_manager_tells_the_tab(server, tmp_path):
    srv, manager, _ = server
    session = open_session(manager, tmp_path)

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            manager.close(session.id)
            try:
                while True:
                    await asyncio.wait_for(ws.recv(), 3)
            except ConnectionClosed as closed:
                return closed.rcvd.code, json.loads(closed.rcvd.reason)

    assert run(attempt()) == (4000, {"exit": None})


class SessionGoneAfterHandshake:
    """Answers the handshake check with the real manager, then reports the session as gone (as close() does)."""

    def __init__(self, real):
        self._real = real
        self._lookups = 0

    def get(self, sid):
        self._lookups += 1
        return self._real.get(sid) if self._lookups == 1 else None

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_a_session_closed_between_the_handshake_and_the_handler_is_reported_as_ended(tmp_path):
    spawner = FakeSpawner()
    manager = TermManager(spawner=spawner)
    session = open_session(manager, tmp_path)
    srv = TermServer(SessionGoneAfterHandshake(manager), token=TOKEN)
    srv.start()

    async def attempt():
        async with await connect_to(url(srv, session.id)) as ws:
            try:
                while True:
                    await asyncio.wait_for(ws.recv(), 3)
            except ConnectionClosed as closed:
                return closed.rcvd.code, closed.rcvd.reason

    try:
        assert run(attempt()) == (4000, json.dumps({"exit": None}))
    finally:
        srv.stop()
        manager.close_all()


def test_stop_ends_the_server_thread(tmp_path):
    srv = TermServer(TermManager(spawner=FakeSpawner()), token=TOKEN)
    port = srv.start()
    assert port == srv.port
    srv.stop()
    assert wait_for(lambda: not srv._thread.is_alive())


# ----- real ConPTY (run once and report) -----


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "win32", reason="ConPTY is Windows only")
def test_real_conpty_cmd_echo_reaches_the_websocket_client():
    manager = TermManager()  # the real pywinpty spawner
    srv = TermServer(manager, token=TOKEN)
    srv.start()
    try:
        session = manager.start("new", "echo", ["cmd.exe", "/c", "echo", "caezen-pty-ok"], str(Path.home()))

        async def attempt():
            out = ""
            async with await connect_to(url(srv, session.id)) as ws:
                try:
                    while True:
                        out += await asyncio.wait_for(ws.recv(), 20)
                except ConnectionClosed as closed:
                    return out, closed.rcvd.code

        out, code = run(attempt())
        print("\n[integration] cmd echo over websocket:", repr(out.strip()[-120:]), "close code", code)
        assert "caezen-pty-ok" in out
        assert code == 4000
    finally:
        srv.stop()
        manager.close_all()


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude is not on PATH")
def test_real_claude_version_runs_in_a_pty():
    manager = TermManager()
    try:
        session = manager.start("new", "claude --version", [shutil.which("claude"), "--version"], str(Path.home()))
        assert wait_for(lambda: session.status == "ended", timeout=60)
        text = "".join(session.replay_text())
        print("\n[integration] claude --version through pywinpty:", repr(text.strip()))
        assert "Claude Code" in text
    finally:
        manager.close_all()
