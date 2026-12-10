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


def _rmtree(path) -> None:
    """Removes a temp folder, read-only files included (git's object files are read-only on Windows)."""
    def unlock(func, name, _exc):
        try:
            os.chmod(name, 0o700)
            func(name)
        except OSError:
            pass

    shutil.rmtree(path, onexc=unlock)


@pytest.fixture(autouse=True)
def _no_real_package_installs(monkeypatch):
    """A test that makes the updater report "updated" must never run the real pip or uv; deps tests inject their own."""
    import caezen_app_update
    monkeypatch.setattr(caezen_app_update, "ensure_deps", lambda *a, **k: {"state": "ok", "packages": [], "message": "", "command": ""})


@pytest.fixture(autouse=True)
def _no_memory_apps_override(monkeypatch):
    """CAEZEN_HOME_MEMORY_APPS_DIR may be set on the machine running the tests; tests that need it set it themselves."""
    monkeypatch.delenv("CAEZEN_HOME_MEMORY_APPS_DIR", raising=False)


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
    _rmtree(path)


LONG_NAME, ALIAS = "czlongnamefolder", "CZLONG~7"


def _short_name_of(path) -> str:
    """The 8.3 short path Windows keeps for path (the same text when the volume has none)."""
    buf = ctypes.create_unicode_buffer(32768)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 32768)
    return buf.value


@pytest.fixture
def runner_tmp(monkeypatch):
    """short_tmp, but spelled with an 8.3 short name in the middle of its path, as on a GitHub Actions runner
    (TEMP is under C:/Users/RUNNER~1, and git prints runneradmin). Works on a volume with 8.3 names and on one without.
    With 8.3 names on, the real short name of a long folder is used, and Windows does the expanding.
    With them off (this machine), the short name is emulated: a junction named like a short name points at the
    long folder, so both spellings work for every file call and git resolves it to the long one, as on the runner,
    and the long-name lookup, the one thing Windows would do itself, is faked at the GetLongPathNameW boundary."""
    import caezen_move_paths as paths
    if os.name != "nt":
        pytest.skip("8.3 short names are Windows only")
    base = Path(tempfile.mkdtemp(prefix="cz"))
    junction = None
    try:
        (base / LONG_NAME).mkdir()
        real_short = Path(_short_name_of(base / LONG_NAME)).name
        if real_short.lower() != LONG_NAME:
            alias = real_short  # a real 8.3 name
        else:
            alias = ALIAS
            junction = base / alias
            paths.make_junction(junction, base / LONG_NAME)
            real = paths._GetLongPathNameW

            def get_long_path_name(src, buf, size):
                swapped = "\\".join(LONG_NAME if p.lower() == ALIAS.lower() else p for p in src.split("\\"))
                out = ctypes.create_unicode_buffer(32768)
                got = real(swapped, out, 32768)
                if got == 0 or got + 1 > size:
                    return got + 1 if got else 0
                buf.value = out.value
                return got

            monkeypatch.setattr(paths, "_GetLongPathNameW", get_long_path_name)
        path = base / alias / "cz"
        path.mkdir()
        yield path
    finally:
        if junction is not None and os.path.lexists(junction):
            os.rmdir(junction)  # the junction, not its target
        _rmtree(base)


@pytest.fixture(params=["plain", "8dot3"])
def either_tmp(request):
    """short_tmp spelled normally, and as a runner's 8.3 short path: tests using it run both ways."""
    return request.getfixturevalue("short_tmp" if request.param == "plain" else "runner_tmp")
