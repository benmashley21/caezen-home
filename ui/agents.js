/* Agents: the Agents page (rail) and a project's Agents tab. Lists Claude Code's agent files, opens one to read it, and
   adds, edits and deletes the ones Caezen Home may write: global agents and each project's own. Plugin agents are
   read-only. The app does the writing through window.pywebview.api; the preview uses sample agents and cannot save.
   Prompt bodies are shown as escaped text, never as HTML. The rung labels and tool list are in agent-form.js. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const F = window.CZAgentForm;
  const MODELS = [["", "Inherit from the chat"], ["fable", "Fable"], ["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]];
  const EFFORTS = ["", "low", "medium", "high", "xhigh", "max"];
  const state = { all: null, loading: false, projects: {}, pending: new Set(), open: new Set(), plugins: false, seq: 0 };
  let editing = null; // {original, stamp, key} while the editor is open; original is "" for a new agent

  const sampleAgent = (name, model, effort, tools, description, body, extra) => ({
    name, description, model, effort, tools, path: `(preview) ${name}.md`, body, expected_model: null, drift: false,
    overrides_global: false, ...extra,
  });
  // Preview only: a debugger on its tier, and a test-runner set one rung too high so the drift warning shows.
  const sampleAll = () => {
    const first = CZ.getData().projects.find((p) => p.path && !p.misc && !p.is_group);
    const global = [
      sampleAgent("debugger", "sonnet", "high", null, "Finds the root cause of hard bugs before anyone changes code.",
        "You find the root cause before anyone changes code.\n\nHow to work:\n1. Reproduce the failure.\n2. Test each hypothesis with evidence.", { expected_model: "sonnet" }),
      sampleAgent("implementer", "haiku", "medium", ["Read", "Edit", "Write", "Bash"], "Writes one clearly specified change.",
        "Implement the change you are given, with its tests.", { expected_model: "haiku" }),
      sampleAgent("scout", "haiku", "low", ["Read", "Grep", "Glob"], "Read-only codebase search.",
        "Return file:line findings, not file dumps.", { expected_model: "haiku" }),
      sampleAgent("test-runner", "sonnet", "low", ["Read", "Bash"], "Runs typecheck and tests and reports what failed.",
        "Run the suites and report only what failed.", { expected_model: "haiku", drift: true }),
    ];
    const projects = first ? [{ key: first.key, name: first.name, color: first.color, agents: [
      sampleAgent("deployer", "sonnet", null, null, "Deploys this project after checks pass.", "Deploy only after the checks pass."),
      sampleAgent("debugger", "haiku", null, null, "Project debugger: overrides the global one here.", "Project-specific debugging notes.", { overrides_global: true }),
    ] }] : [];
    return {
      ok: true, message: "", lead: "opus", ladder: ["fable", "opus", "sonnet", "haiku"],
      roles: { debugger: 1, implementer: 2, scout: 3, "test-runner": 3 }, global, projects,
      plugins: [{ plugin: "sample-plugin", agents: [sampleAgent("reviewer-x", "sonnet", null, null, "A plugin's reviewer.", "Review the diff.")] }],
      local: sampleLocal(),
    };
  };
  // Preview only: Local AI on by default; CAEZEN_SNAPSHOT.agents_local = "off" shows the quiet "off" line, "unchecked" the not-checked state.
  const sampleLocal = () => {
    const how = (window.CAEZEN_SNAPSHOT || {}).agents_local || "on";
    if (how === "off") return { mode: "off", engine: "ollama", address: "", models: {}, registered: null };
    return { mode: "this", engine: "ollama", address: "http://127.0.0.1:11434", registered: how === "unchecked" ? null : true,
      models: { summarise: "llama3.2:3b", extract: "qwen3:8b", classify: "", draft: "", search: "nomic-embed-text" } };
  };
  const sampleProject = (key) => {
    const all = sampleAll();
    const mine = all.projects.find((p) => p.key === key);
    return { ok: true, message: "", agents: mine ? mine.agents : [], global_count: all.global.length };
  };

  const preview = (message) => Promise.resolve({ ok: false, message });
  const api = {
    all: () => (CZ.isApp() ? window.pywebview.api.get_agents() : Promise.resolve(sampleAll())),
    project: (key) => (CZ.isApp() ? window.pywebview.api.project_agents(key) : Promise.resolve(sampleProject(key))),
    open: (path) => (CZ.isApp() ? window.pywebview.api.open_agent_file(path)
      : Promise.resolve({ ok: true, message: "Opening the file in your editor (preview: the app will do this)" })),
    save: (spec) => (CZ.isApp() ? window.pywebview.api.save_agent(spec) : preview("Saving agents needs the app window.")),
    remove: (path, stamp) => (CZ.isApp() ? window.pywebview.api.delete_agent(path, stamp) : preview("Deleting agents needs the app window.")),
  };

  function ensureAll() {
    if (state.all || state.loading) return;
    state.loading = true;
    const id = state.seq;
    const settle = (d) => {
      if (id !== state.seq) return;
      state.loading = false;
      state.all = d || { ok: false, message: "No reply from the app." };
      CZ.render();
    };
    api.all().then(settle, (e) => settle({ ok: false, message: `Couldn't read agents: ${e && e.message ? e.message : e}` }));
  }

  function ensureProject(key) {
    if (state.projects[key] || state.pending.has(key)) return;
    state.pending.add(key);
    const id = state.seq;
    const settle = (d) => {
      if (id !== state.seq) return;
      state.pending.delete(key);
      state.projects[key] = d || { ok: false, message: "No reply from the app.", agents: [], global_count: 0 };
      CZ.render();
    };
    api.project(key).then(settle, (e) => settle({ ok: false, message: `Couldn't read agents: ${e && e.message ? e.message : e}`, agents: [], global_count: 0 }));
  }

  // "⚠ set to sonnet, tier expects haiku": words and colour together, so the warning reads without colour.
  const driftText = (a) => `⚠ ${a.model ? `set to ${esc(a.model)}` : "no model set (runs on the lead)"}, tier expects ${esc(a.expected_model)}`;
  const plusIcon = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-plus"/></svg>`;
  const addButton = (key) => `<button class="btn primary agents-add" type="button" data-agentadd="" data-agentkey="${esc(key || "")}">${plusIcon}Add agent</button>`;

  function ladderBlock(d) {
    const roles = Object.entries(d.roles || {});
    const rows = roles.map(([role, rungs]) => {
      const a = (d.global || []).find((x) => x.name === role);
      if (!a) return `<tr><td>${esc(role)}</td><td colspan="2"><span class="note">no agent file found</span></td><td>${rungs}</td></tr>`;
      const model = a.model ? esc(a.model) : `<span class="note">inherits lead</span>`;
      const drift = a.drift ? `<span class="drift">${driftText(a)}</span>` : "";
      return `<tr><td>${esc(role)}</td><td>${model}${drift}</td><td>${esc(a.effort || "—")}</td><td>${rungs}</td></tr>`;
    }).join("");
    const none = roles.length ? "" : `<p class="note">No tier script found (scripts/set-tier.ps1), so the drift check is off.</p>`;
    return `<section class="sect"><h4>Model ladder</h4><span class="note">Lead: ${esc(d.lead || "not set")}</span></section>
      <p class="note">Change it with /tier &lt;model&gt; in any chat.</p>
      ${roles.length ? `<table class="ladder"><thead><tr><th>Role</th><th>Model</th><th>Effort</th><th>Rungs below lead</th></tr></thead><tbody>${rows}</tbody></table>` : ""}${none}`;
  }

  // owner: {} for a global agent, {key} for a project's agent, {plugin} for a plugin's (read-only).
  const LOCAL_TASKS = ["summarise", "extract", "classify", "draft", "search"];
  const settingsLink = (text) => `<button class="dimlink" type="button" data-localai-open>${text}</button>`;
  // The Local (free) row: the last known Local AI state, read-only. Not a Claude subagent rung: Claude hands work to it
  // through the local-llm tools. Nothing here asks the model server or runs claude.
  function localBlock(d) {
    const l = d.local;
    if (!l) return "";
    const head = `<section class="sect"><h4>Local (free)</h4><span class="note">Not a Claude subagent: Claude decides when to hand reading to it.</span></section>`;
    if (l.mode === "off") return `${head}<p class="note">Local AI is off. ${settingsLink("Set it up in Settings")}</p>`;
    const models = LOCAL_TASKS.map((t) => `<span class="mtype">${esc(t)}: ${(l.models || {})[t] ? esc(l.models[t]) : "not chosen"}</span>`).join(" ");
    const reg = l.registered === true ? "Registered with Claude Code" : l.registered === false ? "Not registered with Claude Code" : "Registered: not checked";
    const row = (label, value) => `<tr><td class="note">${label}</td><td>${value}</td></tr>`;
    return `${head}<table class="ladder local-tier"><tbody>
      ${row("Local AI", l.mode === "other" ? "On, on another computer" : "On, on this computer")}
      ${row("Engine", l.engine === "openai" ? "OpenAI-compatible server" : "Ollama")}
      ${row("Address", esc(l.address || "not set"))}
      ${row("Models", models)}
      ${row("Claude Code", reg)}</tbody></table>
      <p class="note">Claude hands bulky reading to it through the local-llm tools, so it does not use your Claude credits. ${settingsLink("Open Local AI settings")}</p>`;
  }

  // Settings opens asynchronously: wait for its Local AI link, then press it (it scrolls there and moves focus).
  function openLocalAiSettings(tries = 0) {
    if (tries === 0) CZ.settings.open();
    const nav = document.querySelector('[data-sset-nav="local-ai"]');
    if (nav) nav.click();
    else if (tries < 40 && CZ.getView() === "settings") setTimeout(() => openLocalAiSettings(tries + 1), 50);
  }

  function card(a, owner = {}) {
    const open = state.open.has(a.path);
    const model = a.model ? `<span class="mtype">${esc(a.model)}</span>` : `<span class="mtype">inherits lead</span>`;
    const tools = a.tools ? `Tools: ${esc(a.tools.join(", "))}` : "All tools";
    const flags = [
      a.effort ? `<span class="note">effort ${esc(a.effort)}</span>` : "",
      `<span class="note">${tools}</span>`,
      a.drift ? `<span class="drift">${driftText(a)}</span>` : "",
      a.overrides_global ? `<span class="note">overrides your global ${esc(a.name)}</span>` : "",
      a.error ? `<span class="err">needs a look</span>` : "",
    ].join("");
    const detail = open ? `<div class="mdetail">${a.error ? `<p class="err">${esc(a.error)}</p>` : ""}<pre class="agent-body">${esc(a.body || "(no prompt in this file)")}</pre>
        <div class="mpath">${esc(a.path)}</div><div class="mactions"><button class="btn sm ghost" type="button" data-agentopen="${esc(a.path)}">Open file</button></div></div>` : "";
    const key = esc(owner.key || "");
    const actions = owner.plugin ? `<span class="note">Managed by the ${esc(owner.plugin)} plugin</span>`
      : `<button class="btn sm ghost" type="button" data-agentedit="${esc(a.path)}" data-agentkey="${key}">Edit</button><button class="btn sm ghost" type="button" data-agentdelete="${esc(a.path)}" data-agentkey="${key}">Delete</button>`;
    return `<section class="mcard agent-card">
      <button class="mhead" type="button" data-agent="${esc(a.path)}" aria-expanded="${open}">
        <span class="mname">${esc(a.name)}</span>${model}<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>
        ${a.description ? `<span class="mdesc">${esc(a.description)}</span>` : ""}
        <span class="agent-flags">${flags}</span>
      </button>${detail}<div class="mactions agent-actions">${actions}</div></section>`;
  }

  function globalBlock(d) {
    const list = d.global || [];
    const body = list.length ? list.map((a) => card(a)).join("")
      : `<p class="note">No agents yet. Claude Code reads them from ~/.claude/agents.</p>`;
    return `<section class="sect"><h4>Your agents</h4><span class="note">${list.length} in ~/.claude/agents</span></section>${body}`;
  }

  function projectsBlock(d) {
    if (!(d.projects || []).length) return "";
    const groups = d.projects.map((p) => `<div class="agent-group"><h5><span class="dot" style="--c:${esc(p.color)}"></span>
      <button class="dimlink" type="button" data-view="${esc(p.key)}">${esc(p.name)}</button><span class="note">${p.agents.length}</span></h5>${p.agents.map((a) => card(a, { key: p.key })).join("")}</div>`).join("");
    return `<section class="sect"><h4>Project agents</h4><span class="note">in each project's .claude/agents</span></section>${groups}`;
  }

  function pluginsBlock(d) {
    const groups = d.plugins || [];
    const n = groups.reduce((total, g) => total + g.agents.length, 0);
    const body = groups.length ? groups.map((g) => `<div class="agent-group"><h5>${esc(g.plugin)}</h5>${g.agents.map((a) => card(a, { plugin: g.plugin })).join("")}</div>`).join("")
      : `<p class="note">No enabled plugin adds agents.</p>`;
    return `<section class="sect"><button class="btn sm ghost" type="button" data-agentplugins aria-expanded="${state.plugins}"><span class="chev" aria-hidden="true" style="transform:rotate(${state.plugins ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span> From plugins (${n})</button></section>
      ${state.plugins ? body : ""}`;
  }

  function page() {
    ensureAll();
    const d = state.all;
    const ok = d && d.ok;
    const head = `<header class="ahead"><h2>Agents</h2><span class="note">What Claude Code uses in this setup. Plugin agents are read-only.</span>${ok ? addButton("") : ""}</header>`;
    if (!d) return `<div class="agents-page">${head}<p class="note">Loading agents…</p></div>`;
    if (!ok) return `<div class="agents-page">${head}<p class="err">${esc(d.message || "Couldn't read agents.")}</p></div>`;
    return `<div class="agents-page">${head}${ladderBlock(d)}${localBlock(d)}${globalBlock(d)}${projectsBlock(d)}${pluginsBlock(d)}</div>`;
  }

  // A project's own agents, with the count of global agents that also apply there.
  function projectHtml(p) {
    ensureAll(); // the editor needs the ladder and the global agents, even when the Agents page was never opened
    ensureProject(p.key);
    const d = state.projects[p.key];
    if (!d) return `<div class="agents-page"><p class="note">Loading agents…</p></div>`;
    if (!d.ok) return `<div class="agents-page"><p class="err">${esc(d.message || "Couldn't read agents.")}</p></div>`;
    const also = d.global_count ? `<p class="note">Your ${d.global_count} global ${d.global_count === 1 ? "agent" : "agents"} also apply here.</p>` : "";
    const cards = d.agents.length ? d.agents.map((a) => card(a, { key: p.key })).join("") : `<p class="note">No agents in this project's .claude/agents folder.</p>`;
    return `<div class="agents-page"><div class="agents-tools">${also}${addButton(p.key)}</div>${cards}</div>`;
  }

  function reset() {
    state.seq++;
    state.all = null;
    state.loading = false;
    state.projects = {};
    state.pending.clear();
  }

  // ----- add, edit and delete: the editor dialog and the in-page confirm -----

  // The agent's card data, from the Agents page (global) or the project it belongs to.
  function findAgent(path, key) {
    const d = state.all || {};
    const pool = key
      ? [...((d.projects || []).find((p) => p.key === key) || { agents: [] }).agents, ...((state.projects[key] || {}).agents || [])]
      : d.global || [];
    return pool.find((a) => a.path === path) || null;
  }

  // Keeps the page's data in step with a save or delete: the Agents page, and the project tab if one is open.
  function applySaved(r, key) {
    if (!r.agents) return;
    state.all = r.agents;
    state.projects = {};
    if (key) {
      const mine = (r.agents.projects || []).find((p) => p.key === key);
      state.projects[key] = { ok: true, message: "", agents: mine ? mine.agents : [], global_count: r.agents.global.length };
    }
  }

  const radio = (name) => (document.querySelector(`input[name="${name}"]:checked`) || {}).value || null;
  const setRadio = (name, value) => { const el = document.querySelector(`input[name="${name}"][value="${value}"]`); if (el) el.checked = true; };
  const options = (list, current) => {
    const values = list.map((o) => (Array.isArray(o) ? o : [o, o || "Default"]));
    if (current && !values.some(([v]) => v === current)) values.push([current, `${current} (not in the list)`]);
    return values.map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join("");
  };

  function showErr(message) {
    $("ag-err").textContent = message;
    $("ag-err").hidden = false;
    $("ag-err").scrollIntoView({ block: "nearest" }); // the dialog scrolls, so the message may be below the fold
  }

  // Follow the tier needs the global agents, a ladder in set-tier.ps1 and the lead on that ladder.
  function tierState(d) {
    const ladder = d.ladder || [];
    if (!ladder.length) return { ok: false, reason: "Follow the tier is off: scripts/set-tier.ps1 is missing, or has no $Roles block." };
    if (!ladder.includes(d.lead)) return { ok: false, reason: `Follow the tier is off: the lead (${d.lead || "not set"}) isn't on the ladder (${ladder.join(", ")}).` };
    return { ok: true, reason: "" };
  }

  function toggleRows() {
    const tier = radio("ag-mode") === "tier";
    const global = !editing.key;
    $("ag-rung").hidden = !tier;
    $("ag-model").hidden = tier;
    $("ag-model-note").hidden = !global;
  }

  function toggleTools() {
    const only = radio("ag-tools-mode") === "only";
    $("ag-tools").querySelectorAll("input").forEach((box) => { box.disabled = !only; });
  }

  function updateOverride() {
    const key = $("ag-where").value;
    const name = $("ag-name").value.trim();
    const project = CZ.getData().projects.find((p) => p.key === key);
    const clash = !!key && !!name && ((state.all && state.all.global) || []).some((a) => a.name === name);
    $("ag-override").hidden = !clash;
    $("ag-override").textContent = clash ? `This overrides your global ${name} inside ${project ? project.name : "this project"}.` : "";
  }

  function openAgentDialog(agent, key) {
    const d = state.all;
    if (!d || !d.ok) { CZ.toast(d && d.message ? d.message : "Agents are still loading. Try again in a moment."); return; }
    const edit = !!agent;
    const scope = key || ""; // "" is the global folder; a project's key is its own .claude/agents
    editing = { original: edit ? agent.path : "", stamp: edit ? agent.stamp || "" : "", key: scope };
    const projects = CZ.getData().projects.filter((p) => p.path && !p.misc && !p.is_group && !p.archived);
    const tier = tierState(d);
    const rungs = edit && Object.hasOwn(d.roles || {}, agent.name) ? d.roles[agent.name] : null;
    const useTier = !scope && tier.ok && (edit ? rungs !== null : true);

    $("ag-title").textContent = edit ? `Edit ${agent.name}` : "Add agent";
    $("ag-where").innerHTML = [["", "All projects (your agents)"], ...projects.map((p) => [p.key, p.name])]
      .map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join("");
    $("ag-where").value = scope;
    $("ag-where").disabled = edit;
    $("ag-name").value = edit ? agent.name : "";
    $("ag-desc").value = edit ? agent.description || "" : "";
    $("ag-body").value = edit ? agent.body || "" : "";

    const globalScope = !scope;
    $("ag-mode-row").hidden = !globalScope;
    $("ag-tier-off").hidden = !(globalScope && !tier.ok);
    $("ag-tier-off").textContent = tier.reason;
    $("ag-mode-tier").disabled = !tier.ok;
    setRadio("ag-mode", useTier ? "tier" : "fixed");
    $("ag-rung").innerHTML = [0, 1, 2, 3].map((i) => `<option value="${i}">${esc(F.rungLabel(i, d.ladder || [], d.lead))}</option>`).join("");
    $("ag-rung").value = String(rungs !== null ? rungs : 1);
    $("ag-model").innerHTML = options(MODELS, edit ? agent.model || "" : "");
    $("ag-model").value = edit ? agent.model || "" : "";
    $("ag-effort").innerHTML = options(EFFORTS, edit ? agent.effort || "" : "");
    $("ag-effort").value = edit ? agent.effort || "" : "";

    const choice = F.toolChoices(edit ? agent.tools : null);
    setRadio("ag-tools-mode", edit && agent.tools ? "only" : "all");
    $("ag-tools").innerHTML = [...choice.known.map((t) => ({ name: t.name, on: t.on })), ...choice.extra.map((name) => ({ name, on: true }))]
      .map((t) => `<label class="ag-tool"><input type="checkbox" value="${esc(t.name)}"${t.on ? " checked" : ""}><span>${esc(t.name)}</span></label>`).join("");
    toggleTools();
    toggleRows();
    updateOverride();
    $("ag-err").hidden = true;
    if (!$("agdlg").open) $("agdlg").showModal();
    $("ag-name").focus();
  }

  function readForm() {
    const tier = radio("ag-mode") === "tier";
    const onlyTools = radio("ag-tools-mode") === "only";
    return {
      original: editing.original,
      stamp: editing.stamp,
      project_key: editing.key,
      name: $("ag-name").value.trim(),
      description: $("ag-desc").value,
      rungs: tier ? Number($("ag-rung").value) : null,
      model: tier ? "" : $("ag-model").value,
      effort: $("ag-effort").value,
      tools: onlyTools ? [...$("ag-tools").querySelectorAll("input:checked")].map((box) => box.value) : null,
      body: $("ag-body").value,
    };
  }

  async function saveAgent() {
    if (!editing) return;
    const key = editing.key;
    const r = await api.save(readForm());
    if (!r || !r.ok) { showErr((r && r.message) || "Couldn't save the agent."); return; }
    $("agdlg").close();
    applySaved(r, key);
    CZ.run(Promise.resolve(r));
  }

  async function deleteAgent(path, key) {
    const agent = findAgent(path, key);
    const file = path.split(/[\\/]/).pop();
    const ok = await CZ.chats.confirmAction("Delete this agent?",
      `${file} is moved to your backups folder (~/.claude/caezen/backups/agents), and its tier role is removed. Claude Code stops offering it straight away.`, "Delete");
    if (!ok) return;
    const r = await api.remove(path, agent ? agent.stamp || "" : "");
    if (!r || !r.ok) { CZ.toast((r && r.message) || "Couldn't delete the agent."); return; }
    applySaved(r, key);
    CZ.run(Promise.resolve(r));
  }

  $("main").addEventListener("click", (e) => {
    const head = e.target.closest("[data-agent]");
    if (head) {
      const path = head.dataset.agent;
      if (state.open.has(path)) state.open.delete(path); else state.open.add(path);
      CZ.render();
      return;
    }
    if (e.target.closest("[data-localai-open]")) { openLocalAiSettings(); return; }
    if (e.target.closest("[data-agentplugins]")) { state.plugins = !state.plugins; CZ.render(); return; }
    const opener = e.target.closest("[data-agentopen]");
    if (opener) { CZ.run(api.open(opener.dataset.agentopen)); return; }
    const add = e.target.closest("[data-agentadd]");
    if (add) { openAgentDialog(null, add.dataset.agentkey || ""); return; }
    const edit = e.target.closest("[data-agentedit]");
    if (edit) {
      const agent = findAgent(edit.dataset.agentedit, edit.dataset.agentkey || "");
      if (agent) openAgentDialog(agent, edit.dataset.agentkey || "");
      return;
    }
    const del = e.target.closest("[data-agentdelete]");
    if (del) deleteAgent(del.dataset.agentdelete, del.dataset.agentkey || "");
  });

  $("agform").addEventListener("submit", (e) => { e.preventDefault(); saveAgent(); });
  $("ag-cancel").addEventListener("click", () => $("agdlg").close());
  $("agdlg").addEventListener("close", () => { editing = null; });
  $("ag-where").addEventListener("change", updateOverride);
  $("ag-name").addEventListener("input", updateOverride);
  document.querySelectorAll('input[name="ag-mode"]').forEach((el) => el.addEventListener("change", toggleRows));
  document.querySelectorAll('input[name="ag-tools-mode"]').forEach((el) => el.addEventListener("change", toggleTools));
  $("ag-readonly").addEventListener("click", () => {
    setRadio("ag-tools-mode", "only");
    $("ag-tools").querySelectorAll("input").forEach((box) => { box.checked = F.READ_ONLY_TOOLS.includes(box.value); });
    toggleTools();
  });

  CZ.agents = { page, projectHtml, reset };
})();
