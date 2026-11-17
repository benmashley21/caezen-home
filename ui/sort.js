/* Sort order for the project tree: Custom (projects.json order), Recent activity, or A–Z. Pure functions with no DOM,
   so the rail, Home and the Sub-projects grid all agree. Misc always sorts last. test_caezen_sort.py runs these. */
(() => {
  const MODES = ["custom", "recent", "az"];
  const byName = (a, b) => {
    const x = a.name.toLowerCase();
    const y = b.name.toLowerCase();
    return x < y ? -1 : x > y ? 1 : 0;
  };

  // Siblings in the chosen order. latest(p) is the newest chat anywhere under p, or 0 when there is none.
  // Recent puts projects without chats after the rest, then sorts by name.
  function sortSiblings(list, mode, latest = () => 0) {
    const sorted = list.filter((p) => !p.misc);
    if (mode === "az") sorted.sort(byName);
    else if (mode === "recent") sorted.sort((a, b) => (latest(b) - latest(a)) || byName(a, b));
    return sorted.concat(list.filter((p) => p.misc));
  }

  // Keys of the projects that have sub-projects, at any depth. Collapse all folds exactly these.
  function foldableKeys(projects) {
    const by = Object.fromEntries(projects.map((p) => [p.key, p]));
    return projects
      .filter((p) => !p.misc && (p.children || []).some((k) => by[k] && !by[k].misc))
      .map((p) => p.key);
  }

  // The folds after Expand all (none) or Collapse all (every project with sub-projects).
  const foldState = (projects, collapse) => (collapse ? foldableKeys(projects) : []);

  // Where key goes to move one place up (-1) or down (+1) among its siblings: the key to put it before, null for
  // the end of the list, or undefined when it cannot move that way.
  function moveBefore(siblings, key, delta) {
    const i = siblings.findIndex((s) => s.key === key);
    if (i < 0) return undefined;
    if (delta < 0) return i > 0 ? siblings[i - 1].key : undefined;
    if (i >= siblings.length - 1) return undefined;
    return i + 2 < siblings.length ? siblings[i + 2].key : null;
  }

  window.CZSort = { MODES, sortSiblings, foldableKeys, foldState, moveBefore };
})();
