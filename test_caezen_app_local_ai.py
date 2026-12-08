"""Tests for the Local AI settings and the setup wizard's bridge methods (caezen_app_local_ai), with a fake model
server and a fake `claude`: no real network, winget or claude."""
import json
import subprocess

import pytest

import caezen_app_local_ai as lai
import caezen_local_config as cfg
import caezen_settings as cs
from caezen_alerts import load_settings, save_settings
from caezen_app import Api
from caezen_data import Snapshot
from local_ai_fakes import FakeClaude, FakeEngine
from test_caezen_app_alerts import Live, Toasts, listing

SECRET = "invented-test-token-0000"


@pytest.fixture
def made(tmp_path, monkeypatch):
    claude = FakeClaude()
    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, jobs={}, errors=[]), projects_loader=lambda: [], claude_run=claude)
    api._start_alerts(Toasts(), load_live=Live(listing()), settings_path=tmp_path / "settings.json", start=False)
    stored = {"token": ""}
    monkeypatch.setattr(cfg, "set_token", lambda token: stored.update(token=token.strip()))
    monkeypatch.setattr(cfg, "get_token", lambda *a, **k: stored["token"])
    api.claude, api.stored, api.path = claude, stored, tmp_path / "settings.json"
    return api


def finish(api):
    api._lai_thread.join(10)
    return api.local_ai_job()["job"]


def point_at(api, server, models=None):
    values = {"local_ai_mode": "this", "local_ai_engine": server.kind, "local_ai_url": server.url}
    values.update(models or {})
    assert api.local_ai_save(values)["ok"]


# ----- the registry -----

def test_local_ai_defaults_and_section():
    assert [e["key"] for e in cs.SETTINGS if e["section"] == "Local AI"] == lai.KEYS
    d = cs.DEFAULT_SETTINGS
    assert (d["local_ai_mode"], d["local_ai_engine"], d["local_ai_url"]) == ("off", "ollama", "")
    assert all(d["local_ai_model_" + t] == "" for t in cfg.TASKS)


def test_local_ai_values_round_trip_and_survive_saving_another_setting(tmp_path):
    path = tmp_path / "s.json"
    save_settings(path, {"local_ai_mode": "other", "local_ai_engine": "openai", "local_ai_url": "http://10.0.0.5:1234",
                         "local_ai_model_summarise": "qwen3:8b", "local_ai_model_search": "nomic-embed-text"})
    got = load_settings(path)
    assert got["local_ai_mode"] == "other" and got["local_ai_url"] == "http://10.0.0.5:1234" and got["local_ai_model_summarise"] == "qwen3:8b"
    save_settings(path, {**got, "theme": "dark"})  # saving any other setting must not drop them
    again = load_settings(path)
    assert again["theme"] == "dark"
    assert {k: v for k, v in again.items() if k.startswith("local_ai_")} == {k: v for k, v in got.items() if k.startswith("local_ai_")}
    assert json.loads(path.read_text())["local_ai_model_search"] == "nomic-embed-text"
    assert cfg.load_config(path, environ={}).model("summarise") == "qwen3:8b"  # the MCP server reads the same keys


def test_set_setting_keeps_local_ai_values_when_another_setting_is_saved(made):
    assert made.local_ai_save({"local_ai_model_extract": "qwen3:4b"})["ok"]
    assert made.set_setting("theme", "dark")["ok"]
    assert made.local_ai_state()["models"]["extract"] == "qwen3:4b"


def test_the_page_layout_carries_the_local_ai_values():
    layout = cs.page_layout(cs.DEFAULT_SETTINGS)
    sec = next(s for s in layout["sections"] if s["name"] == "Local AI")
    assert {e["key"]: e["value"] for e in sec["entries"]}["local_ai_mode"] == "off"


@pytest.mark.parametrize("name", ["qwen3:8b", "library/qwen3:8b", "nomic-embed-text", "a" * 100, ""])
def test_model_names_that_are_accepted(name):
    assert cs.check("local_ai_model_draft", name) == ""


