/* Caezen Home "reopen your chat tabs from last time". Two halves:
   - Saving: term.js calls CZ.reopen.changed() whenever the open chat tabs change; a debounced save sends the chat ids in
     tab order, and which chat was in front, to the app (save_open_tabs). Terminals die with the app, only the list lives on.
     The saved list changes ONLY when the person opens, closes, reorders or switches tabs on purpose: nothing is saved
     before such a change on this page, nor while the offer is still waiting for an answer, and adopting terminals that
     survived a page reload is not a change.
   - Start-up: the app says which saved chats still exist and are not archived (open_tabs_offer), and the setting
     reopen_mode ("When Caezen Home starts"): "auto" reopens them straight away with no banner and a short toast,
     "ask" shows a quiet banner and nothing opens until the person clicks Reopen, "off" does nothing. Chats already
     open (terminals that survived a page reload) are never opened twice. Preview mode reads
     window.CAEZEN_SNAPSHOT.open_tabs = {chats: [{id, title, project}], active} and .reopen_mode (default "ask", so a
     preview never reopens anything by itself) and .reopen_limit (default 8) instead, so tests can drive it. */
const CZReopen = (() => {
  const CZ = window.CZ;
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const SAVE_MS = 500;      // tabs change in bursts (drag, close several): save once things settle
  const GAP_MS = 250;       // between tabs when reopening, so the app isn't flooded with terminals
  const PROGRESS_FROM = 4;  // show "Reopening 2 of 6" when more than 3 chats
  const MAX_TITLES = 5;
  const DEFAULT_AUTO_MAX = 8;  // the reopen_limit setting's default: more chats than the limit and "auto" asks instead, not a pile of sessions at every sign-in

  let interacted = false;   // pointer or key use since the page loaded: auto-reopen then never jumps to a chat under their hands
  let movesAtOffer = 0;     // tab moves so far when the offer was made: a later move is the person's own order
  let silent = false;       // auto mode: the chats open with no banner
  let autoMax = DEFAULT_AUTO_MAX;  // chats "auto" opens unasked, from the reopen_limit setting
  let savedOrder = [];      // the saved list's chat ids in order, so reopened tabs line up with adopted ones
  let offer = null;         // {chats: [{id, title, project}], active} while the banner is up
  let deciding = true;      // from page load until the offer fetch settles: the old list is left alone meanwhile
  let busy = false;         // reopening in progress: the list is not saved until it is done, so a half-restored set never replaces it
  let touched = false;      // the person has changed the tabs on this page: only then may the list be saved
  let held = [];            // chats a Reopen could not open: kept in the saved list in their place, so a hiccup costs nothing
  let heldOrder = [];       // the offer's order, to put held chats back where they were
  let heldActive = null;
  let progress = "";
  let timer = 0;
  let lastSaved = null;     // the last list sent, so an unchanged one is not sent again
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ----- saving -----

  // The open tabs with the held-back chats put back in the offer's order (after the chat that preceded them).
  function withHeld(ids, active) {
    const open = new Set(ids);
    held = held.filter((id) => !open.has(id));  // opened by now: no longer held
    if (!held.length) return { ids, active };
    const out = ids.slice();
    for (const id of heldOrder.filter((x) => held.includes(x))) {
      let at = 0;
      for (const prev of heldOrder.slice(0, heldOrder.indexOf(id))) { const i = out.indexOf(prev); if (i >= 0) at = i + 1; }
      out.splice(at, 0, id);
    }
    return { ids: out, active: active || (held.includes(heldActive) ? heldActive : null) };
  }

  function flush() {
    clearTimeout(timer);
    timer = 0;
    if (!isApp() || busy || deciding || !touched || offer || !CZ.term) return;
    const snap = CZ.term.snapshot();
    const { ids, active } = withHeld(snap.ids, snap.active);
    const key = JSON.stringify([ids, active]);
    if (key === lastSaved) return;
    lastSaved = key;
    const retry = () => { if (lastSaved === key) lastSaved = null; };  // try again at the next change
    try {
      const p = window.pywebview.api.save_open_tabs(ids, active);
      if (p && p.then) p.then((r) => { if (r && r.ok === false) retry(); }, retry);
    } catch (e) { retry(); }
  }

  // kind "open" / "close" is the person opening or closing a chat themselves: working instead of answering the offer
  // counts as "Not now", so the offer goes and saving starts. Switching or moving tabs does not answer it.
  function changed(kind) {
    if (!isApp() || busy) return;
    if (kind !== "link") touched = true;  // linking a new chat tab to its chat is not a deliberate change
    if (offer && (kind === "open" || kind === "close")) { offer = null; paint(); }
    clearTimeout(timer);
    if (!offer && !deciding) timer = setTimeout(flush, SAVE_MS);  // while the offer waits, the old list is left alone
  }

  // ----- the offer -----

  function names(chats) {
    const shown = chats.slice(0, MAX_TITLES).map((c) => `<li>${esc(c.title)}</li>`).join("");
    const more = chats.length - MAX_TITLES;
    return shown + (more > 0 ? `<li class="ro-more">and ${more} more</li>` : "");
  }

  function html() {
    const n = offer.chats.length;
    const head = progress || `Reopen ${n} chat${n === 1 ? "" : "s"} from last time?`;
    return `<div class="ro" role="group" aria-label="Reopen chats from last time">
      <svg class="i ro-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-refresh"/></svg>
      <div class="ro-body">
        <p class="ro-head">${esc(head)}</p>
        <ul class="ro-list">${names(offer.chats)}</ul>
      </div>
      <div class="ro-actions">
        <button class="btn sm primary" type="button" data-reopen="go"${busy ? " disabled" : ""}>Reopen</button>
        <button class="btn sm" type="button" data-reopen="skip"${busy ? " disabled" : ""}>Not now</button>
      </div>
    </div>`;
  }

  function paint() {
    const host = $("reopenbanner");
    if (!host) return;
    host.hidden = !offer || silent;
    host.innerHTML = offer && !silent ? html() : "";
  }

  function hideOffer() {
    offer = null;
    paint();
    if (touched) changed();  // tabs were changed while the offer waited: save them now
    const main = $("main");  // the banner had the focus: give it to the main pane
    if (main && !main.hidden) {
      if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
      main.focus({ preventScroll: true });
    }
  }

  function setOffer(next) {
    const chats = next && Array.isArray(next.chats) ? next.chats.filter((c) => c && c.id) : [];
    const open = (c) => !!(CZ.term && CZ.term.tabFor && CZ.term.tabFor("chat", c.id));  // already open (adopted): nothing to reopen
    const todo = chats.filter((c) => !open(c));
    offer = todo.length ? { chats: todo, active: next.active || null } : null;
    if (silent && todo.length > autoMax) silent = false;  // too many to open unasked: show the banner
    movesAtOffer = CZ.term && CZ.term.moves ? CZ.term.moves() : 0;
    lastSaved = JSON.stringify([chats.map((c) => c.id), next.active || null]);  // what is on disk, so an unchanged list is not rewritten
    paint();
    return !!offer;
  }

  // The reopen_limit setting ("Reopen automatically up to"); anything unreadable means the default.
  async function readLimit() {
    try {
      const raw = isApp() ? ((await window.pywebview.api.alert_settings()) || {}).settings?.reopen_limit
        : (window.CAEZEN_SNAPSHOT || {}).reopen_limit;
      const n = Number(raw);
      return Number.isInteger(n) && n > 0 ? n : DEFAULT_AUTO_MAX;
    } catch (e) { return DEFAULT_AUTO_MAX; }
  }

  async function fetchOffer() {
    if (isApp()) return window.pywebview.api.open_tabs_offer();
    const fake = window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.open_tabs;
    return fake ? { ok: true, mode: window.CAEZEN_SNAPSHOT.reopen_mode || "ask", ...fake } : null;
  }

  // Open every offered chat as a background tab, one at a time, in the saved order; then bring the one that was in
  // front to the front. Landing on that one is the only focus change: it is the chat the person was in, and they just
  // asked for it back. The others never take focus, so a keystroke meant for something else can't land in a terminal.
  async function reopenAll() {
    if (!offer || busy) return;
    const { chats, active } = offer;
    const startView = CZ.getView();
    const auto = silent;
    busy = true;
    let failed = 0;
    const missing = [];
    let front = null;
    for (let i = 0; i < chats.length; i += 1) {
      const c = chats[i];
      if (chats.length >= PROGRESS_FROM) { progress = `Reopening ${i + 1} of ${chats.length}…`; paint(); }
      const project = ((CZ.getData() || {}).projects || []).find((p) => p.key === c.project);
      let tab = null;
      try {
        tab = await CZ.term.open("chat", c.id, {
          title: c.title, color: project && project.color, projectKey: c.project, focusExisting: true, background: true,
        });
      } catch (e) { tab = null; }
      if (!tab) { failed += 1; missing.push(c.id); }
      else if (c.id === active) front = tab;
      if (i < chats.length - 1) await sleep(GAP_MS);
    }
    busy = false;
    progress = "";
    offer = null;
    paint();
    const moved = CZ.term.moves && CZ.term.moves() !== movesAtOffer;  // they dragged tabs meanwhile: keep their order
    if (CZ.term.applyOrder && savedOrder.length && !moved) CZ.term.applyOrder(savedOrder);
    // Only bring the chat to the front if the person is still where they started (not in Search or another tab). In auto
    // mode they did not ask for it, so also not if they have used the page since it loaded, or a menu is open: their
    // keystrokes must not land in a live Claude session.
    const hands = auto && (interacted || busyUi());
    if (front && !hands && CZ.getView() === startView) { CZ.setView(`term:${front.sid}`); CZ.render(); }
    else CZ.render();
    const plural = (n) => `${n} chat${n === 1 ? "" : "s"}`;
    if (silent) {  // auto mode: nothing was on screen, so say what happened
      const done = chats.length - failed;
      CZ.toast([done ? `Reopened ${plural(done)}.` : "", failed ? `${plural(failed)} couldn't be reopened.` : ""].filter(Boolean).join(" "));
    } else if (failed) CZ.toast(`${plural(failed)} couldn't be reopened`);
    silent = false;
    held = missing;
    heldOrder = chats.map((c) => c.id);
    heldActive = active;
    touched = true;  // clicking Reopen is a deliberate choice about the tabs
    flush();  // one save of the restored set, with any chat that failed to open still in it
  }

  function onClick(e) {
    const b = e.target.closest("[data-reopen]");
    if (!b) return;
    if (b.dataset.reopen === "go") reopenAll();
    else if (b.dataset.reopen === "skip" && !busy) hideOffer();  // the saved list stays until the tabs change
  }

  // The page data (projects, chats) arrives a moment after the scripts run; adopted tabs need it for their colour.
  // app.js signals when its first load has finished, so a machine with no projects or chats doesn't wait.
  async function dataReady() {
    const loaded = () => { const d = CZ.getData(); return !!d && ((d.projects || []).length > 0 || (d.chats || []).length > 0); };
    if (loaded()) return;
    if (CZ.dataLoaded) { await Promise.race([CZ.dataLoaded(), sleep(5000)]); return; }  // app.js settles it after the first load
    for (let i = 0; i < 100 && !loaded(); i += 1) await sleep(50);  // older app.js without the signal
  }

  // A menu or popover is open, or something other than the page itself has the keyboard.
  function busyUi() {
    const open = ["menu", "upop"].some((id) => { const e = $(id); return !!e && !e.hidden; });
    const a = document.activeElement;
    return open || !!(a && a !== document.body && a !== document.documentElement);
  }

  async function start() {
    for (const t of ["pointerdown", "keydown"]) document.addEventListener(t, () => { interacted = true; }, true);
    const host = $("reopenbanner");
    if (host) host.addEventListener("click", onClick);
    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });
    try {
      await dataReady();
      const r = await fetchOffer();
      autoMax = await readLimit();
      const ok = !!r && r.ok !== false && r.mode !== "off";
      // sessions that outlived a page reload become tabs again, in their old order
      if (CZ.term && CZ.term.adopt) await CZ.term.adopt(ok ? { order: (r.chats || []).map((c) => c.id), active: r.active } : null);
      savedOrder = ok ? (r.chats || []).map((c) => c.id) : [];
      silent = ok && r.mode === "auto";
      if (ok) setOffer(r);
      try {
        if (silent && offer) await reopenAll();  // deciding stays true until it is done: nothing is saved meanwhile
      } finally { silent = false; }
    } catch (e) { /* no offer: nothing is lost */ }
    deciding = false;
    if (!offer && touched) changed();  // tabs were changed while the offer was being fetched
  }

  if (isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);
  return { changed, flush, reopenAll, setOffer, hideOffer, html, onClick };
})();
window.CZReopen = CZReopen;
window.CZ.reopen = CZReopen;  // term.js reports tab changes to it
