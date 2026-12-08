"""What to do about a slow test run. Pure functions: the numbers from the test, what ran where, the hardware reading and
the models on offer go in; a short list of advice items comes out, each {"text", "action"?}. An action is
{"kind": "use" | "download", "model"}: the page turns it into a button that goes through the existing save or download
path. Nothing here touches Ollama's settings or the network.
"""
import caezen_local_fit as fit

# ----- thresholds, all in one place -----
TOO_SLOW_WRITING = 2     # tokens per second: below this the model is too slow to be useful
SLOW_WRITING = 8         # below this it is fine only for small background jobs
SLOW_READING = 50        # tokens per second: below this a 12,000-character chunk takes over a minute to read
LONG_LOAD = 30           # seconds: a model load longer than this is worth a word about keeping it loaded
GPU_LINK = "ollama.com/blog/gpu"  # shown as text only


def placement_kind(text) -> str:
    """full, partly, cpu or unknown, from the wording fit.placement gives."""
    text = text or ""
    if text.startswith("Ran fully"):
        return "full"
    if text.startswith("Ran partly"):
        return "partly"
    if text.startswith("Ran on the processor"):
        return "cpu"
    return "unknown"


def verdict(writing) -> str:
    """One plain line from the writing speed; '' when it could not be measured."""
    if writing is None:
        return ""
    if writing < TOO_SLOW_WRITING:
        return "Too slow to be useful: try a smaller model or check it runs on the graphics card."
    if writing < SLOW_WRITING:
        return "Slow: fine for small background jobs."
    if writing < 20:
        return "Usable."
    return "Good."


def _embedding(name: str) -> bool:
    return "embed" in name.lower()


def pick_model(hw, tested_model, tested_bytes, installed, suggestions):
    """A smaller model to try instead: {"model", "installed", "bytes", "rating"} or None. Prefers an installed model rated
    fast (the largest), then a download rated fast (the largest), then the smallest rated slow. Never something rated
    too big or unknown. `installed` and `suggestions` map model name -> bytes. Embedding models are never offered."""
    def candidates(pool, is_installed):
        for name, size in pool.items():
            if name == tested_model or _embedding(name) or not size:
                continue
            if tested_bytes and size >= tested_bytes:
                continue  # not smaller, so not a fix
            if is_installed is False and name in installed:
                continue
            yield {"model": name, "installed": is_installed, "bytes": size, "rating": fit.rate(size, hw)}
    have, offer = list(candidates(installed, True)), list(candidates(suggestions, False))
    for pool in (have, offer):
        fast = [c for c in pool if c["rating"] == "fast"]
        if fast:
            return max(fast, key=lambda c: c["bytes"])
    slow = [c for c in have + offer if c["rating"] == "slow"]
    return min(slow, key=lambda c: c["bytes"]) if slow else None


def _suggest(pick) -> tuple:
    if not pick:
        return "", None
    where = "already installed" if pick["installed"] else f"a download of about {pick['bytes'] / fit.GB:.1f} GB"
    return f" Try {pick['model']} ({where}).", {"kind": "use" if pick["installed"] else "download", "model": pick["model"]}


def advice(trial, hw, model, installed, suggestions) -> list:
    """trial: the trial_run result; hw: the hardware reading (or None); model: the tested model; installed and
    suggestions: model name -> bytes. Returns [] when the speed is fine."""
    writing, reading, load = trial.get("writing_tokens_per_second"), trial.get("reading_tokens_per_second"), trial.get("load_seconds")
    hw = hw or {}
    items = []
    slow = (writing is not None and writing < SLOW_WRITING) or (reading is not None and reading < SLOW_READING)
    if slow:
        kind = placement_kind(trial.get("placement"))
        size = installed.get(model)
        vram, _ = fit.gpu_memory(hw)
        pick = pick_model(hw, model, size, installed, suggestions)
        more, action = _suggest(pick)
        card_too_small = bool(vram) and bool(size) and fit.needed(size) > vram
        if kind == "partly" or (kind == "cpu" and card_too_small):
            text, action_used = "This model is bigger than your graphics card's memory, so part of it runs on the processor. A smaller model that fits will be much faster." + more, action
        elif kind == "cpu" and vram:
            text, action_used = ("Ollama isn't using your graphics card. Check that Ollama supports it (see " + GPU_LINK +
                                 ") and that its drivers are current."), None
        elif kind == "cpu" and not fit.gpu_unsure(hw):
            text, action_used = "This computer has no graphics card that can run models, so the processor is the limit." + (more or " A smaller model (about 3 to 4 billion parameters) will be quicker."), action
        elif kind == "full":
            text, action_used = "Even fully on the graphics card this is slow; an older or unsupported card may be the limit. A smaller model will be quicker." + more, action
        else:
            text, action_used = "A smaller model will be quicker." + more, action
        item = {"text": text}
        if action_used:
            item["action"] = action_used
        items.append(item)
    if load is not None and load > LONG_LOAD:
        items.append({"text": f"Loading took {load:g} s; that only happens after the model has been idle. Keeping it loaded longer (Ollama's keep_alive setting) avoids this."})
    return items