@pytest.mark.parametrize("name", ["bad name", "-lead", "a" * 101, "x;rm", "a\nb", "<b>", 7, None])
def test_model_names_that_are_refused(name):
    assert cs.check("local_ai_model_draft", name)


def test_an_address_is_checked_with_check_address():
    assert cs.check("local_ai_url", "") == ""
    assert cs.check("local_ai_url", "http://192.168.1.20:11434") == ""
    assert cs.check("local_ai_url", "https://example.com") == ""
    for bad in ("ftp://x", "http://user:pw@127.0.0.1", "http://8.8.8.8", "not a url", 3):
        assert cs.check("local_ai_url", bad), bad
    assert cs.check("local_ai_url", "http://8.8.8.8") == cfg.check_address("http://8.8.8.8")[1]


def test_choices_for_mode_and_engine_are_validated():
    assert cs.check("local_ai_mode", "other") == "" and cs.check("local_ai_mode", "sideways")
    assert cs.check("local_ai_engine", "openai") == "" and cs.check("local_ai_engine", "x")


# ----- saving -----

def test_save_validates_everything_first_and_saves_nothing_when_one_is_refused(made):
    r = made.local_ai_save({"local_ai_mode": "this", "local_ai_model_draft": "bad name"})
    assert not r["ok"] and r["key"] == "local_ai_model_draft"
    assert made.local_ai_state()["mode"] == "off"
    r = made.local_ai_save({"local_ai_url": "http://8.8.8.8"})
    assert not r["ok"] and "https" in r["message"]
    assert not made.local_ai_save({"theme": "dark"})["ok"]  # only Local AI keys here
    assert not made.local_ai_save({})["ok"] and not made.local_ai_save("x")["ok"]


def test_save_trims_and_returns_the_state(made):
    r = made.local_ai_save({"local_ai_mode": "other", "local_ai_url": " http://192.168.0.9:11434 ", "local_ai_model_draft": " qwen3:4b "})
    assert r["ok"] and r["message"] == "Saved" and r["mode"] == "other"
    assert r["url"] == "http://192.168.0.9:11434" and r["models"]["draft"] == "qwen3:4b"
    assert made.set_setting("local_ai_model_extract", "  qwen3:8b ")["value"] == "qwen3:8b"
    assert not made.set_setting("local_ai_url", "http://8.8.8.8")["ok"]


def test_the_address_is_shown_without_a_password_and_in_a_variant_window_it_cannot_change(made):
    made.local_ai_save({"local_ai_mode": "other", "local_ai_url": "http://192.168.0.9:11434"})
    assert made.local_ai_state()["address"] == "http://192.168.0.9:11434"
    made._variant = "test"
    assert not made.local_ai_save({"local_ai_mode": "off"})["ok"]


# ----- reading touches nothing -----

def test_state_runs_nothing_and_touches_no_network(made, monkeypatch):
    save_settings(made.path, {"local_ai_mode": "other", "local_ai_url": "http://nas.lan:11434"})  # a name: a lookup if one were done
    assert made.local_ai_state()["address"] == "http://nas.lan:11434"

    def boom(*a, **k):
        raise AssertionError("must not run")
    # the real lookup is bound as a default argument when these are defined, so patching socket would not reach it
    monkeypatch.setattr(cfg.check_address, "__defaults__", (boom,))
    monkeypatch.setattr(cfg.problem, "__defaults__", (boom,))
    monkeypatch.setattr(lai.subprocess, "run", boom)
    made._claude_run = boom
    state = made.local_ai_state()
    assert state["ok"] and state["registered"] is None and state["problem"] == "" and made.claude.calls == []
    save_settings(made.path, {"local_ai_mode": "other", "local_ai_url": ""})
    assert made.local_ai_state()["problem"] == "No address for the other computer has been set."
    save_settings(made.path, {"local_ai_mode": "off"})
    assert made.local_ai_state()["problem"] == ""


# ----- the token -----

