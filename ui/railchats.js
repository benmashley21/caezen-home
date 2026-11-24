/* Chats in the sidebar: the "Show chats in the sidebar" setting (registry key rail_chats). When on, each project row in the
   rail lists that project's own chats under it (not its sub-projects': those sit under their own rows), pinned first then
   newest, 8 at most and then a "+N more" row that opens the project page. A chat row opens the chat like a project page row
   (CZ.openChat, through the shared data-open click), shows the need-dot and the working spinner, and is highlighted while its
   tab is in front. app.js treeRows calls of() and rows(); the Projects ⋯ menu adds menuItem(); Settings calls changed()
   when its switch is used; alerts.js markDots calls paint() so the dots follow Needs you without a redraw. */
const CZRailChats = (() => {
  const CAP = 8;
  let override = null;  // what this page last set; until then the saved setting that prefs.js loaded
  const enabled = () => (override !== null ? override : !!CZPrefs.get("rail_chats"));

  // A project's own chats, in the order of its project page: pinned first, then newest. [] while the setting is off.
  function of(p) {
    if (!enabled()) return [];
    return CZ.getData().chats.filter((c) => c.project === p.key && !c.archived).sort((a, b) => (b.pinned - a.pinned) || (b.mtime - a.mtime));
  }

  const needsYou = (id) => (CZ.getData().needs || []).some((r) => r.sid === id && r.kind === "needs_input");
  const busy = (id) => { const l = (CZ.getData().live || {})[id]; return !!l && l.status === "busy"; };
  function activeChat() {
    const v = CZ.getView();
    if (!v.startsWith("term:")) return "";
    const mine = (id) => { const t = CZ.term.tabFor("chat", id); return !!t && v === `term:${t.sid}`; };
    return CZ.getData().chats.map((c) => c.id).find(mine) || "";
  }

  // The rows under project p (depth d is the project's), after its sub-projects.
  function rows(p, chats, d) {
    if (!chats.length) return "";
    const active = activeChat(), pad = `style="--d:${Math.min(d + 1, 6)}"`;
    const list = chats.slice(0, CAP).map((c) =>
      `<div class="trow crow" ${pad}><span class="caret-sp" aria-hidden="true"></span><button class="ritem rchat" type="button" data-railchat="${c.id}" data-open="${c.id}" title="${CZ.esc(c.title)}" aria-current="${c.id === active}">` +
      `<span class="nm">${CZ.esc(c.title)}</span>${busy(c.id) ? `<span class="spin" aria-hidden="true"></span><span class="sr">(working)</span>` : ""}<span class="need-dot"${needsYou(c.id) ? "" : " hidden"}></span></button></div>`);
    const more = chats.length - CAP;
    if (more > 0) list.push(`<div class="trow crow" ${pad}><span class="caret-sp" aria-hidden="true"></span><button class="ritem rchat rmore" type="button" data-view="${p.key}" data-railmore="${p.key}" title="Open ${CZ.esc(p.name)}">` +
      `<span class="nm">+${more} more</span></button></div>`);
    return list.join("");
  }

  // The red dots on chat rows, repainted from the data without redrawing the rail.
  function paint() {
    document.querySelectorAll("#rail [data-railchat]").forEach((b) => { b.querySelector(".need-dot").hidden = !needsYou(b.dataset.railchat); });
  }

  const save = (value) => {
    if (CZ.isApp()) return window.pywebview.api.set_setting("rail_chats", value);
    if (window.CAEZEN_SNAPSHOT) window.CAEZEN_SNAPSHOT.rail_chats = value;  // the preview remembers it, as the app's saved settings would
    return Promise.resolve({ ok: true });
  };
  // The Settings switch changed (it saved the value itself).
  function changed(value) { override = !!value; CZ.renderRail(); }
  // The Projects ⋯ menu item: saves the same setting and redraws at once; a refused save puts it back.
  async function toggle() {
    const was = enabled(), now = !was;
    override = now; CZ.renderRail();
    let r;
    try { r = await save(now); } catch (e) { r = { ok: false, message: String((e && e.message) || e) }; }
    if (!r || !r.ok) { override = was; CZ.renderRail(); CZ.toast((r && r.message) || "Couldn't save that change."); }
  }
  // Collapse all also folds the projects that have chats of their own (they have a fold arrow while chats show).
  const foldKeys = (projects, collapse) => (collapse && enabled() ? projects.filter((p) => of(p).length).map((p) => p.key) : []);
  const menuItem = () => ({ label: enabled() ? "Hide chats" : "Show chats", run: toggle });

  return { of, foldKeys, rows, paint, changed, menuItem, enabled };
})();
