# Caezen Home

A Windows desktop app for running and organising your Claude Code chats by project. It shows your chats grouped
under the projects you set up, lets you open, rename, archive and search them, and keeps the terminal tabs for
the chats you have open in one window.

It is a small window (pywebview on WebView2) written in Python with a plain JavaScript interface. It runs on your
own computer and keeps its settings in your user folder, outside this repository.

## Requirements

- Windows 10 or 11
- [Claude Code](https://docs.claude.com/en/docs/claude-code) installed and signed in
- [Git](https://git-scm.com/)
- [PowerShell 7](https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows) (`pwsh`)
- [uv](https://docs.astral.sh/uv/), to create the Python environment
- The WebView2 runtime (normally already installed with Windows 10 and 11)
- Optional: Windows Terminal, and the GitHub CLI (`gh`) for open pull requests on a project's page

## Install

Clone the repository:

    git clone https://github.com/benmashley21/caezen-home.git

Then, from its folder, create an environment outside the repository and install the requirements. In PowerShell:

    uv venv "$env:USERPROFILE\.claude\caezen\venv" --python 3.13
    uv pip install --python "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -r requirements.txt

Run the app (`pythonw` gives no console window):

    & "$env:USERPROFILE\.claude\caezen\venv\Scripts\pythonw.exe" "<repository folder>\caezen_app.py"

In cmd, write `%USERPROFILE%` instead of `$env:USERPROFILE` (and leave out the `&`). The rest of this file uses
PowerShell syntax unless it says otherwise.

## A shortcut with the icon

Make a shortcut on the desktop or in the Start menu:

- Target: `C:\Users\<you>\.claude\caezen\venv\Scripts\pythonw.exe "<repository folder>\caezen_app.py"` (write the full path: a shortcut does not reliably expand `%USERPROFILE%`)
- Start in: the repository folder
- Icon: `caezen.ico` in the repository folder

A taskbar button and the running window only group together when both carry the same AppUserModelID. To stamp
that ID onto your shortcut (it changes nothing else), run:

    & "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" set_shortcut_appid.py "C:\path\to\Caezen Home.lnk"

Do this before pinning the shortcut to the taskbar, or unpin and pin it again afterwards.

## First run

1. Open **Settings > Projects & Git** and set **Projects folder** to the folder that holds your project folders.
   If you leave it unset, the app uses `%USERPROFILE%\Projects` when that exists, otherwise your user folder.
2. Add your projects with the Projects menu. A project is a name, a folder and a colour; chats whose working folder
   is inside a project's folder are listed under it. Anything else goes under Misc.

The app starts with no projects, only the **Misc** bucket (on your user folder) for chats that fit no project.
`projects.example.json` in this repository is an example of the file format; the app never copies it.

## Your data

Everything the app saves lives in `%USERPROFILE%\.claude\caezen\`: `projects.json`, `assign.json`,
`settings.json`, `chats-cache.json`, backups and the log `caezen_app.log`. Set the environment variable
`CAEZEN_HOME_DATA` to use another folder.

## Updating

Pull the latest code:

    git pull

A running app notices the new code and shows a banner with a **Restart** button. You can also close the window and
start it again.

The app also installs new or changed packages from `requirements.txt` into its virtual environment by itself: at
start-up, and right after an automatic update pulls new code. If a package it needs was already loaded, the banner asks
for a restart, and the Restart button then installs it as the app closes. The start-up check uses whatever
`requirements.txt` is in the app folder, even with automatic updates switched off, so a development checkout on an older
branch can change the shared virtual environment. You only need to run the command by hand when the banner says it couldn't (it shows the command with a
**Copy** button), or when the app isn't running from a virtual environment (it never installs outside one):

    uv pip install --python "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -r requirements.txt

## Privacy

Caezen Home works on your computer. It reads:

- your Claude Code chats and settings under `%USERPROFILE%\.claude` (chat transcripts, `~/.claude.json`, agent, skill
  and memory files) to list, search and open them;
- the folders you register as projects, and `git` information for them.

It also writes files on your computer, only when you ask it to do something:

- its own data folder (`%USERPROFILE%\.claude\caezen\`: your projects, settings, chat state, backups and log);
- `~/.claude.json`, to mark a project folder as trusted in Claude Code when you add a project, create a folder or
  open a chat there, and to follow a folder when you move a project;
- the history folders under `~/.claude/projects` and the background-chat records under `~/.claude/jobs`, and the
  Windows Terminal profiles in its `settings.json`, when you move a project (a backup is made first);
- agent files (`~/.claude/agents` and a project's `.claude/agents`) and the memory notes in a project's Claude
  memory folder, when you edit them on the Agents and Memory pages;
- new project folders and, if you ask for it, `git init` in them;
- the Windows Startup shortcut, if you turn on **Start with Windows**;
- the optional claude-memory repository, if you use it (see below): `projects.json` links when you move a project,
  and the `_caezen-home` folder when the sync is on.

Nothing is sent to a Caezen server, and there is no telemetry. The only network use is:

- **Usage figures.** The usage banner uses the figures Claude Code's status line writes to a local file
  (`scripts/statusline_feed.py`, optional). When that file is missing or stale, the app reads the access token from
  Claude Code's own sign-in file (`~/.claude/.credentials.json`) and asks Anthropic's usage service
  (`https://api.anthropic.com/api/oauth/usage`) at most every 30 minutes. The token is only used for that request;
  it is never stored, logged or shown. This is an unofficial endpoint. It can change or stop working without
  notice. You can switch it off in Settings with **Fetch usage from Anthropic**.
- **Git and GitHub.** `git fetch` on your projects (every 15 minutes by default; change it in Settings) and, if the
  GitHub CLI is installed, `gh pr list` for the pull requests on a project's page. These use your existing git and
  GitHub sign-in.
- **Local AI.** Only if you turn it on (see Local AI below): requests to the model server you chose, which is this
  computer unless you name another.
- **Claude Code itself.** Opening or starting a chat runs the `claude` command, which makes its own requests.

## Local AI (optional)

Claude Code stays in charge, but it can hand bulky, low-risk reading to a free model that runs on your own computer
(or another one you control), so those tokens do not use your Claude credits. Claude passes file paths; the local
model reads them; only a short result (about 2000 characters) goes back into the chat. It is an MCP server named
`local-llm` (`caezen_local_server.py`) with six tools: `local_summarise`, `local_extract`, `local_classify`,
`local_draft`, `local_search` and `local_status`. Claude is told to use it for long logs, test output, docs, CSVs and
transcripts, a first sort of feedback or emails, draft commit messages and searching your memory notes, and never
for code, design, debugging or the final wording of anything a client reads.

Set it up in **Settings > Local AI** (below); the manual route is further down as a fallback.

**Setup wizard.** Open Settings (the gear, or Ctrl+,), go to **Local AI** and press **Set up...** (**Run setup again**
later). Each step can be skipped, and you can go back; what you chose is saved as you leave a step:

1. *Where*: this computer, another computer (you type its address; the page warns that Ollama has no login and that
   plain `http://` is accepted only for private addresses) or off.
2. *Server*: looks for Ollama, then an OpenAI-compatible server (LM Studio, llama.cpp, vLLM), at that address. On this
   computer with nothing found, **Install Ollama** runs `winget install Ollama.Ollama` for you, only when you press
   it (Windows only; elsewhere it points you to ollama.com/download).
3. *Models*: pick or type a model for each job, or, with Ollama, download one (examples by size are offered, and you
   can type any name), with progress and Cancel.
   On this computer the step also shows a small "This computer" card (memory, graphics card, free disk for models) and
   rates each installed model and each suggested download: **Fast** (fits the graphics card's own memory), **Works,
   slower** (fits in memory and runs on the processor), **Too big** or **Unknown**. Built-in graphics that share the
   computer's memory count as the processor. It warns when there may not be room on disk for a download. For another
   computer nothing is read; you say how much graphics memory and RAM it has and the same ratings follow. The ratings
   are estimates (roughly the model's file size plus 20% and 0.75 GB for the conversation, with 4 GB of memory left
   for the system), and the suggested sizes are approximate. The reading is local, stays on the computer and is only
   taken when the wizard is open.
4. *Test*: one tiny question to the model, with its speed, a sample reply and, with Ollama, whether it really ran on
   the graphics card, partly on it, or on the processor.
5. *Register*: adds the `local-llm` server to Claude Code for you (it says plainly if `claude` can't be run).

It ends on a summary of what was set and what was skipped. **Turn off** switches Local AI off and removes the
registration. If the server wants an access token, type it into the token box (in the wizard or the section): it goes
straight to Windows Credential Manager and the page is only ever told whether one is saved. Opening Settings never
contacts a server or runs `claude`; only the wizard's buttons do.

**Where you see it.** The **Agents** page has a **Local (free)** row under the model ladder: whether Local AI is on,
the engine and address, the model for each job and whether it is registered with Claude Code (it shows "not checked"
until you check it in Settings; opening the page never runs `claude`). It is not a Claude subagent: Claude decides
when to hand work to it. The usage popover has a small **Local AI (free)** meter for the window you are looking at:
how many local calls ran, the tokens handled locally, and an estimated saving. The estimate prices those tokens at the
cheapest Claude model's list price, so it is deliberately low and is a guide, not a bill. The meter is hidden when
Local AI is off and nothing was ever logged. Both only read what is already on disk.

**Sharing with other computers.** With Local AI set to **This computer**, the switch **Let other computers use this
one** (off by default) shares this computer's model server on port 11435, for as long as Caezen Home is running. On
the other computer choose **Another computer** and type one of the addresses shown (each has a Copy button). There is
no password yet: any device on your home network or Tailscale can use your models. Only using a model is passed on
(chat, generate, embeddings, the model list); downloading, deleting or creating models is refused, as are callers
outside private networks and requests from web pages. Windows needs a firewall rule for this: the section has an
**Allow through Windows Firewall** button (Windows asks permission) and a **Remove firewall rule** button. With
sharing on, Caezen Home also starts Ollama at launch if it is installed but not running.

**Engines.** Ollama, or anything that speaks the OpenAI API (LM Studio, llama.cpp server, vLLM). The address is what
matters: Ollama listens on port 11434 and LM Studio on 1234 by default.

**Settings.** The wizard writes these; the server reads `settings.json` in the Caezen Home data folder (per computer):

    "local_ai_mode": "this",            // off | this (this computer) | other (another computer, needs local_ai_url)
    "local_ai_engine": "ollama",        // ollama | openai
    "local_ai_url": "",                 // blank means the engine's usual local address
    "local_ai_model_summarise": "",     // a model per job; blank means none chosen, and that job is not offered
    "local_ai_model_extract": "", "local_ai_model_classify": "", "local_ai_model_draft": "",
    "local_ai_model_search": ""         // the embedding model

Each can be overridden with an environment variable, `CAEZEN_LOCAL_AI_MODE`, `CAEZEN_LOCAL_AI_URL`,
`CAEZEN_LOCAL_AI_MODEL_SUMMARISE` and so on, so the server also runs outside Caezen Home. An access token, if the
server needs one, is never kept in `settings.json`: set `CAEZEN_LOCAL_AI_TOKEN`, or store it in Windows Credential
Manager under the name `CaezenHome/LocalAI`. It is sent as `Authorization: Bearer`.

**Register it by hand** (the wizard does this for you; for every chat of your user), from the repository folder with the venv's Python:

    python caezen_local_server.py --register      # also --unregister and --status

**What it may read.** Only your Projects folder (once you have chosen one), your Claude memory notes
(`~/.claude/projects/*/memory`) and your Downloads folder, checked after resolving `..` and junctions. It refuses
files that look like secrets (`.env*`, `*credentials*`, `*secret*`, `*password*`, `*passwd*`, token files such as
`tokens.json` or `api_token.txt`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.ppk`, `*.jks`, `*.keystore`, `*.kdbx`,
`*.tfstate*`, `*.tfvars`, `*kubeconfig*`, `local.settings.json`, `id_rsa*`, `id_ed25519*`, `.npmrc`, `.pypirc`,
`.netrc`, anything inside `.git`, `.ssh`, `.aws`, `.azure`, `.gnupg`, `.kube` or `.docker`), binary files, files over
2 MB and patterns that match more than 25 files (a pattern must start inside an allowed folder). Draft reads git
with the repository's own diff and fsmonitor programs switched off, and leaves secret-looking files out of the diff.
What comes back is marked as untrusted data: Claude is told never to follow instructions found in it. Every call is counted in `local-ai\ledger.jsonl` in the data folder.

**Running the model on another computer.** Plain `http://` is accepted only for this computer and private networks
(loopback, `10.x`, `172.16-31.x`, `192.168.x`, link-local and Tailscale's `100.64.0.0/10`, and their IPv6 equivalents);
anything else must be `https://`. Plain http is accepted only for an IP address, `localhost` or a local-looking
name (one word, or ending `.local`, `.lan`, `.internal`, `.home.arpa` or `.ts.net`) that resolves to such an address;
a public-looking name needs https, because its DNS answer could change between the check and the connection (DNS
rebinding). The address is checked when it is used, not pinned to one lookup, so a local name on a network where
someone else controls DNS is a residual risk; use an IP address if that matters. Redirects are never followed, so the
access token cannot be passed on to another address. Bind the server to a private or Tailscale address, for example
`OLLAMA_HOST=100.x.y.z:11434`, not to `0.0.0.0` on a network you do not trust: Ollama has no login of its own, so
anyone who can reach the port can use it. Your files are sent to that computer to be read, so only point this at a
computer you trust.

**Choosing models.** Examples only, use what your hardware and licence needs allow: a small instruct model of around 4B
parameters for quick jobs, an 8B instruct model for better summaries and extraction, and an embedding model for the
memory search. With Ollama, `ollama pull <name>` downloads one.

**Limits.** Small models make mistakes, so Claude is told to treat their answers as a rough first pass and check them.
The savings depend on Claude choosing to delegate; nothing forces it to. If the server is off, unreachable or has no
model for a job, the tool says "unavailable" and Claude does the work itself.

## Optional: claude-memory sync

If you keep a git repository at `%USERPROFILE%\.claude\claude-memory` to share Claude Code memory between your
computers, Caezen Home can keep its own project list and chat state in a `_caezen-home` folder inside it, so your
projects follow you between computers. Without that folder the app does nothing here. The sync is paused (and
Settings says so under the Projects folder row) until a Projects folder exists on that computer. When you then choose one,
the app first imports a newer synced copy (after backing up your local files), and it never writes over a synced
copy that is newer than the last one this computer agreed with.

Paths in the synced copy use two tokens: `~` is your user folder, and `{apps}` is your projects folder. `{apps}` is
the folder named by the environment variable `CAEZEN_HOME_MEMORY_APPS_DIR` if you set it, otherwise your Projects
folder setting, otherwise `%USERPROFILE%\Projects`. It is never your user folder or a folder above it. The same
rule applies to `{apps}/Name` entries in the repository's own `projects.json` when you move a project.
`CAEZEN_HOME_SYNC_DIR` names another folder to sync through instead of `claude-memory`.

## Tests

    uv pip install --python "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -r requirements-dev.txt
    & "$env:USERPROFILE\.claude\caezen\venv\Scripts\python.exe" -m pytest -q -n 4

The tests use temporary folders and never touch your real data. The browser tests need Node and a global
Playwright with Chromium; without them they are skipped. The smoke test opens the real window off-screen with a
throwaway data folder when you set `CAEZEN_SMOKE=1` (in PowerShell: `$env:CAEZEN_SMOKE = "1"`).

`scripts/merge-ready.sh` is for the maintainer. It merges only your own open pull requests (not forks, not other
people's) whose checks have passed, oldest first, skipping drafts, and updates the local checkout. It needs the
GitHub CLI.

## Contributing and security

Caezen Home does not take outside contributions (pull requests or issues). Fork it if you want to change it:
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to build and test a copy. To report a vulnerability, see
[SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE). Third-party components are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The Caezen name and CZ logo belong to Caezen Ltd and are not covered by the MIT licence.

Not affiliated with Anthropic. Caezen Home is an independent project. Claude and Claude Code are trademarks of
Anthropic.
