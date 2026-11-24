"""Node-vm scenarios for ui/reopen.js and the tab snapshot in ui/term.js: what is saved when tabs change, and how
the start-up offer behaves. Skipped when Node is not installed."""
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parent / "ui"
NODE = shutil.which("node")

CASES = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const same = (got, want, what) => assert.strictEqual(JSON.stringify(got), JSON.stringify(want), what);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// A page just big enough for term.js and reopen.js: elements remember innerHTML, hidden and listeners.
function page({ app = true, snapshot = null, offer = null, termOk = true, live = [], saveResults = [], data = null, offerLate = false, alertSettings = undefined } = {}) {
  const els = {};
  const mk = (id) => ({ id, hidden: true, innerHTML: "", handlers: {}, attrs: {}, style: {}, parentNode: { appendChild() {} },
    addEventListener(t, f) { this.handlers[t] = f; }, setAttribute(k, v) { this.attrs[k] = v; }, hasAttribute(k) { return k in this.attrs; },
    focus() { this.focused = true; }, appendChild() {}, append() {}, remove() {}, contains() { return false; }, querySelector() { return null; },
    classList: { add() {}, remove() {}, toggle() {} } });
  const saved = [];
  const opens = [];
  let n = 0;
  const api = { save_open_tabs: (ids, active) => { saved.push([ids, active]); return Promise.resolve(saveResults.length ? saveResults.shift() : { ok: true }); },
    term_list: async () => ({ ok: true, data: live }),
    ...(alertSettings === undefined ? {} : { alert_settings: async () => alertSettings }),
    open_tabs_offer: () => (offerLate ? new Promise((r) => { page.resolveOffer = () => r(offer); }) : Promise.resolve(offer)),
    term_open: async (kind, ident) => { n += 1; opens.push(ident); return { ok: true, session_id: `s${n}`, title: ident, attached: false }; },
    term_close: async () => ({ ok: true }),
    term_info: async () => (termOk ? { ok: true, port: 1, token: "t" } : { ok: false, message: "down" }), term_focus() {} };
  const view = { v: "home" };
  const box = { data: data || { projects: [{ key: "p1", color: "#123" }], chats: [{ id: "c2", project: "p1" }] } };
  const termOpts = [];
  const opened = [];
  const toasts = [];
  const CZ = { $: (id) => (els[id] = els[id] || mk(id)), esc: (s) => s, isApp: () => app, toast: (m) => toasts.push(m),
    getView: () => view.v, setView: (v) => { view.v = v; }, render() { if (view.v.startsWith("term:") && CZ.term && CZ.term.show) CZ.term.show(view.v.slice(5)); }, getData: () => box.data, api: {} };
  const Term = function (opts) { termOpts.push(opts); this.loadAddon = () => {}; this.onData = () => {}; this.dispose = () => {}; this.open = () => {}; this.focus = () => {}; };
  const all = {}, handlers = {};
  const reg = (t, f) => { (all[t] = all[t] || []).push(f); handlers[t] = (e) => all[t].forEach((g) => g(e)); };  // several scripts listen for one event
  const ctx = { window: { CZ, addEventListener: reg, CAEZEN_SNAPSHOT: snapshot, pywebview: app ? { api } : undefined },
    document: { createElement: () => mk("x"), addEventListener: reg, visibilityState: "visible", getElementById: (id) => CZ.$(id), activeElement: null },
    setTimeout, clearTimeout, setInterval() {}, clearInterval() {}, Promise, JSON, Terminal: Term,
    FitAddon: { FitAddon: function () { this.fit = () => {}; } }, WebSocket: function () {}, requestAnimationFrame() {}, console };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(process.argv[1] + "/term.js", "utf8"), ctx);
  return { ctx, CZ, els, saved, api, view, opened, toasts, handlers, box, termOpts, opens, term: CZ.term };
}
const load = (p) => vm.runInContext(fs.readFileSync(process.argv[1] + "/reopen.js", "utf8"), p.ctx);
// Stand-in for term.open: records the call and "adds" a tab, the way term.js would report it.
function fakeOpen(p, failIds = []) {
  p.CZ.term = { ...p.term, open: async (kind, ident, meta) => {
    p.opened.push([kind, ident, meta.title, meta.color, !!meta.background]);
    if (failIds.includes(ident)) return null;
    return { sid: "s-" + ident };
  } };
}

