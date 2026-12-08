"""What the Settings page and the setup wizard need: a client for the config, status, models, download, a test run.

Plain functions that return dicts and never raise for an unreachable server, so a page can show the answer as is.
"""
import secrets
import time

import caezen_local_config as cfg
import caezen_local_fit as fit
import caezen_local_ledger as ledger
from caezen_local_engine import EngineError, make_client


TRIAL_SYSTEM = "You are a test. Answer plainly."
TRIAL_ASK = "Write three short sentences about why a tidy desk helps."  # long enough for a steady writing speed
MIN_READ_TOKENS = 10  # fewer prompt tokens than this and the reading speed is not reported
TRIAL_TOKENS = 120  # cap, so the test stays quick
EMBED_TEXT = ("The quarterly invoice for the garden project was sent to the server team on Tuesday. Everyone agreed the holiday "
              "rota needed another look before the next review, so the notes were moved to the shared folder, the old copies "
              "were archived, and a short summary went out to the people who could not attend. The follow-up meeting is booked "
              "for the end of the month, when the budget, the delivery dates and the open questions will be settled. ") * 2


def client_for(config: cfg.LocalConfig, token=None, opener=None):
    """The engine client for this config. Raises EngineError when local AI is off or the address is not allowed."""
    why = cfg.problem(config)
    if why:
        raise EngineError(why)
    return make_client(config.engine, config.base_url, cfg.get_token() if token is None else token, opener)


def installed(wanted: str, names) -> bool:
    """Whether a model name the user chose is among the server's (Ollama lists "name:latest" for "name")."""
    return bool(wanted) and (wanted in names or wanted + ":latest" in names)


def list_models(config: cfg.LocalConfig, client=None) -> dict:
    """{"ok", "models": [names], "error"}."""
    try:
        return {"ok": True, "models": (client or client_for(config)).models(), "error": ""}
    except EngineError as err:
        return {"ok": False, "models": [], "error": str(err)}


def status_info(config: cfg.LocalConfig = None, client=None, data_dir=None) -> dict:
    """Everything a status display needs: mode, address, whether the server answers, which chosen models are there, and
    this week's ledger totals."""
    config = config or cfg.load_config()
    info = {"mode": config.mode, "engine": config.engine, "url": cfg.display_url(config.base_url), "usable": False, "reachable": False,
            "version": "", "reason": cfg.problem(config), "models_installed": [],
            "chosen": {t: {"model": config.model(t), "installed": False} for t in cfg.TASKS},
            "model_sizes": {}, "week": ledger.weekly_totals(data_dir)}
    if info["reason"]:
        return info
    try:
        client = client or client_for(config)
        info["version"] = client.version()
        sizes = client.sizes() if hasattr(client, "sizes") else None  # Ollama: one /api/tags gives names and sizes
        names = sorted(sizes) if sizes is not None else client.models()
    except EngineError as err:
        info["reason"] = str(err)
        return info
    info["reachable"] = True
    info["models_installed"] = names
    info["model_sizes"] = sizes or {}
    for task, entry in info["chosen"].items():
        entry["installed"] = installed(entry["model"], names)
    info["usable"] = any(e["installed"] for e in info["chosen"].values())
    if not info["usable"]:
        info["reason"] = "No model has been chosen yet." if not any(e["model"] for e in info["chosen"].values()) else "The chosen models are not on the server."
    return info


def pull_model(config: cfg.LocalConfig, model: str, progress=None, client=None) -> dict:
    """Downloads a model on an Ollama server. progress(status, completed, total) per update. {"ok", "error"}."""
    try:
        (client or client_for(config)).pull(model, progress)
        return {"ok": True, "error": ""}
    except EngineError as err:
        return {"ok": False, "error": str(err)}


