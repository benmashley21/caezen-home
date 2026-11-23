/* Caezen Home early warning for a changed Claude Code chat file format: a dismissible banner under the top bar
   when the app can no longer read some or all chats. In the app it asks window.pywebview.api.chat_format_status();
   in the preview it shows nothing unless window.CAEZEN_SNAPSHOT.format_status is set (so tests can drive it).
   Dismissing hides the banner until the status or Claude Code version changes (the backend remembers it). */
const CZFormat = (() => {
  const $ = (id) => document.getElementById(id);
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const POLL_MS = 5 * 60 * 1000;
  const MAX_EXAMPLES = 5;
  const SAFE = "Your chats are safe — this only affects what Caezen Home can show.";
  let status = null;       // the last status the page got
  let detailsOpen = false;
  let painted = null;      // what is on screen, so an unchanged status doesn't repaint (and re-announce) the banner
  const dismissedHere = new Set(); // preview only: the app keeps this in format-check.json

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = (m) => { if (window.CZ && CZ.toast) CZ.toast(m); };

  async function fetchStatus(force) {
    if (isApp()) return window.pywebview.api.chat_format_status(!!force);
    return (window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.format_status) || null;
  }

  const total = (s) => (typeof s.total === "number" ? s.total : (s.affected || 0) + (s.parsed || 0));

  // The examples to list (at most MAX_EXAMPLES) and how many more chats are affected than are listed.
  function examples(s) {
    const all = s.examples || [];
    const shown = all.slice(0, MAX_EXAMPLES);
    return { shown, more: Math.max((s.affected || 0), all.length) - shown.length };
  }

  function summary(s) {
    const bits = [];
    if (s.version) bits.push(`Claude Code ${s.version}`);
    if (s.affected) bits.push(`${s.affected} of ${total(s)} chats affected`);
    else if ((s.missing_fields || []).length) bits.push(`affects: ${s.missing_fields.join(", ")}`);
    return bits.join(" · ");
  }

  // The text "Copy details" puts on the clipboard: enough to paste into a bug report.
  function detailsText(s) {
    const lines = [s.headline, "",
      `Claude Code version: ${s.version || "unknown"}` + (s.transcript_version ? ` (chat files written by ${s.transcript_version})` : ""),
      `Chat files found: ${s.files}; read: ${s.parsed}; couldn't read: ${s.affected}; skipped (not chats): ${s.ignored}`];
    if (s.bad_lines) lines.push(`Unreadable lines: ${s.bad_lines}`);
    if ((s.missing_fields || []).length) lines.push(`Missing everywhere: ${s.missing_fields.join(", ")}`);
    const ex = examples(s);
    if (ex.shown.length) {
      lines.push("", "Examples:", ...ex.shown.map((e) => `- ${e.file}: ${e.reason}`));
      if (ex.more > 0) lines.push(`…and ${ex.more} more`);
    }
    return lines.join("\n");
  }

  function html(s) {
    const tone = s.status === "broken" ? "bad" : "warn";
    const exs = examples(s);
    const ex = exs.shown.map((e) => `<li><code>${esc(e.file)}</code> <span>${esc(e.reason)}</span></li>`).join("")
      + (exs.more > 0 ? `<li class="fmt-more">…and ${exs.more} more</li>` : "");
    const extra = (s.missing_fields || []).length ? `<p>Missing in every chat: ${esc(s.missing_fields.join(", "))}.</p>` : "";
    const sum = summary(s);
    return `<div class="fmt ${tone}" role="alert">
      <svg class="i fmt-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-alert"/></svg>
      <div class="fmt-body">
        <p class="fmt-head">${esc(s.headline)}</p>
        <p class="fmt-sub">${esc(sum)}${sum ? ". " : ""}${esc(SAFE)}</p>
        <div class="fmt-details" id="fmt-details"${detailsOpen ? "" : " hidden"}>
          ${extra}${ex ? `<ul>${ex}</ul>` : ""}
          <p class="fmt-note">Checked ${s.files} chat file${s.files === 1 ? "" : "s"}; ${s.parsed} read, ${s.affected} couldn't be read.</p>
        </div>
      </div>
      <div class="fmt-actions">
        <button class="btn sm" type="button" data-fmt="details" aria-expanded="${detailsOpen}" aria-controls="fmt-details">Details</button>
        <button class="btn sm" type="button" data-fmt="copy">Copy details</button>
        <button class="btn sm ghost" type="button" data-fmt="dismiss" aria-label="Dismiss this notice"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-x"/></svg></button>
      </div>
    </div>`;
  }

  function paint() {
    const host = $("fmtbanner");
    if (!host) return;
    const s = status;
    const show = s && (s.status === "warning" || s.status === "broken") && !s.dismissed && !dismissedHere.has(s.key);
    // Everything that shows on screen, so a changed count or example repaints and a truly unchanged status doesn't.
    const sig = show ? [s.key, detailsOpen, s.headline, s.affected, s.total, (s.examples || []).slice(0, MAX_EXAMPLES).map((e) => e.file).join(",")].join("|") : "";
    if (painted === sig) return;
    painted = sig;
    host.hidden = !show;
    host.innerHTML = show ? html(s) : "";
  }

  function copy(text) {
    const fallback = () => {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      ta.remove();
      toast(ok ? "Details copied" : "Couldn't copy the details");
    };
    try { navigator.clipboard.writeText(text).then(() => toast("Details copied"), fallback); }
    catch (e) { fallback(); }
  }

  // The banner is gone, so keyboard focus needs a new home: the main pane, or the search box when that is hidden
  // (the terminal view).
  function focusAfterDismiss() {
    const main = $("main");
    if (main && !main.hidden && main.offsetParent !== null) {
      if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
      main.focus({ preventScroll: true });
      return;
    }
    const q = $("q");
    if (q) q.focus();
  }

  async function dismiss() {
    if (!status) return;
    const key = status.key;
    if (isApp()) status = Object.assign({}, status, { dismissed: true }); // the backend keeps it; the next fetch says so too
    else dismissedHere.add(key);
    paint();
    focusAfterDismiss();
    if (isApp()) { try { await window.pywebview.api.dismiss_chat_format_notice(key); } catch (e) { /* it comes back next start */ } }
  }

  async function refresh(force) {
    try {
      const next = await fetchStatus(force);
      if (next && next.key !== (status && status.key)) detailsOpen = false;
      status = next || null;
      if (status && status.status === "ok") dismissedHere.clear(); // healthy again: the next problem is news
    } catch (e) { status = null; }
    paint();
  }

  function onClick(e) {
    const b = e.target.closest("[data-fmt]");
    if (!b || !status) return;
    if (b.dataset.fmt === "details") {
      detailsOpen = !detailsOpen; paint();
      const d = $("fmtbanner").querySelector('[data-fmt="details"]');
      if (d) d.focus();
    } else if (b.dataset.fmt === "copy") copy(detailsText(status));
    else if (b.dataset.fmt === "dismiss") dismiss();
  }

  function start() {
    const host = $("fmtbanner");
    if (host) host.addEventListener("click", onClick);
    refresh(false);
    setInterval(() => refresh(false), POLL_MS);
    window.addEventListener("focus", () => refresh(false)); // the backend caches, so this is cheap
  }

  if (isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);
  return { refresh, detailsText, paint };
})();
window.CZFormat = CZFormat;