def test_the_token_is_stored_once_and_never_comes_back(made, tmp_path, caplog):
    r = made.local_ai_set_token(SECRET)
    assert r == {"ok": True, "message": "A token is saved", "token_saved": True}
    assert made.stored["token"] == SECRET
    everything = json.dumps([r, made.local_ai_state(), made.local_ai_job(), made.settings_page()]) + caplog.text
    assert SECRET not in everything
    made.local_ai_save({"local_ai_mode": "off"})
    assert SECRET not in made.path.read_text()
    assert made.local_ai_state()["token_saved"] is True
    r = made.local_ai_clear_token()
    assert r["ok"] and r["message"] == "No token" and made.local_ai_state()["token_saved"] is False


def test_token_refusals_and_failures(made, monkeypatch, caplog):
    assert not made.local_ai_set_token("   ")["ok"] and not made.local_ai_set_token(None)["ok"]
    assert not made.local_ai_set_token("x" * 3000)["ok"]

    def fail(token):
        raise OSError("credential store says " + token)
    monkeypatch.setattr(cfg, "set_token", fail)
    r = made.local_ai_set_token(SECRET)
    assert not r["ok"] and SECRET not in json.dumps(r) and SECRET not in caplog.text


def test_clearing_says_so_when_an_environment_token_remains(made, monkeypatch):
    monkeypatch.setattr(cfg, "get_token", lambda *a, **k: "from-environment")
    r = made.local_ai_clear_token()
    assert r["ok"] and r["token_saved"] is True and "CAEZEN_LOCAL_AI_TOKEN" in r["message"]


# ----- detect, trial, pull -----

def test_detect_finds_a_server_and_lists_its_models(made):
    with FakeEngine("ollama", models=("small:latest", "embed:latest")) as server:
        point_at(made, server, {"local_ai_model_summarise": "small"})
        assert made.local_ai_detect()["ok"]
        job = finish(made)
    assert job["state"] == "done" and job["kind"] == "detect"
    status = job["result"]["status"]
    assert status["reachable"] and status["models_installed"] == ["embed:latest", "small:latest"] and status["usable"]


def test_detect_reports_nothing_found_without_raising(made):
    made.local_ai_save({"local_ai_mode": "other", "local_ai_url": "http://127.0.0.1:9"})
    made.local_ai_detect()
    status = finish(made)["result"]["status"]
    assert not status["reachable"] and status["reason"]


def first_row(api):
    """Runs the test of every chosen job and returns the first job's row."""
    assert api.local_ai_test_all()["ok"]
    return finish(api)["result"]["rows"][0]


def test_trial_run_reports_speed_and_a_sample(made):
    with FakeEngine(replies=lambda s, u, j: "<b>I am working</b>") as server:
        point_at(made, server, {"local_ai_model_summarise": "small:latest"})
        r = first_row(made)
    assert r["ok"] and r["reply"] == "<b>I am working</b>" and r["output_tokens"] == 7 and "advice" in r and r["task"] == "summarise"


def test_trial_run_failures(made):
    made.local_ai_save({"local_ai_mode": "this"})
    made.local_ai_test_all()
    assert finish(made)["result"]["error"] == "No model is chosen yet."
    with FakeEngine() as server:
        server.fail_with = (500, {"error": "boom"})
        point_at(made, server, {"local_ai_model_summarise": "small:latest"})
        r = first_row(made)
        assert not r["ok"] and r["error"] and r["verdict"] is None and r["advice"] == []


def test_pull_reports_progress_and_finishes(made):
    with FakeEngine() as server:
        point_at(made, server)
        assert made.local_ai_pull("qwen3:4b")["ok"]
        job = finish(made)
    assert job["state"] == "done" and job["result"] == {"ok": True, "error": "", "model": "qwen3:4b"}
    assert job["progress"]["status"] == "success"
    assert any(r["path"] == "/api/pull" and r["body"]["model"] == "qwen3:4b" for r in server.requests)


def test_pull_refuses_bad_names_and_other_engines(made):
    with FakeEngine("openai") as server:
        point_at(made, server)
        assert "Only Ollama" in made.local_ai_pull("qwen3:4b")["message"]
    assert not made.local_ai_pull("bad name")["ok"] and not made.local_ai_pull("")["ok"] and not made.local_ai_pull(None)["ok"]


