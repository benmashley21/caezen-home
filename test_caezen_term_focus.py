"""Needs-row Open goes through the in-app terminal, not Windows Terminal.

Backend: a chat that only has a background job record attaches by its short id in the job's folder.
Page: term.js reuses an open tab for that chat when asked; the other Open buttons still start a new tab.
The page part runs under Node with stub DOM objects, like test_caezen_sort.py. Skipped when Node is not installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

from caezen_data import Job
from caezen_term import TermManager
from test_caezen_app_chats import CLAUDE, Fakes
from test_caezen_term import FakeSpawner

TERM_JS = Path(__file__).resolve().parent / "ui" / "term.js"
NODE = shutil.which("node")


def test_term_open_for_a_job_only_chat_attaches_in_app_in_the_job_folder(tmp_path):
    spawner = FakeSpawner()
    terms = TermManager(spawner=spawner)
    folder = tmp_path / "Apps" / "AlphaApp"
    jobs = {"j1": Job("zz998877", "busy", "working", "Job only", str(folder))}
    fx = Fakes(tmp_path, [], jobs=jobs, terms=terms, spawner=spawner)

    result = fx.api.term_open("chat", "j1")

    assert result["ok"] is True and result["attached"] is True
    assert result["title"] == "Job only"
    assert spawner.procs[0].argv == [CLAUDE, "attach", "zz998877"]
    assert spawner.procs[0].cwd == str(folder)
    assert fx.calls == []  # nothing went to claude outside the terminal, and no Windows Terminal window was started


CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const calls = { termOpen: [], setView: [], render: 0 };
const el = () => ({
  style: {}, dataset: {}, hidden: false, innerHTML: "", textContent: "",
  classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  addEventListener() {}, appendChild() {}, append() {}, remove() {}, focus() {},
  setAttribute() {}, querySelector() { return el(); }, querySelectorAll() { return []; },
  parentNode: { appendChild() {} },
});
class Terminal { loadAddon() {} onData() {} write() {} open() {} focus() {} dispose() {} get cols() { return 80; } get rows() { return 24; } }
class FitAddon { fit() {} }
class WebSocketStub { constructor() {} send() {} close() {} }

const ctx = {
  window: {
    pywebview: { api: {
      term_info: async () => ({ ok: true, port: 1, token: "t" }),
      term_open: async (kind, ident) => {
        calls.termOpen.push([kind, ident]);
        return { ok: true, session_id: "s" + calls.termOpen.length, title: "T", attached: true };
      },
    } },
    Terminal, FitAddon: { FitAddon }, WebSocket: WebSocketStub,
  },
  localStorage: { getItem() { return null; }, setItem() {} },
  document: { getElementById: () => el(), createElement: () => el(), addEventListener() {} },
  setTimeout, clearTimeout,
};
ctx.Terminal = Terminal;
ctx.FitAddon = { FitAddon };
ctx.window.CZ = {
  $: () => el(), esc: (s) => String(s), isApp: () => true,
  setView: (v) => calls.setView.push(v), getView: () => "home", render: () => { calls.render += 1; },
  toast: () => {}, getData: () => ({ projects: [], chats: [] }),
};
ctx.window.CZ.run = () => {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(require("path").join(require("path").dirname(process.argv[1]), "termorder.js"), "utf8"), ctx);  // term.js uses it
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const T = ctx.window.CZ.term;
const focus = { title: "Chat", color: "#abc", projectKey: "p", focusExisting: true };
const plain = { title: "Chat", color: "#abc", projectKey: "p" };

(async () => {
  await T.open("chat", "c1", focus);
  assert.deepStrictEqual(calls.termOpen, [["chat", "c1"]]);
  assert.strictEqual(calls.setView.at(-1), "term:s1");

  // a second Needs-row Open for the same chat focuses the tab already open instead of attaching again
  await T.open("chat", "c1", focus);
  assert.strictEqual(calls.termOpen.length, 1);
  assert.strictEqual(calls.setView.at(-1), "term:s1");

  // another chat still gets its own tab
  await T.open("chat", "c2", focus);
  assert.strictEqual(calls.termOpen.length, 2);
  assert.strictEqual(calls.setView.at(-1), "term:s2");

  // the other Open buttons keep starting a new tab, as before
  await T.open("chat", "c1", plain);
  assert.strictEqual(calls.termOpen.length, 3);
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_needs_open_reuses_the_open_tab_for_a_chat_and_other_opens_start_a_new_one():
    done = subprocess.run([NODE, "-e", CASES, str(TERM_JS)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
