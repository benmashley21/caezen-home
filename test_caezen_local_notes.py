"""local_draft (from a temp git repo) and local_search (embedding index), plus the ledger, manage and register modules."""
import json
import subprocess
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest

import caezen_local_config as cfg
import caezen_local_draft as draft
import caezen_local_ledger as ledger
import caezen_local_manage as manage
import caezen_local_register as register
import caezen_local_search as search
import caezen_local_tasks as tasks
from caezen_local_guard import Guard
from local_ai_fakes import FakeClaude, FakeEngine

MODELS = (("summarise", "small"), ("draft", "small"), ("search", "embed"))


@pytest.fixture
def env(short_tmp):
    root = short_tmp / "Projects"
    root.mkdir()
    (short_tmp / "data").mkdir()
    return root, short_tmp / "data"


def runtime(fake, roots, data, models=MODELS):
    config = cfg.LocalConfig(mode="this", engine=fake.kind, url=fake.url, models=models)
    return tasks.Runtime(config, fake.client(), Guard(roots), data)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


@pytest.fixture
def repo(env):
    root, _ = env
    r = root / "repo"
    r.mkdir()
    git(r, "init", "-q")
    (r / "a.txt").write_text("one\n")
    git(r, "add", ".")
    git(r, "commit", "-qm", "first")
    return r


# ---- draft

def test_draft_uses_the_staged_diff_and_drops_secret_files(env, repo):
    root, data = env
    (repo / "a.txt").write_text("one\ntwo\n")
    (repo / ".env").write_text("TOKEN=abc123\n")
    git(repo, "add", ".")
    (repo / "a.txt").write_text("one\ntwo\nunstaged\n")
    with FakeEngine(replies=["Add two"]) as fake:
        out = draft.draft(runtime(fake, [root], data), str(repo), "commit")
    sent = fake.requests[-1]["body"]["messages"][1]["content"]
    assert out == "Add two" and "+two" in sent and "unstaged" not in sent and "abc123" not in sent and ".env" not in sent


def test_draft_falls_back_to_unstaged_and_handles_no_changes(env, repo):
    root, data = env
    with FakeEngine(replies=["x"]) as fake:
        rt = runtime(fake, [root], data)
        with pytest.raises(tasks.TaskError, match="no changes"):
            draft.draft(rt, str(repo), "pr")
        (repo / "a.txt").write_text("one\nthree\n")
        draft.draft(rt, str(repo), "changelog")
    assert "+three" in fake.requests[-1]["body"]["messages"][1]["content"]
    assert "changelog entry" in fake.requests[-1]["body"]["messages"][1]["content"]


def test_draft_from_a_diff_file_and_bad_kind(env):
    root, data = env
    (root / "x.diff").write_text("diff --git a/f.py b/f.py\n+print(1)\n")
    with FakeEngine(replies=["msg"]) as fake:
        rt = runtime(fake, [root], data)
        assert draft.draft(rt, str(root / "x.diff")) == "msg"
        with pytest.raises(tasks.TaskError, match="kind"):
            draft.draft(rt, str(root / "x.diff"), "poem")


def test_draft_long_diff_is_cut_and_says_so(env):
    root, data = env
    (root / "x.diff").write_text("diff --git a/f.py b/f.py\n" + "+line\n" * 20000)
    with FakeEngine(replies=["msg"]) as fake:
        out = draft.draft(runtime(fake, [root], data), str(root / "x.diff"))
    assert "only the start was read" in out and len(fake.requests[-1]["body"]["messages"][1]["content"]) < 13000


def test_draft_refuses_outside_roots_and_not_a_repo(env, short_tmp):
    root, data = env
    (short_tmp / "plain").mkdir()
    (root / "plain").mkdir()
    with FakeEngine() as fake:
        rt = runtime(fake, [root], data)
        with pytest.raises(Exception, match="outside"):
            draft.draft(rt, str(short_tmp / "plain"))
        with pytest.raises(tasks.TaskError, match="git could not"):
            draft.draft(rt, str(root / "plain"))


# ---- search

@pytest.fixture
def notes(short_tmp):
    home = short_tmp / "home"
    mem = home / ".claude" / "projects" / "p1" / "memory"
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("# index\n")
    (mem / "garden.md").write_text("---\nname: garden\ndescription: how the garden is laid out\n---\ngarden garden alpha\n")
    (mem / "invoice.md").write_text("---\nname: invoice\ndescription: invoice rules\n---\ninvoice invoice server\n")
    (mem / "secrets-policy.md").write_text("garden")
    return home, mem


