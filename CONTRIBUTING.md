# Contributing

Caezen Home is shared as it is. It does not take pull requests, issues or feature requests.

You are welcome to fork it under the [MIT licence](LICENSE) and change your copy however you like. To report a
security problem, see [SECURITY.md](SECURITY.md).

The rest of this page is for building and testing your own copy.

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
