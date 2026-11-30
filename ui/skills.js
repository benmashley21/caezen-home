/* Skills: the Skills page (rail) and a project's Skills tab. A list of Claude Code's skills: yours, each project's
   own, the ones synced from claude.ai and each plugin's, each with its On/Off state (the switches are in
   skillswitch.js). Opens a skill's SKILL.md in your editor through window.pywebview.api; the preview uses invented
   sample skills. Descriptions are shown as escaped text. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const MANY_PLUGINS = 3; // with more plugins than this they start collapsed
  const state = { all: null, loading: false, projects: {}, pending: new Set(), open: new Set(), flip: new Set(), query: "", seq: 0 };

  const sample = (invoke, description, invocation = "both", plugin = "", extra = {}) => ({
    name: invoke.replace(/^.*[:/]/, ""), invoke, description, invocation, plugin, path: `(preview) ${invoke}/SKILL.md`,
    kind: "skill", state: "on", state_label: "On", switch: "own", note: "", ...extra,
  });
  const OFF = { state: "off", state_label: "Off" };
  const CLAUDE_AI = { switch: "claude_ai", note: "Managed on claude.ai" };
  // Preview only: invented skills in every group, one that Claude only uses, one that only you run, and one unreadable.
  const sampleAll = () => {
    const first = CZ.getData().projects.find((p) => p.path && !p.misc && !p.is_group);
    const plugin = (name, n, on = true) => ({ plugin: name, id: `${name}@demo`, on, required: false, skills: Array.from({ length: n }, (_, i) =>
      sample(`${name}:step-${i + 1}`, `Sample step ${i + 1} from the ${name} plugin.`, "both", name, { switch: "plugin", note: "Follows the plugin", ...(on ? {} : OFF) })) });
    return {
      ok: true, message: "",
      yours: [
        sample("/demo-broken", "", "both", "", { error: "Couldn't read this skill's details." }),
        sample("/demo-command", "Starts a sample check-in.", "both", "", { kind: "command", switch: "command", note: "Command files can't be switched off here", path: "(preview) commands/demo-command.md" }),
        sample("/demo-notes", "Writes up the notes from a sample meeting. Use it when someone asks for a summary of what was decided and who does what next, and keep it short so it fits on one page.", "both"),
        sample("/demo-report", "Builds a sample weekly report.", "you", "", OFF),
      ],
      projects: first ? [{ key: first.key, name: first.name, color: first.color, skills: sampleProject(first.key).skills }] : [],
      claude_ai: [sample("anthropic-skills:sample-doc", "Creates a sample document.", "both", "", CLAUDE_AI), sample("anthropic-skills:sample-sheet", "Fills in a sample spreadsheet.", "claude", "", CLAUDE_AI)],
      plugins: [plugin("sample-plugin", 3), plugin("demo-tools", 2, false), plugin("example-kit", 1), plugin("test-pack", 1)],
    };
  };
  const sampleProject = (key) => {
    const first = CZ.getData().projects.find((p) => p.path && !p.misc && !p.is_group);
    const skills = first && first.key === key ? [sample("/audit-demo", "Checks this sample project.", "claude"), sample("/deploy-demo", "Deploys this sample project after the checks pass.")] : [];
    return { ok: true, message: "", skills };
  };

  const api = {
    all: () => (CZ.isApp() ? window.pywebview.api.get_skills() : Promise.resolve(sampleAll())),
    project: (key) => (CZ.isApp() ? window.pywebview.api.project_skills(key) : Promise.resolve(sampleProject(key))),
    open: (path) => (CZ.isApp() ? window.pywebview.api.open_skill_file(path)
      : Promise.resolve({ ok: true, message: "Opening the file in your editor (preview: the app will do this)" })),
  };

  function load(getter, onDone) {
    const id = state.seq;
    getter().then((d) => onDone(id, d), (e) => onDone(id, { ok: false, message: `Couldn't read skills: ${e && e.message ? e.message : e}` }));
  }

  function ensureAll() {
    if (state.all || state.loading) return;
    state.loading = true;
    load(api.all, (id, d) => {
      if (id !== state.seq) return;
      state.loading = false;
      state.all = d || { ok: false, message: "No reply from the app." };
      CZ.render();
    });
  }

  function ensureProject(key) {
    if (state.projects[key] || state.pending.has(key)) return;
    state.pending.add(key);
    load(() => api.project(key), (id, d) => {
      if (id !== state.seq) return;
      state.pending.delete(key);
      state.projects[key] = d && d.skills ? d : { ok: false, message: (d && d.message) || "No reply from the app.", skills: [] };
      CZ.render();
    });
  }

  const BADGES = {
    both: () => "You or Claude", claude: () => "Claude only", none: () => "Not invocable",
    you: (c) => `You only (/${c.invoke.replace(/^\//, "")})`,
  };
  const chev = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;

  function card(c, scope) {
    const open = state.open.has(c.path);
    const badge = (BADGES[c.invocation] || BADGES.both)(c);
    const text = c.error ? `<span class="mdesc err">${esc(c.error)}</span>`
      : c.description ? `<span class="mdesc skill-desc${open ? "" : " clamp"}">${esc(c.description)}</span>` : "";
    return `<section class="mcard skill-card${c.state === "off" ? " is-off" : ""}">
      <button class="mhead" type="button" data-skill="${esc(c.path)}" aria-expanded="${open}" title="${esc(c.description)}">
        <span class="mname">${esc(c.invoke)}</span><span class="mtype">${esc(badge)}</span>${c.kind === "command" ? `<span class="mtype" title="A slash-command file, not a skill folder">command</span>` : ""}${chev(open)}${text}
      </button>${open ? `<div class="mpath">${esc(c.path)}</div>` : ""}
      <div class="mactions">${CZ.skillSwitch.control(c, scope)}<button class="btn sm ghost" type="button" data-skillopen="${esc(c.path)}" aria-label="Open ${esc(c.invoke)} ${c.kind === "command" ? esc(c.path.split(/[\\/]/).pop()) : "SKILL.md"}">Open</button></div></section>`;
  }

  const matcher = (query) => {
    const q = query.trim().toLowerCase();
    return (c) => !q || `${c.invoke} ${c.name} ${c.description} ${c.plugin || ""}`.toLowerCase().includes(q);
  };
  const everyCard = (d) => [...d.yours, ...d.claude_ai, ...d.projects.flatMap((p) => p.skills), ...d.plugins.flatMap((g) => g.skills)];
  const cardsOf = (list, scope) => list.map((c) => card(c, scope)).join("");

  function section(title, note, cards, emptyNote, scope) {
    if (!cards.length && !emptyNote) return "";
    return `<section class="sect"><h4>${title}</h4><span class="note">${note}</span></section>${cards.length ? cardsOf(cards, scope) : `<p class="note">${emptyNote}</p>`}`;
  }

  function listHtml(d) {
    const searching = !!state.query.trim();
    const filtering = CZ.skillSwitch.filter() !== "all";
    const matches = matcher(state.query);
    const hit = (c) => matches(c) && CZ.skillSwitch.show(c);
    const yours = d.yours.filter(hit);
    const claudeAi = d.claude_ai.filter(hit);
    const projects = d.projects.map((p) => ({ ...p, skills: p.skills.filter(hit) })).filter((p) => p.skills.length);
    const plugins = d.plugins.map((g) => ({ ...g, skills: g.skills.filter(hit) })).filter((g) => g.skills.length);
    if ((searching || filtering) && !yours.length && !claudeAi.length && !projects.length && !plugins.length)
      return `<p class="note">${searching ? `No skills match “${esc(state.query.trim())}”.` : `No skills are ${CZ.skillSwitch.filter()}.`}</p>`;
    const projectGroups = projects.map((p) => `<div class="agent-group"><h5><span class="dot" style="--c:${esc(p.color)}"></span>
      <button class="dimlink" type="button" data-view="${esc(p.key)}">${esc(p.name)}</button><span class="note">${p.skills.length}</span></h5>${cardsOf(p.skills, p.key)}</div>`).join("");
    const startOpen = d.plugins.length <= MANY_PLUGINS;
    const isOpen = (name) => searching || filtering || (state.flip.has(name) ? !startOpen : startOpen);
    const pluginGroups = plugins.map((g) => {
      const open = isOpen(g.plugin);
      return `<div class="agent-group"><h5><button class="btn sm ghost" type="button" data-skillplugin="${esc(g.plugin)}" aria-expanded="${open}">${chev(open)} ${esc(g.plugin)}</button><span class="note">${g.skills.length}</span>${CZ.skillSwitch.pluginControl(g)}</h5>${open ? cardsOf(g.skills, "") : ""}</div>`;
    }).join("");
    return section("Your skills", `${yours.length} in ~/.claude/skills`, yours, searching || filtering ? "" : "No skills yet. Claude Code reads them from ~/.claude/skills.", "user")
      + (projectGroups ? `<section class="sect"><h4>Project skills</h4><span class="note">in each project's .claude/skills</span></section>${projectGroups}` : "")
      + section("From claude.ai", `${claudeAi.length} synced from your account`, claudeAi, "")
      + (pluginGroups ? `<section class="sect"><h4>Plugins</h4><span class="note">${plugins.length} with skills. Claude Code can only switch a plugin on or off as a whole. Open sessions pick this up after /reload-plugins or a new session.</span></section>${pluginGroups}` : "");
  }

  const SWITCH_NOTE = "Changes apply to new Claude Code sessions; open ones may need /reload-skills or /reload-plugins.";
  const countText = (d) => CZ.skillSwitch.counts(everyCard(d).filter(matcher(state.query)));

  function page() {
    ensureAll();
    const d = state.all;
    const head = `<header class="ahead"><h2>Skills</h2><span class="note" id="skl-count">${d && d.ok ? countText(d) : ""}</span>
      ${d && d.ok ? `<input class="skill-search" id="skl-q" type="search" placeholder="Search skills" aria-label="Search skills" value="${esc(state.query)}" autocomplete="off" spellcheck="false">` : ""}</header>`;
    if (!d) return `<div class="agents-page">${head}<p class="note">Loading skills…</p></div>`;
    if (!d.ok) return `<div class="agents-page">${head}<p class="err">${esc(d.message || "Couldn't read skills.")}</p></div>`;
    return `<div class="agents-page">${head}<p class="note">What Claude Code can use in this setup. Claude Code's built-in skills (such as /code-review and /simplify) aren't listed here.</p>
      <p class="note">${SWITCH_NOTE}</p>${CZ.skillSwitch.filterBar()}
      <div class="skill-list" id="skl-list">${listHtml(d)}</div></div>`;
  }

  // A project's own skills (the tab shows only when it has some).
  function projectHtml(p) {
    ensureProject(p.key);
    const d = state.projects[p.key];
    if (!d) return `<div class="agents-page"><p class="note">Loading skills…</p></div>`;
    if (!d.ok) return `<div class="agents-page"><p class="err">${esc(d.message || "Couldn't read skills.")}</p></div>`;
    const cards = d.skills.length ? `<p class="note">${SWITCH_NOTE}</p>${cardsOf(d.skills, p.key)}` : `<p class="note">No skills in this project's .claude/skills folder.</p>`;
    return `<div class="agents-page">${cards}</div>`;
  }

  function reset() {
    state.seq++;
    state.all = null;
    state.loading = false;
    state.projects = {};
    state.pending.clear();
  }

  // Flips one value in a set and redraws; the redraw replaces the button, so focus goes back to its twin.
  const toggle = (set, value, attr) => {
    if (set.has(value)) set.delete(value); else set.add(value);
    CZ.render();
    const again = [...$("main").querySelectorAll(`[${attr}]`)].find((b) => b.getAttribute(attr) === value);
    if (again) again.focus();
  };
  $("main").addEventListener("click", (e) => {
    const head = e.target.closest("[data-skill]");
    if (head) { toggle(state.open, head.dataset.skill, "data-skill"); return; }
    const group = e.target.closest("[data-skillplugin]");
    if (group) { toggle(state.flip, group.dataset.skillplugin, "data-skillplugin"); return; }
    const opener = e.target.closest("[data-skillopen]");
    if (opener) CZ.run(api.open(opener.dataset.skillopen));
  });
  $("main").addEventListener("input", (e) => {
    if (e.target.id !== "skl-q" || !state.all || !state.all.ok) return;
    state.query = e.target.value;
    $("skl-list").innerHTML = listHtml(state.all);
    $("skl-count").textContent = countText(state.all);
  });

  // The card objects for a path (a project's skills are held twice: on the page and on the project's tab), and a plugin's groups.
  const cards = (path) => [...(state.all && state.all.ok ? everyCard(state.all) : []), ...Object.values(state.projects).flatMap((d) => d.skills || [])].filter((c) => c.path === path);
  const group = (id) => (state.all && state.all.ok ? state.all.plugins.filter((g) => g.id === id) : []);
  // Redraws after a switch or a filter; the page rebuilds its search box, so a filter chip takes the focus back itself.
  function redraw(keepChip) {
    CZ.render();
    if (keepChip) { const chip = $("main").querySelector(`[data-skillfilter="${CZ.skillSwitch.filter()}"]`); if (chip) chip.focus(); }
  }

  // Reads the page (and each project tab already opened) again and redraws, keeping the search text, filter chip, open
  // groups and scroll position. A failed read keeps what is on screen.
  function refetch(then) {
    const id = ++state.seq;
    const keys = Object.keys(state.projects);
    const top = $("main").scrollTop;
    Promise.all([api.all(), ...keys.map((k) => api.project(k))]).then(([all, ...projects]) => {
      if (id !== state.seq) return;
      if (all && all.ok) state.all = all;
      keys.forEach((k, i) => { if (projects[i] && projects[i].skills) state.projects[k] = projects[i]; });
      CZ.render();
      $("main").scrollTop = top;
      if (then) then();
    }, () => { if (then) then(); });
  }

  CZ.skills = { page, projectHtml, reset, cards, group, redraw, refetch };
})();
