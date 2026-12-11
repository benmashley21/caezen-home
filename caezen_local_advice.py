"""Is each job's model fast enough, and what to do if not. Pure functions: the numbers from a test, what ran where, the
hardware reading and the models on offer go in; a verdict per job and a short list of advice items come out, each
{"text", "action"?}. An action is {"kind": "use" | "download", "model"}: the page turns it into a button that goes through
the existing save or download path. Nothing here touches Ollama's settings or the network.
"""
import caezen_local_fit as fit

# ----- what each job needs, all in one place -----
# (good_at, enough_at, floor): tokens per second. At or above good_at is Good, at or above enough_at is Fast enough, at
# or above floor is Slow, below it Too slow. A job's verdict is its worst figure. A figure the test could not
# measure is left out. Reading matters for jobs that take in long text; writing for jobs that produce it.
NEEDS = {
    "summarise": {"reading": (100, 50, 20), "writing": (8, 8, 2)},
    "extract": {"reading": (100, 50, 20), "writing": (10, 5, 2)},
    "classify": {"reading": (100, 50, 20), "writing": (2, 2, 0.5)},
    "draft": {"writing": (20, 8, 2)},
    "search": {"reading": (300, 100, 30)},
}
LONG_LOAD = 30           # seconds: a model load longer than this is worth a word about keeping it loaded
# Measured about twice as fast as llama3 8b at the same accuracy for summarise, extract and draft: the pick when speed is
# the problem. Not for classify, where it was well behind qwen3:8b (about 20 of 30 against 27).
QUICK_MODELS = ("llama3.2:3b", "llama3.2")
NOT_QUICK_FOR = ("classify",)
GPU_LINK = "ollama.com/blog/gpu"  # shown as text only
WORDS = ["Too slow", "Slow", "Fast enough", "Good"]  # by level, worst first
LEVELS = ["too_slow", "slow", "ok", "good"]


def _level(value, need) -> int:
    good, enough, floor = need
    return 3 if value >= good else 2 if value >= enough else 1 if value >= floor else 0


def job_verdict(task, trial) -> dict:
    """{"level", "word", "reason"} for one job from its test. level is too_slow, slow, ok, good, or unknown when the test
    measured nothing this job needs. An approximate figure (no timings from the engine) says "Looks slow", not "Slow"."""
    got = {"reading": trial.get("reading_tokens_per_second"), "writing": trial.get("writing_tokens_per_second")}
    scored = [(_level(got[m], need), m, need) for m, need in NEEDS.get(task, {}).items() if got.get(m) is not None]
    if not scored:
        return {"level": "unknown", "word": "Not measured", "reason": "The speed could not be measured."}
    level, metric, need = min(scored, key=lambda s: s[0])
    soft = bool(trial.get("approximate")) and level < 2
    word = ("Looks " + WORDS[level].lower() + " (approximate figure)") if soft else WORDS[level]
    value = got[metric]
    if level == 3:
        reason = "Faster than this job needs: " + _figures(got) + "."
    elif level == 2:
        reason = f"{metric.capitalize()} is {value:g} tokens/s, enough for this job ({need[0]:g} or more would be good)."
    else:
        reason = f"{metric.capitalize()} is {value:g} tokens/s; this job needs {need[1]:g} or more to be fast enough."
    return {"level": LEVELS[level], "word": word, "reason": reason}


def _figures(got) -> str:
    return " and ".join(f"{m} {v:g} tokens/s" for m, v in got.items() if v is not None)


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


def norm(name) -> str:
    """A model name with Ollama's default tag removed, so "qwen3" and "qwen3:latest" are the same model."""
    name = str(name or "")
    return name[: -len(":latest")] if name.endswith(":latest") else name


def _embedding(name: str) -> bool:
    return "embed" in name.lower()


