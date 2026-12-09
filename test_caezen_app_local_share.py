"""The Local AI sharing bridge (caezen_app_local_share): when the gatekeeper runs, the firewall rule, Ollama's start."""
import ctypes
import socket
import subprocess

import pytest

import caezen_app_local_share as ls
import caezen_local_share as share
from caezen_settings import VARIANT_REASON
from local_ai_fakes import FakeEngine
from test_caezen_app_local_ai import finish, made  # noqa: F401  (the fixture)


class Run:
    """A fake subprocess.run for netsh."""

    def __init__(self, rc=0, out=ls.RULE_NAME):
        self.rc, self.out, self.calls = rc, out, []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, self.rc, self.out, "")


@pytest.fixture
def api(made):  # noqa: F811
    made._lshare = share.Sharer(host="127.0.0.1", port=0)
    made._lshare_run = Run()
    made._lshare_windows = True
    yield made
    made._lshare.stop()


@pytest.fixture
def engine():
    e = FakeEngine("ollama")
    e.thread.start()
    yield e
    e.shutdown()
    e.server_close()


def settle(api):
    if api._lshare_thread is not None:
        api._lshare_thread.join(10)


def turn_on(api, engine):
    assert api.local_ai_save({"local_ai_mode": "this", "local_ai_engine": "ollama", "local_ai_url": engine.url, "local_ai_share": True})["ok"]
    settle(api)


def installed_ollama(tmp_path, monkeypatch):
    exe = tmp_path / "Programs" / "Ollama" / "ollama app.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return exe


def test_the_setting_exists_and_is_off_by_default(api):
    assert api.local_ai_state()["share"] is False
    assert api.local_ai_save({"local_ai_share": "yes"})["ok"] is False  # only a real true/false


def test_saving_the_switch_starts_and_stops_the_gatekeeper(api, engine):
    turn_on(api, engine)
    assert api._lshare.status()["running"]
    assert api.local_ai_state()["share"] is True
    assert api.local_ai_save({"local_ai_share": False})["ok"]
    settle(api)
    assert not api._lshare.status()["running"]


def test_changing_the_mode_away_from_this_computer_stops_it(api, engine):
    turn_on(api, engine)
    assert api.local_ai_save({"local_ai_mode": "other", "local_ai_url": "http://10.0.0.5:11434"})["ok"]
    settle(api)
    assert not api._lshare.status()["running"]


def test_the_switch_does_nothing_unless_the_mode_is_this_computer(api):
    assert api.local_ai_save({"local_ai_mode": "off", "local_ai_share": True})["ok"]
    settle(api)
    assert not api._lshare.status()["running"]
    assert api.local_ai_share_state()["on"] is False


def test_the_state_lists_addresses_and_the_firewall_while_sharing(api, engine, monkeypatch):
    monkeypatch.setattr(share, "addresses", lambda port=share.SHARE_PORT, **k: [{"url": f"http://192.168.1.4:{port}", "label": "Home network"}])
    turn_on(api, engine)
    s = api.local_ai_share_state()
    assert s["ok"] and s["on"] and s["running"] and s["error"] == "" and s["firewall"] == "allowed"
    assert s["addresses"] == [{"url": f"http://192.168.1.4:{s['port']}", "label": "Home network"}]
    argv, kw = api._lshare_run.calls[0]
    assert argv == ["netsh", "advfirewall", "firewall", "show", "rule", f"name={ls.RULE_NAME}"]
    assert kw["stdin"] is subprocess.DEVNULL and kw["creationflags"] == ls.caezen_data.NO_WINDOW and kw["timeout"] and kw["encoding"] == "utf-8"


def test_a_port_in_use_is_in_the_state(api, engine):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    api._lshare = share.Sharer(host="127.0.0.1", port=blocker.getsockname()[1], attempts=2, delay=0.05)
    try:
        turn_on(api, engine)
        s = api.local_ai_share_state()
        assert s["running"] is False and "already in use" in s["error"]
    finally:
        blocker.close()


@pytest.mark.parametrize("rc,out,expect", [(0, ls.RULE_NAME + "\n----", "allowed"), (1, "No rules match the specified criteria.", "missing"),
                                           (0, "something else", "unknown"), (1, ls.RULE_NAME, "unknown")])
def test_the_firewall_check_reads_netsh(api, rc, out, expect):
    api._lshare_run = Run(rc, out)
    assert api._firewall_state() == expect


def test_the_firewall_check_survives_netsh_failing(api):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("netsh", 10)
    api._lshare_run = boom
    assert api._firewall_state() == "unknown"


def test_off_windows_the_firewall_is_not_managed(api):
    api._lshare_windows = False
    assert api._firewall_state() == "not_managed"
    assert api.local_ai_share_allow_firewall()["ok"] is False


def test_variant_windows_refuse_everything(api):
    api._variant = "test"
    for call in (api.local_ai_share_state, api.local_ai_share_allow_firewall, api.local_ai_share_remove_firewall):
        r = call()
        assert r["ok"] is False and r["message"] == VARIANT_REASON
    api._share_apply()  # and a variant never starts the gatekeeper
    api._start_local_share()
    assert api._lshare.status()["running"] is False


def fake_rule(api, present):
    """netsh show rule answers from `present` (a one-item list that the fake elevated call flips)."""
    api._lshare_run = lambda argv, **k: subprocess.CompletedProcess(argv, 0 if present[0] else 1, ls.RULE_NAME if present[0] else "", "")


