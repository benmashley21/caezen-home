"""Local WebSocket transport for the terminal tabs.

TermServer binds 127.0.0.1 on a free port, in its own thread with its own asyncio loop. A connection
must present the per-launch token (?token=...) and a live session id in the path (/term/<id>), or
it is refused with 403 or 404.

Server to client: raw pty output as UTF-8 text frames, batched about 10 ms. When the session ends
the socket closes with code 4000 and reason {"exit": <code or null>}.
Client to server: JSON {"type": "input", "data": "..."} or {"type": "resize", "cols": n, "rows": n}.
"""
import asyncio
import hmac
import json
import logging
import threading
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import serve

HOST = "127.0.0.1"
BATCH_SECONDS = 0.01
END_CODE = 4000
MAX_SIZE = 500

log = logging.getLogger("caezen_term_server")


class Subscriber:
    """Hands session output from any thread to one websocket handler on its own loop."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.queue = asyncio.Queue()

    def post(self, item) -> None:
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, item)
        except RuntimeError:  # the loop has already closed
            pass


class TermServer:
    def __init__(self, manager, token: str, host: str = HOST):
        self._manager = manager
        self.token = token
        self.host = host
        self.port = None
        self._loop = None
        self._stop = None
        self._ready = threading.Event()
        self._error = None
        self._thread = None

    def start(self, timeout: float = 5.0) -> int:
        self._thread = threading.Thread(target=self._run, name="caezen-term-ws", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("the terminal server did not start")
        if self._error is not None:
            raise self._error
        return self.port

    def stop(self) -> None:
        loop, stop = self._loop, self._stop
        if loop is not None and stop is not None:
            loop.call_soon_threadsafe(lambda: stop.done() or stop.set_result(None))
        if self._thread is not None:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as exc:  # reported to start() instead of dying silently
            self._error = exc
            self._ready.set()

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = self._loop.create_future()
        async with serve(self._handle, self.host, 0, process_request=self._check,
                         compression=None) as server:
            self.port = server.sockets[0].getsockname()[1]
            log.info("terminal server on %s:%s", self.host, self.port)
            self._ready.set()
            await self._stop

    def _check(self, connection, request):
        parts = urlsplit(request.path)
        segments = parts.path.strip("/").split("/")
        if len(segments) != 2 or segments[0] != "term":
            return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        token = parse_qs(parts.query).get("token", [""])[0]
        if not hmac.compare_digest(token.encode(), self.token.encode()):
            return connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if self._manager.get(segments[1]) is None:
            return connection.respond(HTTPStatus.NOT_FOUND, "no such session\n")
        return None

    async def _handle(self, ws) -> None:
        sid = urlsplit(ws.request.path).path.strip("/").split("/")[1]
        session = self._manager.get(sid)
        if session is None:  # closed after the handshake passed: the same end a subscriber gets from close()
            await _close_for_exit(ws, None)
            return
        sub = Subscriber(asyncio.get_running_loop())
        replay = session.subscribe(sub)
        sender = asyncio.create_task(_pump(ws, sub, replay))
        receiver = asyncio.create_task(self._receive(ws, sid))
        try:
            await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            session.unsubscribe(sub)
            for task in (sender, receiver):
                task.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)

    async def _receive(self, ws, sid: str) -> None:
        async for message in ws:
            try:
                msg = json.loads(message)
            except (TypeError, ValueError):
                continue
            if not isinstance(msg, dict):
                continue
            try:
                if msg.get("type") == "input" and isinstance(msg.get("data"), str):
                    await asyncio.to_thread(self._manager.write, sid, msg["data"])
                elif msg.get("type") == "resize":
                    rows, cols = msg.get("rows"), msg.get("cols")
                    if _valid_size(rows) and _valid_size(cols):
                        await asyncio.to_thread(self._manager.resize, sid, rows, cols)
            except OSError as exc:  # the pty went away between the check and the write
                log.warning("could not reach session %s: %s", sid, exc)


def _valid_size(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_SIZE


async def _pump(ws, sub: Subscriber, replay: str) -> None:
    if replay:
        await ws.send(replay)
    while True:
        kind, value = await sub.queue.get()
        if kind == "end":
            await _close_for_exit(ws, value)
            return
        parts = [value]
        await asyncio.sleep(BATCH_SECONDS)
        end = None
        while not sub.queue.empty():
            kind2, value2 = sub.queue.get_nowait()
            if kind2 == "data":
                parts.append(value2)
            else:
                end = value2
                break
        await ws.send("".join(parts))
        if end is not None:
            await _close_for_exit(ws, end)
            return


async def _close_for_exit(ws, code) -> None:
    await ws.close(END_CODE, json.dumps({"exit": code}))
