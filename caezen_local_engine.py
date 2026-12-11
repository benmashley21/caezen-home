"""Clients for the two kinds of local model server: Ollama, and anything OpenAI-compatible (LM Studio, llama.cpp
server, vLLM). Plain urllib; every call has a timeout and failures become EngineError with a message fit to show.
"""
import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Optional

CONTEXT_TOKENS = 8192  # asked of Ollama per chat; the tasks chunk their text to fit it
QUICK = 5  # seconds: version, model list
CHAT = 300  # seconds for one generation: a small model on a CPU can be slow
PULL_IDLE = 120  # seconds without a progress line before a download is given up


MAX_REPLY = 16 * 1024 * 1024  # a model server's answer is never this big; stop reading there


class EngineError(Exception):
    pass


class EmptyAnswer(EngineError):
    """The model generated tokens but gave no text (thinking used the whole reply). Jobs that read many parts treat it as
    an unusable reply and go on; the others show it as an error."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the access token to an address the address check never saw, so none is followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise EngineError("the model server tried to redirect; not followed")


@dataclass
class Chat:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    # Ollama's own timings in nanoseconds; None when the engine did not report them (or reported nonsense).
    total_ns: Optional[int] = None
    load_ns: Optional[int] = None
    prompt_eval_ns: Optional[int] = None
    eval_ns: Optional[int] = None


def _count(value) -> Optional[int]:
    """A non-negative whole number from an engine's answer, or None (booleans and garbage are not numbers here)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


@dataclass
class Embedded:
    vectors: list = field(default_factory=list)
    input_tokens: int = 0
    total_ns: Optional[int] = None  # Ollama's own timings, as on Chat
    load_ns: Optional[int] = None


class Client:
    """Shared plumbing. `opener` is urllib's by default; plain http goes direct, never through a proxy."""

    engine = ""

    def __init__(self, base_url: str, token: str = "", opener=None):
        self.base = base_url.rstrip("/")
        self.token = token
        if opener is None:
            handlers = [_NoRedirect()] + ([urllib.request.ProxyHandler({})] if self.base.lower().startswith("http://") else [])
            opener = urllib.request.build_opener(*handlers)
        self.opener = opener

    def _request(self, path: str, body=None, timeout: float = QUICK, method: str = ""):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method or ("POST" if body is not None else "GET"))
        try:
            return self.opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as err:
            raise EngineError(self._http_message(err)) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as err:
            reason = getattr(err, "reason", err)
            raise EngineError(f"cannot reach the model server at {self.base} ({reason})") from None

    @staticmethod
    def _http_message(err) -> str:
        try:
            detail = json.loads(err.read().decode("utf-8", "replace"))
            detail = detail.get("error", detail) if isinstance(detail, dict) else detail
            detail = detail.get("message", detail) if isinstance(detail, dict) else detail
        except Exception:
            detail = ""
        if err.code in (401, 403):
            return "the model server refused the access token (set CAEZEN_LOCAL_AI_TOKEN or store one in Credential Manager)"
        return f"the model server answered {err.code}" + (f": {str(detail)[:200]}" if detail else "")

    def _json(self, path: str, body=None, timeout: float = QUICK) -> dict:
        try:
            with self._request(path, body, timeout) as resp:
                raw = resp.read(MAX_REPLY + 1)
                if len(raw) > MAX_REPLY:
                    raise EngineError("the model server's answer is too large")
                data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise EngineError("the model server sent something that is not JSON; check the address and engine") from None
        except TimeoutError:
            raise EngineError(f"the model server did not answer within {int(timeout)} seconds") from None
        except (OSError, http.client.HTTPException) as err:
            raise EngineError(f"the model server connection failed ({err})") from None
        if not isinstance(data, dict):
            raise EngineError("the model server sent an unexpected answer; check the address and engine")
        return data

    def pull(self, model: str, progress=None) -> None:
        raise EngineError("this engine cannot download models; load the model in its own app, then choose it here")


