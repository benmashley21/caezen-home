/* Caezen Home live sync note: shows what the app's background sync check found. A conflict (projects changed on the other
   computer while this one has unsaved changes too) is a banner under the top bar that stays until it is settled, with
   "Use <machine>'s version" and "Keep this laptop's". An import that just happened is a short toast, "Updated with changes
   from <machine>", and the data is reloaded. Polls window.pywebview.api.sync_status() every 15 s and on window focus.
   In the preview it shows nothing unless window.CAEZEN_SNAPSHOT.sync is set, e.g. {conflict: {machine: "DESKTOP"}}. */
const CZSyncNote = (() => {
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const POLL_MS = 15 * 1000;
  let painted = "";

  async function fetchStatus() {
    if (isApp()) return window.pywebview.api.sync_status();
    return (window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.sync) || null;
  }

  const who = (c) => (c && c.machine) || "the other computer";

  function paint(conflict, clash) {
    const host = $("syncbanner");
    if (!host) return;
    const sig = (conflict ? who(conflict) : "") + "|" + (clash ? `${clash.name}|${who(clash)}` : "");
    if (sig === painted) return;
    painted = sig;
    host.hidden = !conflict && !clash;
    const warn = (head, actions) => `<div class="fmt warn" role="alert">
      <svg class="i fmt-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-alert"/></svg>
      <div class="fmt-body"><p class="fmt-head">${head}</p></div>${actions || ""}</div>`;
    host.innerHTML = (conflict ? warn(`Projects changed on ${CZ.esc(who(conflict))} while this laptop also has unsaved changes. Nothing is shared until you choose.`,
      `<div class="fmt-actions">
        <button class="btn sm" type="button" data-sync="theirs">Use ${CZ.esc(who(conflict))}'s version</button>
        <button class="btn sm" type="button" data-sync="mine">Keep this laptop's</button>
      </div>`) : "") +
      (clash ? warn(`A project called “${CZ.esc(clash.name)}” is on both computers (shared from ${CZ.esc(who(clash))}) and couldn't be kept separate automatically. Tick Share on this computer's one to choose a single version. Nothing is shared until then.`) : "");
  }

  async function refresh() {
    let s = null;
    try { s = await fetchStatus(); } catch (e) { return; }
    paint(s && s.conflict, s && s.clash);
    if (s && s.notice) {
      if (window.CZ && CZ.toast) CZ.toast(s.notice);
      if (CZ.live) CZ.live.pollNow({ queue: true });  // the app reloaded its data: show it
    }
  }

  async function settle(choice) {
    const host = $("syncbanner");
    host.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    let r = null;
    try { r = isApp() ? await window.pywebview.api.sync_resolve(choice) : null; } catch (e) { r = null; }
    if (!(r && r.ok) && window.CZ && CZ.toast) CZ.toast((r && r.message) || "Couldn't settle the sync conflict.");
    host.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    await refresh();
    if (r && r.ok && CZ.live) CZ.live.pollNow({ queue: true });
  }

  function onClick(ev) {
    const b = ev.target.closest("[data-sync]");
    if (b) settle(b.dataset.sync);
  }

  function start() {
    const host = $("syncbanner");
    if (host) host.addEventListener("click", onClick);
    refresh();
    setInterval(refresh, POLL_MS);
    window.addEventListener("focus", refresh);
  }

  if (isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);
  return { refresh };
})();
window.CZSyncNote = CZSyncNote;
