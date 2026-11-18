/* Agents: the Agents page (rail) and a project's Agents tab. Read-only: it lists Claude Code's agent files and
   opens one in the editor. The app supplies the data through window.pywebview.api; the preview uses sample agents.
   Prompt bodies are shown as escaped text, never as HTML. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const state = { all: null, loading: false, projects: {}, pending: new Set(), open: new Set(), plugins: false, seq: 0 };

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
    };
  };
  const sampleProject = (key) => {
    const all = sampleAll();
    const mine = all.projects.find((p) => p.key === key);
    return { ok: true, message: "", agents: mine ? mine.agents : [], global_count: all.global.length };
  };

  const api = {
    all: () => (CZ.isApp() ? window.pywebview.api.get_agents() : Promise.resolve(sampleAll())),
    project: (key) => (CZ.isApp() ? window.pywebview.api.project_agents(key) : Promise.resolve(sampleProject(key))),
    open: (path) => (CZ.isApp() ? window.pywebview.api.open_agent_file(path)
      : Promise.resolve({ ok: true, message: "Opening the file in your editor (preview: the app will do this)" })),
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

  function card(a) {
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
    return `<section class="mcard agent-card">
      <button class="mhead" type="button" data-agent="${esc(a.path)}" aria-expanded="${open}">
        <span class="mname">${esc(a.name)}</span>${model}<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>
        ${a.description ? `<span class="mdesc">${esc(a.description)}</span>` : ""}
        <span class="agent-flags">${flags}</span>
      </button>${detail}</section>`;
  }

  function globalBlock(d) {
    const list = d.global || [];
    const body = list.length ? list.map(card).join("")
      : `<p class="note">No agents yet. Claude Code reads them from ~/.claude/agents.</p>`;
    return `<section class="sect"><h4>Your agents</h4><span class="note">${list.length} in ~/.claude/agents</span></section>${body}`;
  }

  function projectsBlock(d) {
    if (!(d.projects || []).length) return "";
    const groups = d.projects.map((p) => `<div class="agent-group"><h5><span class="dot" style="--c:${esc(p.color)}"></span>
      <button class="dimlink" type="button" data-view="${esc(p.key)}">${esc(p.name)}</button><span class="note">${p.agents.length}</span></h5>${p.agents.map(card).join("")}</div>`).join("");
    return `<section class="sect"><h4>Project agents</h4><span class="note">in each project's .claude/agents</span></section>${groups}`;
  }

  function pluginsBlock(d) {
    const groups = d.plugins || [];
    const n = groups.reduce((total, g) => total + g.agents.length, 0);
    const body = groups.length ? groups.map((g) => `<div class="agent-group"><h5>${esc(g.plugin)}</h5>${g.agents.map(card).join("")}</div>`).join("")
      : `<p class="note">No enabled plugin adds agents.</p>`;
    return `<section class="sect"><button class="btn sm ghost" type="button" data-agentplugins aria-expanded="${state.plugins}"><span class="chev" aria-hidden="true" style="transform:rotate(${state.plugins ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span> From plugins (${n})</button></section>
      ${state.plugins ? body : ""}`;
  }

  function page() {
    ensureAll();
    const head = `<header class="ahead"><h2>Agents</h2><span class="note">What Claude Code uses in this setup. Read-only: open a file to edit it.</span></header>`;
    const d = state.all;
    if (!d) return `<div class="agents-page">${head}<p class="note">Loading agents…</p></div>`;
    if (!d.ok) return `<div class="agents-page">${head}<p class="err">${esc(d.message || "Couldn't read agents.")}</p></div>`;
    return `<div class="agents-page">${head}${ladderBlock(d)}${globalBlock(d)}${projectsBlock(d)}${pluginsBlock(d)}</div>`;
  }

  // A project's own agents, with the count of global agents that also apply there.
  function projectHtml(p) {
    ensureProject(p.key);
    const d = state.projects[p.key];
    if (!d) return `<div class="agents-page"><p class="note">Loading agents…</p></div>`;
    if (!d.ok) return `<div class="agents-page"><p class="err">${esc(d.message || "Couldn't read agents.")}</p></div>`;
    const also = d.global_count ? `<p class="note">Your ${d.global_count} global ${d.global_count === 1 ? "agent" : "agents"} also apply here.</p>` : "";
    const cards = d.agents.length ? d.agents.map(card).join("") : `<p class="note">No agents in this project's .claude/agents folder.</p>`;
    return `<div class="agents-page">${also}${cards}</div>`;
  }

  function reset() {
    state.seq++;
    state.all = null;
    state.loading = false;
    state.projects = {};
    state.pending.clear();
  }

  $("main").addEventListener("click", (e) => {
    const head = e.target.closest("[data-agent]");
    if (head) {
      const path = head.dataset.agent;
      if (state.open.has(path)) state.open.delete(path); else state.open.add(path);
      CZ.render();
      return;
    }
    if (e.target.closest("[data-agentplugins]")) { state.plugins = !state.plugins; CZ.render(); return; }
    const opener = e.target.closest("[data-agentopen]");
    if (opener) CZ.run(api.open(opener.dataset.agentopen));
  });

  CZ.agents = { page, projectHtml, reset };
})();
