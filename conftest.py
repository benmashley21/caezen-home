"""Test setup: point the data folder at a throwaway folder before any app module is imported.

Tests must never read or write the user's real Caezen Home data folder.
"""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TEST_DATA = tempfile.mkdtemp(prefix="caezen-home-tests-")
os.environ["CAEZEN_HOME_DATA"] = _TEST_DATA
atexit.register(shutil.rmtree, _TEST_DATA, True)


@pytest.fixture
def short_tmp():
    """A short temp folder. Claude's encoded folder names repeat the whole path, so pytest's long tmp_path
    can push them past the Windows 260-character limit."""
    path = Path(tempfile.mkdtemp(prefix="cz"))
    yield path
    shutil.rmtree(path, ignore_errors=True)
