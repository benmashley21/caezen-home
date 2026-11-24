"""Node-vm scenarios for the reopen_limit setting ("Reopen automatically up to") in ui/reopen.js: how many chats
"auto" opens by itself before it asks instead. Uses the page builder from test_caezen_reopen. Skipped without Node."""
import shutil
import subprocess

import pytest

from test_caezen_reopen import PRELUDE, UI

NODE = shutil.which("node")

CASES = PRELUDE + r"""(async () => {
  // ---- more than the reopen_limit setting: ask instead of opening a pile (default 8; 4, 8 and 16 to choose) ----
  {
    const many = Array.from({ length: 9 }, (_, i) => ({ id: "m" + i, title: "M" + i, project: "p1" }));
    const p = page({ offer: { ok: true, mode: "auto", active: null, chats: many } }); load(p); await wait(300);
    same(p.opens, [], "over the cap: nothing opens by itself");
    assert.ok(!p.els.reopenbanner.hidden && p.els.reopenbanner.innerHTML.includes("Reopen 9 chats from last time?"), "the banner asks instead");
    const e = page({ offer: { ok: true, mode: "auto", active: null, chats: many.slice(0, 8) } }); load(e); await wait(2500);
    same(e.opens.length, 8, "exactly the cap still opens by itself");
  }
  for (const [limit, n] of [["4", 4], ["8", 8], ["16", 16]]) {
    const mk = (count) => Array.from({ length: count }, (_, i) => ({ id: "l" + i, title: "L" + i, project: "p1" }));
    const over = page({ alertSettings: { ok: true, settings: { reopen_limit: limit } }, offer: { ok: true, mode: "auto", active: null, chats: mk(n + 1) } }); load(over); await wait(300);
    same(over.opens, [], "limit " + limit + ": one over asks instead"); assert.ok(!over.els.reopenbanner.hidden && over.els.reopenbanner.innerHTML.includes(`Reopen ${n + 1} chats from last time?`), "limit " + limit + ": the banner asks");
    const at = page({ alertSettings: { ok: true, settings: { reopen_limit: limit } }, offer: { ok: true, mode: "auto", active: null, chats: mk(n) } }); load(at); await wait(250 * n + 1500);
    same(at.opens.length, n, "limit " + limit + ": exactly that many open by themselves");
    assert.ok(at.els.reopenbanner.hidden, "limit " + limit + ": no banner at the limit");
  }
  {  // 16 raises the old cap of 8; a bad or missing value keeps 8; the preview reads the snapshot
    const mk = (count) => Array.from({ length: count }, (_, i) => ({ id: "x" + i, title: "X" + i, project: "p1" }));
    const bad = page({ alertSettings: { ok: true, settings: { reopen_limit: "lots" } }, offer: { ok: true, mode: "auto", active: null, chats: mk(9) } }); load(bad); await wait(300);
    same(bad.opens, [], "an unreadable limit means 8");
    const down = page({ alertSettings: null, offer: { ok: true, mode: "auto", active: null, chats: mk(9) } }); load(down); await wait(300);
    same(down.opens, [], "a failed settings read means 8");
    const prev = page({ app: false, snapshot: { reopen_mode: "auto", reopen_limit: "4", open_tabs: { chats: mk(5) } } }); load(prev); await wait(300);
    same(prev.opens, [], "the preview reads reopen_limit from the snapshot");
  }
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_reopen_limit_scenarios():
    done = subprocess.run([NODE, "-e", CASES, str(UI)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
