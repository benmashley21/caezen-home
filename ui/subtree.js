/* The sub-projects of a project, on its page, as a tree like the sidebar's: colour dot, name, chat count, and a caret on
   a sub-project that has sub-projects of its own. The name opens that project (data-view, with data-subopen so it has
   its own focus key); the caret folds it. Which are open is kept in memory only. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const open = new Set();

  const kidsOf = (p) => CZ.tree.childrenOf(p).filter((c) => !c.hidden);

  function rows(list, depth, seen) {
    return list.map((k) => {
      const kids = depth < 12 && !seen.has(k.key) ? kidsOf(k) : [];
      const isOpen = open.has(k.key);
      const caret = kids.length
        ? `<button class="caret" type="button" data-subtoggle="${k.key}" aria-expanded="${isOpen}" aria-label="${isOpen ? "Fold" : "Unfold"} ${esc(k.name)}">${CZ.ic("chev")}</button>`
        : `<span class="caret-sp" aria-hidden="true"></span>`;
      const row = `<div class="trow" style="--d:${Math.min(depth, 5)}">${caret}<button class="ritem${k.total_chats ? "" : " idle"}" type="button" data-view="${k.key}" data-subopen="${k.key}" style="--c:${k.color}" title="Open ${esc(k.name)}"><span class="dot"></span><span class="nm">${esc(k.name)}</span><span class="ct">${k.total_chats || ""}</span></button></div>`;
      return row + (kids.length && isOpen ? rows(kids, depth + 1, new Set([...seen, k.key])) : "");
    }).join("");
  }

  const html = (p) => {
    const kids = kidsOf(p);
    return !kids.length ? "" : `<div class="sect"><h4>Sub-projects</h4><span class="note">${kids.length} inside ${esc(p.name)}</span></div>
      <div class="subtree">${rows(kids, 0, new Set([p.key]))}</div>`;
  };

  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-subtoggle]");
    if (!t) return;
    const key = t.dataset.subtoggle;
    if (open.has(key)) open.delete(key); else open.add(key);
    CZ.render();
    const again = CZ.$("main").querySelector(`[data-subtoggle="${CSS.escape(key)}"]`);  // the page was redrawn: keep keyboard focus on this caret
    if (again) again.focus();
  });

  CZ.subTree = { html };
})();
