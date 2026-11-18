"""Tests for caezen_agent_file: rewriting an agent's frontmatter. Only name, description, tools, model and effort
change; other keys, their order and the body are kept as they were.
"""
import pytest

from caezen_agents import parse_frontmatter, scan_agents
from caezen_agent_file import agent_text, yaml_value

ORIGINAL = """---
name: debugger
description: Finds the root cause.
model: sonnet
effort: high
color: red
memory: project
hooks:
  PreToolUse:
    - matcher: Bash
---

You find the root cause before anyone changes code.
"""


def _fields(text):
    fields, extra, body = parse_frontmatter(text)
    return fields, extra, body


@pytest.mark.parametrize("text, plain", [
    ("scout", True),
    ("Read, Grep, Bash(npm install *)", True),
    ("Finds the root cause.", True),
    ("Use when: a bug survives", False),  # a colon-space would read as a mapping
    ("a # comment", False),
    ("yes", False),  # YAML reads it as a boolean
    ("3d-viewer", False),  # starts like a number
    ("*star", False),
    ("Claude's helper", False),  # apostrophes are quoted to keep it simple
    ("", False),
])
def test_yaml_value_is_plain_only_when_it_reads_back_unchanged(text, plain):
    value = yaml_value(text)

    assert (value == text) is plain
    assert value.startswith('"') or plain


def test_yaml_value_quotes_escape_quotes_and_backslashes_and_keep_unicode():
    value = yaml_value('He said "hi" \\ and — left')  # the text has one backslash

    assert value == '"He said \\"hi\\" \\\\ and — left"'  # each backslash and quote is escaped


def test_new_file_has_fields_in_order_then_body_and_no_bom():
    text = agent_text({"name": "scout", "description": "Finds things.", "tools": ["Read", "Grep"],
                       "model": "haiku", "effort": "low"}, "Return file:line findings.")

    assert text == ("---\nname: scout\ndescription: Finds things.\ntools: Read, Grep\nmodel: haiku\neffort: low\n"
                    "---\n\nReturn file:line findings.\n")


def test_new_file_leaves_out_empty_optional_fields():
    text = agent_text({"name": "scout", "description": "Finds things.", "tools": None, "model": None,
                       "effort": None}, "Body.")

    assert text == "---\nname: scout\ndescription: Finds things.\n---\n\nBody.\n"


def test_round_trip_keeps_unknown_keys_their_order_and_the_body():
    text = agent_text({"name": "debugger", "description": "Finds the root cause.", "tools": None,
                       "model": "sonnet", "effort": "high"},
                      "You find the root cause before anyone changes code.", original=ORIGINAL)

    assert text == ORIGINAL


def test_editing_the_description_keeps_colour_memory_and_the_hooks_block():
    text = agent_text({"name": "debugger", "description": "Use when: a bug survives one fix.", "tools": None,
                       "model": "sonnet", "effort": "high"}, "Body.", original=ORIGINAL)

    fields, extra, body = _fields(text)
    assert fields["description"] == "Use when: a bug survives one fix."
    assert fields["color"] == "red" and fields["memory"] == "project"
    assert extra["hooks"] == ["PreToolUse:", "- matcher: Bash"]
    assert list(fields)[:4] == ["name", "description", "model", "effort"]  # unknown keys keep their place
    assert body.strip() == "Body."


def test_removing_the_model_drops_its_line_and_keeps_the_rest():
    text = agent_text({"name": "debugger", "description": "Finds the root cause.", "tools": None, "model": None,
                       "effort": "high"}, "Body.", original=ORIGINAL)

    assert "model:" not in text
    assert "color: red" in text and "effort: high" in text


def test_tools_replace_a_yaml_list_and_all_tools_drops_it():
    listed = "---\nname: x\ntools:\n  - Read\n  - Bash\ncolor: blue\n---\nbody\n"

    edited = agent_text({"name": "x", "description": "d", "tools": ["Read", "Edit"], "model": None,
                         "effort": None}, "body", original=listed)
    cleared = agent_text({"name": "x", "description": "d", "tools": None, "model": None, "effort": None},
                         "body", original=listed)

    assert "tools: Read, Edit\n" in edited and "- Bash" not in edited and "color: blue" in edited
    assert "tools" not in cleared and "- Read" not in cleared and "color: blue" in cleared


def test_a_key_the_file_lacked_goes_after_the_managed_key_before_it():
    bare = "---\nname: x\ndescription: d\ncolor: blue\n---\nbody\n"

    text = agent_text({"name": "x", "description": "d", "tools": None, "model": "opus", "effort": None},
                      "body", original=bare)

    assert text == "---\nname: x\ndescription: d\nmodel: opus\ncolor: blue\n---\n\nbody\n"


def test_comments_before_the_first_key_are_kept():
    text = "---\n# kept by hand\nname: x\ndescription: d\n---\nbody\n"

    out = agent_text({"name": "x", "description": "new", "tools": None, "model": None, "effort": None},
                     "body", original=text)

    assert out.startswith("---\n# kept by hand\nname: x\ndescription: new\n")


def test_crlf_eol_is_written_when_asked(tmp_path):
    out = agent_text({"name": "x", "description": "d", "tools": None, "model": None, "effort": None},
                     "body", eol="\r\n")

    assert out == "---\r\nname: x\r\ndescription: d\r\n---\r\n\r\nbody\r\n"


def test_written_file_scans_back_as_the_same_agent(tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    (folder / "x.md").write_bytes(agent_text(
        {"name": "x", "description": "Use when: a: colon.", "tools": ["Read", "Bash(git *)"], "model": "haiku",
         "effort": "low"}, "Body text.\n\nSecond para.").encode("utf-8"))

    agent = scan_agents(folder)[0]

    assert agent["name"] == "x" and agent["description"] == "Use when: a: colon."
    assert agent["tools"] == ["Read", "Bash(git *)"] and agent["model"] == "haiku" and agent["effort"] == "low"
    assert agent["body"] == "Body text.\n\nSecond para."
