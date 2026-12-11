"""Local AI methods for the Caezen Home bridge, mixed into caezen_app.Api: what the Settings section shows, saving the
Local AI choices, the access token, and the actions the setup wizard runs (look for the model server, install Ollama,
download a model, a test run, register with Claude Code, turn off).

Every action that touches the network, winget or `claude` runs on a background thread as the one current "job"; the
page starts it, then polls local_ai_job() until it is finished (the same polling idea as the update banner). Opening
Settings only reads local_ai_state(): no network and no `claude`. The page passes choices and values, never a path or a
command: winget runs with the fixed argument list below. The access token goes in through local_ai_set_token, is handed
straight to Windows Credential Manager, and is never returned, logged or written to settings.json.
"""
import logging
import subprocess
import sys
import threading
import time

import caezen_data
import caezen_local_advice as advice
import caezen_local_fit as fit
import caezen_local_hardware as hardware
import caezen_local_config as cfg
import caezen_local_manage as manage
import caezen_local_register as register
import caezen_local_testall as testall
from caezen_local_engine import EngineError
from caezen_settings import LOCAL_AI_TEXT, VARIANT_REASON, check, clean_model

log = logging.getLogger("caezen_app")

WINGET_ARGS = ["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements", "--accept-source-agreements"]
WINGET_TIMEOUT = 1800
OLLAMA_LINK = "ollama.com/download"
# Examples shown in the wizard, by rough size. The user can edit them or type any model name.
SUGGESTIONS = [
    {"size": "Small (about 2 GB)", "model": "llama3.2:3b", "for": "quick summaries, extraction and drafts"},
    {"size": "Medium (about 5 GB)", "model": "qwen3:8b", "for": "most careful reading and sorting (classify)"},
    {"size": "Large (about 9 GB)", "model": "qwen3:14b", "for": "harder reading, on a strong computer"},
    {"size": "Embeddings (under 1 GB)", "model": "nomic-embed-text", "for": "searching your notes"},
]
KEYS = ["local_ai_mode", "local_ai_engine", "local_ai_url"] + ["local_ai_model_" + t for t in cfg.TASKS] + ["local_ai_share"]
TOKEN_MAX = 2000
HARDWARE_KEEP = 60  # seconds a reading of this computer is reused, so stepping back and forth in the wizard doesn't re-read it
REMOTE_NOTE = "Can't check another computer's hardware from here. Say what it has and the ratings will follow."


def share_changed(changes) -> bool:
    return any(k in changes for k in ("local_ai_share", "local_ai_mode", "local_ai_engine", "local_ai_url"))


def _fail(message: str, **more) -> dict:
    return {"ok": False, "message": message, **more}


class _Cancelled(EngineError):
    pass