def test_pull_can_be_cancelled(made):
    with FakeEngine() as server:
        server.pull_lines = [{"status": "pulling", "total": 100, "completed": 1}] * 3 + [{"status": "success"}]
        point_at(made, server)
        started = made._lai_start

        def cancelled_first(kind, work, outside=False):  # cancel as soon as the job exists, before its first update
            def held(job):
                job["cancel"].set()
                return work(job)
            return started(kind, held, outside)
        made._lai_start = cancelled_first
        made.local_ai_pull("qwen3:4b")
        job = finish(made)
    assert job["state"] == "cancelled" and not job["result"]["ok"]
    assert made.local_ai_cancel()["ok"] is False  # nothing left to cancel


def test_pull_failure_is_shown(made):
    with FakeEngine() as server:
        server.fail_with = (404, {"error": "nope"})
        point_at(made, server)
        made.local_ai_pull("qwen3:4b")
        assert not finish(made)["result"]["ok"]


def test_only_one_step_runs_at_a_time(made):
    import threading
    release = threading.Event()
    assert made._lai_start("detect", lambda job: release.wait(5) and {"ok": True})["ok"]
    r = made.local_ai_register()
    assert not r["ok"] and "still running" in r["message"]
    release.set()
    assert finish(made)["state"] == "done"


def test_a_crashing_step_is_reported_not_raised(made):
    made._lai_start("detect", lambda job: 1 / 0)
    job = finish(made)
    assert job["state"] == "done" and not job["result"]["ok"] and "division" not in json.dumps(job)


# ----- winget -----

def test_winget_runs_only_when_asked_and_with_fixed_arguments(made, monkeypatch):
    calls = []
    monkeypatch.setattr(lai.sys, "platform", "win32")
    made._lai_winget = lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "ok", "")
    made.local_ai_state()
    made.local_ai_save({"local_ai_mode": "this"})
    made.local_ai_detect()
    finish(made)
    assert calls == []
    assert made.local_ai_install_ollama()["ok"]
    job = finish(made)
    assert job["result"]["ok"] and calls == [["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements", "--accept-source-agreements"]]


def test_winget_failures(made, monkeypatch):
    monkeypatch.setattr(lai.sys, "platform", "win32")

    def missing(cmd, **kw):
        raise FileNotFoundError()
    made._lai_winget = missing
    made.local_ai_install_ollama()
    assert "ollama.com/download" in finish(made)["result"]["error"]
    made._lai_winget = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "no network")
    made.local_ai_install_ollama()
    assert "no network" in finish(made)["result"]["error"]

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    made._lai_winget = slow
    made.local_ai_install_ollama()
    assert "too long" in finish(made)["result"]["error"]


def test_winget_is_not_run_off_windows(made, monkeypatch):
    monkeypatch.setattr(lai.sys, "platform", "linux")
    made._lai_winget = lambda *a, **k: pytest.fail("winget must not run")
    r = made.local_ai_install_ollama()
    assert not r["ok"] and "ollama.com/download" in r["message"]
    assert made.local_ai_state()["windows"] is False


# ----- registering -----

def test_register_check_and_unregister(made):
    made.local_ai_check_registration()
    job = finish(made)
    assert job["result"]["ok"] and job["result"]["registered"] is False and made.local_ai_state()["registered"] is False
    made.local_ai_register()
    job = finish(made)
    assert job["result"]["ok"] and job["result"]["changed"] and "output" not in job["result"]
    assert "local-llm" in made.claude.servers and made.local_ai_state()["registered"] is True
    made.local_ai_unregister()
    assert finish(made)["result"]["changed"] and made.local_ai_state()["registered"] is False


def test_register_fails_loudly_when_claude_is_missing_or_refuses(made):
    def missing(cmd, **kw):
        raise FileNotFoundError("claude")
    made._claude_run = missing
    made.local_ai_register()
    job = finish(made)
    assert not job["result"]["ok"] and "could not be run" in job["result"]["error"] and made.local_ai_state()["registered"] is None
    made._claude_run = made.claude
    made.claude.fail_add = 1
    made.local_ai_register()
    assert not finish(made)["result"]["ok"] and made.local_ai_state()["registered"] is None


