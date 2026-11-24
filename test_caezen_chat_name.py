"""Tests for naming a new chat: cleaning the name, the claude -n arguments, and the Api signatures."""
import inspect

from caezen_app import Api
from caezen_chat_name import MAX_NAME, clean_chat_name, name_args, ps_quote
from test_caezen_term import CLAUDE, make_api


def test_clean_trims_collapses_whitespace_and_strips_control_characters():
    assert clean_chat_name("  Fix   the\tpricing \n page ") == "Fix the pricing page"
    assert clean_chat_name("a\x00b\x1b[31mc\x7f") == "ab[31mc"
    assert clean_chat_name(None) == "" and clean_chat_name("   ") == "" and clean_chat_name(5) == ""


def test_clean_keeps_quotes_and_emoji_and_caps_the_length():
    assert clean_chat_name('Say "hi" it\'s 🚀') == 'Say "hi" it\'s 🚀'
    long = clean_chat_name("x" * 500)
    assert len(long) == MAX_NAME == 80
    assert clean_chat_name("word " * 40) == ("word " * 16).strip()  # trimmed again after the cut


def test_name_args_is_an_argument_list():
    assert name_args("Release notes") == ["-n", "Release notes"]
    assert name_args("  ") == [] and name_args("") == [] and name_args(None) == []


def test_ps_quote_survives_single_and_curly_quotes():
    assert ps_quote("it's") == "'it''s'"
    assert ps_quote("‘a’") == "'‘‘a’’'"


def test_term_open_new_passes_the_name_to_claude(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("new", "alphaapp", '  Tidy   "the" docs 🚀 ')
    assert result["ok"] is True and result["title"] == 'Tidy "the" docs 🚀'
    assert spawner.procs[0].argv == [CLAUDE, "-n", 'Tidy "the" docs 🚀']


def test_term_open_new_without_a_name_is_unchanged(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    for args in (("new", "alphaapp"), ("new", "alphaapp", ""), ("new", "alphaapp", "   ")):
        result = h.api.term_open(*args)
        assert result["title"] == "AlphaApp"
    assert all(p.argv == [CLAUDE] for p in spawner.procs)


def test_name_is_ignored_for_existing_chats(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    h.api.term_open("chat", "c2", "ignored")
    assert "-n" not in spawner.procs[0].argv


def test_api_signatures_stay_backward_compatible():
    for fn in (Api.term_open, Api.new_chat):
        p = inspect.signature(fn).parameters["name"]
        assert p.default == ""


def test_new_chat_pop_out_passes_the_name_quoted(tmp_path):
    h, _, _ = make_api(tmp_path)
    result = h.api.new_chat("alphaapp", "It's  a ‘test’")
    assert result["ok"] is True
    argv, _cwd = h.spawned[0]
    assert argv[-1] == "claude -n 'It''s a ‘‘test’’'"
    assert argv[argv.index("--title") + 1].startswith("It's a")
