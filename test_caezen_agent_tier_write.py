"""Tests for caezen_agent_tier_write: edits to the $Roles block of set-tier.ps1. Every line outside the block must
come back byte-for-byte the same, and the block keeps its line endings and alignment.
"""
from caezen_agent_tier_write import set_role_text
from caezen_agents import parse_tier

SCRIPT = """# set-tier.ps1 header
$Ladder = @("fable", "opus", "sonnet", "haiku")
$Roles  = [ordered]@{
    "debugger"    = 1
    "implementer" = 2
    "reviewer"    = 1
    "scout"       = 3
    "test-runner" = 3
}

function Read-Text([string]$Path) { [IO.File]::ReadAllText($Path) }
"""


def _outside_block(text: str) -> tuple:
    start = text.index("$Roles")
    end = text.index("\n}", start) + 2
    return text[:start], text[end:]


def test_adding_a_role_inserts_one_aligned_line_before_the_closing_brace_and_nothing_else_moves():
    out = set_role_text(SCRIPT, old=None, new="helper", rungs=2)

    assert out == SCRIPT.replace('    "test-runner" = 3\n}',
                                 '    "test-runner" = 3\n    "helper"      = 2\n}')
    assert _outside_block(out) == _outside_block(SCRIPT)


def test_changing_rungs_touches_only_that_number():
    out = set_role_text(SCRIPT, old="scout", new="scout", rungs=1)

    assert out == SCRIPT.replace('"scout"       = 3', '"scout"       = 1')


def test_renaming_keeps_the_line_where_it_was_and_its_rungs():
    out = set_role_text(SCRIPT, old="implementer", new="builder", rungs=2)

    assert out == SCRIPT.replace('"implementer" = 2', '"builder"     = 2')


def test_renaming_while_changing_rungs_updates_both():
    out = set_role_text(SCRIPT, old="implementer", new="builder", rungs=3)

    assert '"builder"     = 3' in out and "implementer" not in out


def test_a_fixed_model_removes_the_role_line_and_leaves_the_rest_alone():
    out = set_role_text(SCRIPT, old="reviewer", new="reviewer", rungs=None)

    assert '"reviewer"' not in out
    assert out == SCRIPT.replace('    "reviewer"    = 1\n', "")


def test_deleting_an_agent_removes_its_role_line():
    out = set_role_text(SCRIPT, old="debugger", new=None, rungs=None)

    assert out == SCRIPT.replace('    "debugger"    = 1\n', "")


def test_removing_a_role_that_is_not_there_changes_nothing():
    assert set_role_text(SCRIPT, old="helper", new="helper", rungs=None) == SCRIPT


def test_a_fixed_model_with_a_renamed_orphan_line_of_the_new_name_removes_it_too():
    out = set_role_text(SCRIPT, old="scout", new="reviewer", rungs=None)

    assert '"reviewer"' not in out and '"scout"' not in out


def test_renaming_onto_a_name_that_already_has_a_role_keeps_one_line():
    out = set_role_text(SCRIPT, old="scout", new="reviewer", rungs=2)

    assert out.count('"reviewer"') == 1 and '"reviewer"    = 2' in out and '"scout"' not in out


def test_crlf_script_gets_crlf_on_the_new_line_and_keeps_every_other_byte():
    crlf = SCRIPT.replace("\n", "\r\n")

    out = set_role_text(crlf, old=None, new="helper", rungs=1)

    assert out == crlf.replace('    "test-runner" = 3\r\n}',
                               '    "test-runner" = 3\r\n    "helper"      = 1\r\n}')


def test_a_script_without_a_roles_block_is_left_as_it_is():
    plain = "$Ladder = @(\"fable\")\n"

    assert set_role_text(plain, old=None, new="helper", rungs=1) == plain


def test_a_role_added_here_is_read_back_by_parse_tier(tmp_path):
    script = tmp_path / "set-tier.ps1"
    script.write_text(set_role_text(SCRIPT, old=None, new="helper", rungs=2), encoding="utf-8", newline="")

    ladder, roles = parse_tier(script)

    assert ladder == ["fable", "opus", "sonnet", "haiku"]
    assert roles["helper"] == 2 and roles["scout"] == 3
