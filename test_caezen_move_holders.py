import subprocess
import sys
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


@windows_only
def test_a_process_whose_cwd_is_the_folder_is_found_within_the_time_cap(tmp_path):
    folder = tmp_path / "held"
    folder.mkdir()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=folder)
    try:
        time.sleep(0.5)
        start = time.monotonic()
        found = mh.find_holders(folder)
        assert time.monotonic() - start < mh.TIME_CAP + 2
        assert child.pid in [h.pid for h in found]
        assert "python" in next(h for h in found if h.pid == child.pid).name.lower()
    finally:
        child.kill()
        child.wait()
