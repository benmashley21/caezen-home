"""Smoke mode for the real Caezen Home window: `python caezen_app.py --variant smoke --smoke-report <file>`.

Once the page has loaded it calls a few bridge methods from inside the page, checks the DOM drew and that no script
error was caught, writes a JSON report and closes the window. A timer guarantees the process ends even if the page
never loads. Nothing here runs unless the flag  is given.
"""
import json
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("caezen_app")

FLAG = "--smoke-report"
TIMEOUT_FLAG = "--smoke-timeout"
FORCED_EXIT_CODE = 3  # the window would not close in time
TIMEOUT_S = 45
OFFSCREEN = (-32000, -32000)  # where the window opens, so it never flashes on screen

# Registered with WebView2 as a document-start script, so it runs before the page's own scripts and load-time
# errors are caught too (pywebview's before_load event fires only after the page has loaded).
HOOK_JS = """(function(){window.__smokeErrors=[];
window.addEventListener('error',function(e){window.__smokeErrors.push(String(e.message)+' @'+(e.filename||'')+':'+(e.lineno||0));});
window.addEventListener('unhandledrejection',function(e){window.__smokeErrors.push('rejection: '+String(e.reason));});
})();"""

# Calls the bridge; the answers land in window.__smoke, which Python polls (evaluate_js does not await promises).
CALL_JS = """(function(){window.__smoke={done:false,calls:{}};
var api=window.pywebview&&window.pywebview.api;
var names=['get_data','usage','get_agents','chat_format_status'];
Promise.all(names.map(function(n){
  if(!api||typeof api[n]!=='function'){window.__smoke.calls[n]={missing:true};return Promise.resolve();}
  return api[n]().then(function(r){window.__smoke.calls[n]={result:r};},
                       function(e){window.__smoke.calls[n]={error:String(e)};});
})).then(function(){window.__smoke.done=true;});})();"""

DOM_JS = """JSON.stringify({
  tabs: !!document.querySelector('header.bar #tabs'),
  rail: !!document.getElementById('rail'),
  main: !!document.getElementById('main') && document.getElementById('main').children.length > 0,
  usage: !!document.getElementById('usage'),
  title: document.title,
  errors: window.__smokeErrors || null
})"""


class SmokeError(ValueError):
    """The smoke flags are not usable; the message is for the log."""


def _flag_value(argv, flag):
    """The text after flag (or flag=); None when the flag is absent, "" when it has no value."""
    for i, arg in enumerate(argv):
        if arg == flag:
            return argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("--") else ""
        if arg.startswith(flag + "="):
            return arg[len(flag) + 1:]
    return None


def parse_smoke(argv, env, variant_name: str):
    """(report path, timeout seconds) when --smoke-report is given, None when it is not. Flag only: an environment
    variable could leak into the real app. Raises SmokeError unless it is the smoke variant on a throwaway data folder."""
    value = _flag_value(list(argv), FLAG)
    if value is None:
        return None
    if not value.strip():
        raise SmokeError(f"{FLAG} needs a file to write the report to")
    if variant_name != "smoke":
        raise SmokeError(f"{FLAG} only runs with --variant smoke")
    if not env.get("CAEZEN_HOME_DATA"):
        raise SmokeError(f"{FLAG} needs CAEZEN_HOME_DATA set to a throwaway folder")
    raw = _flag_value(list(argv), TIMEOUT_FLAG)
    try:
        timeout = TIMEOUT_S if raw is None else float(raw)
    except ValueError:
        raise SmokeError(f"{TIMEOUT_FLAG} needs a number of seconds") from None
    if timeout <= 0:
        raise SmokeError(f"{TIMEOUT_FLAG} needs a number of seconds above 0")
    return Path(value), timeout


