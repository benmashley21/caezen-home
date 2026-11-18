"""Tests for ui/agent-form.js: the tier rung labels and the tool list in the agent editor. The functions are pure and
run under Node, the same way test_caezen_sort.py runs ui/sort.js. Skipped when Node is not installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

FORM_JS = Path(__file__).resolve().parent / "ui" / "agent-form.js"
NODE = shutil.which("node")

CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const ctx = { window: {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const F = ctx.window.CZAgentForm;
// Arrays made inside the vm context are another realm, so compare their JSON rather than their prototypes.
const same = (got, want) => assert.strictEqual(JSON.stringify(got), JSON.stringify(want));
const LADDER = ["fable", "opus", "sonnet", "haiku"];

// rungLabel: the rung's name, then the model it resolves to with the current lead and the ladder floor
assert.strictEqual(F.rungLabel(0, LADDER, "opus"), "Same as lead (opus)");
assert.strictEqual(F.rungLabel(1, LADDER, "opus"), "1 below lead (sonnet)");
assert.strictEqual(F.rungLabel(2, LADDER, "opus"), "2 below lead (haiku)");
assert.strictEqual(F.rungLabel(3, LADDER, "opus"), "3 below lead (haiku)");  // floors at the last rung
assert.strictEqual(F.rungLabel(3, LADDER, "fable"), "3 below lead (haiku)");
assert.strictEqual(F.rungLabel(1, LADDER, "haiku"), "1 below lead (haiku)");
// a lead that is not on the ladder (or unset) has no model to name
assert.strictEqual(F.rungLabel(2, LADDER, ""), "2 below lead");
assert.strictEqual(F.rungLabel(0, [], "opus"), "Same as lead");
assert.strictEqual(F.tierModel(LADDER, "mystery", 1), null);

// toolChoices: known tools in dialog order with their state; other names the file lists come after, in file order
const choices = F.toolChoices(["Grep", "Bash(git *)", "Read", "mcp__x__y"]);
same(choices.known.map((t) => t.name), F.TOOL_NAMES);
same(choices.known.filter((t) => t.on).map((t) => t.name), ["Read", "Grep"]);
same(choices.extra, ["Bash(git *)", "mcp__x__y"]);
const none = F.toolChoices(null);
assert.strictEqual(none.known.some((t) => t.on), false);
same(none.extra, []);
same(F.READ_ONLY_TOOLS, ["Read", "Grep", "Glob", "Bash", "PowerShell"]);
console.log("ok");
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_rung_labels_and_tool_choices_behave_as_specified():
    done = subprocess.run([NODE, "-e", CASES, str(FORM_JS)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
