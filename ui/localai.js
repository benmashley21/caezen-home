/* Settings > Local AI: the section (what is set now, Set up..., Turn off, the access token) and the job runner the setup
   wizard (localai-wizard.js) shares. The section is drawn here rather than from the registry's generic rows: the app's
   answer to local_ai_state is all it needs, and that call never touches the network or runs `claude`. Anything that does
   (look for the server, install, download, test, register) is a background job: start it, then poll local_ai_job.
   The preview (no app) answers from localai-preview.js. The access token is typed into a password box, sent once and
   cleared from the box; the page is only ever told whether one is saved. */
(() => {
  const CZ = window.CZ;
  const { $, esc } = CZ;
  const MODES = { off: "Off", this: "This computer", other: "Another computer" };
  const ENGINES = { ollama: "Ollama", openai: "OpenAI-compatible server" };
  const TASKS = [["summarise", "Summarise"], ["extract", "Extract"], ["classify", "Classify"], ["draft", "Draft"], ["search", "Search (embeddings)"]];
  const L = { state: null, loading: false, status: "", statusErr: false, busy: "", wiz: null };

  // Without the app the preview answers, but only when the page was given a snapshot: a call before the app's bridge
  // is ready must fail, never report a made-up success.
  const call = (name, ...args) => {
    if (CZ.isApp()) return window.pywebview.api[name](...args);
    if (!window.CAEZEN_SNAPSHOT) return Promise.resolve({ ok: false, message: "Needs the app window." });
    return Promise.resolve((CZ.localaiPreview || {})[name](...args));
  };
  const safe = async (name, ...args) => {
    try { return (await call(name, ...args)) || { ok: false, message: "No answer from the app." }; }
    catch (e) { return { ok: false, message: String((e && e.message) || e) }; }
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const root = () => $("lai-root");
  const onPage = () => CZ.getView() === "settings";

  // Starts a job and waits for it, calling onProgress(job) on each poll. Resolves with the finished job, or with
  // {state: "refused", result: {ok: false, error}} when the app would not start it, or null when Settings was left.
  async function runJob(start, onProgress) {
    const r = await start();
    if (!r || !r.ok) return { state: "refused", result: { ok: false, error: (r && r.message) || "Couldn't start that." } };
    for (;;) {
      await sleep(CZ.isApp() ? 600 : 40);
      if (!onPage()) return null;
      const j = (await safe("local_ai_job")).job;
      if (j && j.id > r.job) return { state: "refused", result: { ok: false, error: "That step was replaced by a newer one." } };
      if (j && j.id === r.job) {
        if (onProgress) onProgress(j);
        if (j.state !== "running") return j;
      }
    }
  }

  // ----- drawing -----

  function modelsText(s) {
    const set = TASKS.filter(([t]) => s.models[t]).map(([t, label]) => `${label}: ${s.models[t]}`);
    return set.length ? set.join("; ") : "None chosen yet";
  }

  function tokenBlock(where) {
    const s = L.state;
    return `<div class="slai-token"><label for="lai-token-${where}">Access token (only if the server asks for one)</label>
      <div class="slai-line"><input id="lai-token-${where}" data-lai-token="${where}" type="password" autocomplete="off" spellcheck="false" aria-describedby="lai-token-${where}-h">
      <button class="btn sm" type="button" data-lai-act="token-save" data-lai-where="${where}"${s.variant_reason ? " disabled" : ""}>Save token</button>
      ${s.token_saved ? `<button class="btn sm" type="button" data-lai-act="token-clear"${s.variant_reason ? " disabled" : ""}>Clear token</button>` : ""}</div>
      <p class="shelp" id="lai-token-${where}-h">${s.token_saved ? "A token is saved." : "No token."} It is kept in Windows Credential Manager, never in the settings file, and is not shown again.</p></div>`;
  }
  const wantsToken = (mode, engine) => mode === "other" || engine === "openai";

  function registeredText(s) {
    if (s.registered === true) return "Yes, Claude Code can use it";
    if (s.registered === false) return "No";
    return `Not checked yet <button class="btn sm" type="button" data-lai-act="check-registration"${L.busy ? " disabled" : ""}>Check</button>`;
  }

  function summary() {
    const s = L.state;
    const on = s.mode !== "off";
    const row = (k, v) => `<div class="slai-r"><dt>${k}</dt><dd>${v}</dd></div>`;
    const off = L.busy || s.variant_reason ? " disabled" : "";
    const wizOn = !!L.wiz, onSummary = wizOn && L.wiz.step === "summary";  // the wizard's own summary says it all
    return `<span class="slabel" id="lai-title">Local AI</span>
      <p class="shelp">Claude Code stays in charge, but hands long logs, documents and first-pass sorting to a free model running on your own computer, or on another one you control. The files are read there, so those words don't use your Claude usage.</p>
      ${onSummary ? "" : `<dl class="slai-dl" aria-labelledby="lai-title">${row("Now", MODES[s.mode] || esc(s.mode))}
        ${on ? row("Model server", ENGINES[s.engine] || esc(s.engine)) + row("Address", `<span class="sval">${esc(s.address || "(none yet)")}</span>`) : ""}
        ${on ? row("Models", esc(modelsText(s))) : ""}
        ${row("Registered with Claude Code", registeredText(s))}
        ${row("Access token", s.token_saved ? "A token is saved" : "No token")}</dl>`}
      ${s.variant_reason ? `<p class="shelp swhy" id="lai-variant">${esc(s.variant_reason)}</p>` : ""}
      ${s.problem && !onSummary ? `<p class="shelp swhy" id="lai-problem">${esc(s.problem)}</p>` : ""}
      <div class="sbtns slai-btns"><button class="btn sm" type="button" data-lai-act="setup"${off}>${on ? "Run setup again" : "Set up…"}</button>
        ${on || s.registered ? `<button class="btn sm" type="button" data-lai-act="turn-off"${off}>Turn off</button>` : ""}</div>
      ${!wizOn && CZ.localaiShare ? CZ.localaiShare.html(s) : ""}
      ${wantsToken(s.mode, s.engine) && !wizOn ? tokenBlock("section") : ""}
      <p class="shelp slai-status${L.statusErr ? " serr" : ""}" role="status" aria-live="polite">${esc(L.status)}</p>`;
  }

  const inner = () => (L.state ? summary() : `<p class="note">Loading…</p>`) + (L.wiz ? CZ.localaiWizard.html() : "");

  function paint() {
    const el = root();
    if (!el) return;
    const a = document.activeElement;
    const keep = a && el.contains(a) && a.dataset ? (a.dataset.laiAct ? `[data-lai-act="${a.dataset.laiAct}"]` : a.dataset.laiIn ? `[data-lai-in="${a.dataset.laiIn}"]` : "") : "";
    const typed = {};
    el.querySelectorAll("[data-lai-token]").forEach((i) => { typed[i.dataset.laiToken] = i.value; });
    const scroll = $("main").scrollTop;
    el.innerHTML = inner();
    el.querySelectorAll("[data-lai-token]").forEach((i) => { if (typed[i.dataset.laiToken]) i.value = typed[i.dataset.laiToken]; });
    if (keep) { const k = el.querySelector(keep); if (k && !k.disabled) k.focus({ preventScroll: true }); }
    $("main").scrollTop = scroll;
    if (L.wiz && CZ.localaiWizard.painted) CZ.localaiWizard.painted();
  }

  function say(text, err) { L.status = text || ""; L.statusErr = !!err; const s = document.querySelector(".slai-status"); if (s) { s.textContent = L.status; s.classList.toggle("serr", L.statusErr); } }

  async function load() {
    if (L.loading) return;
    L.loading = true;
    const s = await safe("local_ai_state");
    L.loading = false;
    L.state = s.ok ? s : null;
    if (!s.ok) say(s.message || "Couldn't read the Local AI settings.", true);
    if (onPage()) paint();
  }

  // The section's rows, drawn by settings.js inside the Local AI section. Reads the state once per visit.
  function rows(matches) {
    if (!L.state && !L.loading) load();
    const text = "local ai model server ollama lm studio openai token setup wizard claude code register download models embeddings";
    return `<div class="srow slai" data-setting-row="local-ai" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}><div class="stext" id="lai-root">${inner()}</div></div>`;
  }
  const reset = () => { if (CZ.localaiShare) CZ.localaiShare.reset(); L.state = null; L.wiz = null; L.status = ""; L.busy = ""; };

  // ----- the section's own buttons -----

  async function token(act, where) {
    if (act === "token-clear") {
      const r = await safe("local_ai_clear_token");
      if (r.ok) L.state.token_saved = !!r.token_saved;
      say(r.message, !r.ok);
      if (CZ.localaiWizard && L.wiz) CZ.localaiWizard.note(r.message, !r.ok, "token");
      return paint();
    }
    const input = document.querySelector(`[data-lai-token="${where}"]`);
    const value = input ? input.value : "";
    const r = await safe("local_ai_set_token", value);
    if (r.ok) { L.state.token_saved = true; if (input) input.value = ""; }
    say(r.message, !r.ok);
    if (CZ.localaiWizard && L.wiz) CZ.localaiWizard.note(r.message, !r.ok, "token");
    paint();
    const again = document.querySelector(`[data-lai-token="${where}"]`);
    if (again && !r.ok) again.focus({ preventScroll: true });
  }

  async function job(kind, start, working, done) {
    L.busy = kind;
    say(working);
    paint();
    const j = await runJob(start);
    L.busy = "";
    if (!j) return;
    done(j.result || { ok: false, error: "No answer." });
    paint();
  }

  const checkRegistration = () => job("check", () => safe("local_ai_check_registration"), "Asking Claude Code…", (r) => {
    if (r.ok) { L.state.registered = !!r.registered; say(r.registered ? "Registered." : "Not registered."); } else say(r.error, true);
  });

  // Mode off, then out of Claude Code, waiting for that. Resolves {ok, text}: the whole story, failures included.
  async function turnOffCore() {
    const r = await safe("local_ai_turn_off");
    if (!r.ok) return { ok: false, text: r.message || "Couldn't turn it off." };
    if (!r.started) return { ok: true, text: r.message };
    const j = await runJob(async () => ({ ok: true, job: (await safe("local_ai_job")).job.id }));  // the job turn_off started
    if (!j) return null;  // the user left Settings mid-job: nothing to report
    const res = j.result;
    if (res && !res.ok) return { ok: false, text: `Local AI is off, but removing it from Claude Code failed: ${res.error}` };
    return { ok: true, text: "Local AI is off and removed from Claude Code." };
  }

  async function turnOff() {
    L.busy = "off";
    say("Turning off…");
    paint();
    const out = await turnOffCore();
    L.busy = "";
    if (out) say(out.text, !out.ok);
    await load();
  }

  $("main").addEventListener("click", (e) => {
    const b = e.target.closest("[data-lai-act]");
    if (!b || !b.closest(".settings-page")) return;
    const act = b.dataset.laiAct;
    if (act === "token-save" || act === "token-clear") token(act, b.dataset.laiWhere);
    else if (act === "check-registration") checkRegistration();
    else if (act === "turn-off") turnOff();
    else if (act === "setup") CZ.localaiWizard.open();
  });

  CZ.localai = { rows, reset, paint, load, say, turnOffCore, safe, runJob, token, state: () => L.state, setState: (s) => { L.state = s; }, wiz: (w) => { if (w !== undefined) L.wiz = w; return L.wiz; },
    busy: (b) => { if (b !== undefined) L.busy = b; return L.busy; }, MODES, ENGINES, TASKS, wantsToken, tokenBlock };
})();
