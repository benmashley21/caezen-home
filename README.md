# Caezen Home

Desktop window (pywebview) for Claude Code chats, grouped by project.

## Where things live

- This folder: code, `ui/`, `scripts/list_chats.py`, icons, tests, `projects.example.json` (seed config).
- Your data, outside the repo: `%USERPROFILE%\.claude\caezen\` (`projects.json`, `assign.json`,
  `chats-cache.json`, `caezen_app.log`). Set `CAEZEN_HOME_DATA` to use another folder.
- Virtualenv, outside the repo: `%USERPROFILE%\.claude\caezen\venv\`.

## Setup

    uv venv "%USERPROFILE%\.claude\caezen\venv" --python 3.13
    uv pip install --python "%USERPROFILE%\.claude\caezen\venv\Scripts\python.exe" -r requirements.txt

## Run

    "%USERPROFILE%\.claude\caezen\venv\Scripts\pythonw.exe" "<repo folder>\caezen_app.py"

## Test

    "%USERPROFILE%\.claude\caezen\venv\Scripts\python.exe" -m pytest -q

`scripts/merge-ready.sh` merges every open PR whose checks have passed (oldest first) and updates the local checkout.

Tests use a temp data folder (see `conftest.py`) and never touch your real data.
