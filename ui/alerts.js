/* Caezen Home alerts on the page: the Needs you row on Home, in-app toasts for new items, the red dots on projects,
   the gear button that opens Settings, and the usage pill's pulse. Reads CZ.getData() for the data it shows.
   The toasts from the desktop come from the app itself (caezen_alerts); these are the in-window ones. */
const CZAlerts = (() => {
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const call = (name, ...args) => (isApp() ? window.pywebview.api[name](...args) : Promise.resolve(null));
  const VERB = { needs_input: "needs you", finished: "finished", failed: "failed" };
  const LABEL = { needs_input: "Needs you", finished: "Finished", failed: "Failed" };
  const POLL_MS = 30000;
  const PULSE_MS = 6000;
  let seen = null;  // keys of the needs items already announced; null until the first sync, which announces nothing
  let alertAt = 0;

  const itemKey = (r) => `${r.sid}:${r.kind}:${r.at}`;
  const needs = () => (CZ.getData().needs || []);
  const chatOf = (sid) => CZ.getData().chats.find((c) => c.id === sid);

  function needsHtml() {
    const rows = needs();
    const items = rows.map((r) => `<li class="nrow ${r.kind}">
        <span class="ndot" aria-hidden="true"></span>
        <span class="nt" title="${CZ.esc(r.title)}">${CZ.esc(r.title)}</span>
        <span class="nk">${LABEL[r.kind] || r.kind}</span>
        <button class="btn sm" type="button" data-need-open="${CZ.esc(r.sid)}">Open</button>
        ${r.kind === "needs_input" ? "" : `<button class="btn sm ghost" type="button" data-need-dismiss="${CZ.esc(r.sid)}" aria-label="Dismiss ${CZ.esc(r.title)}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-x"/></svg></button>`}
      </li>`).join("");
    return `<section class="needs" id="needsRow" aria-label="Needs you"${rows.length ? "" : " hidden"}>
      <h4>Needs you</h4><ul>${items}</ul></section>`;
  }

  function paint() {
    const row = $("needsRow");
    if (row) row.outerHTML = needsHtml();
  }

  // Open on a Needs row: the chat in an in-app terminal tab (re-using its tab if one is open), never a Windows Terminal window.
  function openNeed(sid) {
    const chat = chatOf(sid);
    const row = needs().find((r) => r.sid === sid);
    const project = chat && CZ.getData().projects.find((p) => p.key === chat.project);
    CZ.term.open("chat", sid, {
      title: (chat && chat.title) || (row && row.title) || "Chat",
      color: project && project.color,
      projectKey: chat && chat.project,
      focusExisting: true,
    });
  }

  function markDots() {
    const count = {};
    needs().forEach((r) => {
      const chat = chatOf(r.sid);
      if (chat) count[chat.project] = (count[chat.project] || 0) + 1;
    });
    document.querySelectorAll("[data-dot]").forEach((el) => { el.hidden = !count[el.dataset.dot]; });
  }

  // Called after every render or data change. Announces items new since the last sync, then repaints the row and dots.
  function sync() {
    const current = needs();
    const keys = new Set(current.map(itemKey));
    if (seen !== null) {
      current.filter((r) => !seen.has(itemKey(r))).forEach((r) => CZ.toast(`${r.title} ${VERB[r.kind] || r.kind}`));
    }
    seen = keys;
    paint();
    markDots();
  }

  async function pollUsage() {
    if (!isApp()) return;
    try {
      const snap = await call("usage");
      if (!snap) return;
      if (snap.alert_at && snap.alert_at !== alertAt && alertAt !== 0) {
        const btn = $("ubtn");
        btn.classList.add("pulse");
        setTimeout(() => btn.classList.remove("pulse"), PULSE_MS);
      }
      alertAt = snap.alert_at || alertAt;
    } catch (e) { /* the banner keeps its last reading */ }
  }

  async function poll() {
    if (!isApp()) return;
    try {
      const d = await call("get_data");
      if (d && d.ok !== false) { CZ.setData(d); sync(); }
    } catch (e) { /* the next poll tries again */ }
  }

  function init() {
    const gear = document.createElement("button");
    gear.className = "btn ghost gear";
    gear.id = "gear";
    gear.type = "button";
    gear.setAttribute("aria-pressed", "false");
    gear.setAttribute("aria-label", "Settings");
    gear.title = "Settings (Ctrl+,)";
    gear.innerHTML = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-sliders"/></svg>`;
    $("newchat").before(gear);
    gear.addEventListener("click", () => CZ.settings.toggle()); // the page lives in settings.js
    document.addEventListener("click", (e) => {
      const open = e.target.closest("[data-need-open]");
      if (open) { openNeed(open.dataset.needOpen); return; }
      const dismiss = e.target.closest("[data-need-dismiss]");
      if (dismiss) call("dismiss_need", dismiss.dataset.needDismiss).then(() => poll());
    });
    setInterval(poll, POLL_MS);
    setInterval(pollUsage, POLL_MS);
  }
  init();

  return { needsHtml, sync, markDots };
})();