def test_turn_off_sets_mode_off_and_unregisters(made):
    made.local_ai_save({"local_ai_mode": "this"})
    made.local_ai_register()
    finish(made)
    r = made.local_ai_turn_off()
    assert r["ok"] and r["started"]
    assert finish(made)["result"]["changed"] and made.claude.servers == {}
    assert made.local_ai_state()["mode"] == "off" and made.local_ai_state()["registered"] is False


def test_turn_off_while_busy_still_turns_the_mode_off_and_says_so(made):
    import threading
    release = threading.Event()
    made.local_ai_save({"local_ai_mode": "this"})
    made._lai_start("detect", lambda job: release.wait(5) and {"ok": True})
    r = made.local_ai_turn_off()
    assert r["ok"] and not r["started"] and "still registered" in r["message"]
    assert made.local_ai_state()["mode"] == "off"
    release.set()
    finish(made)


def test_job_before_any_is_none(made):
    assert made.local_ai_job() == {"ok": True, "job": None}


# ----- review fixes -----

def test_a_too_long_address_is_refused_not_silently_dropped(made):
    long = "https://example.com/" + "a" * 490
    r = made.local_ai_save({"local_ai_mode": "other", "local_ai_url": long})
    assert not r["ok"] and "too long" in r["message"]
    assert made.local_ai_state()["mode"] == "off"
    assert not made.set_setting("local_ai_url", long)["ok"]


def test_the_generic_save_path_checks_addresses_and_names_too(made):
    assert not made.set_alert_settings({"local_ai_url": "http://8.8.8.8:11434"})["ok"]
    assert made.local_ai_state()["url"] == ""
    assert not made.set_alert_settings({"local_ai_model_draft": "bad name"})["ok"]
    assert made.set_alert_settings({"local_ai_url": "http://192.168.1.5:11434"})["ok"]
    assert made.local_ai_state()["url"] == "http://192.168.1.5:11434"


def test_another_computer_needs_an_address(made):
    r = made.local_ai_save({"local_ai_mode": "other"})
    assert not r["ok"] and r["key"] == "local_ai_url"
    assert made.local_ai_save({"local_ai_mode": "other", "local_ai_url": "  "})["ok"] is False
    assert made.local_ai_save({"local_ai_mode": "other", "local_ai_url": "http://10.0.0.2:11434"})["ok"]
    assert not made.local_ai_save({"local_ai_url": ""})["ok"]  # clearing it while in other mode


def test_a_variant_window_cannot_change_anything_outside_the_settings_it_may_not_own(made, monkeypatch):
    monkeypatch.setattr(lai.sys, "platform", "win32")
    made._variant = "test"
    made._lai_winget = lambda *a, **k: pytest.fail("winget must not run")
    for r in (made.local_ai_set_token(SECRET), made.local_ai_clear_token(), made.local_ai_install_ollama(), made.local_ai_register(),
              made.local_ai_unregister(), made.local_ai_pull("qwen3:4b"), made.local_ai_turn_off()):
        assert not r["ok"] and r["message"] == lai.VARIANT_REASON
    assert made.stored["token"] == "" and made.claude.calls == []
    assert made.local_ai_state()["ok"]  # reading is fine


def test_a_thread_that_cannot_start_ends_the_job_failed(made, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(lai.threading, "Thread", broken)
    assert made.local_ai_detect()["ok"]
    job = made.local_ai_job()["job"]
    assert job["state"] == "done" and not job["result"]["ok"]


def test_a_failed_install_says_ollama_may_still_have_been_installed(made, monkeypatch):
    monkeypatch.setattr(lai.sys, "platform", "win32")
    made._lai_winget = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 5, "", "")
    made.local_ai_install_ollama()
    assert "Check again" in finish(made)["result"]["error"]


def test_the_state_tells_a_variant_window_why_it_is_read_only(made):
    assert made.local_ai_state()["variant_reason"] == ""
    made._variant = "test"
    assert made.local_ai_state()["variant_reason"] == lai.VARIANT_REASON