def pick_model(hw, tested_model, installed, suggestions, task=""):
    """A smaller model to try instead: {"model", "installed", "bytes", "rating"} or None. `installed` and `suggestions`
    map model name -> bytes. Needs the tested model's size (found by name, ignoring ":latest") to know what is smaller:
    without it nothing is offered. Prefers an installed model rated fast (the largest), then a download rated fast (the
    largest; the quick default llama3.2:3b wins over a larger one, except for classify), then the smallest rated slow.
    Never something rated too big or unknown, an embedding model, or the tested model itself."""
    sizes = {norm(n): s for n, s in installed.items()}
    tested_bytes = sizes.get(norm(tested_model))
    if not tested_bytes:
        return None

    def candidates(pool, is_installed):
        for name, size in pool.items():
            if norm(name) == norm(tested_model) or _embedding(name) or not size or size >= tested_bytes:
                continue
            if not is_installed and norm(name) in sizes:
                continue  # already installed: offered as installed, not as a download
            yield {"model": name, "installed": is_installed, "bytes": size, "rating": fit.rate(size, hw)}
    have, offer = list(candidates(installed, True)), list(candidates(suggestions, False))
    for pool in (have, offer):
        fast = [c for c in pool if c["rating"] == "fast"]
        if fast:
            quick = [c for c in fast if norm(c["model"]) in QUICK_MODELS and task not in NOT_QUICK_FOR]
            return quick[0] if quick else max(fast, key=lambda c: c["bytes"])
    slow = [c for c in have + offer if c["rating"] == "slow"]
    return min(slow, key=lambda c: c["bytes"]) if slow else None


def _suggest(pick) -> tuple:
    if not pick:
        return "", None
    where = "already installed" if pick["installed"] else f"a download of about {pick['bytes'] / fit.GB:.1f} GB"
    return f" Try {pick['model']} ({where}).", {"kind": "use" if pick["installed"] else "download", "model": pick["model"]}


def advice(trial, hw, model, installed, suggestions, slow=True, engine="ollama", remote=False, task="") -> list:
    """trial: one test result; hw: the hardware reading (None when unknown); model: the tested model; installed and
    suggestions: model name -> bytes. slow: whether this job's verdict was Slow or Too slow (then say why and what to
    try); a long model load gets its own item either way. Downloads are only offered on Ollama. remote: the model runs
    on another computer. task: the job tested, which decides whether the quick model is a fair suggestion."""
    load = trial.get("load_seconds")
    items = []
    if slow:
        kind = placement_kind(trial.get("placement"))
        vram, _ = fit.gpu_memory(hw or {})
        size = {norm(n): s for n, s in installed.items()}.get(norm(model))
        more, action = _suggest(pick_model(hw or {}, model, installed, suggestions if engine == "ollama" else {}, task))
        card_too_small = bool(vram) and bool(size) and fit.needed(size) > vram
        this = "That computer" if remote else "This computer"
        if kind == "partly" or (hw and kind == "cpu" and card_too_small):
            text, used = "This model is bigger than your graphics card's memory, so part of it runs on the processor. A smaller model that fits will be much faster." + more, action
        elif hw and kind == "cpu" and vram:
            text, used = ("Ollama isn't using your graphics card. Check that Ollama supports it (see " + GPU_LINK +
                          ") and that its drivers are current."), None
        elif hw and kind == "cpu" and not fit.gpu_unsure(hw):
            text, used = f"{this} has no graphics card that can run models, so the processor is the limit." + (more or " A smaller model (about 3 to 4 billion parameters) will be quicker."), action
        elif kind == "full":
            text, used = "Even fully on the graphics card this is slow; an older or unsupported card may be the limit. A smaller model will be quicker." + more, action
        else:
            text, used = "A smaller model will be quicker." + more, action
        item = {"text": text}
        if used:
            item["action"] = used
        items.append(item)
    if load is not None and load > LONG_LOAD:
        items.append({"text": f"Loading took {load:g} s; that only happens after the model has been idle. Keeping it loaded longer (Ollama's keep_alive setting) avoids this."})
    return items
