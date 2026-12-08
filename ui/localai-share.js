/* Settings > Local AI > "Let other computers use this one": the switch, whether sharing is running, the addresses to type on
   the other computer, and the Windows Firewall rule. Drawn inside the Local AI section (localai.js) only while Local AI is
   "This computer". The app does the work (caezen_app_local_share.py); the details are read only while the switch is on, and
   the firewall change is a background job the page polls like the section's other slow steps. */
(() => {
  const CZ = window.CZ;
  const { esc } = CZ;
  const SH = { info: null, loading: false, busy: "" };
  const lai = () => CZ.localai;

  const firewallLine = (f, off) => {
    const btn = (act, label) => `<button class="btn sm" type="button" data-lai-act="${act}"${off ? " disabled" : ""}>${label}</button>`;
    if (f === "allowed") return `<p class="shelp">Windows Firewall: allowed ${btn("share-remove", "Remove firewall rule")}</p>`;
    if (f === "missing") return `<p class="shelp">Windows Firewall: not set up, so other computers can't reach this one yet. ${btn("share-allow", "Allow through Windows Firewall")} Windows will ask for permission.</p>`;
    if (f === "unknown") return `<p class="shelp">Windows Firewall: couldn't check. ${btn("share-allow", "Allow through Windows Firewall")} Windows will ask for permission.</p>`;
    return "";
  };

  function details(i, off) {
    if (!i) return `<p class="shelp">Looking…</p>`;
    const addrs = !i.running ? "" : (i.addresses || []).map((a) => `<li><span class="sval">${esc(a.url)}</span> <span class="shelp">${esc(a.label)}</span>
      <button class="btn sm" type="button" data-lai-act="share-copy" data-lai-url="${esc(a.url)}" aria-label="Copy ${esc(a.url)}">Copy</button></li>`).join("");
    return `<p class="shelp ${i.running ? "" : "swhy"}" id="lai-share-status">${i.running ? `Sharing (port ${esc(i.port)}).` : `Not running. ${esc(i.error || "")}`}</p>
      ${addrs ? `<ul class="slai-addrs" aria-label="Addresses for the other computer">${addrs}</ul>
        <p class="shelp">On the other computer, choose Another computer and type one of these addresses.</p>` : i.running ? `<p class="shelp">No network address was found for this computer.</p>` : ""}
      ${firewallLine(i.firewall, off)}`;
  }

  // The block, or "" when it does not apply. Asks the app for the details once, the first time it is drawn with the switch on.
  function html(s) {
    if (s.mode !== "this") return "";
    const off = !!(s.variant_reason || SH.busy);
    if (s.share && !SH.info && !SH.loading && !s.variant_reason) load();
    return `<div class="slai-share"><div class="slai-line"><input class="sw" type="checkbox" role="switch" id="lai-share" data-lai-act="share-toggle" aria-describedby="lai-share-h"${s.share ? " checked" : ""}${off ? " disabled" : ""}>
      <label for="lai-share"><b>Let other computers use this one</b></label></div>
      <p class="shelp" id="lai-share-h">No password yet: any device on your home network or Tailscale can use your models. They can't download or delete them. It works on any network, so switch it off if this computer joins public Wi-Fi.</p>
      ${s.share && !s.variant_reason ? details(SH.info, !!SH.busy) : ""}</div>`;
  }

  async function load() {
    SH.loading = true;
    const r = await lai().safe("local_ai_share_state");
    SH.loading = false;
    SH.info = r.ok ? r : { running: false, error: r.message || "Couldn't read the sharing state.", port: 11435, addresses: [], firewall: "unknown" };
    lai().paint();
  }

  async function toggle(box) {
    const want = box.checked;
    SH.busy = "toggle";
    const r = await lai().safe("local_ai_save", { local_ai_share: want });
    SH.info = null;
    if (r.ok) lai().setState(r); else lai().say(r.message, true);
    // The app starts the gatekeeper just after the save, and may retry a busy port for ~10 s: look until it runs or says why not.
    for (let n = 0; r.ok && want && n < 24 && CZ.getView() === "settings"; n++) {
      const st = await lai().safe("local_ai_share_state");
      if (st.ok) SH.info = st;
      if (!st.ok || st.running || st.error) break;
      await new Promise((res) => setTimeout(res, CZ.isApp() ? 500 : 0));
    }
    SH.busy = "";
    if (CZ.getView() === "settings") lai().paint();
  }

  async function firewall(method, working) {
    SH.busy = "firewall";
    lai().say(working);
    lai().paint();
    const j = await lai().runJob(() => lai().safe(method));
    SH.busy = "";
    if (!j) return;
    const res = j.result || { ok: false, error: "No answer." };
    if (SH.info && res.firewall) SH.info.firewall = res.firewall;
    lai().say(res.ok ? "Done." : res.error, !res.ok);
    lai().paint();
  }

  function copy(url) {
    const done = (ok) => CZ.toast(ok ? "Address copied" : "Couldn't copy the address");
    try { navigator.clipboard.writeText(url).then(() => done(true), () => done(false)); } catch (e) { done(false); }
  }

  const main = CZ.$("main");
  main.addEventListener("change", (e) => { const b = e.target.closest('[data-lai-act="share-toggle"]'); if (b && b.closest(".settings-page")) toggle(b); });
  main.addEventListener("click", (e) => {
    const b = e.target.closest("[data-lai-act]");
    if (!b || !b.closest(".settings-page") || SH.busy) return;
    const act = b.dataset.laiAct;
    if (act === "share-copy") copy(b.dataset.laiUrl);
    else if (act === "share-allow") firewall("local_ai_share_allow_firewall", "Waiting for Windows permission…");
    else if (act === "share-remove") firewall("local_ai_share_remove_firewall", "Waiting for Windows permission…");
  });

  CZ.localaiShare = { html, reset: () => { SH.info = null; SH.busy = ""; } };
})();
