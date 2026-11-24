"""Tests for naming a new chat: cleaning the name, the claude -n arguments, and the Api signatures."""
import base64
import inspect
import re

import pytest

from caezen_app import Api
from caezen_chat_name import MAX_NAME, clean_chat_name, cmd_safe, name_args, ps_quote
from test_caezen_term import CLAUDE, make_api


def test_clean_trims_collapses_whitespace_and_strips_control_characters():
    assert clean_chat_name("  Fix   the\tpricing \n page ") == "Fix the pricing page"
    assert clean_chat_name("a\x00b\x1b[31mc\x7f") == "ab[31mc"
    assert clean_chat_name("a‮bc​d⁦e﻿") == "abcde"  # bidi overrides and zero-width characters
    assert clean_chat_name(None) == "" and clean_chat_name("   ") == "" and clean_chat_name(5) == ""


def test_clean_keeps_quotes_and_emoji_and_caps_the_length():
    assert clean_chat_name('Say "hi" it\'s 🚀') == 'Say "hi" it\'s 🚀'
    long = clean_chat_name("x" * 500)
    assert len(long) == MAX_NAME == 80
    assert clean_chat_name("word " * 40) == ("word " * 16).strip()  # trimmed again after the cut


def test_name_args_is_an_argument_list():
    assert name_args("Release notes") == ["--name=Release notes"]
    assert name_args("-foo") == ["--name=-foo"]  # one argv item, so a leading dash is never read as an option
    assert name_args("  ") == [] and name_args("") == [] and name_args(None) == []


def test_ps_quote_survives_single_and_curly_quotes():
    assert ps_quote("it's") == "'it''s'"
    assert ps_quote("‘a’") == "'‘‘a’’'"


def test_term_open_new_passes_the_name_to_claude(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    result = h.api.term_open("new", "alphaapp", '  Tidy   "the" docs 🚀 ')
    assert result["ok"] is True and result["title"] == 'Tidy "the" docs 🚀'
    assert spawner.procs[0].argv == [CLAUDE, '--name=Tidy "the" docs 🚀', f"--session-id={result['chat_id']}"]


def test_term_open_new_without_a_name_is_unchanged(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    for args in (("new", "alphaapp"), ("new", "alphaapp", ""), ("new", "alphaapp", "   ")):
        result = h.api.term_open(*args)
        assert result["title"] == "AlphaApp"
    ids = [x["chat_id"] for x in h.api.term_list()["data"]]
    assert len(spawner.procs) == len(ids) == 3  # zip would pass on two empty lists
    assert [p.argv for p in spawner.procs] == [[CLAUDE, f"--session-id={r}"] for r in ids]


def test_name_is_ignored_for_existing_chats(tmp_path):
    h, spawner, _ = make_api(tmp_path)
    h.api.term_open("chat", "c2", "ignored")
    assert not any(a.startswith("--name") for a in spawner.procs[0].argv)


def test_api_signatures_stay_backward_compatible():
    for fn in (Api.term_open, Api.new_chat):
        p = inspect.signature(fn).parameters["name"]
        assert p.default == ""


def test_new_chat_pop_out_passes_the_name_quoted(tmp_path):
    h, _, _ = make_api(tmp_path)
    result = h.api.new_chat("alphaapp", "It's  a ‘test’")
    assert result["ok"] is True
    argv, _cwd = h.spawned[0]
    assert argv[argv.index("--title") + 1].startswith("It's a")
    assert argv[-3:-1] == ["-NoExit", "-EncodedCommand"]
    assert decode(argv[-1]) == "$n = 'It''s a ‘‘test’’'; claude \"--name=$n\""


def decode(b64: str) -> str:
    return base64.b64decode(b64).decode("utf-16-le")


@pytest.mark.parametrize("name", ["x ; y", 'a "b" c', 'a\\"b', "$(calc)", "party 🚀", "-foo"])
def test_pop_out_wt_command_line_has_no_raw_name_characters(tmp_path, name):
    h, _, _ = make_api(tmp_path)
    assert h.api.new_chat("alphaapp", name)["ok"] is True
    argv, _cwd = h.spawned[0]
    tail = argv[argv.index("-d") + 2:]
    assert tail[:3] == ["pwsh", "-NoLogo", "-NoExit"] and tail[3] == "-EncodedCommand"
    assert re.fullmatch(r"[A-Za-z0-9+/=]+", tail[4]), "the only thing after pwsh is base64"
    assert decode(tail[4]) == f"$n = {ps_quote(cmd_safe(clean_chat_name(name)))}; claude \"--name=$n\""
    assert not any(c in " ".join(tail) for c in ';"$')


def test_pop_out_without_a_name_is_plain_claude(tmp_path):
    h, _, _ = make_api(tmp_path)
    h.api.new_chat("alphaapp")
    assert h.spawned[0][0][-1] == "claude"


def test_in_app_name_for_a_cmd_shim_loses_cmd_significant_characters(tmp_path):
    shim = r"C:\npm\claude.cmd"
    h, spawner, _ = make_api(tmp_path)
    h.api._claude_path = shim
    result = h.api.term_open("new", "alphaapp", 'a%PATH% ^ & | < > "b" c')
    assert spawner.procs[0].argv == [shim, "--name=aPATH b c", f"--session-id={result['chat_id']}"]
    assert result["title"] == "aPATH b c"


def test_pop_out_name_loses_cmd_significant_characters_and_the_title_matches(tmp_path):
    h, _, _ = make_api(tmp_path)
    h.api.new_chat("alphaapp", 'q " & echo PWNED2 %USERNAME% ^ | < >')
    argv, _cwd = h.spawned[0]
    assert argv[argv.index("--title") + 1] == "q echo PWNED2 USERNAME"
    assert decode(argv[-1]) == "$n = 'q echo PWNED2 USERNAME'; claude \"--name=$n\""


def test_term_open_returns_the_name_actually_used_and_lists_it(tmp_path):
    shim = r"C:\npm\claude.cmd"
    h, _, _ = make_api(tmp_path)
    h.api._claude_path = shim
    named = h.api.term_open("new", "alphaapp", "a & b")
    plain = h.api.term_open("new", "alphaapp", "")
    assert named["name"] == "a b" and plain["name"] == ""
    rows = {r["session_id"]: r["name"] for r in h.api.term_list()["data"]}
    assert rows == {named["session_id"]: "a b", plain["session_id"]: ""}


def test_a_name_equal_to_the_project_name_is_still_a_name(tmp_path):
    h, _, _ = make_api(tmp_path)
    r = h.api.term_open("new", "alphaapp", "AlphaApp")
    assert r["name"] == "AlphaApp"
