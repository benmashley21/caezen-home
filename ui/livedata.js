/* Caezen Home live data: keeps the page current while the app is open. A chat started from New chat has no transcript
   until its first message, and a chat started outside the app never announces itself, so the page asks the app to rescan
   (Api.poll_data) every 30 s, when the window gets focus or shows again, and every 10 s while a new chat's tab waits for its
   first message (not for more than 5 minutes). Nothing polls while the window is hidden. The page is redrawn only when the chats, projects or live states changed, and only when that would not disturb anyone: not under
   an open menu, popover or dialog, a field being typed in, or a drag. When the app says its last scan failed (scan_failed, or the
   whole load failed) the page does not wait out the 30 s: it asks again after 3 s, then 6, 12, 24 s, until a scan succeeds. Settings and terminal tabs keep their page; only the
   rail and footer follow. A redraw put off for any of those is tried again every 2 s until it goes through. */
(() => {
  const CZ = window.CZ;
  const { $ } = CZ;
  const POLL_MS = 30000;
  const FAST_MS = 10000;
  const GAP_MS = 5000;   // a focus event is not worth a rescan if one just ran
  const RETRY_MS = 2000;
  const AGAIN_MS = 3000;  // the first look again after a failed scan; doubles up to POLL_MS
  const limits = { drag: 15000 };  // a drag that never reports its end (its row was redrawn away) stops counting after this
  let last = 0, running = false, queued = false, stale = false, retry = 0, dragging = false, dragT = 0, again = 0, failures = 0;

  // What the page draws from: not `now`, and not `needs` (the Needs you row paints itself, in CZAlerts.sync).
  const shape = (d) => JSON.stringify([d.projects, d.chats, d.live, d.suggestions]);
  const call = (name) => window.pywebview.api[name]();

  // True when the page in front is not drawn from the data (Settings, a live terminal): only the rail and footer follow.
  function railOnly() {
    const view = CZ.getView();
    return view === "settings" || (view.startsWith("term:") && CZ.term.has(view.slice(5)));
  }

  function disturbing() {
    const pop = $("upop");
    if (!$("menu").hidden || !$("tabmenu").hidden || (pop && !pop.hidden) || dragging || document.querySelector("dialog[open]")) return true;
    const a = document.activeElement;
    const typing = a && a.matches && a.matches("input, textarea, select, [contenteditable]");
    return !!(typing && ($("rail").contains(a) || (!railOnly() && $("main").contains(a))));
  }

  // The focused element in the rail or page as [container, selector], so a redraw can hand focus back to its replacement
  // in the same container (the tab bar has a Home button too).
  function focusKey() {
    const a = document.activeElement;
    const box = [$("rail"), $("main")].find((b) => b.contains(a));
    if (!box || a === box) return null;
    if (a.id) return [box, `#${CSS.escape(a.id)}`];
    const attrs = [...a.attributes].filter((x) => x.name.startsWith("data-")).map((x) => `[${x.name}="${CSS.escape(x.value)}"]`);
    return attrs.length ? [box, a.tagName.toLowerCase() + attrs.join("")] : null;
  }

  function redraw() {
    const key = focusKey();
    if (railOnly()) { CZ.renderRail(); CZ.renderFoot(); } else CZ.render();
    const again = key && key[0].querySelector(key[1]);
    if (again && again !== document.activeElement) again.focus({ preventScroll: true });
  }

  function settle() {
    clearTimeout(retry);
    if (!stale) return;
    if (disturbing()) { retry = setTimeout(settle, RETRY_MS); return; }
    stale = false;
    redraw();
  }

  // After data that came from a failed scan (the chat list empty because the helper could not run, say) look again soon.
  function recheck(d) {
    clearTimeout(again);
    if (!d || !(d.ok === false || d.scan_failed)) { failures = 0; return; }
    const wait = Math.min(AGAIN_MS * 2 ** failures, POLL_MS);
    failures += 1;
    again = setTimeout(tick, wait);  // while the window is hidden this does nothing; showing it again polls
  }

  // Takes the app's latest data. The Needs you row and red dots always follow; the rest of the page when it changed.
  function apply(d) {
    recheck(d);
    if (!d || d.ok === false) return;
    const changed = shape(d) !== shape(CZ.getData());
    CZ.setData(d);
    CZ.term.linkNew();
    if (changed) stale = true;
    settle();
    CZAlerts.sync();
  }

  // Asks the app for fresh data. Only one scan runs at a time; with { queue: true } (after the person changed something,
  // such as dismissing a Needs you item) a request that arrives meanwhile runs once more when the scan ends.
  async function pollNow(opts) {
    if (!CZ.isApp()) return;
    if (running) { if (opts && opts.queue) queued = true; return; }
    running = true;
    last = Date.now();
    try { await CZ.dataLoaded(); apply(await call("poll_data")); } catch (e) { /* the next poll tries again */ }
    finally { running = false; }
    if (queued) { queued = false; pollNow(); }
  }

  const tick = () => { if (!document.hidden) pollNow(); };
  const since = (ms) => Date.now() - last >= ms;
  CZ.live = { pollNow, apply, limits, redraw };
  CZ.dataLoaded().then(() => recheck(CZ.getData()));  // the first load may already have failed
  setInterval(tick, POLL_MS);
  // A new chat's tab stays "new" until its first message, so while one waits, look more often.
  setInterval(() => { if (CZ.term.awaitingChat() && since(FAST_MS - 500)) tick(); }, FAST_MS);
  window.addEventListener("focus", () => { if (since(GAP_MS)) tick(); });
  document.addEventListener("visibilitychange", () => { if (since(GAP_MS)) tick(); });  // does nothing while hidden

  const dragOff = () => { dragging = false; clearTimeout(dragT); };
  document.addEventListener("dragstart", () => { dragging = true; clearTimeout(dragT); dragT = setTimeout(dragOff, limits.drag); }, true);
  ["dragend", "drop", "pointerup"].forEach((t) => document.addEventListener(t, dragOff, true));
})();
