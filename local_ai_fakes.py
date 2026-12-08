"""Test helper: a fake local model server (Ollama and OpenAI-compatible) on 127.0.0.1, and a fake `claude` runner."""
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from caezen_local_engine import make_client

WORDS = ["alpha", "beta", "gamma", "delta", "garden", "invoice", "server", "holiday"]


def embed_vector(text: str) -> list:
    low = text.lower()
    counts = [float(low.count(w)) for w in WORDS]
    return counts + [0.0 if any(counts) else 1.0]  # a text with none of the words points the "other" way


class FakeEngine(ThreadingHTTPServer):
    """kind: "ollama" or "openai". replies: a callable (system, user, json_mode) -> text, or a list used in order
    (the last one repeats)."""

    def __init__(self, kind="ollama", models=("small:latest", "embed:latest"), replies=None, token=""):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.kind, self.models, self.token = kind, list(models), token
        self.replies = replies if replies is not None else (lambda system, user, json_mode: "ok")
        self.requests = []
        self.pull_lines = [{"status": "pulling", "total": 100, "completed": 50}, {"status": "pulling", "total": 100, "completed": 100},
                           {"status": "success"}]
        self.sizes = {}  # model name -> file size in bytes, reported by /api/tags
        self.ps_models = []  # what /api/ps lists: dicts of name, size, size_vram
        self.timings = {}  # extra fields in an Ollama chat answer, e.g. {"eval_duration": 5_000_000_000}
        self.fail_with = None  # (status code, body dict) for every call
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def client(self, token=""):
        return make_client(self.kind, self.url, token)

    def next_reply(self, system, user, json_mode):
        if callable(self.replies):
            return self.replies(system, user, json_mode)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        srv = self.server
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        srv.requests.append({"method": method, "path": self.path, "body": body, "auth": self.headers.get("Authorization", "")})
        if srv.token and self.headers.get("Authorization") != "Bearer " + srv.token:
            return self._send(401, {"error": "unauthorised"})
        if srv.fail_with:
            return self._send(srv.fail_with[0], srv.fail_with[1])
        ollama = srv.kind == "ollama"
        path = self.path
        if ollama and path == "/api/version":
            return self._send(200, {"version": "0.0.test"})
        if ollama and path == "/api/tags":
            return self._send(200, {"models": [{"name": m, **({"size": srv.sizes[m]} if m in srv.sizes else {})} for m in srv.models]})
        if ollama and path == "/api/ps":
            return self._send(200, {"models": srv.ps_models})
        if not ollama and path == "/v1/models":
            return self._send(200, {"data": [{"id": m} for m in srv.models]})
        if path in ("/api/chat", "/v1/chat/completions"):
            msgs = body["messages"]
            text = srv.next_reply(msgs[0]["content"], msgs[1]["content"], bool(body.get("format")))
            if ollama:
                return self._send(200, {"message": {"content": text}, "prompt_eval_count": 11, "eval_count": 7, **srv.timings})
            return self._send(200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 11, "completion_tokens": 7}})
        if path in ("/api/embed", "/v1/embeddings"):
            vecs = [embed_vector(t) for t in body["input"]]
            if ollama:
                return self._send(200, {"embeddings": vecs, "prompt_eval_count": 5, **srv.timings})
            return self._send(200, {"data": [{"index": i, "embedding": v} for i, v in enumerate(vecs)], "usage": {"prompt_tokens": 5}})
        if ollama and path == "/api/delete" and method == "DELETE":
            if body.get("model") not in srv.models:
                return self._send(404, {"error": "model not found"})
            srv.models.remove(body["model"])
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if ollama and path == "/api/pull":
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for line in srv.pull_lines:
                self.wfile.write((json.dumps(line) + "\n").encode())
                self.wfile.flush()
            return
        self._send(404, {"error": "not found"})

    def do_GET(self):
        self._handle("GET")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_POST(self):
        self._handle("POST")


class FakeClaude:
    """A stand-in for subprocess.run that behaves like `claude mcp get/add/remove` over an in-memory server list."""

    def __init__(self):
        self.servers = {}  # name -> command line string
        self.calls = []
        self.fail_add = False

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        sub, rest = cmd[2], cmd[3:]
        if sub == "get":
            name = rest[0]
            if name not in self.servers:
                return subprocess.CompletedProcess(cmd, 1, "", "")
            line = self.servers[name]
            return subprocess.CompletedProcess(cmd, 0, f"{name}:\n  Scope: User config\n  Command: {line[0]}\n  Args: {' '.join(line[1:])}\n", "")
        if sub == "add":
            if self.fail_add:  # the number of next adds to fail
                self.fail_add -= 1
                return subprocess.CompletedProcess(cmd, 1, "", "boom")
            i = rest.index("--")
            self.servers[rest[i - 1]] = rest[i + 1:]
            return subprocess.CompletedProcess(cmd, 0, "added", "")
        if sub == "remove":
            self.servers.pop(rest[-1], None)
            return subprocess.CompletedProcess(cmd, 0, "removed", "")
        raise AssertionError(cmd)
