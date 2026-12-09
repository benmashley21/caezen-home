"""Lets other computers use this computer's local model server: a small gatekeeper on port 11435 that forwards only the
"use a model" requests to the server on this computer (Ollama or an OpenAI-compatible one on a loopback address).

There is no password, by decision: any device on the home network or Tailscale can use the models. So the gatekeeper is
strict about everything else. It forwards only an allow-list of endpoints (chat, generate, embed, list; never pull, delete,
create or copy), refuses callers outside the private networks, refuses any request that carries an Origin header (a web
page in a browser on the network), caps request bodies, and forwards only Content-Type and Accept: never Authorization,
Cookie, Origin or Host. Replies are streamed back as they arrive, so chat comes token by token.
"""
import ipaddress
import json
import socket
import threading
import time
import http.client
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import caezen_local_config as cfg
from caezen_local_engine import _NoRedirect

SHARE_PORT = 11435
MAX_BODY = 8 * 1024 * 1024
MAX_CONNECTIONS = 8  # at once; more are closed at once, before any work is started
READ_DEADLINE = 30  # seconds, in all, for a caller to send its request line, headers and body
CONTENT_LENGTH_DIGITS = 10
BIND_ATTEMPTS = 6  # another copy of Caezen Home may be closing: try again for about 10 seconds
BIND_DELAY = 2.0
UPSTREAM_TIMEOUT = 600  # seconds: one generation on a slow computer
CLIENT_TIMEOUT = 15  # seconds of silence from a caller before one read gives up (the deadline above is the real limit)
CHUNK = 8192
ALLOWED = {
    "GET": frozenset(("/api/version", "/api/tags", "/api/ps", "/v1/models")),
    "POST": frozenset(("/api/show", "/api/chat", "/api/generate", "/api/embed", "/api/embeddings",
                       "/v1/chat/completions", "/v1/completions", "/v1/embeddings")),
}
FORWARD_HEADERS = ("Content-Type", "Accept")  # nothing else is ever passed on
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
LINK_LOCAL = ipaddress.ip_network("169.254.0.0/16")


def is_loopback_url(url: str) -> bool:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return (ip.ipv4_mapped or ip).is_loopback if ip.version == 6 else ip.is_loopback


def _source_is_private(ip: str) -> bool:
    try:
        return cfg._is_private(ip.split("%")[0])
    except ValueError:
        return False


