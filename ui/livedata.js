/* Caezen Home live data: keeps the page current while the app is open. A chat started from New chat has no transcript
   until its first message, and a chat started outside the app never announces itself, so the page asks the app to rescan
   (Api.poll_data) every 30 s, when the window gets focus again, and every 10 s while a new chat's tab waits for its first message. The page
   is redrawn only when the chats, projects or live states changed, and only when that would not disturb anyone: not under
   an open menu, popover or dialog, a field being typed in, or a drag. Settings and terminal tabs keep their page; only the
   rail and footer follow. A redraw put off for any of those is tried again every 2 s until it goes through. */
(() => {
  const CZ = window.CZ;
  const { $ } = CZ;
  const POLL_MS = 30000;
  const FAST_MS = 10000;
  const GAP_MS = 5000;   // a focus event is not worth a rescan if one just ran
  const RETRY_MS = 2000;
  let last = 0, running = false, stale = false, retry = 0, dragging = false;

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
    if (!$("menu").hidden || (pop && !pop.hidden) || dragging || document.querySelector("dialog[open]")) return true;
    const a = document.activeElement;
    const typing = a && a.matches && a.matches("input, textarea, select, [contenteditable]");
    return !!(typing && ($("rail").contains(a) || (!railOnly() && $("main").contains(a))));
  }

  // A selector for the focused element in the rail or page, so a redraw can hand focus back to its replacement.
  function focusKey() {
    const a = document.activeElement;
    if (!a || a === document.body || !($("rail").contains(a) || $("main").contains(a))) return "";
    if (a.id) return `#${CSS.escape(a.id)}`;
    const attrs = [...a.attributes].filter((x) => x.name.startsWith("data-")).map((x) => `[${x.name}="${CSS.escape(x.value)}"]`);
    return attrs.length ? a.tagName.toLowerCase() + attrs.join("") : "";
  }

  function redraw() {
    const key = focusKey();
    if (railOnly()) { CZ.renderRail(); CZ.renderFoot(); } else CZ.render();
    const again = key && document.querySelector(key);
    if (again && again !== document.activeElement) again.focus({ preventScroll: true });
  }

  function settle() {
    clearTimeout(retry);
    if (!stale) return;
    if (disturbing()) { retry = setTimeout(settle, RETRY_MS); return; }
    stale = false;
    redraw();
  }

  // Takes the app's latest data. The Needs you row and red dots always follow; the rest of the page when it changed.
  function apply(d) {
    if (!d || d.ok === false) return;
    const changed = shape(d) !== shape(CZ.getData());
    CZ.setData(d);
    CZ.term.linkNew();
    if (changed) stale = true;
    settle();
    CZAlerts.sync();
  }

  async function pollNow() {
    if (!CZ.isApp() || running) return;
    running = true;
    last = Date.now();
    try { await CZ.dataLoaded(); apply(await call("poll_data")); } catch (e) { /* the next poll tries again */ }
    finally { running = false; }
  }

  CZ.live = { pollNow, apply };
  setInterval(pollNow, POLL_MS);
  // A new chat's tab stays "new" for its whole life, so while one is open, look more often.
  setInterval(() => { if (CZ.term.awaitingChat() && Date.now() - last >= FAST_MS - 500) pollNow(); }, FAST_MS);
  window.addEventListener("focus", () => { if (Date.now() - last >= GAP_MS) pollNow(); });
  document.addEventListener("dragstart", () => { dragging = true; }, true);
  ["dragend", "drop"].forEach((t) => document.addEventListener(t, () => { dragging = false; }, true));
})();
