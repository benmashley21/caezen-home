"""Lifecycle tests for the tab bar in ui/term.js: drag to reorder, keyboard moves, focus after a re-render.

term.js is an IIFE that hooks the page on load, so it runs under Node in a vm with a stub page that can fire
events and run timers. Skipped when Node is not installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

TERM_JS = Path(__file__).resolve().parent / "ui" / "term.js"
NODE = shutil.which("node")

LIFECYCLE = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

class Target {
  constructor() { this.ls = []; }
  addEventListener(type, fn, opts) {
    const o = typeof opts === "object" && opts ? opts : { capture: !!opts };
    this.ls.push({ type, fn, capture: !!o.capture, once: !!o.once });
  }
  removeEventListener(type, fn, opts) {
    const cap = typeof opts === "object" && opts ? !!opts.capture : !!opts;
    this.ls = this.ls.filter((l) => !(l.type === type && l.fn === fn && l.capture === cap));
  }
}
function fire(path, type, e) {
  e._s = false; e.stopPropagation = () => { e._s = true; }; e.preventDefault = e.preventDefault || (() => {});
  const run = (t, cap) => {
    for (const l of [...t.ls]) {
      if (l.type !== type || l.capture !== cap) continue;
      if (l.once) t.ls = t.ls.filter((x) => x !== l);
      l.fn(e);
    }
  };
  for (const t of path) { run(t, true); if (e._s) return; }
  for (const t of [...path].reverse()) { run(t, false); if (e._s) return; }
}

function setup({ app = false, fake = 3 } = {}) {
  const timers = []; let intervals = 0; const live = new Set();
  const win = Object.assign(new Target(), { CAEZEN_SNAPSHOT: fake ? { preview_tabs: Array.from({ length: fake }, (_, i) => ({ title: "T" + (i + 1) })) } : undefined });
  const doc = Object.assign(new Target(), { created: [], activeElement: { body: true } });
  const cls = () => { const s = new Set(); return { s, add: (...c) => c.forEach((x) => s.add(x)), remove: (...c) => c.forEach((x) => s.delete(x)), toggle() {}, contains: (c) => s.has(c) }; };
  const generic = () => Object.assign(new Target(), { setAttribute(k, v) { (this.attrs = this.attrs || {})[k] = v; }, style: {}, appendChild() {}, append() {}, remove() {}, classList: cls(), parentNode: { appendChild() {} }, textContent: "" });
  const tabsEl = generic();
  tabsEl.tabEls = [];
  tabsEl.getBoundingClientRect = () => ({ left: 0, right: 1000, top: 0, bottom: 30 });
  tabsEl.scrollLeft = 0;
  tabsEl.contains = (n) => tabsEl.tabEls.some((t) => t.main === n);
  Object.defineProperty(tabsEl, "innerHTML", {
    set(html) {
      tabsEl.html = html;
      doc.activeElement = { body: true };   // rebuilding the bar drops focus
      tabsEl.tabEls = [...html.matchAll(/class="tab" role="tab" data-sid="([^"]+)"/g)].map((m, i) => {
        const sid = m[1];
        const t = { dataset: { sid }, classList: cls(), getBoundingClientRect: () => ({ left: i * 100, width: 100 }) };
        t.main = { dataset: { tabGo: sid }, focus() { doc.activeElement = t.main; }, closest: (s) => (s === ".tab" ? t : s === "[data-tab-go]" ? t.main : null) };
        return t;
      });
    },
    get() { return ""; },
  });
  tabsEl.querySelectorAll = (sel) => (sel === ".tab[data-sid]" ? tabsEl.tabEls : tabsEl.tabEls.filter((t) => [...t.classList.s].some((c) => sel.includes(c))));
  tabsEl.railBtn = { dataset: { railShow: "" }, hasAttribute: (a) => a === "data-rail-show", focus() { doc.activeElement = tabsEl.railBtn; }, closest: (s) => (s === "[data-rail-show]" ? tabsEl.railBtn : null) };
  // Home and the panel toggle live in their own group, outside the strip.
  const pinnedEl = generic();
  Object.defineProperty(pinnedEl, "innerHTML", { set(html) { pinnedEl.html = html; doc.activeElement = { body: true }; }, get() { return ""; } });
  pinnedEl.contains = (n) => n === tabsEl.railBtn;
  pinnedEl.querySelector = (sel) => (sel === "[data-rail-show=\"\"]" && /data-rail-show/.test(pinnedEl.html || "") ? tabsEl.railBtn : null);
  tabsEl.contains = (n) => tabsEl.tabEls.some((t) => t.main === n);
  tabsEl.querySelector = (sel) => {
    const m = /\[data-(?:tab-go|sid)="([^"]+)"\]/.exec(sel);
    const t = m && tabsEl.tabEls.find((x) => x.dataset.sid === m[1]);
    return t ? (sel.includes("tab-go") ? t.main : t) : null;
  };
  const shellCls = cls(); shellCls.toggle = (c, on) => (on ? shellCls.s.add(c) : shellCls.s.delete(c));
  const els = { tabs: tabsEl, "tabs-pinned": pinnedEl, shell: Object.assign(generic(), { classList: shellCls }) };
  const views = [];
  const CZ = {
    $: (id) => els[id] || (els[id] = generic()), esc: (s) => s, isApp: () => app, getView: () => "home",
    setView: (v) => views.push(v), render: () => { if (CZ.term) CZ.term.renderTabs(); }, getData: () => ({ projects: [] }), toast() {},
  };
  doc.createElement = () => { const e = generic(); doc.created.push(e); return e; };
  win.CZ = CZ;
  const ctx = {
    window: win, document: doc,
    setTimeout: (fn) => { timers.push(fn); return timers.length; }, clearTimeout() {},
    setInterval: () => { const id = ++intervals; live.add(id); return id; }, clearInterval: (id) => live.delete(id),
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(require("path").join(require("path").dirname(process.argv[1]), "termorder.js"), "utf8"), ctx);  // term.js uses it
  vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
  const T = win.CZ.term;
  const sids = () => tabsEl.tabEls.map((t) => t.dataset.sid);
  const tab = (i) => tabsEl.tabEls[i];
  const ptr = (extra) => Object.assign({ button: 0, buttons: 1, pointerId: 1, clientY: 10 }, extra);
  return {
    setApp: (v) => { app = v; }, T, CZ, views, win, doc, tabsEl, pinnedEl, sids, tab, live: () => doc.created.find((e) => e.attrs && e.attrs.role === "status"),
    intervals: () => live.size,
    flush: () => { while (timers.length) timers.shift()(); },
    down: (i, x) => fire([win, doc, tabsEl], "pointerdown", ptr({ target: tab(i).main, clientX: x })),
    move: (x, extra) => fire([win, doc], "pointermove", ptr(Object.assign({ clientX: x }, extra))),
    up: () => fire([win, doc], "pointerup", ptr({ buttons: 0 })),
    cancel: (id) => fire([win, doc], "pointercancel", ptr({ buttons: 0, pointerId: id || 1 })),
    key: (k) => fire([win, doc], "keydown", { key: k }),
    blur: () => fire([win], "blur", {}),
    shellCls, clickRail: () => fire([win, doc, pinnedEl], "click", { target: tabsEl.railBtn }),
    click: (i) => fire([win, doc, tabsEl], "click", { target: tab(i).main }),
    tabKey: (i, key) => fire([tabsEl], "keydown", { key, ctrlKey: true, shiftKey: true, altKey: false, target: { closest: (s) => (s === "[data-tab-go]" ? tab(i).main : null) } }),
  };
}
const same = (got, want) => assert.strictEqual(JSON.stringify(got), JSON.stringify(want));
const dragging = (h) => h.tabsEl.tabEls.filter((t) => t.classList.s.has("dragging")).length;

const S = {
  async cancel_then_new_drag() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120);
    assert.strictEqual(dragging(h), 1);
    h.cancel();
    assert.strictEqual(h.intervals(), 0, "interval left running");
    assert.strictEqual(dragging(h), 0);
    h.down(0, 50); h.move(250); h.up();
    assert.notStrictEqual(h.sids()[0], "preview-fake-1", "second drag did not start");
  },
  async blur_ends_drag() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120);
    h.blur();
    assert.strictEqual(h.intervals(), 0, "interval left running");
    assert.strictEqual(dragging(h), 0);
    h.move(300); h.up();
    same(h.sids()[0], "preview-fake-1");   // no move committed after blur
    h.flush();
    h.down(0, 50); h.up(); h.click(0);      // a plain click afterwards still switches
    assert.deepStrictEqual(h.views, ["term:preview-fake-1"]);
  },
  async buttons_zero_ends_drag() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120);
    h.move(300, { buttons: 0 });
    assert.strictEqual(h.intervals(), 0);
    assert.strictEqual(dragging(h), 0);
    h.up();
    same(h.sids()[0], "preview-fake-1");
  },
  async other_pointer_ignored() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120);
    h.cancel(9);
    assert.strictEqual(dragging(h), 1);
    h.move(250); h.up();
    assert.notStrictEqual(h.sids()[0], "preview-fake-1", "the drag did not commit");
    assert.strictEqual(h.intervals(), 0);
  },
  async escape_then_release_does_not_switch() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120); h.key("Escape");
    h.up(); h.click(0);
    assert.deepStrictEqual(h.views, [], "click after Escape switched tab");
    h.flush();
    h.click(1);   // no pointerdown first: only the pointerup-armed clear can have released the swallow
    assert.deepStrictEqual(h.views, ["term:preview-fake-2"], "later click was eaten");
  },
  async cancel_then_keyboard_click_works() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120); h.cancel();
    h.click(0);
    assert.strictEqual(h.views.length, 1, "click eaten");
  },
  async blur_then_keyboard_click_works() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120); h.blur();
    h.click(0);
    assert.strictEqual(h.views.length, 1, "click eaten");
  },
  async buttons_zero_then_keyboard_click_works() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120); h.move(300, { buttons: 0 });
    h.click(0);
    assert.strictEqual(h.views.length, 1, "click eaten");
  },
  async escape_then_keydown_clears_swallow() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(120); h.key("Escape");
    h.key("Enter"); h.click(0);
    assert.strictEqual(h.views.length, 1, "keyboard click eaten");
  },
  async reopen_failed_open_keeps_the_rest() {
    const h = setup(); h.T.renderTabs();
    h.setApp(true);
    h.win.pywebview = { api: { term_open: async () => ({ ok: false, message: "no" }) } };
    await h.T.reopen("preview-fake-2");
    h.T.renderTabs();
    same(h.sids(), ["preview-fake-1", "preview-fake-3"]);
  },
  async committed_drag_click_swallowed_once() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(250); h.up(); h.click(0);
    assert.deepStrictEqual(h.views, []);
    h.flush(); h.click(0);
    assert.strictEqual(h.views.length, 1);
  },
  async render_mid_drag_keeps_indicator() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(150);
    h.T.renderTabs();
    assert.strictEqual(h.tab(0).classList.s.has("dragging"), true, "dragging dropped");
    assert.ok(h.tabsEl.tabEls.some((t) => t.classList.s.has("drop-before") || t.classList.s.has("drop-after")), "drop marker dropped");
    h.up();
    assert.strictEqual(h.intervals(), 0);
  },
  async dragged_tab_closed_mid_drag() {
    const h = setup(); h.T.renderTabs();
    h.down(0, 50); h.move(150);
    await h.T.close("preview-fake-1");
    h.T.renderTabs();
    assert.strictEqual(h.intervals(), 0, "drag not ended");
    assert.strictEqual(dragging(h), 0);
    h.up();
    same(h.sids(), ["preview-fake-2", "preview-fake-3"]);
  },
  async keyboard_at_ends_no_false_announcement() {
    const h = setup(); h.T.renderTabs();
    h.tabKey(0, "ArrowLeft"); h.flush();
    assert.strictEqual(h.live().textContent, "", "announced a move that did not happen");
    h.tabKey(0, "ArrowRight"); h.flush();
    assert.ok(/moved to position 2 of 3/.test(h.live().textContent), h.live().textContent);
    same(h.sids(), ["preview-fake-2", "preview-fake-1", "preview-fake-3"]);
  },
  async keyboard_move_then_tab_closed() {
    const h = setup(); h.T.renderTabs();
    h.tabKey(0, "ArrowRight");
    const moved = h.sids()[1];
    assert.strictEqual(moved, "preview-fake-1");
    await h.T.close(moved);
    h.flush();   // must not throw
  },
  async reopen_keeps_position() {
    const h = setup(); h.T.renderTabs();
    await h.T.reopen("preview-fake-2");
    h.T.renderTabs();
    assert.strictEqual(h.sids().length, 3);
    assert.strictEqual(h.sids()[1].startsWith("preview-fake-"), false, "reopened tab not at index 1: " + h.sids());
    assert.strictEqual(h.sids()[0], "preview-fake-1");
    assert.strictEqual(h.sids()[2], "preview-fake-3");
  },
  async preview_ids_do_not_collide() {
    const h = setup(); h.T.renderTabs();
    await h.T.open("chat", "c1", { title: "x" });
    await h.T.open("chat", "c2", { title: "y" });
    h.T.renderTabs();
    assert.strictEqual(new Set(h.sids()).size, 5, h.sids().join());
  },
  async preview_hook_off_in_app() {
    const h = setup({ app: true }); h.T.renderTabs();
    same(h.sids(), []);
  },
  async click_keeps_focus_on_the_tab() {
    const h = setup(); h.T.renderTabs();
    h.tab(1).main.focus();            // the browser focuses the button on mousedown
    h.click(1);
    assert.strictEqual(h.doc.activeElement, h.tab(1).main, "focus lost after click");
    h.doc.activeElement = { body: true };
    h.click(0);                       // even when the browser did not focus it
    assert.strictEqual(h.doc.activeElement, h.tab(0).main);
  },
  async render_keeps_focus_inside_the_bar() {
    const h = setup(); h.T.renderTabs();
    h.tab(2).main.focus();
    h.T.renderTabs();
    assert.strictEqual(h.doc.activeElement, h.tab(2).main);
  },
  async render_does_not_steal_focus() {
    const h = setup(); h.T.renderTabs();
    const terminal = { terminal: true };
    h.doc.activeElement = terminal;
    h.T.renderTabs();
    assert.strictEqual(h.tabsEl.tabEls.some((t) => t.main === h.doc.activeElement), false, "stole focus");
  },
  async toggle_kept_but_disabled_on_home() {
    const h = setup(); h.T.renderTabs();
    assert.ok(/data-rail-show[^>]* disabled/.test(h.pinnedEl.html), "toggle missing or enabled on Home view");
  },
  async toggle_sits_right_after_home_and_is_not_a_tab() {
    const h = setup(); h.T.renderTabs(); h.T.show("preview-fake-1"); h.T.renderTabs();
    const html = h.pinnedEl.html;
    const home = html.indexOf('data-view="home"'), rail = html.indexOf("data-rail-show");
    assert.ok(home >= 0 && home < rail, "pinned group order: Home, toggle");
    assert.ok(!h.tabsEl.html.includes('data-view="home"') && !h.tabsEl.html.includes("data-rail-show"), "strip holds chat tabs only");
    assert.ok(html.includes("#i-panel"), "panel icon");
    assert.ok(!/class="tab[ "][^>]*data-rail-show/.test(html), "toggle must not be a .tab");
    same(h.sids(), ["preview-fake-1", "preview-fake-2", "preview-fake-3"]);   // only chat tabs are draggable/ordered
    h.down(0, 50); h.move(250); h.up();                                         // a drag still reorders around it
    assert.notStrictEqual(h.sids()[0], "preview-fake-1");
    assert.strictEqual(h.T.dropIndex([50, 150], 999), 2);
  },
  async drag_left_past_first_tab_lands_at_index_0() {
    const h = setup(); h.T.renderTabs(); h.T.show("preview-fake-1"); h.T.renderTabs();
    h.down(2, 250); h.move(5); h.up();   // far left of every chat tab, over where Home and the toggle sit
    same(h.sids(), ["preview-fake-3", "preview-fake-1", "preview-fake-2"]);
    assert.strictEqual(h.T.dropIndex([50, 150], 0), 0);
    assert.ok(!h.tabsEl.html.includes("data-rail-show") && h.pinnedEl.html.includes("data-rail-show"), "toggle must stay outside the strip");
  },
  async toggle_flips_panel_and_aria() {
    const h = setup(); h.T.renderTabs(); h.T.show("preview-fake-1"); h.T.renderTabs();
    assert.ok(/aria-pressed="false"/.test(h.pinnedEl.html) && /title="Show projects panel/.test(h.pinnedEl.html));
    assert.ok(/aria-label="Projects panel"/.test(h.pinnedEl.html), "aria-label must stay constant");
    h.clickRail();
    assert.ok(h.shellCls.s.has("rail-show"), "panel not shown");
    assert.ok(/aria-pressed="true"/.test(h.pinnedEl.html) && /aria-label="Projects panel"/.test(h.pinnedEl.html));
    assert.ok(/title="Hide projects panel \(chat list beside the terminal\)"/.test(h.pinnedEl.html));
    h.clickRail();
    assert.ok(!h.shellCls.s.has("rail-show"), "panel not hidden");
    assert.ok(/aria-pressed="false"/.test(h.pinnedEl.html));
  },
  async toggle_keeps_focus_across_render() {
    const h = setup(); h.T.renderTabs(); h.T.show("preview-fake-1"); h.T.renderTabs();
    h.tabsEl.railBtn.focus();
    h.T.renderTabs();
    assert.strictEqual(h.doc.activeElement, h.tabsEl.railBtn, "focus lost");
    h.clickRail();
    assert.strictEqual(h.doc.activeElement, h.tabsEl.railBtn, "focus lost after click");
  },
};
S[process.argv[2]]().then(() => console.log("ok"), (e) => { console.error(e && e.stack || e); process.exit(1); });
"""

