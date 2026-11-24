"""Tests for the launch options on each way of starting a new chat or task: in-app tab, Windows Terminal pop-out, quick task."""
import base64

import pytest

from caezen_chat_name import ps_command
from test_caezen_app import Harness
from test_caezen_tasks import CLAUDE as TASK_CLAUDE
from test_caezen_tasks import Runner, make_api as make_task_api, project
from test_caezen_term import CLAUDE, make_api

MODES = ("manual", "acceptEdits", "plan", "auto", "bypassPermissions")
ALL = {"chat_mode": "plan", "chat_model": "opus", "chat_effort": "xhigh"}
ULTRA = {"chat_effort": "ultracode"}
ALL_ARGS = ["--permission-mode=plan", "--model=opus", "--effort=xhigh"]


def _with(api, **values):
    api._alert_settings = lambda: dict(values)


def _argv(spawner, i):
    """The argv of spawned process i without the trailing --session-id=<uuid> every in-app new chat now gets."""
    argv = spawner.procs[i].argv
    return argv[:-1] if argv[-1].startswith("--session-id=") else argv


def _script(argv):
    return base64.b64decode(argv[argv.index("-EncodedCommand") + 1]).decode("utf-16-le")


# ----- in-app tab -----


@pytest.mark.parametrize("mode", MODES)
def test_in_app_new_chat_gets_the_permission_mode(tmp_path, mode):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, chat_mode=mode)
    h.api.term_open("new", "alphaapp", "Docs")
    assert _argv(spawner, 0) == [CLAUDE, "--name=Docs", f"--permission-mode={mode}"]


def test_in_app_new_chat_gets_all_three_from_the_settings(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, **ALL)
    h.api.term_open("new", "alphaapp")
    assert _argv(spawner, 0) == [CLAUDE, *ALL_ARGS]


@pytest.mark.parametrize("value", ["claude", "dontAsk", "junk", None, 3])
def test_in_app_new_chat_adds_nothing_for_claude_or_an_invalid_value(tmp_path, value):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, chat_mode=value, chat_model=value, chat_effort=value)
    h.api.term_open("new", "alphaapp")
    assert _argv(spawner, 0) == [CLAUDE]


def test_a_resumed_or_attached_chat_never_gets_launch_options(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, **ALL)
    h.api.term_open("chat", "c2", "", {"mode": "plan", "model": "opus"})
    h.api.term_open("chat", "c1")
    for proc in spawner.procs:
        assert not any(a.startswith(("--permission-mode", "--model", "--effort")) for a in proc.argv)
    assert [row["options"] for row in h.api.term_list()["data"]] == [{}, {}]


def test_per_chat_options_override_the_settings_for_that_chat_only(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, **ALL)
    r = h.api.term_open("new", "alphaapp", "A", {"mode": "auto", "model": "claude", "effort": "low", "junk": "x"})
    assert _argv(spawner, 0) == [CLAUDE, "--name=A", "--permission-mode=auto", "--effort=low"]
    assert r["options"] == {"mode": "auto", "model": "claude", "effort": "low"}
    h.api.term_open("new", "alphaapp", "B")  # the next chat is back to the settings
    assert _argv(spawner, 1) == [CLAUDE, "--name=B", *ALL_ARGS]
    assert h.api.term_list()["data"][1]["options"] == {"mode": "plan", "model": "opus", "effort": "xhigh"}


def test_a_chat_started_without_the_dialog_records_the_effective_options(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, chat_mode="auto", chat_model="junk", chat_effort="max")
    r = h.api.term_open("new", "alphaapp")  # ask_chat_name off: nothing picked, the settings apply
    assert r["options"] == {"mode": "auto", "model": "claude", "effort": "max"}
    assert h.api.term_list()["data"][0]["options"] == r["options"]
    assert _argv(spawner, 0) == [CLAUDE, "--permission-mode=auto", "--effort=max"]
    # a pop-out or restart of that tab replays what it started with, even if the settings have changed since
    (tmp_path / "second").mkdir()
    h2 = Harness(tmp_path / "second")
    _with(h2.api, chat_mode="plan")
    h2.api.new_chat("alphaapp", "", r["options"])
    assert h2.spawned[0][0][-2:] == ["-Command", "claude --permission-mode=auto --effort=max"]


def test_the_session_remembers_its_options_for_a_later_pop_out(tmp_path):
    h, _, _ = make_api(tmp_path)
    h.api.term_open("new", "alphaapp", "A", {"model": "haiku"})
    assert h.api.term_list()["data"][0]["options"] == {"mode": "claude", "model": "haiku", "effort": "claude"}


