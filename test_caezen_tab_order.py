"""Tests for the pure tab-reorder helpers in ui/term.js (moveInOrder, dropIndex).

term.js is an IIFE that hooks the page on load, so it runs under Node in a vm with a minimal stub page.
Skipped when Node is not installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

TERM_JS = Path(__file__).resolve().parent / "ui" / "term.js"
NODE = shutil.which("node")

CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const el = () => ({ addEventListener() {}, setAttribute() {}, style: {}, appendChild() {}, parentNode: { appendChild() {} }, classList: { add() {}, remove() {}, toggle() {} } });
const CZ = { $: () => el(), esc: (s) => s };
const ctx = { window: { CZ, addEventListener() {} }, document: { createElement: el, addEventListener() {} } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(require("path").join(require("path").dirname(process.argv[1]), "termorder.js"), "utf8"), ctx);  // term.js uses it
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const T = ctx.window.CZ.term;
const same = (got, want) => assert.strictEqual(JSON.stringify(got), JSON.stringify(want));
const o = ["a", "b", "c", "d"];

same(T.moveInOrder(o, "c", 0), ["c", "a", "b", "d"]);   // to the start
same(T.moveInOrder(o, "a", 3), ["b", "c", "d", "a"]);   // to the end
same(T.moveInOrder(o, "b", 2), ["a", "c", "b", "d"]);   // right
same(T.moveInOrder(o, "d", 2), ["a", "b", "d", "c"]);   // left
same(T.moveInOrder(o, "b", 1), o);                      // already there
same(T.moveInOrder(o, "zz", 0), o);                     // unknown id
same(T.moveInOrder(o, "home", 0), o);                   // Home is never in the order
same(T.moveInOrder(o, "a", 99), ["b", "c", "d", "a"]);  // clamped
same(T.moveInOrder(o, "d", -5), ["d", "a", "b", "c"]);
same(o, ["a", "b", "c", "d"]);                          // the input is not changed

// dropIndex: pointer x against the centres of the other tabs, in order
assert.strictEqual(T.dropIndex([50, 150, 250], 10), 0);
assert.strictEqual(T.dropIndex([50, 150, 250], 100), 1);
assert.strictEqual(T.dropIndex([50, 150, 250], 999), 3);
assert.strictEqual(T.dropIndex([], 5), 0);
console.log("ok");
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_tab_reorder_helpers_behave_as_specified():
    done = subprocess.run([NODE, "-e", CASES, str(TERM_JS)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
