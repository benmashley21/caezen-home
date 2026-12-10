/* Labelled menus: the project ⋯ menu on a project page, and the Projects ⋯ menu in the sidebar (sort, expand,
   collapse). Each item carries its own action. Reads and changes state through CZ (app.js). */
const CZMenus = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = CZ.esc;
  const SORT_LABELS = { custom: "Custom order", recent: "Recent activity", az: "A–Z" };

  // A menu of labelled actions. Each item carries its own action; `on` marks the current choice.
  function showOptions(anchor, label, items) {
    const m = $("menu");
    m.dataset.owner = "options";
    m.setAttribute("role", "menu");
    m.innerHTML = `<div class="lbl">${esc(label)}</div>` + items.map((it, i) =>
      `<button class="ritem${it.on ? " on" : ""}" type="button" role="menuitem" data-i="${i}"${it.on ? ' aria-current="true"' : ""}><span class="nm">${esc(it.label)}</span></button>`).join("");
    m.hidden = false;
    const r = anchor.getBoundingClientRect();
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 10) + "px";
    m.style.left = Math.max(10, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 10)) + "px";
    m.onclick = (e) => { const b = e.target.closest("[data-i]"); if (b) { m.hidden = true; items[+b.dataset.i].run(); } };
    const first = m.querySelector("button"); if (first) first.focus();
  }
  const projectActions = (anchor, p) => {
    const items = [{ label: "Edit…", run: () => CZ.projects.openEdit(p) }];
    if (!p.misc && !p.hidden) {
      items.push({ label: "Add sub-project…", run: () => CZ.projects.openAdd({ parent: p.key }) });
      items.push({ label: "Archive", run: () => CZ.projects.setArchived(p.key, true) });
    }
    if (p.path && p.gather_count > 0) items.push({ label: "Move sub-project folders inside", run: () => CZ.gatherProject(p.key) });
    if (p.archived) items.push({ label: "Unarchive", run: () => CZ.projects.setArchived(p.key, false) });
    showOptions(anchor, p.name, items);
  };
  const railOptions = (anchor) => showOptions(anchor, "Projects", [
    ...CZSort.MODES.map((m) => ({ label: `Sort: ${SORT_LABELS[m]}`, on: m === CZ.getSortMode(), run: () => { CZ.setSortMode(m); CZ.render(); } })),
    { label: "Expand all", run: () => CZ.setFolds(false) },
    { label: "Collapse all", run: () => CZ.setFolds(true) },
    CZRailChats.menuItem(),
  ]);

  return { projectActions, railOptions };
})();
