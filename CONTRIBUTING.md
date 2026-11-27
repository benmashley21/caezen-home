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

The browser (UI) tests need Node and a global Playwright with Chromium. Without them they are skipped. To
install them, use the version CI uses (see `PLAYWRIGHT_VERSION` in `.github/workflows/tests.yml`):

    npm install -g playwright@1.62.1
    npx playwright install chromium

The tests find the global Playwright on their own. Setting `CAEZEN_UI_TESTS_REQUIRED=1` is optional: it makes the
run fail, rather than skip, when the tools are missing. CI sets it.

## Pull requests

- Keep files under 500 lines.
- One change per pull request.
- Add or update tests with every change.
- Make sure the tests pass before you open the pull request.
