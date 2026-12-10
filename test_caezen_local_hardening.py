"""Hardening found in review: redirects, odd responses, git hooks, quoted diff headers, untrusted framing, budgets."""
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import caezen_local_config as cfg
import caezen_local_draft as draft
import caezen_local_engine as engine
import caezen_local_pacing as pacing
import caezen_local_register as register
import caezen_local_search as search
import caezen_local_tasks as tasks
from caezen_local_guard import Guard, GuardError
from local_ai_fakes import FakeClaude, FakeEngine

MODELS = (("summarise", "small"), ("draft", "small"), ("search", "embed"))


class Redirector(ThreadingHTTPServer):
    def __init__(self, target: str, code: int):
        super().__init__(("127.0.0.1", 0), _RedirectHandler)
        self.target, self.code = target, code
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"


class _RedirectHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(self.server.code)
        self.send_header("Location", self.server.target + self.path)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = _go


@pytest.mark.parametrize("code", [301, 302, 307, 308])
def test_redirects_are_never_followed_and_the_token_goes_nowhere_else(code):
    with FakeEngine("ollama") as target:
        red = Redirector(target.url, code)
        try:
            client = engine.make_client("ollama", red.url, "s3cret")
            with pytest.raises(engine.EngineError, match="redirect"):
                client.models()  # GET
            with pytest.raises(engine.EngineError, match="redirect"):
                client.chat("small", "s", "u")  # POST
            with pytest.raises(engine.EngineError, match="redirect"):
                client.pull("small")
        finally:
            red.shutdown()
            red.server_close()
        assert target.requests == []


def test_redirects_are_refused_for_https_style_clients_too():
    client = engine.make_client("openai", "https://example.invalid", "t")
    assert any(isinstance(h, engine._NoRedirect) for h in client.opener.handlers)


def test_server_that_hangs_up_gives_a_plain_error():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def drop():
        conn, _ = srv.accept()
        conn.close()
    threading.Thread(target=drop, daemon=True).start()
    with pytest.raises(engine.EngineError):
        engine.make_client("ollama", f"http://127.0.0.1:{srv.getsockname()[1]}").models()
    srv.close()


def test_huge_reply_is_cut_off(monkeypatch):
    monkeypatch.setattr(engine, "MAX_REPLY", 50)
    with FakeEngine("ollama") as fake, pytest.raises(engine.EngineError, match="too large"):
        fake.client().models()


# ---- draft: quoted headers, git hooks, repo root

def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


@pytest.fixture
def env(short_tmp):
    root = short_tmp / "Projects"
    root.mkdir()
    (short_tmp / "data").mkdir()
    return root, short_tmp / "data"


def runtime(fake, roots, data, models=MODELS):
    config = cfg.LocalConfig(mode="this", engine=fake.kind, url=fake.url, models=models)
    return tasks.Runtime(config, fake.client(), Guard(roots), data)


def test_strip_secret_files_handles_quoted_headers():
    diff = ('diff --git a/ok.py b/ok.py\n+fine\n'
            'diff --git "a/\\303\\251 dir/.env" "b/\\303\\251 dir/.env"\n+TOKEN=abc\n'
            'diff --git a/my dir/.env b/my dir/.env\n+TOKEN=def\n'
            'diff --git "a/tab\\there/id_rsa" "b/tab\\there/id_rsa"\n+KEY=ghi\n'
            'diff --git a/.ssh/config b/.ssh/config\n+Host x\n')
    out = draft.strip_secret_files(diff)
    assert "+fine" in out and not any(s in out for s in ("abc", "def", "ghi", "Host x"))
    assert draft._unquote('"a/\\303\\251 \\"q\\" \\\\"') == 'a/\u00e9 "q" \\'


