/* Caezen Home "reopen your chat tabs from last time". Two halves:
   - Saving: term.js calls CZ.reopen.changed() whenever the open chat tabs change; a debounced save sends the chat ids in
     tab order, and which chat was in front, to the app (save_open_tabs). Terminals die with the app, only the list lives on.
   - Offering: at start-up the app says which saved chats still exist and are not archived (open_tabs_offer). A quiet
     banner offers to reopen them. Nothing opens until the person clicks Reopen. Preview mode reads
     window.CAEZEN_SNAPSHOT.open_tabs = {chats: [{id, title, project}], active} instead, so tests can drive it. */
const CZReopen = (() => {
  const CZ = window.CZ;
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const SAVE_MS = 500;      // tabs change in bursts (drag, close several): save once things settle
  const GAP_MS = 250;       // between tabs when reopening, so the app isn't flooded with terminals
  const PROGRESS_FROM = 4;  // show "Reopening 2 of 6" when more than 3 chats
  const MAX_TITLES = 5;

  let offer = null;         // {chats: [{id, title, project}], active} while the banner is up
  let busy = false;         // reopening in progress: the list is not saved until it is done, so a half-restored set never replaces it
  let progress = "";
  let timer = 0;
  let lastSaved = null;     // the last list sent, so an unchanged one is not sent again
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ----- saving -----

  function flush() {
    clearTimeout(timer);
    timer = 0;
    if (!isApp() || busy || !CZ.term) return;
    const { ids, active } = CZ.term.snapshot();
    const key = JSON.stringify([ids, active]);
    if (key === lastSaved) return;
    lastSaved = key;
    try {
      const p = window.pywebview.api.save_open_tabs(ids, active);
      if (p && p.catch) p.catch(() => { lastSaved = null; });  // try again at the next change
    } catch (e) { lastSaved = null; }
  }

  function changed() {
    if (!isApp() || busy) return;
    clearTimeout(timer);
    timer = setTimeout(flush, SAVE_MS);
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
    host.hidden = !offer;
    host.innerHTML = offer ? html() : "";
  }

  function hideOffer() {
    offer = null;
    paint();
    const main = $("main");  // the banner had the focus: give it to the main pane
    if (main && !main.hidden) {
      if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
      main.focus({ preventScroll: true });
    }
  }

  function setOffer(next) {
    const chats = next && Array.isArray(next.chats) ? next.chats.filter((c) => c && c.id) : [];
    offer = chats.length ? { chats, active: next.active || null } : null;
    paint();
    return !!offer;
  }

  async function fetchOffer() {
    if (isApp()) return window.pywebview.api.open_tabs_offer();
    const fake = window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.open_tabs;
    return fake ? { ok: true, enabled: true, ...fake } : null;
  }

  // Open every offered chat as a background tab, one at a time, in the saved order; then bring the one that was in
  // front to the front. Landing on that one is the only focus change: it is the chat the person was in, and they just
  // asked for it back. The others never take focus, so a keystroke meant for something else can't land in a terminal.
  async function reopenAll() {
    if (!offer || busy) return;
    const { chats, active } = offer;
    busy = true;
    let failed = 0;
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
      if (!tab) failed += 1;
      else if (c.id === active) front = tab;
      if (i < chats.length - 1) await sleep(GAP_MS);
    }
    busy = false;
    progress = "";
    offer = null;
    paint();
    if (front) { CZ.setView(`term:${front.sid}`); CZ.render(); }
    else CZ.render();
    if (failed) CZ.toast(`${failed} chat${failed === 1 ? "" : "s"} couldn't be reopened`);
    flush();  // one save of the restored set
  }

  function onClick(e) {
    const b = e.target.closest("[data-reopen]");
    if (!b) return;
    if (b.dataset.reopen === "go") reopenAll();
    else if (b.dataset.reopen === "skip" && !busy) hideOffer();  // the saved list stays until the tabs change
  }

  async function start() {
    const host = $("reopenbanner");
    if (host) host.addEventListener("click", onClick);
    window.addEventListener("pagehide", flush);
    try {
      const r = await fetchOffer();
      if (r && r.ok !== false && r.enabled !== false) setOffer(r);
    } catch (e) { /* no offer: nothing is lost */ }
  }

  if (isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);
  return { changed, flush, reopenAll, setOffer, hideOffer, html, onClick };
})();
window.CZReopen = CZReopen;
window.CZ.reopen = CZReopen;  // term.js reports tab changes to it