SCENARIOS = [
    "cancel_then_new_drag", "blur_ends_drag", "buttons_zero_ends_drag", "other_pointer_ignored",
    "escape_then_release_does_not_switch", "cancel_then_keyboard_click_works", "blur_then_keyboard_click_works",
    "buttons_zero_then_keyboard_click_works", "escape_then_keydown_clears_swallow", "reopen_failed_open_keeps_the_rest",
    "committed_drag_click_swallowed_once",
    "render_mid_drag_keeps_indicator", "dragged_tab_closed_mid_drag",
    "keyboard_at_ends_no_false_announcement", "keyboard_move_then_tab_closed",
    "reopen_keeps_position", "preview_ids_do_not_collide", "preview_hook_off_in_app",
    "click_keeps_focus_on_the_tab", "render_keeps_focus_inside_the_bar", "render_does_not_steal_focus",
    "toggle_kept_but_disabled_on_home", "toggle_sits_right_after_home_and_is_not_a_tab", "toggle_flips_panel_and_aria", "drag_left_past_first_tab_lands_at_index_0", "toggle_keeps_focus_across_render",
]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_tab_drag_and_keyboard_lifecycle(scenario):
    done = subprocess.run([NODE, "-e", LIFECYCLE, str(TERM_JS), scenario], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
