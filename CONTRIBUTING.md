# Contributing

Thank you for helping. Issues are welcome, whether it is a bug, a question or an idea.

## Before you start

Caezen Home runs on Windows 10 and 11 only. The tests need Windows too.

## Set up

In PowerShell, from the repository folder:

    uv venv "$env:USERPROFILE\.claude\caezen\venv" --python 3.13
    uv pip install --python "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -r requirements-dev.txt

Run the tests:

    & "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -m pytest -q -n 4

The browser (UI) tests need Node and a global Playwright with Chromium. Without them they are skipped. CI runs
them for real: it installs Playwright (see `.github/workflows/tests.yml` for the version), sets `NODE_PATH` to the
global `node_modules` folder and sets `CAEZEN_UI_TESTS_REQUIRED=1` so that missing tools fail the run. Do the same
to run them locally.

## Pull requests

- Keep files under 500 lines.
- One change per pull request.
- Add or update tests with every change.
- Make sure the tests pass before you open the pull request.
