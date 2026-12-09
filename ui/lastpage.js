/* The Home tab in the tab bar goes back to the last page (a project, Agents, Settings, Archived, Home) when you are
   in a chat tab; from a page it opens the real Home page, so Home stays reachable. In memory only. */
(() => {
  const CZ = window.CZ;
  let last = "home";

  // Called after every render with the view now shown.
  const note = (view) => { if (!view.startsWith("term:")) last = view; };

  const stillThere = (v) => v === "home" || v === "agents" || v === "people" || v === "skills" || v === "parked" || v === "settings" || !!CZ.tree.byKey(v) || !!CZ.chats.onArchived(v);

  // Where a click on the Home tab (el) goes, from the view now in front.
  const target = (el, view) => {
    if (!el.classList.contains("tab") || !view.startsWith("term:")) return "home";
    return stillThere(last) ? last : "home";
  };

  CZ.lastPage = { note, target };
})();
