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

  const toggle = (own, label, attrs, disabled) => `<button class="skill-sw" type="button" role="switch" aria-checked="${own}" aria-label="${esc(label)}" ${attrs}${disabled ? " disabled" : ""}></button>`;

  // The right-hand part of a card: its state, and a switch, a note or a link, depending on who manages it.
  function control(c, scope) {
    const on = isOn(c);
    const pill = `<span class="skill-state${on ? "" : " off"}">${esc(c.state_label || (on ? "On" : "Off"))}</span>`;
    if (c.switch === "own" || c.switch === "locked")
      return `${pill}${c.note ? `<span class="note">${esc(c.note || "")}</span>` : ""}${toggle(on, c.name, `data-skillsw="${esc(c.path)}" data-scope="${esc(scope)}" data-name="${esc(c.name)}"`, c.switch === "locked")}`;
    if (c.switch === "claude_ai")
      return `${pill}<span class="note">${esc(c.note || "")}</span><button class="btn sm ghost" type="button" data-skillurl="${CLAUDE_AI_URL}">Manage on claude.ai</button>`;
    if (c.switch === "plugin") return `${pill}<span class="note">${esc(c.note || "")}</span>`;
    return `<span class="skill-state" title="${esc(c.note || "")}">${esc(c.state_label || "On")}</span>`;
  }

  // The note says where a project's own settings differ from this switch; a required plugin's switch cannot be used.
  const pluginControl = (g) => `${g.required ? `<span class="note">Required by your organisation</span>` : g.note ? `<span class="note">${esc(g.note)}</span>` : ""}${toggle(g.on, g.plugin, `data-pluginsw="${esc(g.id)}"`, !!g.required)}`;

  const filterBar = () => `<div class="skill-filter" role="group" aria-label="Show skills">${FILTERS.map(([key, text]) =>
    `<button class="btn sm ghost" type="button" data-skillfilter="${key}" aria-pressed="${state.filter === key}">${text}</button>`).join("")}</div>`;

  // In the preview the card objects are updated in place from the sample answer. In the app the page is read again,
  // because a skill's setting is keyed by name and so can change other cards (a project's skill with the same name).
  const applyState = (card, r) => Object.assign(card, { state: r.state, state_label: r.state_label, switch: r.switch, note: r.note });

  const setSkill = (button) => {
    const { skillsw: path, scope, name } = button.dataset;
    const on = button.getAttribute("aria-checked") !== "true";
    const call = CZ.isApp() ? window.pywebview.api.set_skill_on(scope, name, on)
      : Promise.resolve({ ok: true, message: `Preview: turned ${name} ${on ? "on" : "off"}`, state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "own", note: "" });
    done(call, button, `[data-skillsw="${CSS.escape(path)}"]`, (r) => CZ.skills.cards(path).forEach((c) => applyState(c, r)));
  };

  const setPlugin = (button) => {
    const id = button.dataset.pluginsw;
    const on = button.getAttribute("aria-checked") !== "true";
    const call = CZ.isApp() ? window.pywebview.api.set_plugin_on(id, on)
      : Promise.resolve({ ok: true, message: `Preview: turned ${id} ${on ? "on" : "off"}`, state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "plugin", note: "Follows the plugin" });
    done(call, button, `[data-pluginsw="${CSS.escape(id)}"]`, (r) => CZ.skills.group(id).forEach((g) => { g.on = on; g.skills.forEach((c) => applyState(c, r)); }));
  };

  // Runs the call with the switch disabled and busy, so a double click sends one request. On success the page is
  // refreshed and focus goes back to the (redrawn) switch; on a refusal the switch is as it was.
  function done(call, button, selector, applyPreview) {
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    const restore = () => { button.disabled = false; button.removeAttribute("aria-busy"); };
    const refocus = () => { const again = document.querySelector(selector); if (again) again.focus(); };
    CZ.run(call.then((r) => {
      if (!(r && r.ok)) { restore(); button.focus(); return r || { ok: false, message: "No reply from the app." }; }
      if (CZ.isApp()) CZ.skills.refetch(refocus); else { applyPreview(r); CZ.skills.redraw(); refocus(); }
      return r;
    }, (e) => { restore(); throw e; }));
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
