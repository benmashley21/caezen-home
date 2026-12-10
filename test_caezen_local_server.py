import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

import caezen_local_server as server

pytest.importorskip("mcp")

TOOLS = {"local_summarise", "local_extract", "local_classify", "local_draft", "local_search", "local_status"}


def test_server_lists_the_six_tools_and_instructions():
    srv = server.build_server()
    tools = asyncio.run(srv.list_tools())
    assert {t.name for t in tools} == TOOLS
    assert "do the work yourself" in server.INSTRUCTIONS and "paths" in server.INSTRUCTIONS
    assert "code, design, debugging" in server.INSTRUCTIONS
    assert "FIRST" in server.INSTRUCTIONS and "about 10-100 KB" in server.INSTRUCTIONS and "Grep -c" in server.INSTRUCTIONS
    assert "no retry" in server.INSTRUCTIONS and "count things" not in server.INSTRUCTIONS and "local_draft" in server.INSTRUCTIONS
    assert all(t.description.startswith("Use instead of") for t in tools if t.name != "local_status")


def test_tools_answer_unavailable_when_off(monkeypatch):
    monkeypatch.setenv("CAEZEN_LOCAL_AI_MODE", "off")
    srv = server.build_server()
    result = asyncio.run(srv.call_tool("local_summarise", {"paths": ["C:/x.txt"]}))
    text = str(result)
    assert "unavailable:" in text


def test_status_switch_runs_without_mcp_traffic(tmp_path):
    env = {**os.environ, "CAEZEN_HOME_DATA": str(tmp_path), "CAEZEN_LOCAL_AI_MODE": "off", "PATH": str(Path(sys.executable).parent)}  # no claude on PATH
    done = subprocess.run([sys.executable, str(Path(server.__file__)), "--status"], capture_output=True, text=True, env=env, timeout=60,
                          cwd=str(Path(server.__file__).parent))
    assert done.returncode == 0 and "not available" in done.stdout