class Smoke:
    def __init__(self, window, path: Path, timeout: float = TIMEOUT_S):
        self.window, self.path, self.timeout = window, Path(path), timeout
        self.checks, self.errors = [], []
        self._started = time.monotonic()
        self._finished = threading.Event()
        self._reloaded = False
        self._lock = threading.Lock()
        self._reported = False
        window.events.before_show += self._arm_hook
        window.events.loaded += self._on_loaded
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})

    def _arm_hook(self, *_):
        """On the GUI thread, just before the window shows: once WebView2 is ready, add the error hook to it."""
        try:
            view = self.window.native.webview

            def add(*_args):
                try:  # a failure here must never break pywebview's own start-up
                    view.CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync(HOOK_JS)
                except Exception as exc:
                    self.errors.append(f"error hook not installed: {exc!r}")

            if view.CoreWebView2 is not None:
                add()
            else:
                view.CoreWebView2InitializationCompleted += add
        except Exception as exc:
            self.errors.append(f"error hook not installed: {exc!r}")

    def _on_loaded(self, *_):
        threading.Thread(target=self._run, daemon=True).start()  # never block the GUI thread

    def _run(self):
        try:
            if not self.window.evaluate_js("!!window.__smokeErrors"):
                with self._lock:
                    again = not self._reloaded
                    self._reloaded = True
                if again:  # the first navigation was under way when the hook was added: load again so the hook sees it
                    self.window.evaluate_js("location.reload()")
                    return
            self._check("page loaded", True, f"{time.monotonic() - self._started:.1f}s")
            self.window.evaluate_js(CALL_JS)
            state = self._wait_for_calls()
            self._check_calls((state or {}).get("calls", {}), bool(state and state.get("done")))
            time.sleep(0.5)  # let the page draw from the data it just fetched
            self._check_dom(json.loads(self.window.evaluate_js(DOM_JS)))
        except Exception as exc:
            self.errors.append(f"smoke run failed: {exc!r}")
        self._finish()

    def _wait_for_calls(self):
        deadline = time.monotonic() + 20
        state = None
        while time.monotonic() < deadline:
            state = self.window.evaluate_js("window.__smoke")
            if state and state.get("done"):
                return state
            time.sleep(0.2)
        return state

    def _check_calls(self, calls: dict, done: bool) -> None:
        self._check("bridge calls finished", done)
        data = (calls.get("get_data") or {}).get("result") or {}
        self._check("get_data returns ok with projects and chats",
                    data.get("ok", True) and isinstance(data.get("projects"), list) and isinstance(data.get("chats"), list),
                    str(data)[:200])
        self._check("get_data reports the smoke variant", data.get("variant") == "smoke", str(data.get("variant")))
        usage = (calls.get("usage") or {}).get("result")
        self._check("usage returns a snapshot", isinstance(usage, dict), str(calls.get("usage"))[:200])
        agents = (calls.get("get_agents") or {}).get("result")
        self._check("get_agents returns a result", isinstance(agents, dict), str(calls.get("get_agents"))[:200])
        fmt = (calls.get("chat_format_status") or {}).get("result")
        self._check("chat_format_status returns a status", isinstance(fmt, dict) and "status" in fmt,
                    str(calls.get("chat_format_status"))[:200])

    def _check_dom(self, dom: dict) -> None:
        self._check("title bar and tabs drawn", dom.get("tabs"))
        self._check("project rail present", dom.get("rail"))
        self._check("main area drawn", dom.get("main"))
        self._check("usage button present", dom.get("usage"))
        errors = dom.get("errors")
        self._check("error hook was installed", errors is not None)
        for err in errors or []:
            self.errors.append("page error: " + err)

    def _watchdog(self):
        if self._finished.wait(self.timeout):
            return
        self.errors.append(f"timed out after {self.timeout}s (page never finished)")
        self._finish()

    def _finish(self):
        with self._lock:
            if self._reported:
                return
            self._reported = True
        self._finished.set()
        ok = bool(self.checks) and all(c["ok"] for c in self.checks) and not self.errors
        report = {"ok": ok, "checks": self.checks, "errors": self.errors,
                  "timings": {"total_s": round(time.monotonic() - self._started, 2)}}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)  # the test never sees half a report
        except OSError:
            log.exception("could not write the smoke report")
        # Armed before destroy(), which can block on a wedged GUI thread; the distinct code tells the test it was forced.
        killer = threading.Timer(10, os._exit, args=(FORCED_EXIT_CODE,))
        killer.daemon = True
        killer.start()
        try:
            self.window.destroy()
        except Exception:
            log.exception("could not close the smoke window")
