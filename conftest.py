"""Test setup: point the data folder at a throwaway folder before any app module is imported.

Tests must never read or write the user's real Caezen Home data folder.
"""
import atexit
import os
import shutil
import tempfile

_TEST_DATA = tempfile.mkdtemp(prefix="caezen-home-tests-")
os.environ["CAEZEN_HOME_DATA"] = _TEST_DATA
atexit.register(shutil.rmtree, _TEST_DATA, True)
