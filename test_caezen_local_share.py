"""The sharing gatekeeper (caezen_local_share), run for real on 127.0.0.1 in front of a fake model server."""
import http.client
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import caezen_local_share as share
from caezen_local_config import LocalConfig


class Upstream:
    """A fake Ollama: records what reached it and answers a few paths."""

    def __init__(self):
        self.seen = []
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _record(self, body=b""):
                outer.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})

            def do_GET(self):
                self._record()
                body = b'{"version":"0.0.test"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self._record(body)
                if self.path == "/api/show":  # an error status from the model server goes through as it is
                    out = b'{"error":"model not found"}'
                    self.send_response(404)
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                    return
                self.send_response(200)  # a stream: three lines, with a pause the caller can see
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for i in range(3):
                    line = b'{"n":%d}\n' % i
                    self.wfile.write(b"%x\r\n%b\r\n" % (len(line), line))
                    self.wfile.flush()
                    time.sleep(0.25 if self.path == "/api/chat" else 0)
                self.wfile.write(b"0\r\n\r\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def up():
    u = Upstream()
    yield u
    u.close()


@pytest.fixture
def gate(up):
    s = share.Sharer(host="127.0.0.1", port=0)
    status = s.start(LocalConfig(mode="this", url=up.url))
    assert status["running"], status
    yield s
    s.stop()


def call(gate, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", gate.port, timeout=10)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data


def test_get_is_forwarded_with_its_status_and_body(gate, up):
    status, data = call(gate, "GET", "/api/version")
    assert status == 200 and json.loads(data) == {"version": "0.0.test"}
    assert up.seen[0]["path"] == "/api/version"


def test_every_allowed_endpoint_reaches_the_model_server(gate, up):
    for path in sorted(share.ALLOWED["GET"]):
        assert call(gate, "GET", path)[0] == 200
    for path in sorted(share.ALLOWED["POST"] - {"/api/show"}):
        assert call(gate, "POST", path, b"{}", {"Content-Type": "application/json"})[0] == 200
    assert len(up.seen) == len(share.ALLOWED["GET"]) + len(share.ALLOWED["POST"]) - 1


def test_post_body_and_content_type_are_forwarded(gate, up):
    body = json.dumps({"model": "m", "messages": []}).encode()
    status, _ = call(gate, "POST", "/api/chat", body, {"Content-Type": "application/json"})
    assert status == 200
    got = up.seen[0]
    assert got["body"] == body and got["headers"]["Content-Type"] == "application/json"


def test_an_error_from_the_model_server_goes_through(gate):
    status, data = call(gate, "POST", "/api/show", b'{"model":"x"}', {"Content-Type": "application/json"})
    assert status == 404 and json.loads(data) == {"error": "model not found"}


def test_a_stream_arrives_in_pieces_not_all_at_the_end(gate):
    conn = http.client.HTTPConnection("127.0.0.1", gate.port, timeout=10)
    conn.request("POST", "/api/chat", body=b"{}", headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    t0 = time.monotonic()
    first = r.readline()  # the first line, before the upstream has finished
    assert time.monotonic() - t0 < 0.6 and first.strip() == b'{"n":0}'
    rest = r.read()
    assert time.monotonic() - t0 > 0.4 and b'{"n":2}' in rest
    conn.close()


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/pull"), ("DELETE", "/api/delete"), ("POST", "/api/create"), ("POST", "/api/push"), ("POST", "/api/copy"),
    ("POST", "/api/blobs/sha256:abc"), ("GET", "/"), ("GET", "/api/tags/../pull"), ("POST", "/api/tags"), ("GET", "/api/chat"),
    ("HEAD", "/api/tags"), ("PUT", "/api/tags"), ("OPTIONS", "/api/tags")])
def test_everything_else_is_refused_and_never_reaches_the_model_server(gate, up, method, path):
    status, data = call(gate, method, path, b"{}" if method in ("POST", "PUT", "DELETE") else None,
                        {"Content-Type": "application/json"})
    assert status == 403
    assert up.seen == []
    if method != "HEAD":
        assert "error" in json.loads(data)


def test_a_query_string_is_not_passed_on(gate, up):
    assert call(gate, "GET", "/api/tags?x=1")[0] == 200
    assert up.seen[0]["path"] == "/api/tags"


def test_a_request_with_an_origin_is_refused(gate, up):
    assert call(gate, "GET", "/api/tags", headers={"Origin": "http://evil.example"})[0] == 403
    assert call(gate, "POST", "/api/chat", b"{}", {"Origin": "null"})[0] == 403
    assert up.seen == []


def test_a_caller_outside_the_private_networks_is_refused(up):
    s = share.Sharer(host="127.0.0.1", port=0, source_ok=lambda ip: False)
    assert s.start(LocalConfig(mode="this", url=up.url))["running"]
    try:
        assert call(s, "GET", "/api/tags")[0] == 403
        assert up.seen == []
    finally:
        s.stop()


def test_the_real_source_check_accepts_private_and_refuses_public():
    ok = share._source_is_private
    assert ok("127.0.0.1") and ok("192.168.1.9") and ok("100.101.102.103") and ok("::ffff:10.0.0.4")
    assert not ok("8.8.8.8") and not ok("2001:db8::1") and not ok("not an address")


def test_a_body_over_the_cap_is_refused_without_being_read(gate, up):
    status, _ = call(gate, "POST", "/api/chat", None, {"Content-Length": str(share.MAX_BODY + 1)})
    assert status == 413 and up.seen == []


def test_a_post_without_a_length_is_refused(gate, up):
    sock = socket.create_connection(("127.0.0.1", gate.port), timeout=5)
    sock.sendall(b"POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n\r\n")
    assert sock.recv(200).startswith(b"HTTP/1.1 411")
    sock.close()
    assert up.seen == []


def test_the_model_server_being_down_is_a_502(up):
    s = share.Sharer(host="127.0.0.1", port=0)
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    port = dead.getsockname()[1]
    dead.close()
    assert s.start(LocalConfig(mode="this", url=f"http://127.0.0.1:{port}"))["running"]
    try:
        status, data = call(s, "GET", "/api/tags")
        assert status == 502 and "error" in json.loads(data)
    finally:
        s.stop()


def test_only_content_type_and_accept_are_forwarded(gate, up):
    call(gate, "POST", "/api/chat", b"{}", {"Content-Type": "application/json", "Accept": "application/json", "Authorization": "Bearer secret",
                                            "Cookie": "a=b", "X-Other": "1"})
    sent = {k.lower(): v for k, v in up.seen[0]["headers"].items()}
    assert "authorization" not in sent and "cookie" not in sent and "origin" not in sent and "x-other" not in sent
    assert sent["host"].startswith("127.0.0.1:" + str(up.port))  # the model server's own host, not the caller's
    assert sent["content-type"] == "application/json" and sent["accept"] == "application/json"


@pytest.mark.parametrize("url", ["http://192.168.1.5:11434", "http://example.com", "https://10.0.0.1", "http://100.64.1.1:11434", ""])
def test_a_model_server_that_is_not_on_this_computer_is_refused(url):
    s = share.Sharer(host="127.0.0.1", port=0)
    status = s.start(LocalConfig(mode="this", url=url or "http://192.168.0.9:1"))
    assert not status["running"] and "this computer" in status["error"]


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:1", "http://[::1]:11434", "http://127.5.5.5:9"])
def test_loopback_upstreams_are_accepted(url):
    assert share.is_loopback_url(url)


def test_sharing_needs_this_computer_mode():
    s = share.Sharer(host="127.0.0.1", port=0)
    assert not s.start(LocalConfig(mode="other", url="http://127.0.0.1:11434"))["running"]


def test_a_port_in_use_is_reported_plainly(up):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    try:
        s = share.Sharer(host="127.0.0.1", port=blocker.getsockname()[1], attempts=2, delay=0.05)
        status = s.start(LocalConfig(mode="this", url=up.url))
        assert not status["running"]
        assert status["error"] == f"Port {blocker.getsockname()[1]} is already in use — is another copy of Caezen Home running?"
    finally:
        blocker.close()


def test_start_and_stop_can_be_repeated(up):
    s = share.Sharer(host="127.0.0.1", port=0)
    config = LocalConfig(mode="this", url=up.url)
    first = s.start(config)
    assert first["running"] and s.start(config) == first  # the same server, not a second one
    assert s.stop()["running"] is False and s.stop()["running"] is False
    assert s.start(config)["running"]
    s.stop()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", first["port"]), timeout=1)


def test_a_changed_model_server_restarts_it(up):
    other = Upstream()
    s = share.Sharer(host="127.0.0.1", port=0)
    try:
        s.start(LocalConfig(mode="this", url=up.url))
        s.start(LocalConfig(mode="this", url=other.url))
        call(s, "GET", "/api/tags")
        assert other.seen and not up.seen
    finally:
        s.stop()
        other.close()


def test_addresses_are_private_unique_and_labelled():
    got = share.addresses(names=lambda: ["127.0.0.1", "192.168.1.20", "100.101.5.6", "8.8.8.8", "169.254.3.3", "fe80::1"],
                          probe=lambda: ["192.168.1.20"])
    assert got == [{"url": "http://192.168.1.20:11435", "label": "Home network"},
                   {"url": "http://100.101.5.6:11435", "label": "Tailscale"}]


def test_addresses_survive_a_failed_lookup():
    def boom():
        raise OSError("no network")
    assert share.addresses(names=boom, probe=lambda: ["10.0.0.2"]) == [{"url": "http://10.0.0.2:11435", "label": "Home network"}]
    assert share.addresses(names=boom, probe=boom) == []


def test_the_real_address_lookup_returns_only_private_addresses():
    for a in share.addresses():
        assert a["url"].startswith("http://") and a["label"] in ("Home network", "Tailscale")


# ----- review fixes: closing, limits, rebinding, framing -----

def raw(gate, data: bytes, read=400):
    sock = socket.create_connection(("127.0.0.1", gate.port), timeout=5)
    sock.sendall(data)
    out = sock.recv(read)
    sock.close()
    return out


def test_stopping_cuts_a_keep_alive_connection(up):
    s = share.Sharer(host="127.0.0.1", port=0)
    s.start(LocalConfig(mode="this", url=up.url))
    conn = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
    conn.request("GET", "/api/version")
    assert conn.getresponse().read()
    s.stop()  # the connection is still open on the caller's side
    with pytest.raises((OSError, http.client.HTTPException)):
        conn.request("GET", "/api/version")
        conn.getresponse().read()
    conn.close()


def test_stopping_ends_a_stream_under_way(gate):
    conn = http.client.HTTPConnection("127.0.0.1", gate.port, timeout=10)
    conn.request("POST", "/api/chat", body=b"{}", headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    assert r.readline().strip() == b'{"n":0}'
    t0 = time.monotonic()
    gate.stop()
    with pytest.raises(http.client.IncompleteRead):
        r.read()
    assert time.monotonic() - t0 < 2
    conn.close()


def test_a_flood_of_connections_beyond_the_cap_is_refused(gate, monkeypatch):
    held = [socket.create_connection(("127.0.0.1", gate.port), timeout=5) for _ in range(share.MAX_CONNECTIONS)]
    try:
        time.sleep(0.3)  # let the server take them all
        extra = socket.create_connection(("127.0.0.1", gate.port), timeout=5)
        assert extra.recv(100).startswith(b"HTTP/1.1 503")
        extra.close()
    finally:
        for h in held:
            h.close()
    time.sleep(0.3)
    assert call(gate, "GET", "/api/version")[0] == 200  # the slots come back when callers leave


def test_a_slow_client_is_cut_at_the_deadline(up, monkeypatch):
    monkeypatch.setattr(share, "READ_DEADLINE", 0.6)
    s = share.Sharer(host="127.0.0.1", port=0)
    s.start(LocalConfig(mode="this", url=up.url))
    try:
        sock = socket.create_connection(("127.0.0.1", s.port), timeout=5)
        t0 = time.monotonic()
        try:
            for ch in b"GET /api/version HTTP/1.1\r\nHost: 127.0.0.1\r\n":
                sock.sendall(bytes([ch]))  # a byte every so often: each read is quick, the whole is not
                time.sleep(0.1)
        except OSError:
            pass
        sock.settimeout(3)
        try:
            assert sock.recv(100) == b""  # the server has closed: no answer comes
        except ConnectionError:  # (Windows reports a close it forced as a reset)
            pass
        assert time.monotonic() - t0 < 2.5
        assert up.seen == []
        sock.close()
    finally:
        s.stop()


@pytest.mark.parametrize("headers", [{"Sec-Fetch-Mode": "cors"}, {"Sec-Fetch-Site": "cross-site"}, {"sec-fetch-dest": "empty"}])
def test_fetch_metadata_headers_are_refused(gate, up, headers):
    assert call(gate, "GET", "/api/tags", headers=headers)[0] == 403 and up.seen == []


@pytest.mark.parametrize("host,ok", [("127.0.0.1:1", True), ("192.168.1.5", True), ("[::1]:80", True), ("localhost:11435", True),
                                     ("MyPC:11435", True), ("mypc.tailnet.ts.net:11435", True), ("MYPC.", True),
                                     ("evil.example.com", False), ("evil.example.com:11435", False), ("mypcx.example.com", False), ("", False)])
def test_the_host_header_must_name_this_computer(up, host, ok):
    s = share.Sharer(host="127.0.0.1", port=0, hostname=lambda: "mypc")
    s.start(LocalConfig(mode="this", url=up.url))
    try:
        out = raw(s, f"GET /api/version HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.1 200" if ok else b"HTTP/1.1 403")
    finally:
        s.stop()


def test_a_request_without_a_host_is_refused(gate):
    assert raw(gate, b"GET /api/version HTTP/1.0\r\n\r\n").startswith(b"HTTP/1.1 403")


@pytest.mark.parametrize("extra", [b"Transfer-Encoding: chunked\r\n", b"Content-Length: 2\r\nContent-Length: 2\r\n", b"Content-Length: 2\r\nContent-Length: 9\r\n",
                                   b"Content-Length: 2, 2\r\n", b"Content-Length: \xd9\xa2\r\n", b"Content-Length: 12345678901\r\n", b"Content-Length: -1\r\n"])
def test_odd_framing_is_a_400(gate, up, extra):
    out = raw(gate, b"POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n" + extra + b"\r\n{}")
    assert out.startswith(b"HTTP/1.1 400") and up.seen == []


def test_the_model_server_dying_mid_stream_ends_the_reply_quietly(capsys):
    dying = socket.socket()
    dying.bind(("127.0.0.1", 0))
    dying.listen(1)

    def serve():
        c, _ = dying.accept()
        c.recv(4096)
        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n")
        time.sleep(0.2)
        c.close()
    threading.Thread(target=serve, daemon=True).start()
    s = share.Sharer(host="127.0.0.1", port=0)
    s.start(LocalConfig(mode="this", url=f"http://127.0.0.1:{dying.getsockname()[1]}"))
    try:
        conn = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
        conn.request("POST", "/api/chat", body=b"{}", headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        with pytest.raises(http.client.IncompleteRead):
            r.read()
        conn.close()
        time.sleep(0.2)
    finally:
        s.stop()
        dying.close()
    assert "Traceback" not in capsys.readouterr().err


def test_head_is_refused_without_a_body_and_the_server_header_is_clean(gate):
    out = raw(gate, b"HEAD /api/tags HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", 1000)
    assert out.startswith(b"HTTP/1.1 403") and out.endswith(b"\r\n\r\n")
    assert b"Server: CaezenShare\r\n" in out


def test_a_busy_port_is_tried_again_and_used_once_it_is_free(up):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    port = blocker.getsockname()[1]
    s = share.Sharer(host="127.0.0.1", port=port, attempts=20, delay=0.1)
    threading.Timer(0.5, blocker.close).start()
    try:
        status = s.start(LocalConfig(mode="this", url=up.url))
        assert status["running"] and status["error"] == ""
    finally:
        s.stop()


def test_stop_ends_the_waiting_for_a_busy_port(up):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    s = share.Sharer(host="127.0.0.1", port=blocker.getsockname()[1], attempts=100, delay=0.1)
    t = threading.Thread(target=s.start, args=(LocalConfig(mode="this", url=up.url),))
    t.start()
    time.sleep(0.3)
    s.stop()
    t.join(3)
    assert not t.is_alive() and s.status()["error"] == ""
    blocker.close()
