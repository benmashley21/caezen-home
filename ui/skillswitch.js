/* Skill switches: the On/Off control on each Skills card, the switch on each plugin header, the All / On / Off chips
   and the counts. Claude Code switches a skill of yours or a project's one by one, a plugin only as a whole, and
   claude.ai skills on claude.ai, so each card says which it is. Clicks call window.pywebview.api (set_skill_on,
   set_plugin_on); the preview answers for itself. Loaded before skills.js, which draws the cards and redraws after a switch. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const CLAUDE_AI_URL = "https://claude.ai/settings/capabilities";
  const state = { filter: "all" };
  const FILTERS = [["all", "All"], ["on", "On"], ["off", "Off"]];

  const isOn = (c) => c.state !== "off";
  const show = (c) => state.filter === "all" || (state.filter === "on") === isOn(c);
  const counts = (cards) => { const on = cards.filter(isOn).length; return `${on} on · ${cards.length - on} off`; };

  const toggle = (own, label, attrs, disabled) => `<button class="skill-sw" type="button" role="switch" aria-checked="${own}" aria-label="Turn ${esc(label)} ${own ? "off" : "on"}" ${attrs}${disabled ? " disabled" : ""}></button>`;

  // The right-hand part of a card: its state, and a switch, a note or a link, depending on who manages it.
  function control(c, scope) {
    const on = isOn(c);
    const pill = `<span class="skill-state${on ? "" : " off"}">${esc(c.state_label || (on ? "On" : "Off"))}</span>`;
    if (c.switch === "own" || c.switch === "locked")
      return `${pill}${c.note ? `<span class="note">${esc(c.note || "")}</span>` : ""}${toggle(on, c.invoke, `data-skillsw="${esc(c.path)}" data-scope="${esc(scope)}" data-name="${esc(c.name)}"`, c.switch === "locked")}`;
    if (c.switch === "claude_ai")
      return `${pill}<span class="note">${esc(c.note || "")}</span><button class="btn sm ghost" type="button" data-skillurl="${CLAUDE_AI_URL}">Manage on claude.ai</button>`;
    if (c.switch === "plugin") return `${pill}<span class="note">${esc(c.note || "")}</span>`;
    return `<span class="skill-state" title="${esc(c.note || "")}">${esc(c.state_label || "On")}</span>`;
  }

  const pluginControl = (g) => (g.required
    ? `<span class="note">Required by your organisation</span>${toggle(g.on, g.plugin, `data-pluginsw="${esc(g.id)}"`, true)}`
    : toggle(g.on, g.plugin, `data-pluginsw="${esc(g.id)}"`, false));

  const filterBar = () => `<div class="skill-filter" role="group" aria-label="Show skills">${FILTERS.map(([key, text]) =>
    `<button class="btn sm ghost" type="button" data-skillfilter="${key}" aria-pressed="${state.filter === key}">${text}</button>`).join("")}</div>`;

  // The card objects the page holds are updated in place from the app's answer, then the page redraws.
  const applyState = (card, r) => Object.assign(card, { state: r.state, state_label: r.state_label, switch: r.switch, note: r.note });

  const setSkill = (button) => {
    const { skillsw: path, scope, name } = button.dataset;
    const on = button.getAttribute("aria-checked") !== "true";
    const call = CZ.isApp() ? window.pywebview.api.set_skill_on(scope, name, on)
      : Promise.resolve({ ok: true, message: `Preview: turned ${name} ${on ? "on" : "off"}`, state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "own", note: "" });
    done(call, `[data-skillsw="${CSS.escape(path)}"]`, (r) => CZ.skills.cards(path).forEach((c) => applyState(c, r)));
  };

  const setPlugin = (button) => {
    const id = button.dataset.pluginsw;
    const on = button.getAttribute("aria-checked") !== "true";
    const call = CZ.isApp() ? window.pywebview.api.set_plugin_on(id, on)
      : Promise.resolve({ ok: true, message: `Preview: turned ${id} ${on ? "on" : "off"}`, state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "plugin", note: "Follows the plugin" });
    done(call, `[data-pluginsw="${CSS.escape(id)}"]`, (r) => CZ.skills.group(id).forEach((g) => { g.on = on; g.skills.forEach((c) => applyState(c, r)); }));
  };

  // Runs the call; on success applies the answer and redraws, then puts focus back on the (redrawn) switch.
  function done(call, selector, apply) {
    CZ.run(call.then((r) => {
      if (r && r.ok) { apply(r); CZ.skills.redraw(); const again = document.querySelector(selector); if (again) again.focus(); }
      return r || { ok: false, message: "No reply from the app." };
    }));
  }

  CZ.$("main").addEventListener("click", (e) => {
    const sw = e.target.closest("[data-skillsw]");
    if (sw && !sw.disabled) { setSkill(sw); return; }
    const plugin = e.target.closest("[data-pluginsw]");
    if (plugin && !plugin.disabled) { setPlugin(plugin); return; }
    const filter = e.target.closest("[data-skillfilter]");
    if (filter) { state.filter = filter.dataset.skillfilter; CZ.skills.redraw(true); return; }
    const link = e.target.closest("[data-skillurl]");
    if (link) CZ.run(CZ.api.openUrl(link.dataset.skillurl));
  });

  CZ.skillSwitch = { control, pluginControl, filterBar, show, counts, filter: () => state.filter };
})();