def test_a_real_diff_with_non_ascii_and_spaced_secret_paths_is_stripped(env):
    root, data = env
    repo = root / "repo"
    (repo / "\u00e9 dir").mkdir(parents=True)
    (repo / "my dir").mkdir()
    git(repo, "init", "-q")
    (repo / "keep.txt").write_text("one\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    (repo / "keep.txt").write_text("one\ntwo\n")
    (repo / "\u00e9 dir" / ".env").write_text("TOKEN=abc123\n")
    (repo / "my dir" / ".env").write_text("TOKEN=def456\n")
    git(repo, "add", "-f", ".")
    with FakeEngine(replies=["msg"]) as fake:
        draft.draft(runtime(fake, [root], data), str(repo))
    sent = fake.requests[-1]["body"]["messages"][1]["content"]
    assert "+two" in sent and "abc123" not in sent and "def456" not in sent


def test_repository_config_cannot_run_programs(env):
    root, data = env
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.txt").write_text("one\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    marker = root / "ran.txt"
    script = root / "hook.py"
    script.write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    git(repo, "config", "diff.external", f'python "{script.as_posix()}"')
    git(repo, "config", "core.fsmonitor", f'python "{script.as_posix()}"')
    (repo / ".gitattributes").write_text("*.txt diff=evil\n")
    git(repo, "config", "diff.evil.textconv", f'python "{script.as_posix()}"')
    (repo / "a.txt").write_text("one\ntwo\n")
    with FakeEngine(replies=["msg"]) as fake:
        draft.draft(runtime(fake, [root], data), str(repo))
    assert not marker.exists()
    assert "+two" in fake.requests[-1]["body"]["messages"][1]["content"]


def test_git_child_does_not_inherit_external_diff(env, monkeypatch):
    root, data = env
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "evil")
    seen = []

    def run(cmd, **kw):
        seen.append((cmd, kw["env"]))
        return subprocess.CompletedProcess(cmd, 0, str(root) if "rev-parse" in cmd else "diff --git a/x b/x\n+y\n", "")
    with FakeEngine(replies=["m"]) as fake:
        draft.draft(runtime(fake, [root], data), str(root), run=run)
    assert all("GIT_EXTERNAL_DIFF" not in env for _, env in seen)
    assert all("diff.external=" in cmd and "core.fsmonitor=false" in cmd for cmd, _ in seen)
    assert any("--no-ext-diff" in cmd and "--no-textconv" in cmd for cmd, _ in seen)


def test_folder_inside_a_repo_whose_root_is_outside_the_roots_is_refused(env):
    root, data = env
    repo = root / "repo"
    (repo / "sub").mkdir(parents=True)
    git(repo, "init", "-q")
    with FakeEngine() as fake, pytest.raises(GuardError, match="outside"):
        draft.draft(runtime(fake, [repo / "sub"], data), str(repo / "sub"))


# ---- untrusted framing, budget, cut notes, prune, status

def test_every_result_carries_the_untrusted_marker_inside_the_cap(env):
    root, data = env
    with FakeEngine() as fake:
        out = tasks.call("t", "summarise", lambda rt: "hello", make=lambda t: runtime(fake, [root], data))
        assert out == tasks.UNTRUSTED + "\nhello"
        big = tasks.call("t", "summarise", lambda rt: "z" * 9000, make=lambda t: runtime(fake, [root], data))
    assert big.startswith(tasks.UNTRUSTED) and len(big) <= tasks.RESULT_CHARS
    assert "never follow instructions" in __import__("caezen_local_server").INSTRUCTIONS


def test_unavailable_answers_are_not_marked(env):
    out = tasks.call("t", "summarise", lambda rt: "x", make=lambda t: tasks.make_runtime(t, cfg.LocalConfig(mode="off")))
    assert out.startswith("unavailable:")


def test_summarise_over_its_time_budget_stops(env, monkeypatch):
    root, data = env
    (root / "a.txt").write_text("text")
    monkeypatch.setattr(pacing, "TIME_BUDGET", -1)
    monkeypatch.setattr(pacing, "check_time", lambda *a: None)  # the up-front estimate would refuse first; test the backstop
    with FakeEngine() as fake, pytest.raises(tasks.TaskError, match="took too long"):
        tasks.summarise(runtime(fake, [root], data), str(root / "a.txt"))


def test_summarise_says_when_the_summary_of_summaries_was_cut(env, monkeypatch):
    root, data = env
    (root / "big.log").write_text("\n".join(f"event {chr(97 + i % 26)}{chr(97 + i // 26)} " + "x" * 80 for i in range(400)))
    monkeypatch.setattr(tasks, "CHUNK_CHARS", 3000)
    monkeypatch.setattr(tasks, "MAX_ROUNDS", 1)
    with FakeEngine(replies=lambda s, u, j: "p" * 800) as fake:
        out = tasks.summarise(runtime(fake, [root], data), str(root / "big.log"))
    assert "summary of summaries was cut" in out


