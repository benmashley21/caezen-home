"""Tests for ui/sort.js: the project sort modes, Misc last, folds, and move up / move down targets.

The functions are pure and live in the page's script, so they run under Node. Skipped when Node is not installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

SORT_JS = Path(__file__).resolve().parent / "ui" / "sort.js"
NODE = shutil.which("node")

CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const ctx = { window: {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const S = ctx.window.CZSort;
const keys = (list) => list.map((p) => p.key);
// Arrays made inside the vm context are another realm, so compare their JSON rather than their prototypes.
const same = (got, want) => assert.strictEqual(JSON.stringify(got), JSON.stringify(want));
const P = (key, name, extra = {}) => ({ key, name, ...extra });

// sortSiblings: custom keeps the order given, recent is newest first with A-Z for ties, az is case-insensitive
const list = [P("b", "Beta"), P("a", "alpha"), P("m", "Misc", { misc: true }), P("c", "Gamma")];
const latest = (p) => ({ a: 5, b: 0, c: 9 })[p.key] || 0;
same(keys(S.sortSiblings(list, "custom", latest)), ["b", "a", "c", "m"]);
same(keys(S.sortSiblings(list, "recent", latest)), ["c", "a", "b", "m"]);
same(keys(S.sortSiblings(list, "az", latest)), ["a", "b", "c", "m"]);
const ties = [P("z", "Zed"), P("y", "amy")];
same(keys(S.sortSiblings(ties, "recent", () => 0)), ["y", "z"]);
same(keys(S.sortSiblings(ties, "az", () => 0)), ["y", "z"]);

// Misc is last in every mode, even when it comes first
const miscFirst = [P("m", "Misc", { misc: true }), P("q", "Quill")];
for (const mode of ["custom", "recent", "az"]) {
  same(keys(S.sortSiblings(miscFirst, mode, () => 1)), ["q", "m"], mode);
}

// Nested siblings: the same call applies to any list, so a sub-project list sorts within its parent
const subs = [P("a2", "Second"), P("a1", "First"), P("a0", "Zero")];
same(keys(S.sortSiblings(subs, "az", () => 0)), ["a1", "a2", "a0"]);  // First, Second, Zero

// foldableKeys: every project with sub-projects, at any depth; leaves and Misc are not included
const projects = [
  P("a", "A", { children: ["a1", "a2"] }),
  P("a1", "A1", { children: ["a1x"] }),
  P("a1x", "A1X", { children: [] }),
  P("a2", "A2", { children: [] }),
  P("b", "B", { children: [] }),
  P("m", "Misc", { misc: true, children: ["x"] }),
];
same(S.foldableKeys(projects), ["a", "a1"]);
same(S.foldState(projects, true), ["a", "a1"]);   // Collapse all
same(S.foldState(projects, false), []);           // Expand all

// moveBefore: the key a project goes before when it moves one place, null for the end, undefined when it cannot move
const sib = [P("a", "A"), P("b", "B"), P("c", "C"), P("d", "D")];
assert.strictEqual(S.moveBefore(sib, "b", -1), "a");
assert.strictEqual(S.moveBefore(sib, "a", -1), undefined);
assert.strictEqual(S.moveBefore(sib, "a", 1), "c");
assert.strictEqual(S.moveBefore(sib, "b", 1), "d");
assert.strictEqual(S.moveBefore(sib, "c", 1), null);
assert.strictEqual(S.moveBefore(sib, "d", 1), undefined);
assert.strictEqual(S.moveBefore(sib, "zz", 1), undefined);
console.log("ok");
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_sort_fold_and_move_functions_behave_as_specified():
    done = subprocess.run([NODE, "-e", CASES, str(SORT_JS)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
