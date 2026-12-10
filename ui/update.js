/* Caezen Home update notice: a slim banner under the top bar when the app's code on disk is newer than the code this
   window started with (a PR was merged under it). Polls window.pywebview.api.update_status() every 60 s and on window
   focus. Restart calls restart_app(); Later hides it until the version changes again. A second banner says an update is
   waiting but can't be applied automatically (status.blocked, status.reason); Dismiss hides it for this session (until the
   reason changes). In the preview it shows nothing unless window.CAEZEN_SNAPSHOT.update is set, e.g.
   {updated: true, from: "a", to: "b"} or {blocked: true, reason: "..."}. status.deps is the package install's outcome
   ({state: installed|restart|failed|manual, packages, message, command}): restart reuses the restart banner, failed and
   manual show the message with the command and Copy, installed shows nothing. */
const CZUpdate = (() => {
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const POLL_MS = 60 * 1000;
  let status = null;
  let later = null;     // the "to" version Later was pressed for
  let dismissed = null; // the can't-apply reason Dismiss was pressed for
  let painted = "";
  let fastPoll = 0;     // the quick re-check while packages are being installed

  async function fetchStatus() {
    if (isApp()) return window.pywebview.api.update_status();
    return (window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.update) || null;
  }

  const ICON = `<svg class="i fmt-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-alert"/></svg>`;
  const cmdLine = (cmd) => cmd ? `<p class="upd-cmd"><code data-upd-cmd>${CZ.esc(cmd)}</code> <button class="btn sm ghost" type="button" data-upd="copy">Copy</button></p>` : "";
  const restartBanner = (text) => `<div class="fmt warn" role="status">${ICON}
      <div class="fmt-body"><p class="fmt-head">${CZ.esc(text)}</p></div>
      <div class="fmt-actions">
        <button class="btn sm" type="button" data-upd="restart">Restart</button>
        <button class="btn sm ghost" type="button" data-upd="later">Later</button>
      </div></div>`;
  const commandBanner = (headAttr, text, cmd) => `<div class="fmt warn" role="status">${ICON}
      <div class="fmt-body"><p class="fmt-head" ${headAttr}>${text}</p>${cmdLine(cmd)}</div>
      <div class="fmt-actions"><button class="btn sm ghost" type="button" data-upd="dismiss">Dismiss</button></div></div>`;

  // Which banner, most urgent first: the code was updated; packages were changed under the running app; an update can't
  // be applied; packages couldn't be installed (deps.state failed or manual). "installed" is quiet: log only.
  function pick() {
    if (!status) return { sig: "" };
    const deps = status.deps || null;
    if (status.installing) return { sig: "i", kind: "i" };  // never offer Restart while packages are being installed
    if (status.updated && status.to !== later) return { sig: "u:" + String(status.to), kind: "u" };
    if (deps && deps.state === "restart" && deps.message !== later) return { sig: "r:" + deps.message, kind: "r" };
    if (status.blocked && status.reason && status.reason !== dismissed) return { sig: "b:" + status.reason, kind: "b" };
    if (deps && (deps.state === "failed" || deps.state === "manual") && deps.message !== dismissed) return { sig: "d:" + deps.message, kind: "d" };
    return { sig: "" };
  }

  function paint() {
    const host = $("updbanner");
    if (!host) return;
    const { sig, kind } = pick();
    if (sig === painted) return;
    painted = sig;
    host.hidden = !sig;
    if (kind === "b") {
      host.innerHTML = commandBanner("data-upd-blocked", `An update for Caezen Home is waiting, but it can't be applied automatically: ${CZ.esc(status.reason)}${status.command ? ":" : "."}`, status.command);
    } else if (kind === "d") {
      const d = status.deps;
      host.innerHTML = commandBanner("data-upd-deps", `${CZ.esc(d.message)}${d.command ? ":" : "."}`, d.command);
    } else if (kind === "i") {
      host.innerHTML = `<div class="fmt warn" role="status">${ICON}<div class="fmt-body"><p class="fmt-head" data-upd-installing>Installing new packages…</p></div></div>`;
    } else if (kind === "r") {
      host.innerHTML = restartBanner(status.deps.message + ".");
    } else if (kind === "u") {
      host.innerHTML = restartBanner("Caezen Home was updated — restart to use the new version.");
    } else {
      host.innerHTML = "";
    }
  }

  async function refresh() {
    try { status = await fetchStatus(); } catch (e) { return; }
    paint();
    clearTimeout(fastPoll);
    if (status && status.installing) fastPoll = setTimeout(refresh, 3000);  // Restart comes back as soon as the install ends
  }

  async function restart() {
    const btn = $("updbanner").querySelector('[data-upd="restart"]');
    if (btn) btn.disabled = true;
    let r = null;
    try { r = isApp() ? await window.pywebview.api.restart_app() : null; } catch (e) { r = null; }
    if (r && r.ok) return; // the window is about to close
    if (btn) btn.disabled = false;
    if (window.CZ && CZ.toast) CZ.toast((r && r.message) || "Couldn't restart.");
  }

  function copyCommand() {
    const say = (m) => { if (window.CZ && CZ.toast) CZ.toast(m); };
    const cmd = (($("updbanner").querySelector("[data-upd-cmd]") || {}).textContent || "").trim();  // the one on show
    try { navigator.clipboard.writeText(cmd).then(() => say("Command copied"), () => say("Couldn't copy the command")); }
    catch (e) { say("Couldn't copy the command"); }
  }

  function onClick(ev) {
    const b = ev.target.closest("[data-upd]");
    if (!b) return;
    const kind = pick().kind;
    if (b.dataset.upd === "later") { later = kind === "r" ? status.deps.message : status && status.to; paint(); }
    else if (b.dataset.upd === "copy") copyCommand();
    else if (b.dataset.upd === "dismiss") { dismissed = kind === "d" ? status.deps.message : status && status.reason; paint(); }
    else restart();
  }

  function start() {
    const host = $("updbanner");
    if (host) host.addEventListener("click", onClick);
    refresh();
    setInterval(refresh, POLL_MS);
    window.addEventListener("focus", refresh); // the backend caches, so this is cheap
  }

  if (isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);
  return { refresh, paint };
})();
window.CZUpdate = CZUpdate;