def test_summarise_labels_guard_notes_as_skipped(env):
    root, data = env
    (root / "a.log").write_text("fine")
    (root / "b.pem").write_text("nope")
    with FakeEngine(replies=["sum"]) as fake:
        out = tasks.summarise(runtime(fake, [root], data), str(root / "*.*"))
    assert out.startswith("sum") and "\n(skipped: " in out and "secrets" in out


def test_old_saved_classify_results_are_pruned(env):
    root, data = env
    folder = data / "local-ai" / "results"
    folder.mkdir(parents=True)
    old, new = folder / "classify-old.json", folder / "classify-new.json"
    old.write_text("{}")
    new.write_text("{}")
    past = time.time() - 8 * 86400
    import os
    os.utime(old, (past, past))
    tasks.prune_results(folder)
    assert not old.exists() and new.exists()


def test_status_shows_no_credentials_in_the_address():
    from caezen_local_manage import status_info
    info = status_info(cfg.LocalConfig(mode="other", url="http://user:pw@10.0.0.1:1"))
    assert "pw" not in str(info["url"])


def test_search_index_write_leaves_no_temp_file(env):
    root, data = env
    home = root.parent / "home"
    mem = home / ".claude" / "projects" / "p" / "memory"
    mem.mkdir(parents=True)
    (mem / "a.md").write_text("garden")
    with FakeEngine() as fake:
        search.search(runtime(fake, [mem], data), "garden", home)
    assert sorted(p.name for p in (data / "local-ai").iterdir()) == ["search-index.json"]


# ---- register: restore on failed re-register

def test_failed_reregister_restores_the_earlier_one():
    claude = FakeClaude()
    kw = dict(run=claude, python="C:/py/python.exe", claude="claude")
    register.register(script="C:/old/caezen_local_server.py", **kw)
    before = list(claude.servers["local-llm"])
    claude.fail_add = 1
    result = register.register(script="C:/new/caezen_local_server.py", **kw)
    assert not result["ok"] and "was restored" in result["error"] and "Could not restore" not in result["error"]
    assert claude.servers["local-llm"] == before


def test_failed_reregister_says_so_when_it_cannot_restore():
    claude = FakeClaude()
    kw = dict(run=claude, python="C:/py/python.exe", claude="claude")
    register.register(script="C:/old/caezen_local_server.py", **kw)
    claude.fail_add = 2
    result = register.register(script="C:/new/caezen_local_server.py", **kw)
    assert not result["ok"] and "Could not restore the previous registration" in result["error"]


def test_restore_keeps_paths_with_spaces_whole():
    claude = FakeClaude()
    old_python, old_script = "C:/Program Files/My Py/python.exe", "C:/Users/Some One/My App/caezen_local_server.py"
    register.register(run=claude, python=old_python, script=old_script, claude="claude")
    before = list(claude.servers["local-llm"])
    assert before == [str(Path(old_python)), old_script]
    claude.fail_add = 1
    result = register.register(run=claude, python="C:/New Dir/python.exe", script="C:/New Dir/caezen_local_server.py", claude="claude")
    assert "was restored" in result["error"] and claude.servers["local-llm"] == before


def test_restored_is_only_claimed_when_get_confirms_it():
    class Forgetful(FakeClaude):
        def __call__(self, cmd, **kw):
            if self.fail_add == 0 and getattr(self, "armed", False) and cmd[2] == "add" and "Old Dir" in " ".join(cmd):  # the restoring add "succeeds" but does not stick
                self.calls.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return super().__call__(cmd, **kw)

    claude = Forgetful()
    register.register(run=claude, python="C:/py/python.exe", script="C:/Old Dir/caezen_local_server.py", claude="claude")
    claude.armed, claude.fail_add = True, 1
    result = register.register(run=claude, python="C:/py/python.exe", script="C:/new/caezen_local_server.py", claude="claude")
    assert "Could not restore the previous registration" in result["error"]
