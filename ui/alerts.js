/* Caezen Home alerts on the page: the Needs you row on Home, in-app toasts for new items, the red dots on projects,
   the gear menu with the alert toggles, and the usage pill's pulse. Reads CZ.getData() for the data it shows.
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

  // ----- the gear menu: the three alert toggles, kept per computer -----

  const TOGGLES = [
    ["needs_input", "Notify when a chat needs me"],
    ["finished", "Notify when a chat finishes"],
    ["usage", "Usage alerts at 80% and 95%"],
    ["git_fetch", "Fetch Git repos in the background every 15 min"],
  ];

  const REOPEN = [["auto", "Reopen my chats"], ["ask", "Ask me first"], ["off", "Don't reopen"]];

  // Arrowing through the radios changes the choice at every step: save once it settles, and show what was saved.
  let modeTimer = 0;
  let modeSeq = 0;
  function saveMode(value) {
    clearTimeout(modeTimer);
    const seq = ++modeSeq;
    modeTimer = setTimeout(() => {
      call("set_alert_settings", { reopen_mode: value }).then((r) => {
        const saved = r && r.settings && r.settings.reopen_mode;
        if (saved && seq === modeSeq) $("gpop").querySelectorAll("[data-reopen-mode]").forEach((x) => { x.checked = x.value === saved; });
      });
    }, 300);
  }

  function gearHtml() {
    const reopen = `<fieldset class="rset" data-reopen-set><legend>When Caezen Home starts</legend>` +
      REOPEN.map(([v, t]) => `<label class="tog"><input type="radio" name="reopen_mode" value="${v}" data-reopen-mode> <span>${t}</span></label>`).join("") +
      `</fieldset>`;
    return TOGGLES.map(([key, text]) => `<label class="tog"><input type="checkbox" data-alert-set="${key}"> <span>${text}</span></label>`).join("") + reopen +
      `<label class="tog" data-startup-row><input type="checkbox" data-startup-set> <span>Start Caezen Home when I sign in</span></label>` +
      `<p class="note" data-variant-note hidden>Start with Windows is set by the main Caezen Home window.</p>` +
      `<p class="note">Saved on this computer only.</p>`;
  }

  async function openGear(open) {
    const pop = $("gpop");
    pop.hidden = !open;
    $("gear").setAttribute("aria-expanded", String(open));
    if (!open) return;
    const r = await call("alert_settings");
    const s = (r && r.settings) || { needs_input: true, finished: true, usage: true, reopen_mode: (window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.reopen_mode) || "auto" };
    pop.querySelectorAll("[data-alert-set]").forEach((box) => { box.checked = !!s[box.dataset.alertSet]; });
    pop.querySelectorAll("[data-reopen-mode]").forEach((r) => { r.checked = r.value === (s.reopen_mode || "auto"); });
    const st = await call("start_with_windows");
    // A variant window leaves Start with Windows to the main window, so the toggle is replaced by a note.
    const variant = !!CZ.getData().variant;
    pop.querySelector("[data-startup-row]").hidden = variant;
    pop.querySelector("[data-variant-note]").hidden = !variant;
    pop.querySelector("[data-startup-set]").checked = !!(st && st.enabled);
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
    const wrap = document.createElement("span");
    wrap.className = "gearwrap";
    wrap.innerHTML = `<button class="btn ghost gear" id="gear" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="gpop" aria-label="Settings" title="Settings"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-sliders"/></svg></button>
      <div class="upop gpop" id="gpop" role="dialog" aria-label="Settings" hidden>${gearHtml()}</div>`;
    $("newchat").before(wrap);
    $("gear").addEventListener("click", () => openGear($("gpop").hidden));
    $("gpop").addEventListener("change", (e) => {
      const box = e.target.closest("[data-alert-set]");
      if (box) call("set_alert_settings", { [box.dataset.alertSet]: box.checked });
      const mode = e.target.closest("[data-reopen-mode]");
      if (mode && mode.checked) saveMode(mode.value);
      const startup = e.target.closest("[data-startup-set]");
      if (startup) {
        call("set_start_with_windows", startup.checked).then((r) => {
          if (!r || r.ok) return;
          startup.checked = !!r.enabled; // the shortcut was not changed, so the box shows what is true
          CZ.toast(r.message || "Couldn't change Start with Windows.");
        });
      }
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") openGear(false); });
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
