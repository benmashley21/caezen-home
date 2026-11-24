/* Chats in the sidebar: the "Show chats in the sidebar" setting (registry key rail_chats). When on, each project row in the
   rail lists that project's own chats under it (not its sub-projects': those sit under their own rows), before its
   sub-projects, pinned first then newest, 8 at most and then a "+N more" row that opens the project page. The chat in front
   is always shown (as the last row when it falls past the cap). A chat row opens the chat like a project page row (CZ.openChat,
   through the shared data-open click), shows a chat icon, the need-dot and the working spinner, and is highlighted while its
   tab is in front. app.js renderRail calls begin() once per draw, then treeRows calls of() and rows(); the Projects ⋯ menu
   adds menuItem(); Settings calls changed() when its switch is used; alerts.js markDots calls paint() so the dots follow
   Needs you without a redraw. */
const CZRailChats = (() => {
  const CAP = 8;
  let override = null;  // what this page last set; until then the saved setting that prefs.js loaded
  let ctx = null;       // what one redraw of the rail needs, worked out once by begin()
  const enabled = () => (override !== null ? override : !!CZPrefs.get("rail_chats"));

  // The chat whose tab is in front, or "".
  function activeChat(chats) {
    const v = CZ.getView();
    if (!v.startsWith("term:")) return "";
    const mine = (id) => { const t = CZ.term.tabFor("chat", id); return !!t && v === `term:${t.sid}`; };
    return chats.map((c) => c.id).find(mine) || "";
  }

  const needsOf = (d) => new Set((d.needs || []).filter((r) => r.kind === "needs_input").map((r) => r.sid));

  // Each project's own chats in the order of its project page (pinned first, then newest), grouped once.
  function build() {
    const d = CZ.getData(), by = {};
    if (enabled()) {
      d.chats.filter((c) => !c.archived).sort((a, b) => (b.pinned - a.pinned) || (b.mtime - a.mtime)).forEach((c) => { (by[c.project] = by[c.project] || []).push(c); });
    }
    return { by, active: activeChat(d.chats), needs: needsOf(d), live: d.live || {} };
  }
  const begin = () => { ctx = build(); };

  // A project's own chats. [] while the setting is off.
  const of = (p) => (ctx || build()).by[p.key] || [];

  // The rows under project p (depth d is the project's): one level in, like its sub-projects.
  function rows(p, chats, d) {
    if (!chats.length) return "";
    const c0 = ctx || build(), pad = `style="--d:${Math.min(d + 1, 6)}"`;
    let shown = chats.slice(0, CAP);
    const front = chats.findIndex((c) => c.id === c0.active);
    if (front >= CAP) shown = [...shown.slice(0, CAP - 1), chats[front]];  // the chat in front is never hidden by the cap
    const list = shown.map((c) => {
      const l = c0.live[c.id];
      return `<div class="trow crow" ${pad} draggable="true" data-dragchat="${c.id}"><span class="caret-sp" aria-hidden="true"></span><button class="ritem rchat" type="button" data-railchat="${c.id}" data-open="${c.id}" title="${CZ.esc(c.title)}" aria-current="${c.id === c0.active}">` +
        `${CZ.ic("chat")}<span class="nm">${CZ.esc(c.title)}</span>${l && l.status === "busy" ? `<span class="spin" aria-hidden="true"></span><span class="sr">(working)</span>` : ""}` +
        `<span class="need-dot"${c0.needs.has(c.id) ? "" : " hidden"}><span class="sr">(needs you)</span></span></button></div>`;
    });
    const more = chats.length - shown.length;
    if (more > 0) list.push(`<div class="trow crow" ${pad}><span class="caret-sp" aria-hidden="true"></span><button class="ritem rchat rmore" type="button" data-view="${p.key}" data-railmore="${p.key}" title="Open ${CZ.esc(p.name)}">` +
      `<span class="nm">+${more} more</span></button></div>`);
    return list.join("");
  }

  // The red dots on chat rows, repainted from the data without redrawing the rail.
  function paint() {
    const needs = needsOf(CZ.getData());
    document.querySelectorAll("#rail [data-railchat]").forEach((b) => { b.querySelector(".need-dot").hidden = !needs.has(b.dataset.railchat); });
  }

  const save = (value) => {
    if (CZ.isApp()) return window.pywebview.api.set_setting("rail_chats", value);
    if (window.CAEZEN_SNAPSHOT) window.CAEZEN_SNAPSHOT.rail_chats = value;  // the preview remembers it, as the app's saved settings would
    return Promise.resolve({ ok: true });
  };
  const show = (value) => { override = value; CZ.renderRail(); if (CZ.settings && CZ.settings.sync) CZ.settings.sync("rail_chats", value); };
  // The Settings switch changed (it saved the value itself).
  function changed(value) { override = !!value; CZ.renderRail(); }
  // The Projects ⋯ menu item: redraws at once, saves the same setting one at a time and in order; a refused save puts
  // the old value back unless a later click has already changed it again.
  let chain = Promise.resolve();
  function toggle() {
    const now = !enabled();
    show(now);
    chain = chain.then(async () => {
      let r;
      try { r = await save(now); } catch (e) { r = { ok: false, message: String((e && e.message) || e) }; }
      if (r && r.ok) return;
      if (override === now) show(!now);
      CZ.toast((r && r.message) || "Couldn't save that change.");
    });
    return chain;
  }
  const menuItem = () => ({ label: enabled() ? "Hide chats" : "Show chats", run: toggle });

  // Collapse all also folds the projects that have chats of their own (they have a fold arrow while chats show).
  const foldKeys = (projects, collapse) => { const by = build().by; return collapse ? projects.filter((p) => by[p.key]).map((p) => p.key) : []; };

  return { begin, of, foldKeys, rows, paint, changed, menuItem, enabled };
})();
