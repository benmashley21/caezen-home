"""Tests for caezen_move_paths: extended-length paths and junctions past the 260-character limit. Windows only."""
import os
from pathlib import Path

import pytest

from caezen_move_paths import junction_target, long_path, make_junction

pytestmark = pytest.mark.skipif(os.name != "nt", reason="extended-length paths and junctions are Windows only")


def test_long_path_prefixes_an_absolute_path():
    assert long_path("C:\\Work\\Apps\\X") == "\\\\?\\C:\\Work\\Apps\\X"


def test_long_path_normalises_slashes_and_dots_because_the_prefix_turns_normalising_off():
    assert long_path("C:/Work/./Apps/../Apps/X") == "\\\\?\\C:\\Work\\Apps\\X"
    assert long_path(Path("C:\\Work\\Apps\\X")) == "\\\\?\\C:\\Work\\Apps\\X"


def test_long_path_leaves_an_already_prefixed_path_alone():
    prefixed = "\\\\?\\C:\\Work\\Apps\\X"
    assert long_path(prefixed) == prefixed


def test_long_path_uses_the_unc_form_for_a_share():
    assert long_path("\\\\server\\share\\dir\\X") == "\\\\?\\UNC\\server\\share\\dir\\X"


def test_make_junction_links_a_short_and_a_long_path(short_tmp):
    store = short_tmp / "store"
    store.mkdir()
    (store / "note.md").write_text("note", encoding="utf-8")

    short_link = short_tmp / "short-link"
    make_junction(short_link, store)
    assert os.path.isjunction(short_link)
    assert junction_target(short_link).lower() == str(store).lower()

    deep = short_tmp / ("L" * 240)  # a single name under the 255-character limit, past 260 with the rest of the path
    os.mkdir(long_path(deep))
    long_link = deep / "memory"
    assert len(str(long_link)) > 260
    make_junction(long_link, store)
    assert os.path.isjunction(long_path(long_link))
    assert junction_target(long_path(long_link)).lower() == str(store).lower()
    with open(long_path(long_link / "note.md"), encoding="utf-8") as fh:
        assert fh.read() == "note"
    os.rmdir(long_path(long_link))
    assert not os.path.lexists(long_path(long_link))


def test_a_short_junction_is_made_with_the_windows_api_and_never_by_running_mklink(short_tmp, monkeypatch):
    import subprocess

    def no_subprocess(*args, **kwargs):
        raise AssertionError("mklink must not run: junctions always go through the Windows API")

    monkeypatch.setattr(subprocess, "run", no_subprocess)
    store = short_tmp / "store"
    store.mkdir()
    link = short_tmp / "link"
    make_junction(link, store)
    assert os.path.isjunction(link)
    assert junction_target(link).lower() == str(store).lower()


# --- 8.3 short names: C:\Users\RUNNER~1 and C:\Users\runneradmin are one folder -------------------------------

import caezen_move_paths as paths  # noqa: E402
from caezen_move_paths import map_under, norm_key, same_or_under, suffix_under  # noqa: E402

SHORT = "C:\\Users\\RUNNER~1\\Temp\\home"
LONG = "C:\\Users\\runneradmin\\Temp\\home"


@pytest.fixture
def fake_short_names(monkeypatch):
    """Windows' long-name lookup, faked: RUNNER~1 is runneradmin, and only the folders up to ...\\home exist."""
    existing = {
        SHORT.lower(): LONG,
        "c:\\users\\runner~1\\temp": LONG.rsplit("\\", 1)[0],
        "c:\\users\\runner~1": LONG.rsplit("\\", 2)[0],
        "c:\\users": "C:\\Users",
    }
    monkeypatch.setattr(paths, "_long_name", lambda p: existing.get(p.lower().rstrip("\\")))


def test_a_short_form_path_is_under_the_same_folder_in_long_form(fake_short_names):
    assert same_or_under(LONG + "\\Apps\\X\\.claude\\worktrees\\x", SHORT + "\\Apps\\X")
    assert same_or_under(SHORT + "\\Apps\\X", LONG + "\\Apps\\X")
    assert not same_or_under(LONG + "\\Apps\\XY", SHORT + "\\Apps\\X")


def test_map_under_and_suffix_under_work_across_short_and_long_forms(fake_short_names):
    assert suffix_under(LONG + "\\Apps\\X\\wt", SHORT + "\\Apps\\X") == "\\wt"
    assert map_under(LONG + "\\Apps\\X\\wt", [(SHORT + "\\Apps\\X", SHORT + "\\Apps\\Y")]) == SHORT + "\\Apps\\Y\\wt"
    assert map_under(LONG + "\\Other", [(SHORT + "\\Apps\\X", SHORT + "\\Apps\\Y")]) == LONG + "\\Other"


def test_norm_key_is_the_same_for_short_and_long_forms(fake_short_names):
    assert norm_key(SHORT + "\\Apps/X") == norm_key(LONG.upper() + "\\apps\\x\\")


def test_worktrees_under_matches_git_long_names_with_a_short_form_folder(short_tmp, monkeypatch):
    from types import SimpleNamespace
    import caezen_move_git
    (short_tmp / "repo" / ".git").mkdir(parents=True)
    folder = str(short_tmp / "repo")
    prefix = str(short_tmp).lower()
    monkeypatch.setattr(paths, "_long_name",
                        lambda p: "C:\\LongName" + p[len(prefix):] if p.lower().startswith(prefix) else None)
    out = "worktree C:\\LongName\\repo\nHEAD x\n\nworktree C:\\LongName\\repo\\.claude\\worktrees\\x\nHEAD y\n"
    roots = SimpleNamespace(git=lambda args, cwd: SimpleNamespace(returncode=0, stdout=out, stderr=""))
    assert caezen_move_git.worktrees_under(roots, folder, []) == ["C:\\LongName\\repo\\.claude\\worktrees\\x"]


def _short_form(path):
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 1024)
    return buf.value


def test_a_real_8dot3_name_resolves_to_the_long_folder(short_tmp):
    folder = short_tmp / "a folder with a long name"
    folder.mkdir()
    short = _short_form(folder)
    if short.lower() == str(folder).lower():
        pytest.skip("8.3 name generation is off on this volume, so there is no short form to test")
    assert same_or_under(short + "\\new\\child", folder)
    assert norm_key(short) == norm_key(folder)