def test_unknown_override_values_are_ignored(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, chat_model="sonnet")
    h.api.term_open("new", "alphaapp", "", {"mode": "dontAsk", "model": "gpt", "effort": ["max"]})
    h.api.term_open("new", "alphaapp", "", "not a dict")
    assert _argv(spawner, 0) == [CLAUDE, "--model=sonnet"] and _argv(spawner, 1) == [CLAUDE, "--model=sonnet"]
    assert h.api.term_list()["data"][0]["options"] == {"mode": "claude", "model": "sonnet", "effort": "claude"}


def test_ultracode_is_passed_on_the_in_app_path_and_as_a_per_chat_choice(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    _with(h.api, **ULTRA)
    h.api.term_open("new", "alphaapp")
    h.api.term_open("new", "alphaapp", "", {"effort": "ultracode"})
    assert _argv(spawner, 0) == [CLAUDE, "--effort=ultracode"] == _argv(spawner, 1)


# ----- Windows Terminal pop-out -----


def test_ps_command_adds_only_the_known_flags_as_bare_words():
    assert ps_command("", ALL_ARGS) == "claude " + " ".join(ALL_ARGS)
    assert ps_command("Docs", ["--model=opus"]) == "$n = 'Docs'; claude \"--name=$n\" --model=opus"
    assert ps_command("Docs") == "$n = 'Docs'; claude \"--name=$n\""
    assert ps_command("", ["--model=opus; calc", "--model=$(x)", "-x", "--effort=", "--name=a"]) == "claude"


@pytest.mark.parametrize("mode", MODES)
def test_popout_new_chat_launches_with_the_mode(tmp_path, mode):
    h = Harness(tmp_path)
    _with(h.api, chat_mode=mode)
    h.api.new_chat("alphaapp", "Docs")
    assert _script(h.spawned[0][0]).endswith(f'claude "--name=$n" --permission-mode={mode}')
    h.api.new_chat("alphaapp")
    assert h.spawned[1][0][-2:] == ["-Command", f"claude --permission-mode={mode}"]


def test_popout_new_chat_carries_all_three_and_the_tabs_own_options(tmp_path):
    h = Harness(tmp_path)
    _with(h.api, **ALL)
    h.api.new_chat("alphaapp")
    assert h.spawned[0][0][-2:] == ["-Command", "claude " + " ".join(ALL_ARGS)]
    h.api.new_chat("alphaapp", "", {"model": "haiku", "mode": "claude"})  # a popped-out tab keeps its own picks
    assert h.spawned[1][0][-2:] == ["-Command", "claude --model=haiku --effort=xhigh"]


@pytest.mark.parametrize("value", ["claude", "dontAsk", "junk", None])
def test_popout_new_chat_adds_nothing_for_claude_or_an_invalid_value(tmp_path, value):
    h = Harness(tmp_path)
    _with(h.api, chat_mode=value, chat_model=value, chat_effort=value)
    h.api.new_chat("alphaapp")
    assert h.spawned[0][0][-5:] == ["pwsh", "-NoLogo", "-NoExit", "-Command", "claude"]


def test_ultracode_is_passed_on_the_popout_path(tmp_path):
    h = Harness(tmp_path)
    _with(h.api, **ULTRA)
    h.api.new_chat("alphaapp")
    assert h.spawned[0][0][-2:] == ["-Command", "claude --effort=ultracode"]


# ----- quick tasks -----


def test_a_task_gets_the_launch_flags_before_the_task_and_nothing_for_claude_or_junk(tmp_path):
    cases = (({"chat_mode": "plan"}, ["--permission-mode=plan"]),
             ({"chat_mode": "bypassPermissions"}, ["--permission-mode=bypassPermissions"]),
             (ALL, ALL_ARGS), (ULTRA, ["--effort=ultracode"]),
             ({"chat_mode": "claude", "chat_model": "claude"}, []),
             ({"chat_mode": "dontAsk", "chat_effort": "huge"}, []), ({"chat_mode": None}, []), ({}, []))
    for values, extra in cases:
        runner = Runner()
        p = project(tmp_path)
        api = make_task_api(tmp_path, runner, [p])
        api._alert_settings = lambda values=values: values
        api.quick_task(p.key, "Tidy the readme")
        assert runner.calls[0][0] == [TASK_CLAUDE, "--bg", "-n", "Caezen Home: Tidy the readme", *extra, "Tidy the readme"]