class LocalAiActions:
    _lai_lock = threading.Lock()
    _lai_job = None  # the current or last job: {"id", "kind", "state", "progress", "result", "cancel"}
    _lai_seq = 0
    _lai_thread = None
    _lai_registered = None  # None until asked: finding out runs `claude`, which opening the page never does
    _lai_winget = staticmethod(subprocess.run)  # tests replace this: no real winget
    _lai_probe = staticmethod(hardware.probe)  # tests replace this: no real hardware reading
    _lai_hw_lock = threading.Lock()
    _lai_hw = None  # (when, reading) of this computer, from the last wizard look
    _lai_sizes = {}  # installed model name -> bytes, from the last look for the server

    # ----- reading: no network, no claude -----

    def local_ai_state(self) -> dict:
        return self._run(self._lai_state)

    def _lai_config(self) -> cfg.LocalConfig:
        s = self._alert_settings()
        return cfg.LocalConfig(mode=s["local_ai_mode"], engine=s["local_ai_engine"], url=s["local_ai_url"],
                               models=tuple((t, s["local_ai_model_" + t]) for t in cfg.TASKS))

    def _lai_state(self) -> dict:
        config = self._lai_config()
        why = ""
        if config.mode != "off":  # a stand-in lookup: the real one waits until the user runs a check
            why = cfg.problem(config, resolve=lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 0))])
        return {"ok": True, "message": "", "mode": config.mode, "engine": config.engine, "url": config.url,
                "address": cfg.display_url(config.base_url), "default_url": cfg.DEFAULT_URLS[config.engine],
                "models": {t: config.model(t) for t in cfg.TASKS}, "problem": why,
                "registered": self._lai_registered, "token_saved": bool(cfg.get_token()),
                "share": bool(self._alert_settings().get("local_ai_share")),
                "variant_reason": VARIANT_REASON if self._variant else "", "windows": sys.platform == "win32", "install_link": OLLAMA_LINK, "suggestions": SUGGESTIONS}

    def local_ai_save(self, values) -> dict:
        """Saves some of the Local AI settings together: all are checked first, and none is saved if one is refused.
        What comes back is compared with what was asked, so a value that was silently not stored is a failure."""
        if not isinstance(values, dict) or not values:
            return _fail("Nothing to save.")
        if self._variant and "local_ai_share" in values:
            return _fail(VARIANT_REASON, key="local_ai_share")
        changes = {}
        for key, value in values.items():
            if key not in KEYS:
                return _fail("That setting doesn't exist.")
            if key in LOCAL_AI_TEXT:  # the save checks these (once): an address against check_address, a name against its pattern
                if not isinstance(value, str):
                    return _fail("Type some text.", key=key)
                value = value.strip()
            else:
                reason = check(key, value)
                if reason:
                    return _fail(reason, key=key)
            changes[key] = value
        now = self._lai_config()
        mode, url = changes.get("local_ai_mode", now.mode), changes.get("local_ai_url", now.url)
        if mode == "other" and not url.strip():
            return _fail("Type the address of the other computer.", key="local_ai_url")
        saved = self._guarded(self._save_alert_settings, changes)
        if not saved["ok"]:
            return _fail(saved["message"], key=saved.get("key", ""))
        if any(saved["settings"].get(k) != v for k, v in changes.items()):
            return _fail("Some of that could not be saved.")
        if share_changed(changes):
            self._share_apply_later()
        state = self._run(self._lai_state)
        state["message"] = "Saved"
        return state

    # ----- the access token -----

    def local_ai_set_token(self, token) -> dict:
        if self._variant:
            return _fail(VARIANT_REASON)
        if not isinstance(token, str) or not token.strip():
            return _fail("Type the token first.")
        if len(token) > TOKEN_MAX:
            return _fail("That token is too long.")
        try:
            cfg.set_token(token)
        except Exception:  # never log or show anything that might carry the token
            log.warning("could not save the local AI token")
            return _fail("Couldn't save the token: Windows Credential Manager is not available here.")
        return {"ok": True, "message": "A token is saved", "token_saved": True}

    def local_ai_clear_token(self) -> dict:
        if self._variant:
            return _fail(VARIANT_REASON)
        try:
            cfg.set_token("")
        except Exception:
            log.warning("could not clear the local AI token")
            return _fail("Couldn't clear the token: Windows Credential Manager is not available here.")
        if cfg.get_token():  # something else supplies one
            return {"ok": True, "message": "Cleared here, but CAEZEN_LOCAL_AI_TOKEN is still set on this computer.", "token_saved": True}
        return {"ok": True, "message": "No token", "token_saved": False}

    # ----- jobs: one at a time, on a background thread -----

    def local_ai_job(self) -> dict:
        with self._lai_lock:
            job = self._lai_job
            if job is None:
                return {"ok": True, "job": None}
            return {"ok": True, "job": {k: job[k] for k in ("id", "kind", "state", "progress", "result")}}

    def local_ai_cancel(self) -> dict:
        with self._lai_lock:
            job = self._lai_job
            if job is None or job["state"] != "running" or job["kind"] not in ("pull", "test"):
                return _fail("Nothing to cancel.")
            job["cancel"].set()
        return {"ok": True, "message": "Cancelling"}

    def _lai_start(self, kind: str, work, outside=False) -> dict:
        """outside: the step changes something beyond Caezen Home's own settings (installs, downloads, Claude Code's
        configuration), so a --variant window refuses it, as it does the settings the main window owns."""
        if outside and self._variant:
            return _fail(VARIANT_REASON)
        with self._lai_lock:
            if self._lai_job is not None and self._lai_job["state"] == "running":
                return _fail("Another Local AI step is still running. Wait for it to finish.")
            self._lai_seq += 1
            job = {"id": self._lai_seq, "kind": kind, "state": "running", "progress": {}, "result": None,
                   "cancel": threading.Event()}
            self._lai_job = job
        try:
            self._lai_thread = threading.Thread(target=self._lai_finish, args=(job, work), daemon=True)
            self._lai_thread.start()
        except RuntimeError:  # no thread could be started: the job ends at once, failed
            log.exception("could not start local AI step %s", kind)
            with self._lai_lock:
                job["result"], job["state"] = {"ok": False, "error": "Couldn't start that step."}, "done"
        return {"ok": True, "message": "", "job": job["id"]}

    def _lai_finish(self, job: dict, work) -> None:
        try:
            result = work(job)
            state = "cancelled" if job["cancel"].is_set() and not result.get("ok") else "done"
        except Exception:
            log.exception("local AI step %s failed", job["kind"])
            result, state = {"ok": False, "error": "Something went wrong. The log has the details."}, "done"
        with self._lai_lock:
            job["result"], job["state"] = result, state

    def local_ai_detect(self) -> dict:
        """Looks for the model server at the saved address: its version and installed models."""
        def work(job):
            status = manage.status_info(self._lai_config())
            self._lai_sizes = status.get("model_sizes") or {}
            return {"ok": True, "status": status}
        return self._lai_start("detect", work)

    def local_ai_hardware(self, choice=None) -> dict:
        """What this computer can run, for the wizard only (Settings never calls it). Read-only, so a --variant window
        may use it. Another computer is not probed: `choice` ({"gpu", "ram"}, values from fit.GPU_CHOICES/RAM_CHOICES)
        says what it has. {"ok", "remote", "hardware", "note", "fits": {"installed", "suggestions"}, "choices"}."""
        return self._run(lambda: self._lai_hardware(choice))

    def _lai_reading(self, choice):
        """(hardware reading, remote?) for this computer, or for the other one as `choice` describes it (None if invalid)."""
        if self._lai_config().mode == "other":
            choice = choice if isinstance(choice, dict) else {}
            return fit.remote_hardware(str(choice.get("gpu", "unknown")), str(choice.get("ram", "unknown"))), True
        with self._lai_hw_lock:  # two calls at once share one reading
            now = time.monotonic()
            if self._lai_hw is None or now - self._lai_hw[0] > HARDWARE_KEEP:
                self._lai_hw = (now, self._lai_probe())
            return self._lai_hw[1], False

    def _lai_hardware(self, choice) -> dict:
        hw, remote = self._lai_reading(choice)
        out = {"ok": True, "message": "", "remote": remote, "hardware": None, "note": "",
               "choices": {"gpu": list(fit.GPU_CHOICES), "ram": list(fit.RAM_CHOICES)}}
        if remote:
            if hw is None:
                return _fail("That isn't one of the choices.")
            out["note"] = REMOTE_NOTE
        else:
            out["hardware"] = {k: hw.get(k) for k in ("os", "ram_total", "ram_available", "gpus", "disk_free", "notes")}
        approx = fit.APPROX_BYTES
        out["fits"] = {"installed": {n: {**fit.fit(size, hw), "bytes": size} for n, size in self._lai_sizes.items()},
                       "suggestions": {x["model"]: {**fit.fit(approx.get(x["model"]), hw), "bytes": approx.get(x["model"], 0),
                                                    "disk": fit.disk_warning(approx.get(x["model"]), hw.get("disk_free"))} for x in SUGGESTIONS}}
        return out

    def local_ai_install_ollama(self) -> dict:
        """Installs Ollama with winget. Only ever called by the button; the argument list is fixed."""
        if sys.platform != "win32":
            return _fail(f"Installing from here works on Windows only. Download Ollama from {OLLAMA_LINK}.")
        return self._lai_start("install", self._lai_install, True)

    def _lai_install(self, job: dict) -> dict:
        try:
            done = self._lai_winget(list(WINGET_ARGS), capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=WINGET_TIMEOUT, stdin=subprocess.DEVNULL, creationflags=caezen_data.NO_WINDOW)
        except FileNotFoundError:
            return {"ok": False, "error": f"winget was not found. Download Ollama from {OLLAMA_LINK}."}
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "The install took too long and was stopped."}
        except (OSError, subprocess.SubprocessError) as err:
            return {"ok": False, "error": f"The install could not start ({err})."}
        if done.returncode != 0:
            tail = (done.stderr or done.stdout or "").strip()[-200:]
            return {"ok": False, "error": "The installer reported a problem" + (f" ({tail})" if tail else "") + ". Ollama may still have been installed: press Check again."}
        return {"ok": True, "error": ""}

    def local_ai_pull(self, model) -> dict:
        name, reason = clean_model(model)
        if reason or not name:
            return _fail(reason or "Type the name of the model to download.")
        if self._lai_config().engine != "ollama":
            return _fail("Only Ollama can download models from here; load the model in your server's own app.")

        def work(job):
            def progress(status, completed, total):
                job["progress"] = {"status": status, "completed": completed, "total": total}
                if job["cancel"].is_set():
                    raise _Cancelled("The download was cancelled.")
            return {**manage.pull_model(self._lai_config(), name, progress), "model": name}
        return self._lai_start("pull", work, True)

    def local_ai_test_all(self, choice=None) -> dict:
        """Tests every job that has a model chosen, one distinct model at a time, as one background job (progress:
        {"index", "total", "model"}; cancel stops between models). `choice` is the wizard's graphics card and memory answer
        for another computer, as for local_ai_hardware. Read-only, so a --variant window may run it. The result is
        caezen_local_testall.run_all's: {"ok", "error", "rows"}, a row per job with its speeds, verdict and advice."""
        def work(job):
            config = self._lai_config()
            try:
                hw, remote = self._lai_reading(choice)
            except Exception:  # advice is a nicety: no reading is not a reason to skip the test
                log.exception("local ai hardware reading failed")
                hw, remote = None, config.mode == "other"

            def progress(p):
                job["progress"] = p
            return testall.run_all(config, hw, dict(self._lai_sizes), remote, progress, job["cancel"])
        return self._lai_start("test", work)

    def local_ai_delete_model(self, model) -> dict:
        """Deletes an installed model from this computer's Ollama. Refused in a --variant window, for another computer
        ("delete it on that computer"), for a name that isn't one the server lists as installed, and for a model that a
        job still uses."""
        return self._run(self._lai_delete_model, model)

    def _lai_delete_model(self, model) -> dict:
        if self._variant:
            return _fail(VARIANT_REASON)
        config = self._lai_config()
        if config.mode == "other":
            return _fail("Delete it on that computer: Caezen Home won't remove models from another computer.")
        if config.engine != "ollama":
            return _fail("Only Ollama models can be deleted from here.")
        name, why = clean_model(model)
        if why or not name:
            return _fail(why or "Type the name of the model.")
        if self._used_by_a_job(config, name):
            return _fail("A job still uses that model. Remove it from the job first.")
        with self._lai_lock:
            if self._lai_job is not None and self._lai_job["state"] == "running":
                return _fail("Another Local AI step is still running. Wait for it to finish.")
        try:
            client = manage.client_for(config)
            installed = client.models()
            exact = next((m for m in installed if advice.norm(m) == advice.norm(name)), "")
            if not exact:
                return _fail("That model isn't installed on this computer.")
            if self._used_by_a_job(self._lai_config(), name):  # the settings may have changed while the server was asked
                return _fail("A job still uses that model. Remove it from the job first.")
            client.delete(exact)
        except EngineError as err:
            return _fail(str(err))
        self._lai_sizes = {n: b for n, b in self._lai_sizes.items() if advice.norm(n) != advice.norm(exact)}
        return {"ok": True, "message": f"Deleted {exact}."}

    @staticmethod
    def _used_by_a_job(config, name) -> bool:
        return any(advice.norm(config.model(t)) == advice.norm(name) for t in cfg.TASKS)

    def local_ai_check_registration(self) -> dict:
        return self._lai_start("check_registration", lambda job: self._lai_remember(register.status(run=self._claude_run)))

    def local_ai_register(self) -> dict:
        return self._lai_start("register", lambda job: self._lai_remember(register.register(run=self._claude_run), True), True)

    def local_ai_unregister(self) -> dict:
        return self._lai_start("unregister", lambda job: self._lai_remember(register.unregister(run=self._claude_run), False), True)

    def _lai_remember(self, result: dict, now=None) -> dict:
        """Keeps what is known about the registration (now: True or False after a change that worked; None after a
        status check), so the section can say it without running claude again."""
        result = dict(result)
        result.pop("output", None)
        if result.get("error"):
            result["ok"] = False
        elif now is None:
            result["ok"] = True
            self._lai_registered = bool(result["registered"])
        else:
            self._lai_registered = now
        return result

    def local_ai_turn_off(self) -> dict:
        """Mode off, then take it out of Claude Code (a job the page polls)."""
        saved = self.local_ai_save({"local_ai_mode": "off"})
        if not saved["ok"]:
            return saved
        if not self.local_ai_unregister()["ok"]:
            return {"ok": True, "started": False, "message": "Local AI is off, but another step is still running, so it is "
                    "still registered with Claude Code. Turn it off again when that has finished."}
        return {"ok": True, "started": True, "message": "Local AI is off"}
