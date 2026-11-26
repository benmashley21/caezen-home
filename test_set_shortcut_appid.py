"""Tests for set_shortcut_appid.py, run only against temporary .lnk files.

The real pinned shortcuts are never touched by the test suite.
"""
import sys
import time
from pathlib import Path

import pytest

import set_shortcut_appid as ssa

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts only")


def make_lnk(folder: Path, name: str = "Caezen Test.lnk") -> Path:
    import win32com.client

    path = folder / name
    shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    shortcut.TargetPath = sys.executable
    shortcut.Save()
    return path


def target_of(path: Path) -> str:
    import win32com.client

    return win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path)).TargetPath


def test_a_commit_that_antivirus_briefly_blocks_is_tried_again(tmp_path, monkeypatch):
    """Just after a .lnk is written, antivirus can hold it, and Commit fails with 0x80070497."""
    import pywintypes

    lnk = make_lnk(tmp_path)
    real_write, naps, blocked = ssa._write, [], {"left": 2}

    def briefly_blocked(path, app_id):
        if blocked["left"]:
            blocked["left"] -= 1
            raise pywintypes.com_error(-2147023721, "Unable to remove the file to be replaced.", None, None)
        real_write(path, app_id)

    monkeypatch.setattr(ssa, "_write", briefly_blocked)
    monkeypatch.setattr(ssa, "_pause", lambda s: (naps.append(s), time.sleep(s)))  # real: a real lock can follow
    ssa.stamp(lnk)
    assert ssa.read_app_id(lnk) == ssa.APP_ID
    assert len(naps) >= 2


def test_a_com_error_that_is_not_a_lock_is_raised_at_once(tmp_path, monkeypatch):
    import pywintypes

    def broken(path, app_id):
        raise pywintypes.com_error(-2147024894, "The system cannot find the file specified.", None, None)

    naps = []
    monkeypatch.setattr(ssa, "_write", broken)
    monkeypatch.setattr(ssa, "_pause", naps.append)
    with pytest.raises(pywintypes.com_error):
        ssa.stamp(tmp_path / "missing.lnk")
    assert naps == []


def test_stamp_writes_the_app_id_and_it_reads_back(tmp_path):
    lnk = make_lnk(tmp_path)

    ssa.stamp(lnk)

    assert ssa.read_app_id(lnk) == "Caezen.Home"


def test_stamp_can_write_a_variant_app_id_for_the_new_look_window(tmp_path):
    lnk = make_lnk(tmp_path)

    ssa.stamp(lnk, "Caezen.Home.newlook")

    assert ssa.read_app_id(lnk) == "Caezen.Home.newlook"


def test_stamp_leaves_the_shortcut_target_alone(tmp_path):
    lnk = make_lnk(tmp_path)
    before = target_of(lnk)

    ssa.stamp(lnk)

    assert target_of(lnk) == before


def test_stamping_twice_is_harmless(tmp_path):
    lnk = make_lnk(tmp_path)
    ssa.stamp(lnk)
    ssa.stamp(lnk)

    assert ssa.read_app_id(lnk) == "Caezen.Home"


def test_main_stamps_every_given_shortcut_and_reports_missing_ones(tmp_path, capsys):
    first = make_lnk(tmp_path, "one.lnk")
    second = make_lnk(tmp_path, "two.lnk")
    missing = tmp_path / "gone.lnk"

    code = ssa.main([str(first), str(missing), str(second)])

    out = capsys.readouterr()
    assert code == 1
    assert ssa.read_app_id(first) == "Caezen.Home"
    assert ssa.read_app_id(second) == "Caezen.Home"
    assert "not found" in out.err and "gone.lnk" in out.err


def test_main_without_arguments_prints_usage_and_fails(capsys):
    assert ssa.main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_main_refuses_files_that_are_not_shortcuts(tmp_path, capsys):
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")

    assert ssa.main([str(text)]) == 1
    assert "not a .lnk" in capsys.readouterr().err
