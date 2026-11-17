/* Rail project order: the sort picker, Expand all / Collapse all, drag to reorder among siblings, and Move up / Move down
   in a project's ⋯ menu. The custom order is written to projects.json by the bridge (reorder_project). A drop onto another
   parent is refused: moving a project under another is done in Edit, because it moves folders on disk. Loaded after
   app.js; app.js calls the helpers below while it draws the rail. */
(() => {
  const CZ = window.CZ;
  const rail = CZ.$("rail");
  const LABELS = { custom: "Custom", recent: "Recent activity", az: "A–Z" };
  let dragKey = null;

  const isCustom = (mode) => mode === "custom";
  const byKey = (key) => CZ.tree.byKey(key);

  // The sort picker and the fold buttons, at the top of the Projects section.
  function toolbar(mode) {
    const options = CZSort.MODES.map((m) => `<option value="${m}"${m === mode ? " selected" : ""}>${LABELS[m]}</option>`).join("");
    return `<div class="sortbar"><select id="psort" aria-label="Sort projects" title="Sort projects">${options}</select>` +
      `<button class="icon-btn" type="button" data-fold="expand" title="Expand all" aria-label="Expand all">⊞</button>` +
      `<button class="icon-btn" type="button" data-fold="collapse" title="Collapse all" aria-label="Collapse all">⊟</button></div>`;
  }

  // Only in Custom order can a row be dragged: in the other orders the drop would not show.
  const rowAttrs = (p, mode) => (isCustom(mode) && !p.misc ? ` draggable="true" data-drag="${p.key}"` : "");
  const moreBtn = (p, mode) => (isCustom(mode) && !p.misc
    ? `<button class="more" type="button" data-projmenu="${p.key}" aria-haspopup="menu" aria-label="Order options for ${CZ.esc(p.name)}" title="Move up or down">⋯</button>`
    : "");

  // The projects a project can be moved among: its visible siblings in Custom order.
  function siblingsOf(p) {
    const list = p.parent
      ? CZ.tree.childrenOf(byKey(p.parent))
      : CZ.getData().projects.filter((q) => !q.parent && !q.misc);
    return list.filter((q) => !q.hidden);
  }

  // Sends the order to the bridge. Only a change that went through makes the page show the Custom order.
  async function reorder(key, before) {
    const r = await CZ.api.reorder(key, before).catch((e) => ({ ok: false, message: String(e && e.message ? e.message : e) }));
    if (r && r.ok) CZ.setSortMode("custom");
    CZ.run(Promise.resolve(r));
  }

  function projectMenu(anchor, key) {
    const p = byKey(key);
    if (!p) return;
    const siblings = siblingsOf(p);
    const items = [];
    const up = CZSort.moveBefore(siblings, key, -1);
    const down = CZSort.moveBefore(siblings, key, 1);
    if (up !== undefined) items.push({ name: "Move up", color: p.color, before: up });
    if (down !== undefined) items.push({ name: "Move down", color: p.color, before: down });
    if (!items.length) { CZ.toast(`${p.name} has no other project at this level to swap with.`); return; }
    CZ.showMenu(anchor, `Order · ${p.name}`, items, (item) => reorder(key, item.before));
  }

  // Drag among siblings only. A row is a valid target when it shares the dragged project's parent (and is not Misc).
  const sameLevel = (a, b) => {
    const pa = byKey(a);
    const pb = byKey(b);
    return !!(pa && pb && a !== b && !pa.misc && !pb.misc && (pa.parent || "") === (pb.parent || ""));
  };
  const rowOf = (e) => e.target.closest && e.target.closest("[data-drag]");
  function markDrop(row, state) {
    rail.querySelectorAll(".drop-ok, .drop-no").forEach((el) => el.classList.remove("drop-ok", "drop-no"));
    if (!row) return;
    row.classList.add(state);
    row.title = state === "drop-no" ? "Projects move under another only in Edit → Inside" : "";
  }

  rail.addEventListener("change", (e) => {
    if (e.target.id !== "psort") return;
    CZ.setSortMode(e.target.value);
    CZ.render();
  });
  rail.addEventListener("dragstart", (e) => {
    const row = rowOf(e);
    if (!row) return;
    dragKey = row.dataset.drag;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragKey);  // Firefox needs data before a drag starts
  });
  rail.addEventListener("dragover", (e) => {
    const row = rowOf(e);
    if (!row || !dragKey) return;
    if (sameLevel(dragKey, row.dataset.drag)) {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      markDrop(row, "drop-ok");
    } else {
      e.dataTransfer.dropEffect = "none";  // not-allowed cursor, with the hint on the row
      markDrop(row, "drop-no");
    }
  });
  rail.addEventListener("drop", (e) => {
    const row = rowOf(e);
    const target = row && row.dataset.drag;
    markDrop(null);
    if (!dragKey || !target || !sameLevel(dragKey, target)) { dragKey = null; return; }
    e.preventDefault();
    const key = dragKey;
    dragKey = null;
    reorder(key, target);  // placed before the row it was dropped on
  });
  rail.addEventListener("dragend", () => {
    dragKey = null;
    markDrop(null);
  });

  window.CZRail = { toolbar, rowAttrs, moreBtn, projectMenu };
})();
