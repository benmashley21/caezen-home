"""Test setup: point the data folder at a throwaway folder before any app module is imported.

Tests must never read or write the user's real Caezen Home data folder.
"""
import atexit
import ctypes
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TEST_DATA = tempfile.mkdtemp(prefix="caezen-home-tests-")
os.environ["CAEZEN_HOME_DATA"] = _TEST_DATA
atexit.register(shutil.rmtree, _TEST_DATA, True)


@pytest.fixture
def short_tmp(request):
    """A short temp folder. Claude's encoded folder names repeat the whole path, so pytest's long tmp_path
    can push them past the Windows 260-character limit. With CAEZEN_FAKE_8DOT3=1 it is spelled as a runner's 8.3
    short path (see runner_tmp), to run the whole suite the way CI does on a machine without 8.3 names."""
    if os.environ.get("CAEZEN_FAKE_8DOT3") and os.name == "nt":
        yield request.getfixturevalue("runner_tmp")
        return
    path = Path(tempfile.mkdtemp(prefix="cz"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _fake_8dot3_tmp(monkeypatch):
    """A temp folder that behaves as on a GitHub Actions runner, where TEMP is under Users/RUNNER~1 and git
    prints Users/runneradmin instead. This machine has 8.3 name generation off, so the short name is emulated:
    a junction RUNNER~1 points at the real long folder (so both spellings work for every file call, and git
    resolves it to the long one, as on the runner), and the long-name lookup, the one thing Windows would do
    itself, is faked at the GetLongPathNameW boundary to expand RUNNER~1. Returns the short-spelled folder."""
    import caezen_move_paths as paths
    if os.name != "nt":
        pytest.skip("8.3 short names are Windows only")
    base = Path(tempfile.mkdtemp(prefix="cz"))
    (base / "runneradmin").mkdir()
    paths.make_junction(base / "RUNNER~1", base / "runneradmin")
    real = paths._GetLongPathNameW

    def get_long_path_name(src, buf, size):
        parts = src.split("\\")
        swapped = "\\".join("runneradmin" if p.lower() == "runner~1" else p for p in parts)
        out = ctypes.create_unicode_buffer(32768)
        got = real(swapped, out, 32768)
        if got == 0 or got + 1 > size:
            return got + 1 if got else 0
        buf.value = out.value
        return got

    monkeypatch.setattr(paths, "_GetLongPathNameW", get_long_path_name)
    return base


@pytest.fixture
def runner_tmp(monkeypatch):
    """short_tmp, but spelled as a runner's 8.3 short path (see _fake_8dot3_tmp)."""
    base = _fake_8dot3_tmp(monkeypatch)
    path = base / "RUNNER~1" / "cz"
    path.mkdir()
    yield path
    os.rmdir(base / "RUNNER~1")  # the junction, not its target
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(params=["plain", "8dot3"])
def either_tmp(request):
    """short_tmp spelled normally, and as a runner's 8.3 short path: tests using it run both ways."""
    return request.getfixturevalue("short_tmp" if request.param == "plain" else "runner_tmp")
