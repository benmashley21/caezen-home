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