def _host_ok(value, name: str) -> bool:
    """The Host header names this computer: an IP address, localhost, or this computer's name (or a name under it, as
    Tailscale's MagicDNS gives). Anything else is a web page reaching us through a name it controls (DNS rebinding)."""
    value = (value or "").strip()
    if not value:
        return False
    host = value[1:].split("]")[0] if value.startswith("[") else (value.rsplit(":", 1)[0] if value.count(":") == 1 else value)
    host = host.lower().rstrip(".")
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        pass
    name = (name or "").lower()
    return host == "localhost" or bool(name) and (host == name or host.startswith(name + "."))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "CaezenShare"
    sys_version = ""
    timeout = CLIENT_TIMEOUT

    def version_string(self):
        return self.server_version  # no trailing space

    def handle_one_request(self):
        """The whole request must arrive within READ_DEADLINE: a caller trickling bytes is cut off, not waited for."""
        timer = self._deadline = threading.Timer(READ_DEADLINE, self._cut)
        timer.daemon = True
        timer.start()
        try:
            super().handle_one_request()
        except OSError:  # cut off by the deadline or by stopping, or the caller left: nothing to report
            self.close_connection = True
        finally:
            timer.cancel()

    def _cut(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def log_message(self, *args):  # nothing is logged: not the paths, and never a body
        pass

    # ----- replies -----

    def _error(self, code: int, message: str) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _stream(self, resp, code: int) -> None:
        """Sends the model server's answer on as it arrives: its length if it gave one, else chunked."""
        length = resp.headers.get("Content-Length")
        chunked = length is None or not length.isdigit()
        self.send_response(code)
        self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", length)
        self.end_headers()
        while True:
            data = resp.read1(CHUNK)
            if not data:
                break
            self.wfile.write(b"%x\r\n%b\r\n" % (len(data), data) if chunked else data)
            self.wfile.flush()
        if chunked:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

    # ----- the request -----

    def _handle(self, method: str) -> None:
        srv = self.server
        if srv.closed:
            return self._error(503, "Sharing has been switched off.")
        if not srv.source_ok(self.client_address[0]):
            return self._error(403, "Only computers on a private network can use this.")
        if self.headers.get("Origin") is not None or any(k.lower().startswith("sec-fetch-") for k in self.headers.keys()):
            return self._error(403, "Web pages can't use this.")
        if not _host_ok(self.headers.get("Host"), srv.hostname()):
            return self._error(403, "Use this computer's address or name.")
        if self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length") or ()) > 1:
            return self._error(400, "That request can't be understood.")
        path = self.path.split("?", 1)[0]
        if path not in ALLOWED.get(method, ()):
            return self._error(403, "That isn't available through sharing: only using a model is.")
        data = None
        if method == "POST":
            raw = self.headers.get("Content-Length")
            if raw is None:
                return self._error(411, "Send a Content-Length with the request.")
            if not (raw.isascii() and raw.isdigit() and len(raw) <= CONTENT_LENGTH_DIGITS):
                return self._error(400, "That Content-Length isn't a number.")
            if int(raw) > MAX_BODY:
                return self._error(413, "That request is too big.")
            data = self.rfile.read(int(raw))
            if len(data) != int(raw):
                return self._error(400, "The request ended early.")
        elif self.headers.get("Content-Length", "0") != "0":
            return self._error(400, "A GET has no body.")
        self._deadline.cancel()  # the request is in; what follows is the model's own time
        headers = {h: self.headers[h] for h in FORWARD_HEADERS if self.headers.get(h)}
        req = urllib.request.Request(srv.upstream + path, data=data, headers=headers, method=method)
        try:
            resp = srv.opener.open(req, timeout=srv.upstream_timeout)
        except urllib.error.HTTPError as err:  # the model server's own refusal (unknown model...) goes through as it is
            resp = err
        except Exception:
            return self._error(502, "The model server on this computer did not answer.")
        try:
            self._stream(resp, resp.status if hasattr(resp, "status") else resp.code)
        except (OSError, ValueError, http.client.HTTPException):  # the caller went away, or the model server broke off mid-answer
            self.close_connection = True
        finally:
            resp.close()

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _deny(self):
        self._error(403, "That isn't available through sharing.")

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _deny


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows reuse would let a second copy bind the same port without an error
    closed = False
    hostname = staticmethod(socket.gethostname)

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.clients, self.clients_lock = set(), threading.Lock()

    def process_request(self, request, client_address):
        if self.closed or not self.slots.acquire(blocking=False):
            try:
                request.send(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            return self.shutdown_request(request)
        with self.clients_lock:
            self.clients.add(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._done(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._done(request)

    def _done(self, request):
        with self.clients_lock:
            self.clients.discard(request)
        self.slots.release()

    def cut_clients(self):
        """Ends every open connection, idle keep-alives and streams under way alike."""
        with self.clients_lock:
            clients = list(self.clients)
        for c in clients:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Sharer:
    """Starts and stops the gatekeeper. host/port/source_ok/opener can be replaced for tests."""

    def __init__(self, host="0.0.0.0", port=SHARE_PORT, source_ok=_source_is_private, opener=None, upstream_timeout=UPSTREAM_TIMEOUT,
                 hostname=socket.gethostname, attempts=BIND_ATTEMPTS, delay=BIND_DELAY):
        self._host, self._want_port, self._source_ok = host, port, source_ok
        self._hostname, self._attempts, self._delay, self._gen = hostname, attempts, delay, 0
        self._opener = opener or urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))
        self._timeout = upstream_timeout
        self._lock = threading.Lock()
        self._server = self._thread = None
        self._upstream = ""
        self._error = ""

    @property
    def port(self) -> int:
        return self._server.server_address[1] if self._server else self._want_port

    def status(self) -> dict:
        with self._lock:
            return {"running": self._server is not None, "error": self._error, "port": self.port}

    def start(self, config) -> dict:
        """Starts the gatekeeper. A port that is in use is tried again for about 10 seconds (another copy of Caezen Home
        may be closing), so call this from a background thread; stop() ends the waiting."""
        upstream = config.base_url
        with self._lock:
            if self._server is not None and self._upstream == upstream:
                return {"running": True, "error": "", "port": self.port}
            self._stop()
            self._gen += 1
            gen = self._gen
            self._error = ""
            if config.mode != "this":
                self._error = "Sharing only works when Local AI is set to This computer."
            elif not is_loopback_url(upstream):
                self._error = "Sharing only works when the model server is on this computer (a localhost address)."
        if self._error:
            return self.status()
        for attempt in range(self._attempts):
            with self._lock:
                if gen != self._gen:
                    break
                try:
                    server = _Server((self._host, self._want_port), _Handler)
                except OSError:
                    server = None
                else:
                    server.upstream, server.source_ok, server.hostname = upstream, self._source_ok, self._hostname
                    server.opener, server.upstream_timeout = self._opener, self._timeout
                    self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, name="caezen-local-share", daemon=True)
                    self._thread.start()
                    self._server, self._upstream = server, upstream
                    break
            if attempt < self._attempts - 1:
                time.sleep(self._delay)
        else:
            with self._lock:
                if gen == self._gen:
                    self._error = f"Port {self._want_port} is already in use — is another copy of Caezen Home running?"
        return self.status()

    def stop(self) -> dict:
        with self._lock:
            self._gen += 1  # ends a start that is still waiting for the port
            self._stop()
            self._error = ""
        return self.status()

    def _stop(self) -> None:
        server, thread, self._server, self._thread, self._upstream = self._server, self._thread, None, None, ""
        if server is not None:
            server.closed = True
            server.shutdown()
            server.server_close()
            server.cut_clients()
            thread.join(5)


def _udp_address() -> list:
    """The address this computer would use to reach another one: a UDP connect sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return [s.getsockname()[0]]


def _host_addresses() -> list:
    return [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]


def addresses(port: int = SHARE_PORT, names=_host_addresses, probe=_udp_address) -> list:
    """[{"url", "label"}] for each address other computers could use: this computer's private IPv4 addresses (not
    loopback or link-local), "Home network" or "Tailscale". No subprocess."""
    found = []
    for source in (names, probe):
        try:
            found.extend(source())
        except OSError:
            pass
    out, seen = [], set()
    for text in found:
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            continue
        if ip.version != 4 or ip.is_loopback or ip in LINK_LOCAL or not cfg._is_private(ip) or ip in seen:
            continue
        seen.add(ip)
        out.append({"url": f"http://{ip}:{port}", "label": "Tailscale" if ip in TAILSCALE else "Home network"})
    return sorted(out, key=lambda a: a["label"] == "Tailscale")
