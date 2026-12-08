"""What the Settings page and the setup wizard need: a client for the config, status, models, download, a test run.

Plain functions that return dicts and never raise for an unreachable server, so a page can show the answer as is.
"""
import time

import caezen_local_config as cfg
import caezen_local_fit as fit
import caezen_local_ledger as ledger
from caezen_local_engine import EngineError, make_client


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
        names = client.models()
    except EngineError as err:
        info["reason"] = str(err)
        return info
    info["reachable"] = True
    info["models_installed"] = names
    if hasattr(client, "sizes"):  # Ollama says how big each model is, which the ratings use
        try:
            info["model_sizes"] = client.sizes()
        except EngineError:
            pass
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
    """One tiny chat with the model chosen for `task`: {"ok", "reply", "seconds", "input_tokens", "output_tokens", "error"}."""
    out = {"ok": False, "reply": "", "seconds": 0.0, "input_tokens": 0, "output_tokens": 0, "error": "", "placement": ""}
    model = config.model(task) if task != "search" else ""
    if not model:
        out["error"] = "No model is chosen for this job." if task != "search" else "Test the embedding model with a search instead."
        return out
    started = time.monotonic()
    try:
        client = client or client_for(config)
        chat = client.chat(model, "You are a test. Answer in one short sentence.", "Say that you are working.")
    except EngineError as err:
        out["error"] = str(err)
        return out
    out.update(ok=True, reply=chat.text.strip()[:300], seconds=round(time.monotonic() - started, 2),
               input_tokens=chat.input_tokens, output_tokens=chat.output_tokens, placement=_placement(client, model))
    return out


def _placement(client, model: str) -> str:
    """Where the model that just answered ran (graphics card or processor), from Ollama's /api/ps."""
    if not hasattr(client, "ps"):
        return "Not reported by this engine"
    try:
        loaded = client.ps()
    except EngineError:
        return "Not reported by this engine"
    for row in loaded:
        if row["name"] == model or row["name"] == model + ":latest" or row["name"] + ":latest" == model:
            return fit.placement(row["size"], row["size_vram"])
    return "Not reported by this engine"