def test_search_ranks_notes_and_skips_index_and_refused(env, notes):
    root, data = env
    home, mem = notes
    with FakeEngine() as fake:
        rt = runtime(fake, [mem], data)
        out = search.search(rt, "garden", home)
    lines = out.splitlines()
    assert "(of 3)" in out  # MEMORY.md is not searched; the refused note is counted but never embedded
    assert lines[1].endswith("garden.md") and "how the garden is laid out" in lines[2]
    assert "MEMORY.md" not in out and "secrets-policy" not in out


def test_search_index_refreshes_only_changed_notes(env, notes):
    root, data = env
    home, mem = notes
    with FakeEngine() as fake:
        rt = runtime(fake, [mem], data)
        search.search(rt, "garden", home)
        embeds = lambda: [r for r in fake.requests if r["path"] == "/api/embed"]
        first = embeds()
        assert len(first) == 2 and len(first[0]["body"]["input"]) == 2  # notes batch, then the query
        search.search(rt, "invoice", home)
        assert len(embeds()) == 3  # only the query again: nothing changed
        (mem / "invoice.md").write_text("---\ndescription: holiday plans\n---\nholiday holiday\n")
        search.search(rt, "holiday", home)
        again = embeds()[3:]
        assert len(again[0]["body"]["input"]) == 1 and "holiday" in again[0]["body"]["input"][0]
        assert "invoice.md" in search.search(rt, "holiday", home).splitlines()[1]
    index = json.loads((data / "local-ai" / "search-index.json").read_text())
    assert index["model"] == "embed" and len(index["notes"]) == 2


def test_search_rebuilds_when_model_changes_and_drops_deleted_notes(env, notes):
    root, data = env
    home, mem = notes
    with FakeEngine(models=("embed", "embed2")) as fake:
        search.search(runtime(fake, [mem], data, (("search", "embed"),)), "garden", home)
        (mem / "invoice.md").unlink()
        search.search(runtime(fake, [mem], data, (("search", "embed2"),)), "garden", home)
    batches = [len(r["body"]["input"]) for r in fake.requests if r["path"] == "/api/embed"]
    assert batches == [2, 1, 1, 1]  # second model re-embeds the one remaining note
    index = json.loads((data / "local-ai" / "search-index.json").read_text())
    assert len(index["notes"]) == 1


def test_search_errors_and_no_match(env, notes):
    root, data = env
    home, mem = notes
    with FakeEngine() as fake:
        rt = runtime(fake, [mem], data)
        with pytest.raises(tasks.TaskError, match="query"):
            search.search(rt, " ", home)
        assert "No notes match" in search.search(rt, "zebra", home)
        with pytest.raises(tasks.TaskError, match="no memory notes"):
            search.search(rt, "x", home / "nowhere")


def test_search_without_embedding_model_is_unavailable(env, notes):
    root, data = env
    home, mem = notes
    out = None
    with FakeEngine() as fake:
        out = tasks.call("local_search", "search", lambda rt: search.search(rt, "garden", home),
                         make=lambda t: runtime(fake, [mem], data, (("search", ""),)))
    assert out.startswith("unavailable: no model is chosen for search")


# ---- ledger

def test_ledger_totals_window_and_rotation(env, monkeypatch):
    _, data = env
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    ledger.record("local_summarise", "ollama", "m", 100, 20, 4000, 1500, True, data, now - timedelta(days=1))
    ledger.record("local_summarise", "ollama", "m", 50, 10, 1000, 500, False, data, now - timedelta(days=2))
    ledger.record("local_classify", "ollama", "m", 7, 3, 10, 5, True, data, now - timedelta(days=9))
    t = ledger.weekly_totals(data, now)
    assert (t["calls"], t["ok"], t["errors"], t["input_tokens"], t["output_tokens"], t["bytes_read"], t["duration_ms"]) == (2, 1, 1, 150, 30, 5000, 2000)
    assert list(t["by_tool"]) == ["local_summarise"] and t["by_tool"]["local_summarise"]["calls"] == 2
    assert ledger.totals(30, data, now)["calls"] == 3
    monkeypatch.setattr(ledger, "MAX_BYTES", 200)
    for _ in range(10):
        ledger.record("t", "e", "m", 1, 1, 1, 1, True, data, now)
    folder = ledger.ledger_file(data).parent
    assert (folder / "ledger.1.jsonl").exists() and ledger.ledger_file(data).stat().st_size < 600
    assert ledger.totals(30, data, now)["calls"] >= 3  # old and current files both count


