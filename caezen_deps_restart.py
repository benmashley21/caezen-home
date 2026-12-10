"""Detached helper for a restart that has packages to install first. Run as `python caezen_deps_restart.py <json spec>` by
the Restart button (caezen_app_update.restart_app) when a package the app has already imported must change: on Windows
its files are locked while the app runs. The helper waits for the old app process to exit, takes the install lock file,
runs the same install with no window, leaves the outcome in a small JSON file (read at the next start-up so a failed
install is shown, not retried in a loop), then starts the app again with the same command line.

Standard library only. spec: pid, cwd, argv (the app's command line), timeout (seconds to wait for the exit), python,
req, which ("uv" path or ""), lock, result, log, pins.
"""
import json
import logging
import shutil
import subprocess
import sys
import time

import caezen_deps_run as shared
from caezen_update_git import _last_line, run_killing_tree

log = logging.getLogger("caezen_deps_restart")
INSTALL_TIMEOUT = 10 * 60


def command(spec: dict, python: str = None) -> list:
    """The command line that starts the helper."""
    return [python or sys.executable, __file__, json.dumps(spec)]


def wait_for_exit(pid: int, timeout: float, alive=shared.pid_alive, sleep=time.sleep, clock=time.monotonic) -> bool:
    """True once the process is gone, False when it is still there after `timeout` seconds."""
    end = clock() + timeout
    while alive(pid):
        if clock() >= end:
            return False
        sleep(0.25)
    return True


def _run(argv):
    return run_killing_tree(argv, timeout=INSTALL_TIMEOUT, text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _launch(argv, cwd):
    subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def run(spec: dict, wait=wait_for_exit, run_install=_run, launch=_launch, which=shutil.which) -> dict:
    """Wait, install, record, relaunch. The app is always started again. Returns {"ok", "error", "skipped"}."""
    outcome = {"ok": False, "error": "", "skipped": False}
    gone = wait(spec["pid"], spec.get("timeout", 30))
    if not gone:
        outcome.update(skipped=True, error="Caezen Home did not close in time")
        log.warning("deps restart: %s; not installing", outcome["error"])
    elif not shared.acquire_lock(spec["lock"]):
        outcome.update(skipped=True, error="another install is running")
        log.info("deps restart: another install is running; not installing")
    else:
        try:
            argv = shared.install_argv(spec["python"], spec["req"], (lambda n: spec["which"]) if spec.get("which") else which)
            try:
                done = run_install(argv)
                outcome["ok"] = done.returncode == 0
                if not outcome["ok"]:
                    outcome["error"] = _last_line(done.stderr) or _last_line(done.stdout) or f"exit code {done.returncode}"
            except subprocess.TimeoutExpired:
                outcome["error"] = "timed out after 10 minutes"
            except (OSError, subprocess.SubprocessError) as exc:
                outcome["error"] = str(exc)[:200]
            shared.write_result(outcome["ok"], outcome["error"], spec.get("pins", []), spec["result"])
            log.info("deps restart: install %s", "worked" if outcome["ok"] else f"failed: {outcome['error']}")
        finally:
            shared.release_lock(spec["lock"])
    try:
        launch(spec["argv"], spec["cwd"])
    except OSError:
        log.exception("deps restart: could not start Caezen Home again")
    return outcome


def main(args: list) -> int:
    spec = json.loads(args[0])
    if spec.get("log"):
        logging.basicConfig(filename=spec["log"], level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(spec)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
