"""Tests every job that has a model chosen, one distinct model at a time, and says for each job whether it is fast enough.
Plain functions; the app runs this as one background job (progress and cancel come from the job)."""
import caezen_local_advice as advice
import caezen_local_config as cfg
import caezen_local_fit as fit
import caezen_local_manage as manage
from caezen_local_engine import EngineError


def run_all(config, hw, sizes, remote=False, progress=None, cancel=None, client=None) -> dict:
    """{"ok", "error", "rows"}. One row per job that has a model, in the order of cfg.TASKS: {"task", "model", "ok",
    "error", "reply", the speeds from manage.trial_run, "verdict", "advice", "size_bytes", "shared_with"}. A model used by
    several jobs is tested once and its numbers shared. A model used only for search is timed as an embedding model.
    hw: the hardware reading (or None); sizes: installed model name -> bytes. progress({"index", "total", "model"}) is
    called before each model; the run stops between models once `cancel` is set (rows so far are kept)."""
    jobs = [(t, config.model(t)) for t in cfg.TASKS if config.model(t)]
    if not jobs:
        return {"ok": False, "error": "No model is chosen yet.", "rows": []}
    models = list({advice.norm(m): m for _, m in reversed(jobs)}.values())[::-1]  # one per model, "qwen3" and "qwen3:latest" being the same
    try:
        client = client or manage.client_for(config)
    except EngineError as err:
        return {"ok": False, "error": str(err), "rows": []}
    results, stopped = {}, False
    for i, model in enumerate(models, 1):
        if cancel is not None and cancel.is_set():
            stopped = True
            break
        if progress:
            progress({"index": i, "total": len(models), "model": model})
        chat_task = next((t for t, m in jobs if advice.norm(m) == advice.norm(model) and t != "search"), "")
        key = advice.norm(model)
        results[key] = manage.trial_run(config, chat_task, client) if chat_task else manage.embed_run(config, client)
    rows = []
    for task, model in jobs:
        trial = results.get(advice.norm(model))
        if trial is None:
            continue
        row = {"task": task, "model": model, **trial,
               "shared_with": [t for t, m in jobs if advice.norm(m) == advice.norm(model) and t != task],
               "size_bytes": {advice.norm(n): b for n, b in sizes.items()}.get(advice.norm(model), 0)}
        row["verdict"] = advice.job_verdict(task, trial) if trial["ok"] else None
        slow = bool(row["verdict"]) and row["verdict"]["level"] in ("slow", "too_slow")
        row["advice"] = advice.advice(trial, hw, model, sizes, fit.APPROX_BYTES, slow, config.engine, remote, task) if trial["ok"] else []
        for item in row["advice"]:
            if item.get("action"):
                item["action"]["task"] = task  # the suggestion is for this job
        rows.append(row)
    if stopped:
        return {"ok": False, "error": "Testing was cancelled.", "rows": rows}
    return {"ok": True, "error": "", "rows": rows}