(async () => {
  // ---- real tabs: persisted list, order and active ----
  {
    const p = page(); load(p);
    const T = p.term;
    same(T.snapshot(), { ids: [], active: null }, "empty page");
    const t1 = await T.open("chat", "c1", { title: "One", projectKey: "p1" });
    const t2 = await T.open("chat", "c2", { title: "Two", projectKey: "p1" });
    await T.open("new", "p1", { title: "New chat" });
    const t4 = await T.open("chat", "c4", { title: "Four", projectKey: "p1" });
    T.show(t2.sid);
    await wait(10);
    same(T.snapshot(), { ids: ["c1", "c2", "c4"], active: "c2" }, "new chats are skipped; active is the one in front");
    T.hide();
    same(T.snapshot().active, "c2", "going Home keeps the last chat as the active one");
    // reorder with the keyboard: Ctrl+Shift+Right on c1
    p.els.tabs.handlers.keydown({ target: { closest: () => ({ dataset: { tabGo: t1.sid } }) }, ctrlKey: true, shiftKey: true, altKey: false, key: "ArrowRight", preventDefault() {} });
    same(T.snapshot().ids, ["c2", "c1", "c4"], "reorder shows in the snapshot");
    await wait(700);
    same(p.saved.at(-1), [["c2", "c1", "c4"], "c2"], "reorder is saved after the debounce");
    const before = p.saved.length;
    await T.close(t4.sid);
    await wait(700);
    same(p.saved.length, before + 1);
    same(p.saved.at(-1), [["c2", "c1"], "c2"], "close is saved");
  }
  {
    // a tab that lost its connection (or never got one) is ended, but stays in the list until the person closes it
    const p = page({ termOk: false }); load(p);
    const t = await p.term.open("chat", "c1", { title: "One" });
    await wait(20);
    same(p.term.snapshot().ids, ["c1"], "ended tabs stay in the list");
    await p.term.close(t.sid);
    same(p.term.snapshot().ids, [], "closing removes it");
  }
  {
    // preview tabs are fake
    const p = page({ app: false, snapshot: {} }); load(p);
    await p.term.open("chat", "c1", { title: "One" });
    same(p.term.snapshot().ids, [], "preview tabs are left out");
  }

  // ---- saving: debounced, sent only when the list changed, nothing in preview, nothing while reopening ----
  {
    const p = page(); load(p);
    let list = { ids: ["a", "b"], active: "b" };
    p.CZ.term = { snapshot: () => list };
    p.CZ.reopen.changed(); p.CZ.reopen.changed(); p.CZ.reopen.changed();
    assert.strictEqual(p.saved.length, 0, "not saved on every change");
    await wait(700);
    same(p.saved, [[["a", "b"], "b"]], "one debounced save");
    p.CZ.reopen.changed(); await wait(700);
    assert.strictEqual(p.saved.length, 1, "an unchanged list is not sent again");
    list = { ids: [], active: null };
    p.CZ.reopen.flush();
    same(p.saved[1], [[], null], "flush saves at once, and an empty list is a real list");
  }
  {
    const p = page({ app: false, snapshot: {} }); load(p);
    p.CZ.term = { snapshot: () => ({ ids: ["a"], active: null }) };
    p.CZ.reopen.changed(); await wait(700);
    assert.strictEqual(p.saved.length, 0, "preview saves nothing");
  }

  // ---- the offer ----
  const offer = { ok: true, mode: "ask", active: "c3", chats: ["c1", "c2", "c3", "c4"].map((id, i) => ({ id, title: "Chat " + (i + 1), project: "p1" })) };
  {
    const p = page({ offer }); load(p); await wait(20);
    const b = p.els.reopenbanner;
    assert.ok(!b.hidden, "offer shows");
    assert.ok(b.innerHTML.includes("Reopen 4 chats from last time?"), b.innerHTML);
    for (const t of ["Chat 1", "Chat 4"]) assert.ok(b.innerHTML.includes(t));
    assert.strictEqual(p.term.snapshot().ids.length, 0, "nothing opens by itself");
  }
  {
    const many = { ...offer, chats: Array.from({ length: 8 }, (_, i) => ({ id: "x" + i, title: "T" + i, project: "p1" })) };
    const p = page({ offer: many }); load(p); await wait(20);
    const h = p.els.reopenbanner.innerHTML;
    assert.strictEqual((h.match(/<li>/g) || []).length, 5, "max 5 titles");
    assert.ok(h.includes("and 3 more"), h);
  }
  {
    const p = page({ offer: { ...offer, chats: [offer.chats[0]], active: null } }); load(p); await wait(20);
    assert.ok(p.els.reopenbanner.innerHTML.includes("Reopen 1 chat from last time?"), "singular");
  }
  {
    const p = page({ offer: { ok: true, mode: "off", chats: offer.chats } }); load(p); await wait(20);
    assert.ok(p.els.reopenbanner.hidden, "setting off: no offer");
    const q = page({ offer: { ok: true, mode: "ask", chats: [] } }); load(q); await wait(20);
    assert.ok(q.els.reopenbanner.hidden, "nothing to offer");
  }
  {
    const p = page({ offer: { ok: true, chats: [{ id: "a", title: "<img src=x onerror=alert(1)>", project: "p1" }] } }); load(p); await wait(20);
    assert.ok(!p.els.reopenbanner.innerHTML.includes("<img"), "titles are escaped");
  }
  {
    const p = page({ app: false, snapshot: { open_tabs: { chats: offer.chats, active: "c1" } } }); load(p); await wait(20);
    assert.ok(!p.els.reopenbanner.hidden, "preview: the snapshot drives the offer");
  }

  // ---- Not now ----
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p);
    const b = p.els.reopenbanner;
    b.handlers.click({ target: { closest: () => ({ dataset: { reopen: "skip" } }) } });
    assert.ok(b.hidden && b.innerHTML === "", "Not now hides the offer");
    assert.strictEqual(p.opened.length, 0, "Not now opens nothing");
    assert.strictEqual(p.saved.length, 0, "Not now does not touch the saved list");
  }

  // ---- Reopen: in saved order, background, active restored, one save at the end ----
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p);
    const b = p.els.reopenbanner;
    const went = p.CZ.reopen.reopenAll();
    await wait(20);
    assert.ok(b.innerHTML.includes("Reopening 1 of 4"), "progress shows for more than 3 chats: " + b.innerHTML);
    assert.ok(b.innerHTML.includes("disabled"), "buttons are off while reopening");
    await went;
    same(p.opened.map((o) => o[1]), ["c1", "c2", "c3", "c4"], "saved order");
    assert.ok(p.opened.every((o) => o[4] && o[0] === "chat"), "every chat tab opened in the background");
    same(p.opened[0].slice(2, 4), ["Chat 1", "#123"], "title and project colour");
    assert.strictEqual(p.view.v, "term:s-c3", "the previously active chat is brought to the front");
    assert.ok(b.hidden, "offer is gone");
  }
  {
    const p = page({ offer: { ...offer, chats: offer.chats.slice(0, 2), active: "c1" } }); load(p); await wait(20);
    fakeOpen(p);
    await p.CZ.reopen.reopenAll();
    assert.ok(!p.els.reopenbanner.innerHTML.includes("Reopening"), "no progress for 3 or fewer");
    assert.strictEqual(p.view.v, "term:s-c1");
  }
  {
    const p = page({ offer: { ...offer, active: null } }); load(p); await wait(20);
    fakeOpen(p);
    await p.CZ.reopen.reopenAll();
    assert.strictEqual(p.view.v, "home", "no active chat: stay on Home, no terminal takes focus");
  }
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p, ["c3", "c2"]);
    await p.CZ.reopen.reopenAll();
    same(p.opened.map((o) => o[1]), ["c1", "c2", "c3", "c4"], "failures do not stop the rest");
    assert.strictEqual(p.view.v, "home", "the active chat failed: stay on Home");
    assert.ok(p.toasts.some((t) => t.includes("2 chats couldn't be reopened")), p.toasts.join("|"));
  }
  {
    // saves are held back while reopening, then one save of the restored set
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p);
    p.CZ.term.snapshot = () => ({ ids: ["c1", "c2", "c3", "c4"], active: "c3" });
    const went = p.CZ.reopen.reopenAll();
    p.CZ.reopen.changed(); await wait(700);
    assert.strictEqual(p.saved.length, 0, "no partial save while reopening");
    await went;
    assert.strictEqual(p.saved.length, 0, "the restored set equals what is on disk: nothing to rewrite");
  }

  // ---- rule: the saved list only changes when the person deliberately changes the tabs ----
  {
    const p = page(); load(p);  // a fresh page, no offer, no tab change
    p.handlers.pagehide();
    p.ctx.document.visibilityState = "hidden"; p.handlers.visibilitychange();
    await wait(20);
    assert.strictEqual(p.saved.length, 0, "a fresh page never saves an empty list over the real one");
  }
  {
    const p = page({ offer }); load(p); await wait(20);  // offer pending: ignored, then the window closes
    p.handlers.pagehide();
    assert.strictEqual(p.saved.length, 0, "no save while the offer is pending");
    p.CZ.term = { snapshot: () => ({ ids: ["z1"], active: null }) };
    p.CZ.reopen.changed();  // a tab switch, say: not an answer to the offer
    await wait(700);
    assert.strictEqual(p.saved.length, 0, "no save while the offer is pending, even after a tab change");
    p.CZ.reopen.hideOffer();  // Not now: the person's own change is saved now
    await wait(700);
    same(p.saved, [[["z1"], null]]);
  }
  {
    const p = page({ offer }); load(p); await wait(20);  // hiding the page while a change is pending flushes it
    p.CZ.reopen.hideOffer();
    await p.term.open("chat", "z1", { title: "Z" });
    p.ctx.document.visibilityState = "hidden"; p.handlers.visibilitychange();
    same(p.saved, [[["z1"], "z1"]], "visibilitychange to hidden flushes a deliberate change");
  }
  // ---- a failed save is retried ----
  {
    const p = page({ saveResults: [{ ok: false, message: "disk" }] }); load(p);
    p.CZ.term = { snapshot: () => ({ ids: ["a"], active: null }) };
    p.CZ.reopen.changed(); await wait(700);
    p.CZ.reopen.changed(); await wait(700);
    assert.strictEqual(p.saved.length, 2, "the same list is sent again after {ok:false}");
  }
  // ---- failed chats stay in the saved list ----
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p, ["c1", "c2", "c3", "c4"]);
    await p.CZ.reopen.reopenAll();
    assert.strictEqual(p.saved.length, 0, "everything failed: the list on disk is left alone, not emptied");
    p.CZ.term.snapshot = () => ({ ids: ["z"], active: "z" });  // later the person opens something else
    p.CZ.reopen.changed(); await wait(700);
    same(p.saved, [[["c1", "c2", "c3", "c4", "z"], "z"]], "the chats that failed are still in the next save");
  }
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p, ["c2", "c3"]);
    p.CZ.term.snapshot = () => ({ ids: ["c1", "c4"], active: null });
    await p.CZ.reopen.reopenAll();
    assert.strictEqual(p.saved.length, 0, "merged list equals the disk list: nothing to rewrite");
    p.CZ.term.snapshot = () => ({ ids: ["c1", "z", "c4"], active: "c4" });
    p.CZ.reopen.changed(); await wait(700);
    same(p.saved, [[["c1", "c2", "c3", "z", "c4"], "c4"]], "failed chats are merged back after the chat before them");
  }
  // ---- not yanked away from where the person went meanwhile ----
  {
    const p = page({ offer }); load(p); await wait(20);
    fakeOpen(p);
    const open = p.CZ.term.open;
    p.CZ.term.open = async (...a) => { const r = await open(...a); p.view.v = "search"; return r; };
    await p.CZ.reopen.reopenAll();
    assert.strictEqual(p.view.v, "search", "the active chat is not forced to the front");
  }
  // ---- terminals that survived a page reload are re-adopted, never resumed twice ----
  {
    const live = [{ session_id: "s9", title: "Live one", kind: "chat", status: "running", attached: true, ident: "c2" },
      { session_id: "s8", title: "Gone", kind: "chat", status: "ended", attached: false, ident: "c1" }];
    const p = page({ live, offer }); load(p); await wait(60);
    same(p.term.snapshot().ids, ["c2"], "the running session is a tab again; the exited one is not");
    await wait(700);
    assert.strictEqual(p.saved.length, 0, "adopting is not a deliberate change: nothing saved");
    assert.ok(!p.els.reopenbanner.innerHTML.includes("Chat 2"), "a chat that is already open is not offered: " + p.els.reopenbanner.innerHTML);
    assert.ok(p.els.reopenbanner.innerHTML.includes("Reopen 3 chats"), p.els.reopenbanner.innerHTML);
  }

  // ---- adopting: data that arrives late, kind "new", order and active from the saved list, pty size, races ----
  {
    const live = [{ session_id: "s9", title: "Live one", kind: "chat", status: "running", attached: true, ident: "c2", cols: 100, rows: 30 }];
    const p = page({ live, data: { projects: [], chats: [] } }); load(p);
    await wait(120);
    same(p.term.snapshot().ids, [], "adoption waits for the page data");
    p.box.data = { projects: [{ key: "p1", color: "#abc" }], chats: [{ id: "c2", project: "p1" }] };
    await wait(200);
    same(p.term.snapshot().ids, ["c2"]);
    const tab = p.term.tabFor("chat", "c2");
    same([tab.projectKey, tab.color], ["p1", "#abc"], "colour and project resolved from the loaded data");
    same([p.termOpts[0].cols, p.termOpts[0].rows], [100, 30], "the terminal is sized to the pty before the replay");
  }
  {
    const live = [{ session_id: "s7", title: "Newbie", kind: "new", status: "running", attached: false, ident: "p1", cols: 80, rows: 24 }];
    const p = page({ live }); load(p); await wait(60);
    const tab = p.term.tabFor("new", "p1");
    assert.ok(tab, "a new-chat session is adopted too");
    same([tab.projectKey, tab.color], ["p1", "#123"]);
    same(p.term.snapshot().ids, [], "but it is not a chat to reopen");
  }
  {
    const live = ["c1", "c2", "c3"].reverse().map((id, i) => ({ session_id: "s" + (i + 5), title: id, kind: "chat", status: "running", attached: false, ident: id }));
    const p = page({ live, offer: { ok: true, mode: "ask", active: "c2", chats: ["c1", "c2", "c3", "c4"].map((id) => ({ id, title: id, project: "p1" })) } });
    load(p); await wait(60);
    same(p.term.snapshot(), { ids: ["c1", "c2", "c3"], active: "c2" }, "saved order and active chat are restored");
  }
  {
    const live = [{ session_id: "s1", title: "Live", kind: "chat", status: "running", attached: false, ident: "c5" }];
    const p = page({ live }); load(p); await wait(60);
    await p.term.open("chat", "c5", { title: "Live" });  // term_open answers with the same session id
    same(p.term.snapshot().ids, ["c5"], "the same session is never two tabs");
  }
  // ---- start-up: the offer is still being fetched ----
  {
    const p = page({ offer, offerLate: true }); load(p); await wait(20);
    await p.term.open("chat", "z1", { title: "Z" });
    await wait(700);
    assert.strictEqual(p.saved.length, 0, "no save before the offer fetch settles");
    page.resolveOffer(); await wait(20);
    assert.ok(!p.els.reopenbanner.hidden, "the offer still shows");
    assert.strictEqual(p.saved.length, 0, "and nothing was overwritten");
  }
  {
    const p = page({ offer: { ok: true, mode: "ask", chats: [] }, offerLate: true }); load(p); await wait(20);
    await p.term.open("chat", "z1", { title: "Z" });
    page.resolveOffer(); await wait(700);
    same(p.saved, [[["z1"], "z1"]], "no offer after all: the change made meanwhile is saved");
  }
  // ---- an unanswered offer does not block saving forever ----
  {
    const p = page({ offer }); load(p); await wait(20);
    const t = await p.term.open("chat", "z1", { title: "Z" });  // working instead of answering = "Not now"
    assert.ok(p.els.reopenbanner.hidden, "opening a chat answers the offer");
    await wait(700);
    same(p.saved, [[["z1"], "z1"]]);
    await p.term.close(t.sid); await wait(700);
    same(p.saved.at(-1), [[], null]);
  }
  {
    const p = page({ offer }); load(p); await wait(20);
    p.CZ.reopen.changed(); await wait(20);  // only a switch or move: not an answer
    assert.ok(!p.els.reopenbanner.hidden, "switching tabs does not dismiss the offer");
  }

  // ---- reopen_mode: auto (the default) opens with no banner, ask shows it, off does nothing ----
  const autoOffer = { ...offer, mode: "auto" };
  {
    const p = page({ offer: autoOffer }); load(p);
    await wait(300);
    assert.ok(p.els.reopenbanner.hidden && p.els.reopenbanner.innerHTML === "", "auto: no banner");
    await wait(1200);
    same(p.opens, ["c1", "c2", "c3", "c4"], "auto: opened in saved order");
    same(p.term.snapshot(), { ids: ["c1", "c2", "c3", "c4"], active: "c3" }, "auto: all four are tabs, c3 active");
    assert.strictEqual(p.view.v, "term:" + p.term.tabFor("chat", "c3").sid, "auto: the previously active chat is in front");
    assert.ok(p.toasts.includes("Reopened 4 chats."), p.toasts.join("|"));
    assert.ok(p.els.reopenbanner.hidden, "auto: never a banner");
    await wait(700);
    assert.strictEqual(p.saved.length, 0, "auto: the list on disk is left alone");
  }
  {
    const p = page({ offer: autoOffer }); load(p); await wait(50);
    await p.term.open("chat", "z1", { title: "Z" });  // while the auto-reopen runs
    await wait(300);
    assert.strictEqual(p.saved.length, 0, "auto: nothing saved while it runs");
    await wait(2200);
    assert.ok(p.saved.length >= 1 && p.saved.at(-1)[0].includes("z1"), "and the person's own tab is saved once it is done: " + JSON.stringify(p.saved));
  }
  {
    const p = page({ offer: autoOffer }); load(p); await wait(1500);
    await p.term.close(p.term.tabFor("chat", "c4").sid); await wait(700);
    same(p.saved.at(-1), [["c1", "c2", "c3"], "c3"], "auto: after it finishes, the person's own changes save again");
  }
  {
    const live = [{ session_id: "s9", title: "Live", kind: "chat", status: "running", attached: true, ident: "c2" }];
    const p = page({ live, offer: autoOffer }); load(p); await wait(1500);
    same(p.opens, ["c1", "c3", "c4"], "auto after a reload: the chat that is already open is not opened again");
    same(p.term.snapshot().ids, ["c2", "c1", "c3", "c4"].sort(), "no duplicates");
  }
  {
    const p = page({ live: [1, 2, 3, 4].map((i) => ({ session_id: "s" + (i + 20), title: "c" + i, kind: "chat", status: "running", attached: true, ident: "c" + i })), offer: autoOffer });
    load(p); await wait(800);
    same(p.opens, [], "auto: everything is already open: nothing to do");
    assert.strictEqual(p.toasts.length, 0, "and nothing to say");
  }
  {
    const p = page({ offer: autoOffer }); load(p); p.CZ.term.open = async () => null; await wait(1800);
    assert.ok(p.toasts.some((t) => t.includes("4 chats couldn't be reopened") && !t.includes("Reopened")), p.toasts.join("|"));
  }
  {
    const p = page({ offer: { ...offer, mode: "off" } }); load(p); await wait(500);
    same(p.opens, [], "off: nothing opens");
    assert.ok(p.els.reopenbanner.hidden, "off: no banner");
    const q = page({ offer }); load(q); await wait(500);   // no mode at all behaves as ask
    same(q.opens, [], "ask: nothing opens by itself");
    assert.ok(!q.els.reopenbanner.hidden, "ask: banner");
  }
  {
    const p = page({ app: false, snapshot: { open_tabs: { chats: offer.chats, active: "c3" } } }); load(p); await wait(500);
    same(p.opens, [], "preview: never auto-opens unless the snapshot asks");
    assert.ok(!p.els.reopenbanner.hidden);
  }

  // ---- auto mode only jumps to the active chat if the person has not touched the page since it loaded ----
  {
    const p = page({ offer: autoOffer }); load(p);
    await wait(50);
    p.handlers.keydown({ key: "a" });  // typing in search, say
    await wait(1500);
    same(p.opens, ["c1", "c2", "c3", "c4"], "the chats still open");
    assert.ok(!p.view.v.startsWith("term:"), "but the view is left alone: " + p.view.v);
    assert.ok(p.toasts.includes("Reopened 4 chats."), p.toasts.join("|"));
  }
  {
    const p = page({ offer: autoOffer }); load(p);
    await wait(50);
    p.els.upop = p.els.upop || p.CZ.$("upop"); p.els.upop.hidden = false;  // the usage popover is open
    await wait(1500);
    assert.ok(!p.view.v.startsWith("term:"), "an open popover also stops the jump");
  }
  {
    const p = page({ offer: autoOffer }); load(p);
    await wait(50);
    p.handlers.pointerdown({});
    await wait(1500);
    assert.ok(!p.view.v.startsWith("term:"), "a click stops the jump too");
    const q = page({ offer: { ...offer, mode: "ask" } }); load(q); await wait(30);
    q.handlers.keydown({ key: "x" });
    q.fakeClick = true;
    await q.CZ.reopen.reopenAll();
    assert.ok(q.view.v.startsWith("term:"), "ask mode: they clicked Reopen, so the jump stays");
  }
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
  // ---- reopening never undoes the person's own drag ----
  {
    const live = ["c1", "c2"].reverse().map((id, i) => ({ session_id: "s" + (i + 30), title: id, kind: "chat", status: "running", attached: false, ident: id }));
    const p = page({ live, offer }); load(p); await wait(100);
    same(p.term.snapshot().ids, ["c1", "c2"], "adopted in saved order");
    const t = p.term.tabFor("chat", "c1");
    p.els.tabs.handlers.keydown({ target: { closest: () => ({ dataset: { tabGo: t.sid } }) }, ctrlKey: true, shiftKey: true, altKey: false, key: "ArrowRight", preventDefault() {} });
    same(p.term.snapshot().ids, ["c2", "c1"], "the person moved c1");
    await p.CZ.reopen.reopenAll();
    same(p.term.snapshot().ids, ["c2", "c1", "c3", "c4"], "their order is kept; the new chats go after");
  }
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_reopen_scenarios():
    done = subprocess.run([NODE, "-e", CASES, str(UI)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