def test_allowing_the_firewall_runs_netsh_elevated_with_fixed_arguments(api):
    seen, present = [], [False]
    fake_rule(api, present)

    def elevate(params):
        seen.append(params)
        present[0] = True
        return "done", 0
    api._lshare_elevate = elevate
    assert api.local_ai_share_allow_firewall()["ok"]
    assert finish(api)["result"] == {"ok": True, "error": "", "firewall": "allowed"}
    assert seen == [f'advfirewall firewall add rule name="Caezen Home - Local AI sharing" dir=in action=allow protocol=TCP localport=11435 '
                    f'remoteip=localsubnet,100.64.0.0/10 profile=any']


def test_removing_the_rule_deletes_it_by_name(api):
    seen, present = [], [True]
    fake_rule(api, present)

    def elevate(params):
        seen.append(params)
        present[0] = False
        return "done", 0
    api._lshare_elevate = elevate
    api.local_ai_share_remove_firewall()
    assert finish(api)["result"]["firewall"] == "missing"
    assert seen == ['advfirewall firewall delete rule name="Caezen Home - Local AI sharing"']


@pytest.mark.parametrize("outcome,words", [(("declined", ""), "permission wasn't given"), (("timeout", ""), "in time"),
                                           (("error", "Windows error 5"), "Couldn't ask")])
def test_a_declined_or_failed_prompt_is_a_plain_message(api, outcome, words):
    api._lshare_elevate = lambda params: outcome
    api._lshare_run = Run(1, "No rules match")
    api.local_ai_share_allow_firewall()
    r = finish(api)["result"]
    assert r["ok"] is False and words in r["error"] and "Windows error" not in r["error"] and r["firewall"] == "missing"


def test_the_elevated_call_is_built_with_the_fixed_verb_file_and_hidden_window(monkeypatch):
    got = {}

    def shell(info):
        got.update(verb=info.lpVerb, file=info.lpFile, params=info.lpParameters, show=info.nShow, mask=info.fMask, size=info.cbSize)
        info.hProcess = 77
        return True
    monkeypatch.setattr(ls, "_shell_execute", shell)
    monkeypatch.setattr(ls, "_wait_and_close", lambda handle, ms: (got.update(handle=handle, ms=ms), 0)[1])
    assert ls.elevated_netsh(ls.delete_rule_params()) == ("done", 0)
    assert got["verb"] == "runas" and got["file"].lower().endswith(r"system32\netsh.exe") and got["show"] == 0
    assert got["mask"] == ls.SEE_MASK_NOCLOSEPROCESS and got["params"] == ls.delete_rule_params() and got["handle"] == 77
    assert got["ms"] == ls.NETSH_WAIT_MS and got["size"] == ctypes.sizeof(ls._ExecInfo)


def test_declining_the_windows_prompt_is_reported_as_declined(monkeypatch):
    monkeypatch.setattr(ls, "_shell_execute", lambda info: False)
    monkeypatch.setattr(ls, "_last_error", lambda: ls.ERROR_CANCELLED)
    assert ls.elevated_netsh("x") == ("declined", "")
    monkeypatch.setattr(ls, "_last_error", lambda: 5)
    assert ls.elevated_netsh("x")[0] == "error"


def test_a_netsh_that_does_not_finish_is_a_timeout(monkeypatch):
    def shell(info):
        info.hProcess = 5
        return True
    monkeypatch.setattr(ls, "_shell_execute", shell)
    monkeypatch.setattr(ls, "_wait_and_close", lambda handle, ms: None)
    assert ls.elevated_netsh("x") == ("timeout", "")


# ----- starting with the app, and Ollama -----

def test_starting_the_app_starts_the_gatekeeper_when_switched_on(api, engine):
    api.local_ai_save({"local_ai_mode": "this", "local_ai_engine": "ollama", "local_ai_url": engine.url})
    api._alerts.save({"local_ai_share": True})
    api._start_local_share()
    settle(api)
    assert api._lshare.status()["running"]
    api._stop_local_share()
    assert not api._lshare.status()["running"]


def test_ollama_is_launched_detached_only_when_it_is_down_and_installed(api, tmp_path, monkeypatch):
    exe = installed_ollama(tmp_path, monkeypatch)
    launched = []
    api._lshare_popen = lambda argv, **kw: launched.append((argv, kw))
    api.local_ai_save({"local_ai_mode": "this", "local_ai_engine": "ollama", "local_ai_url": "http://127.0.0.1:1"})  # nothing there
    assert api._start_ollama_if_down() is True
    argv, kw = launched[0]
    assert argv == [str(exe)] and kw["stdin"] is subprocess.DEVNULL and kw["stdout"] is subprocess.DEVNULL and kw["stderr"] is subprocess.DEVNULL
    assert kw["creationflags"] & ls.caezen_data.NO_WINDOW and kw["creationflags"] & subprocess.DETACHED_PROCESS and "shell" not in kw
    exe.unlink()
    assert api._start_ollama_if_down() is False and len(launched) == 1  # not installed


def test_ollama_is_left_alone_when_it_is_already_answering(api, engine, tmp_path, monkeypatch):
    installed_ollama(tmp_path, monkeypatch)
    launched = []
    api._lshare_popen = lambda argv, **kw: launched.append(argv)
    api.local_ai_save({"local_ai_mode": "this", "local_ai_engine": "ollama", "local_ai_url": engine.url})
    assert api._start_ollama_if_down() is False and launched == []


def test_a_variant_window_cannot_save_the_sharing_switch(api):
    api._variant = "test"
    r = api.local_ai_save({"local_ai_share": True})
    assert r["ok"] is False and r["message"] == VARIANT_REASON
    api._variant = ""
    assert api.local_ai_state()["share"] is False


def test_the_firewall_rule_names_no_program():
    assert "program=" not in ls.add_rule_params() and "localport=11435" in ls.add_rule_params()