def test_ledger_ignores_garbage_lines(env):
    _, data = env
    f = ledger.ledger_file(data)
    f.parent.mkdir(parents=True)
    f.write_text('not json\n{"t":"bad"}\n[1]\n', encoding="utf-8")
    assert ledger.weekly_totals(data)["calls"] == 0


# ---- manage

def test_manage_status_models_trial_and_pull(env):
    _, data = env
    with FakeEngine() as fake:
        config = cfg.LocalConfig(mode="this", url=fake.url, models=(("summarise", "small"), ("draft", "missing")))
        info = manage.status_info(config, fake.client(), data)
        assert info["usable"] and info["reachable"] and info["version"] == "0.0.test"
        assert info["chosen"]["summarise"]["installed"] and not info["chosen"]["draft"]["installed"]
        assert manage.list_models(config, fake.client())["models"] == ["embed:latest", "small:latest"]
        run = manage.trial_run(config, "summarise", fake.client())
        assert run["ok"] and run["input_tokens"] == 11 and run["output_tokens"] == 7
        assert not manage.trial_run(config, "extract", fake.client())["ok"]
        seen = []
        assert manage.pull_model(config, "small", lambda *a: seen.append(a), fake.client()) == {"ok": True, "error": ""}
        assert seen[-1][0] == "success"


def test_manage_unreachable_and_off_never_raise(env):
    _, data = env
    assert "switched off" in manage.status_info(cfg.LocalConfig(mode="off"), data_dir=data)["reason"]
    with FakeEngine() as fake:
        config = cfg.LocalConfig(mode="this", url=fake.url)
    assert not manage.list_models(config)["ok"]
    assert "cannot reach" in manage.status_info(config, data_dir=data)["reason"]
    assert not manage.pull_model(config, "x")["ok"]
    assert not manage.trial_run(config)["ok"]


def test_manage_refuses_public_http_address():
    config = cfg.LocalConfig(mode="other", url="http://8.8.8.8:11434")
    assert "https" in manage.status_info(config)["reason"]


def test_installed_name_matching():
    assert manage.installed("small", ["small:latest"]) and manage.installed("a:4b", ["a:4b"]) and not manage.installed("", ["x"])


# ---- register

def test_register_is_idempotent_and_unregisters():
    claude = FakeClaude()
    kw = dict(run=claude, python="C:/py/python.exe", script="C:/app/caezen_local_server.py", claude="claude")
    assert register.register(**kw) == {"ok": True, "changed": True, "error": ""}
    add = [c for c in claude.calls if c[2] == "add"][0]
    assert add[3:] == ["--scope", "user", "local-llm", "--", str(Path("C:/py/python.exe")), "C:/app/caezen_local_server.py"]
    assert register.register(**kw)["changed"] is False
    assert len([c for c in claude.calls if c[2] == "add"]) == 1
    st = register.status(**kw)
    assert (st["registered"], st["current"], st["error"]) == (True, True, "")
    assert register.register(**{**kw, "script": "D:/moved/caezen_local_server.py"})["changed"] is True  # replaces the old path
    assert any(c[2] == "remove" for c in claude.calls) and "moved" in " ".join(claude.servers["local-llm"])
    assert register.unregister(run=claude, claude="claude") == {"ok": True, "changed": True, "error": ""}
    assert register.unregister(run=claude, claude="claude")["changed"] is False
    assert register.status(**kw)["registered"] is False


def test_register_reports_failures():
    claude = FakeClaude()
    claude.fail_add = 1
    assert register.register(run=claude, claude="claude")["error"] == "boom"

    def missing(*a, **k):
        raise FileNotFoundError("claude")
    assert "could not be run" in register.register(run=missing, claude="claude")["error"]
    assert "could not be run" in register.unregister(run=missing, claude="claude")["error"]


def test_server_python_prefers_python_exe_over_pythonw(short_tmp):
    (short_tmp / "pythonw.exe").write_text("")
    assert register.server_python(short_tmp / "pythonw.exe").endswith("pythonw.exe")  # no python.exe beside it: kept
    (short_tmp / "python.exe").write_text("")
    assert register.server_python(short_tmp / "pythonw.exe").endswith("python.exe")