def trial_run(config: cfg.LocalConfig, task: str = "summarise", client=None) -> dict:
    """One short chat with the model chosen for `task`. Returns {"ok", "reply", "seconds" (wall clock), "input_tokens",
    "output_tokens", "load_seconds", "writing_tokens_per_second", "reading_tokens_per_second", "approximate", "error",
    "placement"}. The speeds are None when they could not be worked out. Ollama reports its own timings, so the cold
    model load is kept apart from the speeds; an OpenAI-compatible engine reports none, so a warm-up call comes first and
    the second call's whole time is used (approximate: it includes reading the question)."""
    out = {"ok": False, "reply": "", "seconds": 0.0, "input_tokens": 0, "output_tokens": 0, "error": "", "placement": "",
           "load_seconds": None, "writing_tokens_per_second": None, "reading_tokens_per_second": None, "approximate": False}
    model = config.model(task) if task != "search" else ""
    if not model:
        out["error"] = "No model is chosen for this job." if task != "search" else "Test the embedding model with a search instead."
        return out
    try:
        client = client or client_for(config)
        # A new id at the very start of the prompt, so Ollama can't reuse a cached copy of the last run's prompt (which
        # would make the reading figure meaningless).
        system = f"[{secrets.token_hex(4)}] {TRIAL_SYSTEM}"
        if client.engine == "openai":
            client.chat(model, system, "Say hello.", max_tokens=4)  # warm-up: loads the model, not timed
        started = time.monotonic()
        chat = client.chat(model, system, TRIAL_ASK, max_tokens=TRIAL_TOKENS)
        seconds = time.monotonic() - started
    except EngineError as err:
        out["error"] = str(err)
        return out
    out.update(ok=True, reply=chat.text.strip()[:300], seconds=round(seconds, 2), input_tokens=chat.input_tokens,
               output_tokens=chat.output_tokens, placement=_placement(client, model))
    if chat.load_ns is not None:
        out["load_seconds"] = round(chat.load_ns / 1e9, 1)
    if client.engine == "openai":
        out["approximate"] = True
        out["writing_tokens_per_second"] = _rate(chat.output_tokens, seconds)
    else:
        out["writing_tokens_per_second"] = _rate(chat.output_tokens, chat.eval_ns, 1e9)
        if chat.input_tokens >= MIN_READ_TOKENS:  # a handful of tokens is too few to time
            out["reading_tokens_per_second"] = _rate(chat.input_tokens, chat.prompt_eval_ns, 1e9)
    return out


def embed_run(config: cfg.LocalConfig, client=None) -> dict:
    """Times the embedding model on a short paragraph (about 200 tokens) after a tiny warm-up. Same shape as trial_run;
    only "reading_tokens_per_second" is a speed. Ollama gives its own timings (the time after loading); other engines
    give none, so the whole call is timed and the figure is approximate."""
    out = {"ok": False, "reply": "", "seconds": 0.0, "input_tokens": 0, "output_tokens": 0, "error": "", "placement": "",
           "load_seconds": None, "writing_tokens_per_second": None, "reading_tokens_per_second": None, "approximate": False}
    model = config.model("search")
    if not model:
        out["error"] = "No model is chosen for this job."
        return out
    try:
        client = client or client_for(config)
        warm = client.embed(model, ["Hello."])  # warm-up: loads the model, not timed
        started = time.monotonic()
        got = client.embed(model, [EMBED_TEXT])
        seconds = time.monotonic() - started
    except EngineError as err:
        out["error"] = str(err)
        return out
    estimated = not got.input_tokens
    tokens = got.input_tokens or len(EMBED_TEXT) // 4
    own = got.total_ns - (got.load_ns or 0) if got.total_ns else None
    out.update(ok=True, seconds=round(seconds, 2), input_tokens=tokens, placement=_placement(client, model))
    if warm.load_ns is not None:
        out["load_seconds"] = round(warm.load_ns / 1e9, 1)
    if own and own > 0:
        out["reading_tokens_per_second"] = _rate(tokens, own, 1e9)
    else:
        out["approximate"] = True
        out["reading_tokens_per_second"] = _rate(tokens, seconds)
    if estimated:
        out["approximate"] = True  # the token count is a guess
    return out


def _rate(tokens, duration, per_second=1.0):
    """tokens per second, or None when either figure is missing or zero (so nothing divides by zero or lies)."""
    if not tokens or not duration or duration <= 0:
        return None
    return round(tokens / (duration / per_second), 1)


def _placement(client, model: str) -> str:
    """Where the model that just answered ran (graphics card or processor), from Ollama's /api/ps."""
    if not hasattr(client, "ps"):
        return "Not reported by this engine"
    try:
        loaded = client.ps()
    except EngineError:
        return fit.UNKNOWN_PLACEMENT
    for row in loaded:
        if row["name"] == model or row["name"] == model + ":latest" or row["name"] + ":latest" == model:
            return fit.placement(row["size"], row["size_vram"])
    return fit.UNKNOWN_PLACEMENT
