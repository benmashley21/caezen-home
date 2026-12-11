import ctypes
import json
import subprocess
import sys
import threading
import time

import pytest

import caezen_move_holders as mh
from caezen_move_holders import Holder, describe, holders_message

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="handle scan is Windows only")


def test_known_holders_get_a_hint():
    worker = Holder(22704, "bun.exe", r'"C:\bun.exe" C:\x\claude-mem\scripts\worker-service.cjs --daemon')
    assert "claude-mem's memory worker (bun.exe, PID 22704)" in describe(worker)
    assert "restarts by itself" in describe(worker)
    assert "a Claude chat" in describe(Holder(1, "claude.exe"))
    assert "a File Explorer window" in describe(Holder(2, "Explorer.exe"))
    for term in ("pwsh.exe", "cmd.exe", "OpenConsole.exe", "WindowsTerminal.exe"):
        assert "a terminal" in describe(Holder(3, term))
    assert "try again in a minute" in describe(Holder(4, "OneDrive.exe"))
    assert describe(Holder(5, "notepad.exe")) == "notepad.exe (PID 5) is using that folder; close it"
    assert "bun.exe (PID 6)" in describe(Holder(6, "bun.exe", "bun other.js"))  # a bun that is not the worker


def test_message_names_the_folder_and_every_holder():
    msg = holders_message("General", r"C:\p\General", [Holder(7, "claude.exe"), Holder(8, "Explorer.exe")])
    assert msg.startswith(r"Can't move General (C:\p\General): ") and "PID 7" in msg and "PID 8" in msg
    assert msg.endswith("Nothing was moved.")
    assert "nothing was moved" in holders_message("General", "x", [])  # no holder found: generic text


def test_find_holders_never_raises(monkeypatch):
    def boom(folder, deadline):
        raise RuntimeError("x")
    monkeypatch.setattr(mh, "_restart_manager", boom)
    monkeypatch.setattr(mh, "_handle_scan", boom)
    assert mh.find_holders("C:\\nowhere") == []


def test_find_holders_is_empty_off_windows(monkeypatch):
    monkeypatch.setattr(mh.sys, "platform", "linux")
    assert mh.find_holders("/tmp") == []


def test_the_list_is_capped_and_a_cut_short_look_says_so():
    many = mh.Found(Holder(i, "a.exe") for i in range(8))
    many.partial = True
    msg = holders_message("P", "x", many)
    assert "PID 4" in msg and "PID 5" not in msg and "and 3 more" in msg and "(there may be others)" in msg


def test_a_look_that_outlives_its_cap_is_killed_and_gives_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(mh, "_child_command", lambda folder, cap: [sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(mh.sys, "platform", "win32")
    start = time.monotonic()
    assert mh.find_holders(tmp_path, cap=0.2) == []
    assert time.monotonic() - start < 5


def test_a_child_that_prints_rubbish_gives_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(mh, "_child_command", lambda folder, cap: [sys.executable, "-c", "print('not json')"])
    monkeypatch.setattr(mh.sys, "platform", "win32")
    assert mh.find_holders(tmp_path) == []


@windows_only
def test_finding_holders_leaks_no_handles_or_threads_here(tmp_path):
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetProcessHandleCount.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]

    def handles():
        n = ctypes.c_ulong()
        k.GetProcessHandleCount(k.GetCurrentProcess(), ctypes.byref(n))
        return n.value

    mh.find_holders(tmp_path)  # the first call may load things once
    before, threads = handles(), threading.active_count()
    for _ in range(3):
        mh.find_holders(tmp_path)
    assert handles() - before < 50
    assert threading.active_count() <= threads


@windows_only
def test_a_process_whose_cwd_is_the_folder_is_found_within_the_time_cap(tmp_path):
    folder = tmp_path / "held"
    folder.mkdir()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=folder)
    try:
        time.sleep(0.5)
        start = time.monotonic()
        found = mh.find_holders(folder, cap=8)  # slack: a busy CI runner has many handles to walk
        assert time.monotonic() - start < 10
        # the venv launcher, when there is one, holds the folder too, so either process counts
        assert found and any("python" in h.name.lower() for h in found)
    finally:
        child.kill()
        child.wait()


@windows_only
def test_the_asking_app_and_a_launcher_with_its_child_are_not_listed_twice_or_at_all(tmp_path):
    folder = tmp_path / "held"
    folder.mkdir()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=folder)
    try:
        time.sleep(0.5)
        run = subprocess.run([sys.executable, "-I", mh.__file__, str(folder), "8", str(child.pid)],
                             capture_output=True, text=True, cwd=tmp_path, timeout=15)
        data = json.loads(run.stdout)
        assert child.pid not in [h["pid"] for h in data["holders"]]  # the app's own pid is left out
    finally:
        child.kill()
        child.wait()
