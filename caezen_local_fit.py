"""Can this computer run that model? Turns the hardware reading (caezen_local_hardware) and a model's file size into
a rating: Fast, Works slower, Too big or Unknown. These are estimates, not promises: real needs depend on the model
and on what else is running. Also the wording for where a test run actually ran (from Ollama's /api/ps).
"""
from caezen_local_hardware import GB

# ----- the rule of thumb, all in one place -----
OVERHEAD = 1.2          # a model needs its file size plus about 20% to run
CONTEXT_BYTES = 0.75 * GB  # plus about 0.75 GB for an 8k-token context
RAM_HEADROOM = 4 * GB   # memory kept back for the operating system and your other programs
UNIFIED_SHARE = 0.75    # Apple silicon: roughly three quarters of the memory can be used as GPU memory
DISK_HEADROOM = 1 * GB  # a download should leave this much free
GPU_CHOICES = {"unknown": None, "none": 0, "4": 4, "6": 6, "8": 8, "12": 12, "16": 16, "24": 24}  # remote choice: GPU GB
RAM_CHOICES = {"unknown": None, "8": 8, "16": 16, "32": 32, "64": 64}

# Approximate download sizes (bytes) of the models the wizard suggests; shown as approximate.
APPROX_BYTES = {"qwen3:4b": int(2.6 * GB), "qwen3:8b": int(5.2 * GB), "qwen3:14b": int(9.3 * GB),
                "llama3.2:3b": int(2.0 * GB), "nomic-embed-text": int(0.3 * GB)}

UNKNOWN_PLACEMENT = "Couldn't tell where it ran"
LABELS = {"fast": "Fast", "slow": "Works, slower", "too_big": "Too big", "unknown": "Unknown"}


def needed(model_bytes: int) -> float:
    return model_bytes * OVERHEAD + CONTEXT_BYTES


def gpu_memory(hw: dict):
    """(bytes the graphics card can hold for a model, whether it was read) from the best dedicated card, or the shared pool
    of Apple silicon. (0, True) when there is no usable card; (0, False) when the card's memory could not be read."""
    best, known = 0, True
    for gpu in hw.get("gpus") or []:
        if gpu.get("unified"):
            best = max(best, (hw.get("ram_total") or 0) * UNIFIED_SHARE)
        elif not gpu.get("integrated"):
            best = max(best, gpu.get("vram") or 0)
        if gpu.get("vram_known") is False:
            known = False
    return best, known


def gpu_unsure(hw: dict) -> bool:
    """True when the graphics card is not known: a remote "don't know", a card whose memory could not be read, or no card
    listed because the reading failed. Nothing is rated Too big on that."""
    if hw.get("gpu_unsure"):
        return True
    gpus = hw.get("gpus") or []
    if any(g.get("vram_known") is False for g in gpus):
        return True
    return not gpus and any("graphics card" in n for n in hw.get("notes") or [])


def rate(model_bytes, hw) -> str:
    """fast: fits the graphics card; slow: fits in memory and runs on the processor; too_big; unknown."""
    if not model_bytes or not hw:
        return "unknown"
    need = needed(model_bytes)
    vram, vram_known = gpu_memory(hw)
    if vram and need <= vram:
        return "fast"
    ram = hw.get("ram_total")
    if ram is None:
        return "unknown"
    if need <= ram - RAM_HEADROOM:
        return "slow"
    if gpu_unsure(hw):  # a card we know nothing about might still hold it
        return "unknown"
    return "too_big"


def hint(rating: str, hw: dict) -> str:
    if rating == "fast":
        return "Fits in the graphics card's memory, so it should answer quickly."
    if rating == "slow":
        if gpu_unsure(hw):
            return "Fits in memory. How fast depends on its graphics card."
        return "Fits in memory but runs on the processor, so answers take longer."
    if rating == "too_big":
        return "More than this computer can hold comfortably; it may crawl or fail."
    return "Not enough is known to say."


def fit(model_bytes, hw) -> dict:
    rating = rate(model_bytes, hw)
    return {"rating": rating, "label": LABELS[rating], "hint": hint(rating, hw or {})}


def disk_warning(download_bytes, free) -> str:
    """A sentence when there may not be room for the download, else ''."""
    if not download_bytes or free is None or free >= download_bytes + DISK_HEADROOM:
        return ""
    return f"Only {free / GB:.1f} GB is free for models; this download needs about {download_bytes / GB:.1f} GB plus 1 GB to spare."


def remote_hardware(gpu_choice, ram_choice) -> dict:
    """What the wizard's two drop-downs stand for, shaped like a hardware reading. None for a value not on the list."""
    if gpu_choice not in GPU_CHOICES or ram_choice not in RAM_CHOICES:
        return None
    gpu, ram = GPU_CHOICES[gpu_choice], RAM_CHOICES[ram_choice]
    gpus = [{"name": "Graphics card", "vram": gpu * GB, "integrated": False, "unified": False, "vram_known": True}] if gpu else []
    return {"os": "", "ram_total": ram * GB if ram else None, "ram_available": None, "gpus": gpus, "disk_free": None,
            "notes": [], "remote": True, "gpu_unsure": gpu is None}


def placement(size, size_vram) -> str:
    """Where a model that has just answered was running, from Ollama's /api/ps: size, and how much of it is in GPU memory."""
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (size, size_vram)) or size <= 0 or size_vram < 0:
        return UNKNOWN_PLACEMENT
    share = min(size_vram / size, 1.0)
    if share >= 0.99:
        return "Ran fully on the graphics card"
    if share <= 0.01:
        return "Ran on the processor"
    return f"Ran partly on the graphics card ({round(share * 100)}%)"
