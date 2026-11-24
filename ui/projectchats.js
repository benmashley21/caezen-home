/* The chat list on a project's page. A project with sub-projects shows its own chats first, then each sub-project's
   chats (and everything under it) below a heading with that sub-project's colour and name, which opens it. A project
   whose sub-projects hold no chats shows one flat list, as before. Rows keep the order they come in (pinned first,
   then newest). The tab count and the rail count are still the whole subtree. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const rows = (cs, showProject) => `<div class="rows">${cs.map((c) => CZ.chatRow(c, showProject(c))).join("")}</div>`;

  // cs: the chats to list (the project's whole subtree, already filtered by the search box).
  function html(p, cs) {
    const kids = CZ.tree.childrenOf(p).filter((k) => !k.hidden).map((k) => ({ k, keys: new Set(CZ.tree.subtreeKeys(k.key)) }));
    const under = kids.map(({ k, keys }) => ({ k, list: cs.filter((c) => keys.has(c.project)) }));
    const taken = new Set(under.flatMap((g) => g.list));
    const own = cs.filter((c) => !taken.has(c));  // chats in this project, plus any in a hidden sub-project
    const shown = under.filter((g) => g.list.length);
    if (!shown.length) return rows(cs, (c) => c.project !== p.key);
    return `<div class="pgroups">${own.length ? rows(own, (c) => c.project !== p.key) : ""}${shown.map(({ k, list }) =>
      `<h4 class="grp-h"><button class="grp-link" type="button" data-view="${k.key}" data-grp="${k.key}" style="--c:${k.color}" title="Open ${esc(k.name)}"><i></i><span class="nm">${esc(k.name)}</span></button><span class="ct">${list.length}</span></h4>` +
      rows(list, (c) => c.project !== k.key)).join("")}</div>`;
  }

  // "n archived" under a project's chats, opening the Archived page filtered to it.
  const archivedLink = (p) => {
    const n = CZ.getData().chats.filter((c) => c.archived && c.project === p.key).length;
    return n ? `<p class="note"><button class="dimlink" type="button" data-archived-view="${p.key}">${n} archived</button></p>` : "";
  };

  CZ.projectChats = { html, archivedLink };
})();
