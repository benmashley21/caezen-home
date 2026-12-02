/* To-do: the To-do page (rail; its view id is still "parked"). One tree of every project's open to-do items and of
   everything /park has set aside in any Claude Code project: each note's project, thread, date, who is waited on and the
   next step. The two switches at the top (todoparked.js, shared with the project tab) show or hide the to-do items and
   the parked ones (park notes and parked to-dos); counts and branches follow them. Opening a note card shows the state
   and open items; "Open note" opens the .md file in your editor through window.pywebview.api. To-do items have Park or
   Unpark and Done (todo.js). The preview uses invented sample notes. Everything from a note is shown as escaped text. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const state = { all: null, loading: false, open: new Set(), seq: 0 };

  const note = (project, slug, thread, parked, sort, extra = {}) => ({
    path: `(preview) ${project}/memory/park-${slug}.md`, folder: project, project, project_path: [project], slug: `park-${slug}`, thread, parked, sort,
    summary: "", waiting: [], next: "", state: "", open_items: "", error: "", ...extra,
  });
  // Preview only: invented notes in two projects, one with nothing waited on and one that could not be read.
  // The first two projects with a folder stand in for Acme Portal and Sample Shop; the unreadable note matches none.
  const sampleAll = () => {
    const [a, b] = CZ.getData().projects.filter((p) => p.path && !p.misc && !p.is_group).map((p) => p.key);
    const d = sampleNotes();
    d.items.forEach((i) => { i.project_key = i.folder === "Acme Portal" ? a || "" : i.slug === "park-stock" ? b || "" : ""; });
    return d;
  };
  const sampleNotes = () => ({
    ok: true, message: "", waiting_on: ["Alex", "Acme billing system"],
    items: [
      note("Acme Portal", "invoices", "Invoice export", "28 Nov 2026", "2026-11-28", { project_path: ["Clients", "Acme Portal"],
        waiting: [{ who: "Alex", what: "sign-off on the layout", since: "24 Nov 2026" }, { who: "Acme billing system", what: "test credentials", since: "" }],
        next: "Send Alex the draft layout and ask for sign-off.", state: "The export runs and the totals match.", open_items: "1. Rounding on part-paid invoices\n2. Add the VAT column" }),
      note("Acme Portal", "login", "Login page", "3 Nov 2026", "2026-11-03", { project_path: ["Clients", "Acme Portal"], next: "Check the reset email wording." }),
      note("Sample Shop", "stock", "Stock sync", "30 Nov 2026", "2026-11-30", { next: "Run the sync against the test shop.", state: "Waiting for the first full run." }),
      note("Sample Shop", "old", "Old note", "", "2026-10-01", { error: "Couldn't read this note (it isn't valid UTF-8 text)." }),
    ],
  });

  const api = {
    all: () => (CZ.isApp() ? window.pywebview.api.get_parked() : Promise.resolve(sampleAll())),
    forProject: (key) => (CZ.isApp() ? window.pywebview.api.get_parked_for(key) : Promise.resolve({ ok: true, message: "", items: [] })),  // preview: no notes
    open: (path) => (CZ.isApp() ? window.pywebview.api.open_parked_note(path)
      : Promise.resolve({ ok: true, message: "Opening the note in your editor (preview: the app will do this)" })),
  };

  function ensureAll() {
    if (state.all || state.loading) return;
    state.loading = true;
    const id = state.seq;
    const done = (d) => {
      if (id !== state.seq) return;
      state.loading = false;
      state.all = d || { ok: false, message: "No reply from the app." };
      CZ.render();
    };
    api.all().then(done, (e) => done({ ok: false, message: `Couldn't read parked work: ${e && e.message ? e.message : e}` }));
  }

  const chev = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;
  const waitText = (w) => [w.who, w.what, w.since ? `since ${w.since}` : ""].filter(Boolean).join(" · ");
  const block = (title, text) => (text ? `<div class="parked-block"><h6>${title}</h6><p class="parked-text">${esc(text)}</p></div>` : "");

  function card(c) {
    if (c.kind === "todo") return CZ.todo.parkedCard(c);  // a parked to-do item (todo.js), not a park note
    const open = state.open.has(c.path);
    const waiting = c.waiting.length ? `<ul class="parked-wait">${c.waiting.map((w) => `<li>${esc(waitText(w))}</li>`).join("")}</ul>` : "";
    const detail = open ? `${block("State", c.state)}${block("Open items", c.open_items)}${!c.state && !c.open_items && !c.error ? `<p class="note">${esc(c.summary || "No more detail in this note.")}</p>` : ""}<div class="mpath">${esc(c.path)}</div>` : "";
    return `<section class="mcard parked-card">
      <button class="mhead" type="button" data-parked="${esc(c.path)}" aria-expanded="${open}">
        <span class="mname">${esc(c.thread)}</span>${c.parked ? `<span class="mtype">parked ${esc(c.parked)}</span>` : ""}${chev(open)}
        ${c.error ? `<span class="mdesc err">${esc(c.error)}</span>` : ""}
        ${waiting ? `<span class="mdesc"><strong>Waiting on</strong>${waiting}</span>` : ""}
        ${c.next ? `<span class="mdesc"><strong>Next</strong> ${esc(c.next)}</span>` : ""}
      </button>${detail}
      <div class="mactions"><button class="btn sm ghost" type="button" data-parkedopen="${esc(c.path)}" aria-label="Open note ${esc(c.slug)}.md">Open note</button></div></section>`;
  }

  // What the switches let through: an open to-do item is in the "todo" section, a note or a parked to-do in "parked".
  function visible(d) {
    const on = CZ.todoParked.show();
    return d.items.filter((i) => (i.section === "todo" ? on.todo : on.parked));
  }

  function summary(items) {
    const on = CZ.todoParked.show();
    if (!on.todo && !on.parked) return "Both switched off";
    if (!items.length) return on.todo && on.parked ? "Nothing to do or parked" : on.todo ? "Nothing to do" : "Nothing parked";
    const todo = items.filter((i) => i.section === "todo").length;
    const names = [], seen = new Set();  // who is waited on, among what is shown
    items.forEach((i) => (i.waiting || []).forEach((w) => { if (!seen.has(w.who.toLowerCase())) { seen.add(w.who.toLowerCase()); names.push(w.who); } }));
    const parts = [todo ? `${todo} to-do` : "", items.length - todo ? `${items.length - todo} parked` : ""].filter(Boolean).join(" · ");
    return `${parts}${names.length ? ` · waiting on: ${names.join(", ")}` : ""}`;
  }

  // Ancestors muted, the project itself last; every segment escaped.
  const crumbs = (path) => `<span class="crumbs">${path.map((n, i) => (i < path.length - 1
    ? `<span class="crumb-up">${esc(n)}</span><span class="crumb-sep" aria-hidden="true"> › </span>` : `<span class="crumb-here">${esc(n)}</span>`)).join("")}</span>`;

  function listHtml(items) {
    const on = CZ.todoParked.show();
    if (!on.todo && !on.parked) return CZ.todoParked.hint;
    if (!items.length) return `<p class="note">${on.todo ? "Nothing on any to-do list. Add one on a project's To-do tab, or in a chat type /todo add and what needs doing." : ""}${on.todo && on.parked ? " " : ""}${on.parked ? "Nothing is parked. When you pause a piece of work, type /park in Claude Code and it leaves a note here: the state, what you are waiting on and the exact next step." : ""}</p>`;
    return CZ.parkedTree.html(items, card);  // the projects as a tree, like the rail (parkedtree.js)
  }

  function page() {
    ensureAll();
    const d = state.all;
    const shown = d && d.ok ? visible(d) : [];
    const head = `<header class="ahead"><h2>To-do</h2><span class="note" id="park-count">${d && d.ok ? esc(summary(shown)) : ""}</span></header>`;
    if (!d) return `<div class="agents-page">${head}<p class="note">Loading to-do and parked work…</p></div>`;
    if (!d.ok) return `<div class="agents-page">${head}<p class="err">${esc(d.message || "Couldn't read parked work.")}</p></div>`;
    return `<div class="agents-page">${head}<p class="note">Every project's open to-do items, and the work you parked with /park. Park notes are read-only here.</p>
      ${CZ.todoParked.switches(false)}
      <div class="parked-list" id="park-list">${listHtml(shown)}</div></div>`;
  }

  function reset() {
    state.seq++;
    state.all = null;
    state.loading = false;
  }

  $("main").addEventListener("click", (e) => {
    const head = e.target.closest("[data-parked]");
    if (head) {
      const path = head.dataset.parked;
      if (state.open.has(path)) state.open.delete(path); else state.open.add(path);
      CZ.render();
      const again = [...$("main").querySelectorAll("[data-parked]")].find((b) => b.dataset.parked === path);
      if (again) again.focus();
      return;
    }
    const opener = e.target.closest("[data-parkedopen]");
    if (opener) CZ.run(api.open(opener.dataset.parkedopen));
  });

  // Reads the notes again when the page is entered, so a note added with /park since shows up. What is on screen stays
  // until the new answer arrives, and a failed read keeps it.
  function enter() {
    const id = ++state.seq;
    state.loading = false;
    api.all().then((d) => {
      if (id !== state.seq || !d || !d.ok) return;
      state.all = d;
      CZ.render();
    }, () => {});
  }

  CZ.parked = { page, reset, enter, card, crumbs, api };
})();
