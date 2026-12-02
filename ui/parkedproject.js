/* The Parked section of a project's To-do tab (todoparked.js): the park notes and parked to-dos that belong to this
   project, then its sub-projects' under their breadcrumbs, with a link to the whole To-do page. With nothing parked (or a
   failed read) the section says so and mentions /park. The cards are
   the To-do page's own (CZ.parked.card), so opening one and "Open note" work the same. The notes are read again
   whenever the page is drawn and the last read is a couple of seconds old; the page is redrawn only when they changed. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const STALE_MS = 2000;
  const seen = new Map();  // project key -> { items, at, seq, loaded, failed }

  function read(key) {
    const rec = seen.get(key) || { items: [], at: 0, seq: 0, loaded: false, failed: false };
    seen.set(key, rec);
    if (Date.now() - rec.at < STALE_MS) return rec;
    rec.at = Date.now();
    const id = ++rec.seq;
    const redraw = () => { if (CZ.getView() === key && !busy()) CZ.live.redraw(); };  // else the next redraw shows it; focus is handed back
    CZ.parked.api.forProject(key).then((d) => {
      if (id !== rec.seq) return;  // a newer read
      if (!d || !d.ok) {  // a failed read keeps what is shown; with nothing read yet it says so
        if (!rec.loaded && !rec.failed) { rec.failed = true; redraw(); }
        return;
      }
      const items = d.items || [];
      const same = rec.loaded && !rec.failed && JSON.stringify(items) === JSON.stringify(rec.items);
      Object.assign(rec, { items, loaded: true, failed: false });
      if (!same) redraw();
    }, () => { if (id === rec.seq && !rec.loaded && !rec.failed) { rec.failed = true; redraw(); } });
    return rec;
  }

  // Typing, a menu or a dialog: a redraw now could throw away what is being entered or close what is open.
  function busy() {
    const a = document.activeElement;
    if (a && a.matches && a.matches("input, textarea, select, [contenteditable]")) return true;
    return ["menu", "tabmenu", "upop"].some((id) => { const el = document.getElementById(id); return el && !el.hidden; })
      || !!document.querySelector("dialog[open]");
  }

  function reset() { seen.clear(); }
  function stale() { seen.forEach((r) => { r.at = 0; }); }  // read again at the next draw, keeping what is shown meanwhile

  // The cards of the section: the project's own first (park notes, and its parked to-dos newest first), then its
  // sub-projects'. mine is the project's own parked to-dos made from its to-do list (todo.js), which is read at the same
  // time as the section is drawn, so an item flipped to Parked moves at once; null (that list not read yet) keeps the
  // app's own to-do cards instead.
  function cards(rec, mine) {
    const rest = mine ? rec.items.filter((i) => !(i.own && i.kind === "todo")) : rec.items;
    const own = rest.filter((i) => i.own).concat(mine || []);
    if (mine) own.sort((a, b) => String(b.sort || "").localeCompare(String(a.sort || "")));
    return own.concat(rest.filter((i) => !i.own));
  }

  // How many park notes and sub-project items, or null until the first read has come back (so a page not yet read is
  // never taken for an empty one). The project's own parked to-dos are left out when mine is given: its to-do count has
  // them already. With mine null (its list could not be read) the app's own cards are shown, so they are counted.
  const count = (p, mine) => { const rec = read(p.key); return rec.loaded ? cards(rec, mine).filter((i) => !mine || !(i.own && i.kind === "todo")).length : null; };

  function html(p, mine) {
    const rec = read(p.key);
    const items = cards(rec, mine);
    const head = `<h4 class="grp-h"><span class="nm">Parked</span><span class="ct">${rec.loaded ? items.length : ""}</span><span class="grow"></span><button class="dimlink" type="button" data-view="parked">See all</button></h4>`;
    if (!rec.loaded) return `<section class="pparked" aria-label="Parked">${head}<p class="note">${rec.failed ? "Couldn't read the parked notes for this project." : "Loading parked notes…"}</p></section>`;
    if (!items.length) return `<section class="pparked" aria-label="Parked">${head}<p class="note">Nothing parked here. When you pause a piece of work, type /park in Claude Code and it leaves a note here: the state, what you are waiting on and the exact next step.</p></section>`;
    const own = items.filter((i) => i.own);
    const groups = [];
    items.filter((i) => !i.own).forEach((c) => {
      const last = groups[groups.length - 1];
      if (last && last.folder === c.folder) last.items.push(c); else groups.push({ folder: c.folder, path: c.project_path && c.project_path.length ? c.project_path : [c.project], items: [c] });
    });
    return `<section class="pparked" aria-label="Parked">${head}
      ${own.map(CZ.parked.card).join("")}
      ${groups.map((g) => `<div class="agent-group"><h5>${CZ.parked.crumbs(g.path)}<span class="note">${g.items.length}</span></h5>${g.items.map(CZ.parked.card).join("")}</div>`).join("")}</section>`;
  }

  CZ.parkedProject = { html, count, reset, stale };
})();