class OllamaClient(Client):
    engine = "ollama"

    def version(self) -> str:
        return str(self._json("/api/version").get("version", ""))

    def models(self) -> list:
        return sorted(self.sizes())

    def sizes(self) -> dict:
        """{installed model name: file size in bytes} from /api/tags (0 when the server gave no usable size)."""
        out = {}
        for m in self._json("/api/tags").get("models", []):
            if isinstance(m, dict):
                size = m.get("size")
                out[str(m.get("name", ""))] = size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else 0
        return out

    def ps(self) -> list:
        """The models loaded right now, from /api/ps: [{"name", "size", "size_vram"}] (bytes; size_vram is the part in GPU memory)."""
        rows = []
        for m in self._json("/api/ps").get("models", []):
            if isinstance(m, dict):
                size, vram = m.get("size"), m.get("size_vram")
                good = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
                rows.append({"name": str(m.get("name") or m.get("model") or ""), "size": size if good(size) else 0,
                             "size_vram": vram if good(vram) else None})  # None: not reported, which is not "none in GPU memory"
        return rows

    def chat(self, model: str, system: str, user: str, json_mode: bool = False, max_tokens: int = 0) -> Chat:
        # think False: no reasoning step (Ollama thinks by default for models like qwen3, which doubles job time and can
        # spend a num_predict cap before any answer); models without thinking support ignore it
        body = {"model": model, "stream": False, "think": False, "options": {"num_ctx": CONTEXT_TOKENS, "temperature": 0.2},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if max_tokens > 0:
            body["options"]["num_predict"] = max_tokens
        if json_mode:
            body["format"] = "json"
        data = self._json("/api/chat", body, CHAT)
        if data.get("error"):
            raise EngineError(str(data["error"])[:200])
        text = (data.get("message") or {}).get("content") or ""
        if not text.strip() and (_count(data.get("eval_count")) or 0) > 0:
            # some models (gpt-oss) cannot fully turn thinking off and can spend the whole reply on it
            raise EmptyAnswer("the model spent its whole reply thinking and gave no answer; try a different model")
        return Chat(text, _count(data.get("prompt_eval_count")) or 0, _count(data.get("eval_count")) or 0,
                    _count(data.get("total_duration")), _count(data.get("load_duration")),
                    _count(data.get("prompt_eval_duration")), _count(data.get("eval_duration")))

    def embed(self, model: str, texts: list) -> Embedded:
        data = self._json("/api/embed", {"model": model, "input": texts}, CHAT)
        if data.get("error"):
            raise EngineError(str(data["error"])[:200])
        vectors = data.get("embeddings") or []
        if len(vectors) != len(texts):
            raise EngineError("the model server returned the wrong number of embeddings")
        return Embedded(vectors, _count(data.get("prompt_eval_count")) or 0, _count(data.get("total_duration")), _count(data.get("load_duration")))

    def delete(self, model: str) -> None:
        """Deletes a model from the server's disk (Ollama's DELETE /api/delete, which answers with an empty body)."""
        try:
            with self._request("/api/delete", {"model": model}, QUICK, "DELETE") as resp:
                resp.read(1024)
        except (OSError, http.client.HTTPException) as err:
            raise EngineError(f"the model server connection failed ({err})") from None

    def pull(self, model: str, progress=None) -> None:
        """Downloads a model. progress(status, completed_bytes, total_bytes) is called for every update."""
        done = False
        with self._request("/api/pull", {"model": model, "stream": True}, PULL_IDLE) as resp:
            try:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    try:
                        update = json.loads(line)
                    except ValueError:
                        continue
                    if update.get("error"):
                        raise EngineError(f"download of {model} failed: {str(update['error'])[:200]}")
                    status = str(update.get("status", ""))
                    if progress:
                        progress(status, int(update.get("completed") or 0), int(update.get("total") or 0))
                    done = done or status == "success"
            except TimeoutError:
                raise EngineError(f"download of {model} stalled (no progress for {PULL_IDLE} seconds)") from None
            except (OSError, http.client.HTTPException) as err:
                raise EngineError(f"download of {model} was interrupted ({err})") from None
        if not done:
            raise EngineError(f"download of {model} ended before it finished")


class OpenAIClient(Client):
    engine = "openai"

    def version(self) -> str:
        self.models()
        return ""  # the API has no version call; a model list that answers proves it is up

    def models(self) -> list:
        return sorted(str(m.get("id", "")) for m in self._json("/v1/models").get("data", []) if isinstance(m, dict))

    def chat(self, model: str, system: str, user: str, json_mode: bool = False, max_tokens: int = 0) -> Chat:
        body = {"model": model, "stream": False, "temperature": 0.2,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if max_tokens > 0:
            body["max_tokens"] = max_tokens
        data = self._json("/v1/chat/completions", body, CHAT)
        if data.get("error"):
            err = data["error"]
            raise EngineError(str(err.get("message", err) if isinstance(err, dict) else err)[:200])
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise EngineError("the model server's answer had no text in it") from None
        usage = data.get("usage") or {}
        return Chat(text, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))

    def embed(self, model: str, texts: list) -> Embedded:
        data = self._json("/v1/embeddings", {"model": model, "input": texts}, CHAT)
        rows = sorted((r for r in data.get("data", []) if isinstance(r, dict)), key=lambda r: r.get("index", 0))
        if len(rows) != len(texts):
            raise EngineError("the model server returned the wrong number of embeddings")
        return Embedded([r.get("embedding", []) for r in rows], int((data.get("usage") or {}).get("prompt_tokens") or 0))


def make_client(engine: str, base_url: str, token: str = "", opener=None) -> Client:
    return (OllamaClient if engine == "ollama" else OpenAIClient)(base_url, token, opener)
