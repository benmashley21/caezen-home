/* The Local AI setup wizard, drawn inside the Local AI section of Settings (localai.js). Steps: where the model runs,
   which engine, which models (and downloading one), a test run, registering with Claude Code, then a summary. Every
   step has Back and Skip; it can be run again at any time. Each step saves its own choices through local_ai_save as
   you leave it, so closing the wizard half-way keeps what was done. Things that take time (looking for the server,
   installing Ollama, downloading, the test, registering) are background jobs run through CZ.localai.runJob; nothing
   here starts one until a button is pressed, except the look for the server when its step opens. The page only
   passes choices and values to the app, never a path or a command. */
(() => {
  const CZ = window.CZ;
  const { $, esc } = CZ;
  const Z = () => CZ.localai;
  const Fit = () => CZ.localaiFit;
  const STEPS = ["where", "engine", "models", "test", "register", "summary"];
  const TITLES = { where: "Where should the model run?", engine: "Find the model server", models: "Choose the models", test: "Try it out", register: "Register with Claude Code", summary: "All done" };
  let W = null;

  const fresh = (s) => ({ step: "where", mode: s.mode === "off" ? "this" : s.mode, engine: s.engine, url: s.url || "", models: { ...s.models },
    detect: null, busy: "", msg: "", err: false, at: "", other: {}, engineTouched: false, shown: false, offNote: "", pull: { name: "", progress: null, note: "" }, tests: null, testProg: null, kept: {}, removed: {}, switched: {}, delNote: {}, deleted: {}, confirmDel: "", reg: null, did: {}, installNote: "", triedAuto: false });

  // at: which field an error is about ("url", "token", "model-<job>"); "" for the line under the step. A new error clears
  // success lines left over from before.
  const say = (msg, err, at) => { W.msg = msg || ""; W.err = !!err; W.at = err ? at || "" : ""; if (err) { W.pull.note = ""; W.installNote = ""; } };
  const fieldErr = (name) => (W.err && W.at === name ? (W.shown = true, `<p class="shelp serr" id="lai-err-${name}" role="alert">${esc(W.msg)}</p>`) : "");
  const atFor = (key) => (key === "local_ai_url" ? "url" : key && key.startsWith("local_ai_model_") ? "model-" + key.slice(15) : "");
  const note = (t) => `<p class="shelp">${t}</p>`;

  // ----- the steps -----

  function whereBody() {
    const radio = (v, label, help) => `<label class="sopt slai-opt"><input type="radio" name="lai-mode" value="${v}" data-lai-in="mode"${W.mode === v ? " checked" : ""}> <span><b>${label}</b><br><span class="shelp">${help}</span></span></label>`;
    const other = W.mode === "other" ? `<div class="slai-other"><label for="lai-url">Address of the other computer</label>
      <input id="lai-url" data-lai-in="url" type="text" spellcheck="false" autocomplete="off" placeholder="http://100.64.0.5:11434" value="${esc(W.url)}" aria-describedby="lai-warn${W.err && W.at === "url" ? " lai-err-url" : ""}"${W.err && W.at === "url" ? ' aria-invalid="true"' : ""}>
      ${fieldErr("url")}
      <p class="slai-warn" id="lai-warn" role="note"><b>Ollama has no login.</b> Anyone who can reach that address can use the model, and your files are sent there to be read. Only point this at a computer on your own network, or on a private network such as Tailscale. Plain <code>http://</code> is accepted only for private addresses; anything else must start with <code>https://</code>.</p>
      ${Z().tokenBlock("wizard")}${fieldErr("token")}</div>` : "";
    return `<div class="sradios slai-radios" role="radiogroup" aria-label="Where the model runs">${radio("this", "This computer", "Free, private, and nothing leaves your machine. Needs a reasonably modern computer.")}
      ${radio("other", "Another computer", "A stronger machine of your own, such as one with a graphics card.")}
      ${radio("off", "Off", "Don't use a local model.")}</div>${other}`;
  }

  function engineBody() {
    const radio = (v, label) => `<label class="sopt"><input type="radio" name="lai-engine" value="${v}" data-lai-in="engine"${W.engine === v ? " checked" : ""}> <span>${label}</span></label>`;
    const d = W.detect;
    if (CZ.localai.state().mode === "off") return note("Local AI is off, so there is no server to look for. Go back to choose where it runs, or skip this step.");
    let found = "";
    if (W.busy === "detect") found = `<p class="shelp" role="status">Looking for the model server…</p>`;
    else if (W.busy === "install") found = `<p class="shelp" role="status">Installing Ollama. This can take a few minutes, and Windows may ask for permission…</p>`;
    else if (d && d.reachable) found = `<p class="slai-ok" role="status">Found ${Z().ENGINES[W.engine] || ""}${d.version ? ` ${esc(d.version)}` : ""} at ${esc(d.url)}. ${d.models_installed.length} model${d.models_installed.length === 1 ? "" : "s"} installed.</p>`;
    else if (d) found = `<p class="slai-bad" role="status">Nothing found at ${esc(d.url || "that address")}. ${esc(d.reason || "")}</p>`;
    const app = CZ.localai.state();
    const canInstall = d && !d.reachable && W.mode === "this" && W.engine === "ollama";
    const install = canInstall ? (app.windows
      ? `<p class="shelp">No Ollama here yet? Caezen Home can install it with Windows' own installer (<code>winget install Ollama.Ollama</code>). It only runs if you press the button.</p>
         <button class="btn sm" type="button" data-lai-act="install"${W.busy ? " disabled" : ""}>Install Ollama</button>`
      : `<p class="shelp">Download and install Ollama from ${esc(app.install_link)}, then press Check again.</p>`) : "";
    return `<div class="sradios slai-radios" role="radiogroup" aria-label="Model server">${radio("ollama", "Ollama")}${radio("openai", "OpenAI-compatible server (LM Studio, llama.cpp, vLLM)")}</div>
      ${found}${W.installNote ? `<p class="shelp serr" role="alert">${esc(W.installNote)}</p>` : ""}${install}
      <p><button class="btn sm" type="button" data-lai-act="detect"${W.busy ? " disabled" : ""}>Check again</button></p>
      ${Z().wantsToken(W.mode, W.engine) ? Z().tokenBlock("wizard") + fieldErr("token") : ""}`;
  }

  function modelsBody() {
    const installed = (W.detect && W.detect.models_installed) || [];
    const head = W.busy === "detect" ? `<p class="shelp" role="status">Looking at the installed models…</p>`
      : installed.length ? `<p class="shelp">Installed on the server:</p><ul class="slai-ex slai-inst">${installed.map((m) => `<li><b>${esc(m)}</b> ${Fit().installed(m)}</li>`).join("")}</ul>` : note("No models found on the server yet. Download one below, or type the name of one you have.");
    const pickers = Z().TASKS.map(([t, label]) => {
      const cur = W.models[t] || "";
      const other = W.other[t] || (cur && !installed.includes(cur));
      const opts = [`<option value=""${!cur && !other ? " selected" : ""}>(none)</option>`,
        ...installed.map((m) => `<option value="${esc(m)}"${cur === m && !other ? " selected" : ""}>${esc(m)}${esc(Fit().optionText(m))}</option>`),
        `<option value="__other"${other ? " selected" : ""}>Other name…</option>`].join("");
      return `<div class="slai-pick"><label for="lai-m-${t}">${label}</label><select id="lai-m-${t}" data-lai-in="msel-${t}">${opts}</select>
        ${other ? `<input id="lai-mt-${t}" data-lai-in="model-${t}" type="text" spellcheck="false" autocomplete="off" aria-label="Model name for ${label}" placeholder="model name" value="${esc(cur)}"${W.err && W.at === "model-" + t ? ` aria-invalid="true" aria-describedby="lai-err-model-${t}"` : ""}>` : ""}
        ${!other && cur ? `<span class="slai-pickfit">${Fit().installed(cur)}</span>` : ""}${fieldErr("model-" + t)}</div>`;
    }).join("");
    return `${Fit().card(W.busy === "detect")}${head}<div class="slai-picks">${pickers}</div>${pullBlock()}`;
  }

  function pullBlock() {
    if (W.engine !== "ollama") return note("This kind of server downloads models in its own app. Load one there, then press Check again on the previous step.");
    const examples = (Z().state().suggestions || []).map((x) => `<li><button class="btn sm" type="button" data-lai-act="suggest" data-lai-model="${esc(x.model)}">${esc(x.model)}</button> ${esc(x.size)}: ${esc(x.for)}${Fit().suggestion(x.model)}</li>`).join("");
    const p = W.pull;
    const running = W.busy === "pull";
    const bar = running ? `<div class="slai-bar"><progress id="lai-prog" max="100" value="${pct(p.progress)}" aria-label="Download progress"></progress> <span id="lai-prog-t">${esc(progressText(p.progress))}</span> <button class="btn sm" type="button" data-lai-act="cancel-pull">Cancel</button></div>` : "";
    return `<div class="slai-pull"><h5>Download a model</h5>${note("Examples by rough size. Edit the name or type any model Ollama offers. Big downloads take a while.")}
      <ul class="slai-ex">${examples}</ul>
      <div class="slai-line"><label for="lai-pull">Model to download</label><input id="lai-pull" data-lai-in="pull" type="text" spellcheck="false" autocomplete="off" value="${esc(p.name)}"${running ? " disabled" : ""}>
      <button class="btn sm" type="button" data-lai-act="pull"${W.busy ? " disabled" : ""}>Download</button></div>${bar}${p.note ? `<p class="shelp ${p.noteErr ? "serr" : ""}" role="${p.noteErr ? "alert" : "status"}">${esc(p.note)}</p>` : ""}</div>`;
  }
  const pct = (g) => (g && g.total ? Math.min(100, Math.round((g.completed / g.total) * 100)) : 0);
  const progressText = (g) => (g ? `${g.status || "working"}${g.total ? `, ${pct(g)}%` : ""}` : "starting…");

  const label = (task) => (Z().TASKS.find(([k]) => k === task) || ["", task])[1];
  const tested = () => !!(W.tests && W.tests.rows.length);
  const modelJobs = () => Z().TASKS.filter(([t]) => W.models[t]);
  const norm = (m) => (m || "").replace(/:latest$/, "");
  const installedHas = (m) => ((W.detect && W.detect.models_installed) || []).some((x) => norm(x) === norm(m));
  // A model may be offered for deleting only when it is installed here, no job uses it, and this window may change things.
  const canDelete = (m) => W.engine === "ollama" && W.mode !== "other" && !Z().state().variant_reason && installedHas(m) && !Z().TASKS.some(([t]) => norm(W.models[t]) === norm(m));
  const ctx = () => ({ label, canDelete, variant: !!Z().state().variant_reason, otherComputer: W.mode === "other", pct: pct(W.pull.progress), pullText: progressText(W.pull.progress),
    progress: () => (W.testProg ? `Testing ${W.testProg.index} of ${W.testProg.total}: ${W.testProg.model}…` : "Starting the tests…"), tasks: Z().TASKS });
  function testBody() {
    if (!modelJobs().length && !tested()) return note("No model is chosen yet. Go back to choose one, or skip this step.");
    return `${note("Tests every job that has a model: a few short sentences for the chat models and a short paragraph for the search model. Each model is tested once, one after another. Keep a job as it is, or Remove its model.")}
      <div class="slai-line"><button class="btn sm" type="button" data-lai-act="test-all"${W.busy ? " disabled" : ""}>Test again</button></div>${CZ.localaiTrial.rows(W, ctx())}`;
  }

  function registerBody() {
    const r = W.reg;
    const result = !r ? "" : r.ok ? `<p class="slai-ok" role="status">${r.changed ? "Registered." : "It was already registered."} Chats you start from now on can use it; chats that are already open need restarting.</p>`
      : `<p class="slai-bad" role="alert">Couldn't register: ${esc(r.error || "no reason given")}</p>`;
    return `${note("Tells Claude Code about the local model, for all your chats. It runs <code>claude mcp add</code> for you, which can take up to a minute. If Claude Code isn't installed, this will say so.")}
      <p><button class="btn sm" type="button" data-lai-act="register"${W.busy ? " disabled" : ""}>${W.busy === "register" ? "Registering…" : "Register with Claude Code"}</button></p>${result}`;
  }

  function summaryBody() {
    const s = CZ.localai.state();
    const did = (k, text, skipText) => `<li><b>${k}:</b> ${W.did[k] === "skipped" || !W.did[k] ? esc(skipText || "Skipped") : esc(text)}</li>`;
    const testLines = () => (W.tests && W.tests.rows.length ? CZ.localaiTrial.summary(W, ctx()).join("") : did("Test", ""));
    const regLine = () => (W.reg ? `<li><b>Registered:</b> ${W.reg.ok ? "Registered with Claude Code" : "Failed: " + esc(W.reg.error || "no reason given")}</li>` : did("Registered", ""));
    const names = Z().TASKS.filter(([t]) => W.models[t]).map(([t, l]) => `${l} ${W.models[t]}`).join("; ");
    return `<ul class="slai-sum">
      ${did("Where", W.mode === "off" ? W.offNote || "Off" : `${Z().MODES[W.mode]}${W.mode === "other" ? " at " + (s.address || W.url) : ""}`)}
      ${W.mode === "off" ? "" : did("Server", W.detect && W.detect.reachable ? `${Z().ENGINES[W.engine]} found` : `${Z().ENGINES[W.engine]} chosen, but nothing answered yet`) + did("Models", names || "None chosen") + testLines() + regLine()}</ul>
      ${W.mode === "off" ? "" : note("Anything skipped can be done later with Run setup again.")}`;
  }

  const BODY = { where: whereBody, engine: engineBody, models: modelsBody, test: testBody, register: registerBody, summary: summaryBody };

  function html() {
    if (!W) return "";
    const i = STEPS.indexOf(W.step);
    const last = W.step === "summary";
    const b = !!W.busy && W.busy !== "pull";
    const stuck = W.step === "test" && !modelJobs().length && !tested();  // nothing to test: Skip, or go back and choose a model
    W.shown = false;
    const body = BODY[W.step]();  // draws any field error on this step and sets W.shown
    const own = !(W.err && W.at && !W.shown);  // an error for a field this step doesn't show goes in the line below instead
    const nav = `<div class="sbtns slai-nav">${i > 0 && !last ? `<button class="btn sm" type="button" data-lai-act="back"${b ? " disabled" : ""}>Back</button>` : ""}
      ${!last ? `<button class="btn sm" type="button" data-lai-act="skip"${b ? " disabled" : ""}>Skip</button><button class="btn sm primary" type="button" data-lai-act="next"${b || stuck ? " disabled" : ""}>${W.step === "register" ? "Finish" : "Next"}</button>` : `<button class="btn sm primary" type="button" data-lai-act="done">Done</button>`}
      ${!last ? `<button class="btn sm" type="button" data-lai-act="close">Close setup</button>` : ""}</div>`;
    return `<section class="slai-wiz" aria-labelledby="lai-step-h"><p class="slai-count">${last ? "Summary" : `Step ${i + 1} of ${STEPS.length - 1}`}</p>
      <h4 id="lai-step-h" tabindex="-1">${TITLES[W.step]}</h4>${body}
      <p class="slai-msg${W.err ? " serr" : ""}" role="${W.err && (!W.at || !own) ? "alert" : "status"}">${W.at && own ? "" : esc(W.msg)}</p>${nav}</section>`;
  }

  // ----- moving between steps -----

  function go(step) {
    W.step = step;
    if (step === "where") W.engineTouched = false;  // choosing Where again lets a later auto-detect switch the engine
    say("");
    Z().paint();
    const h = $("lai-step-h");
    if (h) h.focus({ preventScroll: true });
    const off = Z().state().mode === "off";  // nothing to look for, and no setting for the look to change
    if (step === "engine" && !W.triedAuto && !off) { W.triedAuto = true; autodetect(); }
    if (step === "models" && !W.detect && !off) detect();
    if (step === "models" && !off) Fit().load().then(() => { if (W && W.step === "models") Z().paint(); });  // the card shows even when no server answered
    if (step === "test" && modelJobs().length && W.busy !== "test") testAll();  // runs by itself on entering the step
  }
  const after = (step) => STEPS[Math.min(STEPS.indexOf(step) + 1, STEPS.length - 1)];

  async function save(values) {
    const r = await Z().safe("local_ai_save", values);
    if (r.ok) Z().setState(r); else say(r.message, true, atFor(r.key));
    return r.ok;
  }

  async function next() {
    const step = W.step;
    const typed = document.querySelector(".slai-wiz [data-lai-token]");
    if (typed && typed.value.trim()) { say("You've typed a token but not saved it. Press Save token, or empty the box.", true, "token"); Z().paint(); return; }
    if (step === "where" && W.mode === "other" && !W.url.trim()) {
      say("Type the address of the other computer.", true, "url"); Z().paint();
      const i = $("lai-url"); if (i) i.focus({ preventScroll: true });
      return;
    }
    W.busy = "save"; Z().paint();
    let ok = true;
    if (step === "where") {
      if (W.mode === "off") {
        const out = await Z().turnOffCore();
        W.busy = "";
        if (!out) return Z().paint();  // the user left Settings mid-job
        if (!out.ok) { say(out.text, true); return Z().paint(); }
        W.did.Where = "set"; W.offNote = out.text;
        await Z().load();
        return go("summary");
      } else {
        ok = await save({ local_ai_mode: W.mode, local_ai_url: W.mode === "other" ? W.url : "", local_ai_engine: W.engine });
        if (ok) { W.did.Where = "set"; W.detect = null; W.triedAuto = false; }
      }
    } else if (step === "engine") {
      W.did.Server = "set";
    } else if (step === "models") {
      const values = {};
      Z().TASKS.forEach(([t]) => { values["local_ai_model_" + t] = W.models[t] || ""; });
      ok = await save(values);
      if (ok) W.did.Models = "set";
    } else if (step === "test") {
      W.did.Test = W.tests && W.tests.rows.length ? "set" : "skipped";
    } else if (step === "register") {
      W.did.Registered = W.reg ? "set" : "skipped";
    }
    W.busy = "";
    if (ok) go(after(step)); else Z().paint();
  }

  // ----- the jobs -----

  async function detect() {
    W.busy = "detect"; say(""); Z().paint();
    const j = await Z().runJob(() => Z().safe("local_ai_detect"));
    W.busy = "";
    if (!j) return;
    W.detect = j.result && j.result.status ? j.result.status : { reachable: false, reason: (j.result && j.result.error) || "No answer.", models_installed: [], url: "" };
    Z().paint();
    if (W.detect.reachable) { await Fit().load(); Z().paint(); }  // reads this computer (never another) for the ratings; only the wizard does
    return W.detect;
  }

  // Tries the chosen engine, then the other one, so most people never have to know which they run.
  async function autodetect() {
    const first = W.engine;
    let d = await detect();
    if (W.engineTouched || !d) return;  // the user chose an engine meanwhile: theirs stands
    if (!d.reachable) {
      const other = first === "ollama" ? "openai" : "ollama";
      if (await save({ local_ai_engine: other })) {
        W.engine = other;
        d = await detect();
        if (W.engineTouched) return;
        if (!(d && d.reachable)) { W.engine = first; await save({ local_ai_engine: first }); await detect(); }
      }
    }
    Z().paint();
  }

  async function install() {
    W.busy = "install"; W.installNote = ""; Z().paint();
    const j = await Z().runJob(() => Z().safe("local_ai_install_ollama"));
    W.busy = "";
    if (!j) return;
    if (j.result && j.result.ok) {
      Z().paint();
      const d = await detect();
      if (d && !d.reachable) { W.installNote = "The installer finished, but Ollama may still be starting. Wait a moment, then press Check again."; Z().paint(); }
      return;
    }
    W.installNote = (j.result && (j.result.error || j.result.message)) || "The install did not finish.";
    Z().paint();
  }

  async function pull() {
    const name = W.pull.name.trim();
    W.busy = "pull"; W.pull.progress = null; W.pull.note = ""; Z().paint();
    const j = await Z().runJob(() => Z().safe("local_ai_pull", name), (job) => {
      W.pull.progress = job.progress;
      const bar = $("lai-prog"), t = $("lai-prog-t");
      if (bar) bar.value = pct(job.progress);
      if (t) t.textContent = progressText(job.progress);
    });
    W.busy = "";
    if (!j) return;
    const r = j.result || {};
    W.pull.note = r.ok ? (W.step === "test" ? `Downloaded ${name}. Use the button above to switch to it.` : `Downloaded ${name}. Choose it for a job above.`) : j.state === "cancelled" ? "Download cancelled." : (r.error || "The download failed.");
    W.pull.noteErr = !r.ok && j.state !== "cancelled";
    if (r.ok) { W.pull.name = ""; await detect(); } else Z().paint();
  }

  async function testAll() {
    W.busy = "test"; W.tests = null; W.testProg = null; W.kept = {}; W.switched = {}; W.confirmDel = ""; W.delNote = {}; W.pull.note = ""; Z().paint();
    const j = await Z().runJob(() => Z().safe("local_ai_test_all", Fit().choice()), (job) => {
      W.testProg = job.progress && job.progress.total ? job.progress : null;
      const t = $("lai-test-prog");
      if (t) t.textContent = ctx().progress();
    });
    W.busy = "";
    if (j) W.tests = { rows: [], ...(j.result || { ok: false, error: "No answer." }), cancelled: j.state === "cancelled" };
    if (j && W.tests.cancelled) W.tests.error = "Testing was cancelled. The jobs below were tested before that.";
    Z().paint();
  }

  // A decision on a job's row. Remove clears that job's model through the same save as everything else; the page
  // forgets the model only once the save went through.
  // After a repaint, focus goes to `selector` in the row if it is there, else to the row's heading, so a keyboard user keeps their place.
  const refocus = (task, selector) => { const el = (selector && document.querySelector(selector)) || $("lai-job-h-" + task); if (el) el.focus({ preventScroll: true }); };
  const keep = (task) => { W.kept[task] = "kept"; Z().paint(); refocus(task); };
  async function remove(task) {
    W.busy = "save"; Z().paint();
    const model = W.models[task];
    const ok = await save({ ["local_ai_model_" + task]: "" });
    W.busy = "";
    if (ok) { W.models[task] = ""; W.removed[task] = model; W.kept[task] = "removed"; }
    Z().paint();
    refocus(task, ok ? '[data-lai-act="del-ask"][data-lai-task="' + CSS.escape(task) + '"]' : '[data-lai-act="job-remove"][data-lai-task="' + CSS.escape(task) + '"]');
  }
  async function deleteModel(model, task) {
    W.busy = "delete"; W.confirmDel = ""; Z().paint();
    const r = await Z().safe("local_ai_delete_model", model);
    W.delNote[model] = { text: r.message || "Couldn't delete it.", err: !r.ok };
    W.busy = "";
    if (r.ok) { W.deleted[model] = true; await detect(); } else Z().paint();
    refocus(task);
  }

  // Advice buttons: both go through the same save and download paths as the Models step. The model is remembered
  // only after the save went through.
  async function adviceUse(model, task) {
    W.busy = "save"; Z().paint();
    const ok = await save({ ["local_ai_model_" + task]: model });
    W.busy = "";
    if (ok) { W.models[task] = model; W.switched[task] = model; }
    Z().paint();
    refocus(task);
  }
  async function adviceDownload(model) {
    W.pull.name = model;
    await pull();
  }

  async function register() {
    W.busy = "register"; W.reg = null; Z().paint();
    const j = await Z().runJob(() => Z().safe("local_ai_register"));
    W.busy = "";
    if (j) { W.reg = j.result || { ok: false, error: "No answer." }; if (W.reg.ok) Z().state().registered = true; }
    Z().paint();
  }

  // ----- opening, closing, events -----

  function open() {
    const s = Z().state();
    if (!s || s.variant_reason) return;
    W = fresh(s);
    Fit().reset();
    Z().wiz(W);
    go("where");
  }
  function close() { W = null; Fit().reset(); Z().wiz(null); Z().load(); }

  $("main").addEventListener("click", (e) => {
    const b = e.target.closest("[data-lai-act]");
    if (!b || !W || !b.closest(".slai-wiz")) return;
    const act = b.dataset.laiAct;
    if (act === "next") next();
    else if (act === "skip") { W.did[{ where: "Where", engine: "Server", models: "Models", test: "Test", register: "Registered" }[W.step]] = "skipped"; go(after(W.step)); }
    else if (act === "back") go(STEPS[Math.max(0, STEPS.indexOf(W.step) - 1)]);
    else if (act === "done" || act === "close") close();
    else if (act === "detect") detect();
    else if (act === "install") install();
    else if (act === "pull") pull();
    else if (act === "advice-use") adviceUse(b.dataset.laiModel, b.dataset.laiTask);
    else if (act === "job-keep") keep(b.dataset.laiTask);
    else if (act === "job-remove") remove(b.dataset.laiTask);
    else if (act === "del-ask") { W.confirmDel = b.dataset.laiModel; Z().paint(); const c = document.querySelector('[data-lai-act="del-no"]'); if (c) c.focus({ preventScroll: true }); }
    else if (act === "del-no") { const m = W.confirmDel; W.confirmDel = ""; Z().paint(); refocus(b.dataset.laiTask, `[data-lai-act="del-ask"][data-lai-model="${CSS.escape(m)}"]`); }
    else if (act === "del-yes") deleteModel(b.dataset.laiModel, b.dataset.laiTask);
    else if (act === "advice-download") adviceDownload(b.dataset.laiModel);
    else if (act === "cancel-pull") Z().safe("local_ai_cancel");
    else if (act === "test-all") testAll();
    else if (act === "register") register();
    else if (act === "suggest") { W.pull.name = b.dataset.laiModel; Z().paint(); const i = $("lai-pull"); if (i) i.focus({ preventScroll: true }); }
  });

  $("main").addEventListener("input", (e) => {
    const k = e.target.dataset && e.target.dataset.laiIn;
    if (!W || !k) return;
    if (k === "url") W.url = e.target.value;
    else if (k === "pull") W.pull.name = e.target.value;
    else if (k.startsWith("model-")) W.models[k.slice(6)] = e.target.value;
  });
  $("main").addEventListener("change", (e) => {
    const k = e.target.dataset && e.target.dataset.laiIn;
    if (!W || !k) return;
    if (k === "mode") { W.mode = e.target.value; W.engineTouched = false; W.detect = null; W.triedAuto = false; say(""); Z().paint(); }
    else if (k === "engine") { W.engine = e.target.value; W.engineTouched = true; save({ local_ai_engine: W.engine }).then(() => detect()); }
    else if (k.startsWith("msel-")) {
      const t = k.slice(5);
      if (e.target.value === "__other") { W.other[t] = true; Z().paint(); const i = $("lai-mt-" + t); if (i) i.focus({ preventScroll: true }); }
      else { W.other[t] = false; W.models[t] = e.target.value; Z().paint(); }
    }
  });

  CZ.localaiWizard = { open, html, note: (msg, err, at) => { if (W) say(msg, err, at); }, painted: () => { if (W && W.step === "test") CZ.localaiTrial.samples(W); } };
})();
