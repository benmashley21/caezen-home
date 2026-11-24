"""Tests for caezen_launch: the --permission-mode / --model / --effort arguments, validated against the registry."""
import pytest

from caezen_launch import args_for, clean_options, launch_args


def test_launch_args_is_one_validated_item_per_flag_in_a_fixed_order():
    assert launch_args("plan", "opus", "max") == ["--permission-mode=plan", "--model=opus", "--effort=max"]
    assert launch_args(effort="xhigh") == ["--effort=xhigh"]
    assert launch_args() == [] and launch_args("claude", "claude", "claude") == []


@pytest.mark.parametrize("mode", ["manual", "acceptEdits", "plan", "auto", "bypassPermissions"])
def test_every_mode_choice_is_passed(mode):
    assert launch_args(mode) == [f"--permission-mode={mode}"]


@pytest.mark.parametrize("model", ["fable", "opus", "sonnet", "haiku"])
def test_every_model_choice_is_passed(model):
    assert launch_args(model=model) == [f"--model={model}"]


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max", "ultracode"])
def test_every_effort_choice_is_passed(effort):
    assert launch_args(effort=effort) == [f"--effort={effort}"]


@pytest.mark.parametrize("bad", ["", "dontAsk", "Plan", "plan --x", "opus;calc", None, 3, ["plan"], {"a": 1}])
def test_invalid_values_add_nothing(bad):
    assert launch_args(bad, bad, bad) == []


def test_each_flag_only_takes_its_own_choices():
    assert launch_args(mode="opus", model="plan", effort="auto") == []


def test_clean_options_keeps_only_known_names_with_valid_values():
    assert clean_options({"mode": "plan", "model": "claude", "effort": "bogus", "x": "y"}) == {"mode": "plan", "model": "claude"}
    for junk in (None, "plan", 5, [], ["mode"]):
        assert clean_options(junk) == {}


def test_effective_options_are_the_settings_with_the_chats_own_on_top_cleaned():
    from caezen_launch import effective_options
    assert effective_options({"chat_mode": "plan", "chat_model": "junk"}, {"effort": "max", "mode": "dontAsk"}) == {
        "mode": "plan", "model": "claude", "effort": "max"}
    assert effective_options(None) == {"mode": "claude", "model": "claude", "effort": "claude"}


def test_args_for_layers_the_chats_options_over_the_settings():
    settings = {"chat_mode": "plan", "chat_model": "opus", "chat_effort": "low"}
    assert args_for(settings) == ["--permission-mode=plan", "--model=opus", "--effort=low"]
    assert args_for(settings, {"model": "claude", "effort": "max"}) == ["--permission-mode=plan", "--effort=max"]
    assert args_for(settings, {"mode": "dontAsk"}) == ["--permission-mode=plan", "--model=opus", "--effort=low"]
    assert args_for(None) == [] and args_for("x", None) == []
