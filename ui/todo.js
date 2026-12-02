/* The To-do section of a project's To-do tab (with the Parked section below it, todoparked.js): the project's shared
   to-do list (todo.md in its Claude memory folder, which every chat in the project also reads and changes with /todo).
   Add with Enter, tick an item done, click a title to edit it (Enter saves, Esc cancels), switch an item Parked (it
   then moves to the Parked section), delete with a confirm. Done items sit in a collapsed group at the
   bottom. Every change goes to the app, which re-reads the file first and answers with the list as it now is.
   The list is read again whenever the page is drawn and the last read is a couple of seconds old, and the page is
   redrawn only when it changed, never while someone is typing, a menu or dialog is open, or a title is being edited.
   Also draws the to-do cards on the To-do page and the Parked section and handles their Park, Unpark and Done buttons.
   Everything from the file is shown as escaped text. The preview keeps an in-memory list per project. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const STALE_MS = 2000;
  const seen = new Map();  // project key -> { items, at, seq, loaded, failed }
  const ui = { editing: null, doneOpen: new Set(), drafts: new Map(), working: false };  // editing: { key, id, text }
  const mock = new Map();  // preview only: project key -> items
  let seq = 0;             // preview only: the next id

  // ----- the app (or, in the preview, a list kept in memory) -----

  function previewCall(name, key, id, a, b) {
    const list = mock.get(key) || [];
    mock.set(key, list);
    const find = () => list.find((i) => i.id === id);
    const fail = (message) => ({ ok: false, message, items: list.slice(), exists: true });
    if (name === "todo_add") {
      const title = String(id || "").replace(/\s+/g, " ").trim();
      if (!title) return fail("Type what needs doing first.");
      list.splice(list.filter((i) => !i.done).length, 0, { id: `t${(++seq).toString(36).padStart(5, "0")}`, title, done: false, parked: false,
        waiting: "", next: "", note: "", from: "Caezen Home", added: new Date().toISOString().slice(0, 10), done_on: "", readonly: false, problem: "" });
    } else if (name !== "get_todo") {
      const it = find();
      if (!it) return { ...fail("That to-do changed elsewhere, so the list was reloaded.") };
      if (name === "todo_set_done") { it.done = !!a; list.splice(list.indexOf(it), 1); list.splice(a ? list.length : list.filter((i) => !i.done).length, 0, it); }
      if (name === "todo_set_parked") { it.parked = !!a; if (b != null) it.waiting = b; }
      if (name === "todo_edit") it.title = String(a || "").trim() || it.title;
      if (name === "todo_delete") list.splice(list.indexOf(it), 1);
    }
    return { ok: true, message: "", items: list.slice(), exists: list.length > 0 };
  }
  const call = (name, ...args) => {
    if (!CZ.isApp()) return Promise.resolve(previewCall(name, ...args));
    const fn = window.pywebview.api[name];
    return typeof fn === "function" ? fn(...args) : Promise.resolve({ ok: false, message: "This version of the app can't read the to-do list.", items: [] });
  };
  const api = {
    get: (key) => call("get_todo", key),
    add: (key, title) => call("todo_add", key, title),
    done: (key, id, on) => call("todo_set_done", key, id, on),
    park: (key, id, on) => call("todo_set_parked", key, id, on),
    edit: (key, id, title) => call("todo_edit", key, id, title),
    del: (key, id) => call("todo_delete", key, id),
  };

  // ----- reading -----

  // Typing, a menu, a dialog or a title being edited: a redraw now could throw away what is being entered.
  function busy() {
    const a = document.activeElement;
    if (ui.editing || (a && a.matches && a.matches("input, textarea, select, [contenteditable]"))) return true;
    return ["menu", "tabmenu", "upop"].some((id) => { const el = document.getElementById(id); return el && !el.hidden; })
      || !!document.querySelector("dialog[open]");
  }

  function read(key) {
    const rec = seen.get(key) || { items: [], at: 0, seq: 0, loaded: false, failed: false };
    seen.set(key, rec);
    if (Date.now() - rec.at < STALE_MS) return rec;
    rec.at = Date.now();
    const id = ++rec.seq;
    const redraw = () => { if (CZ.getView() === key && !busy()) CZ.live.redraw(); };
    api.get(key).then((d) => {
      if (id !== rec.seq) return;  // a newer read, or a change made since
      if (!d || !d.ok) {  // a failed read keeps what is shown; with nothing read yet it says so
        if (!rec.loaded && !rec.failed) { rec.failed = true; rec.message = (d && d.message) || ""; redraw(); }
        return;
      }
      const items = d.items || [];
      const same = rec.loaded && !rec.failed && JSON.stringify(items) === JSON.stringify(rec.items);
      Object.assign(rec, { items, loaded: true, failed: false });
      if (!same) redraw();
    }, () => { if (id === rec.seq && !rec.loaded && !rec.failed) { rec.failed = true; rec.message = ""; redraw(); } });
    return rec;
  }

  const reset = () => { seen.clear(); ui.editing = null; };
  // How many open items (parked ones included), or null until the first read has come back. A list that could not be
  // read counts as none, so the tab's number still shows the park notes.
  const count = (p) => { const rec = read(p.key); return rec.loaded ? rec.items.filter((i) => !i.done).length : rec.failed ? 0 : null; };

  // ----- drawing -----

  const meta = (i) => [i.waiting && `Waiting on: ${i.waiting}`, i.next && `Next: ${i.next}`, i.note && i.note,
    i.from && `from ${i.from}`, i.added && `added ${i.added}`, i.done && i.done_on && `done ${i.done_on}`].filter(Boolean);

  function item(key, i) {
    const title = i.title || "(no title)";
    const lock = i.readonly;
    const label = esc(title);
    const editing = ui.editing && ui.editing.key === key && ui.editing.id === i.id;
    const name = editing
      ? `<input class="todo-edit" type="text" maxlength="2000" value="${esc(ui.editing.text)}" aria-label="Edit to-do: ${label}">`
      : lock ? `<span class="todo-title">${label}</span>`
        : `<button class="todo-title" type="button" data-todoedit="${esc(i.id)}" title="Click to edit" aria-label="Edit: ${label}">${label}</button>`;
    const sw = lock || i.done ? "" : `<span class="todo-park"><span class="note" aria-hidden="true">Park</span><button class="skill-sw" type="button" role="switch" aria-checked="${i.parked}" aria-label="Parked: ${label}" data-todopark="${esc(i.id)}"></button></span>`;
    return `<li class="todo-item${i.done ? " is-done" : ""}">
      <input class="todo-chk" type="checkbox" data-tododone="${esc(i.id)}" aria-label="Done: ${label}"${i.done ? " checked" : ""}${lock ? " disabled" : ""}>
      <div class="todo-body"><div class="todo-row">${name}</div>
        ${meta(i).length ? `<div class="note todo-meta">${meta(i).map(esc).join(" · ")}</div>` : ""}${lock ? `<div class="note todo-meta">${esc(i.problem)}</div>` : ""}</div>
      ${sw}${lock ? "" : `<button class="ibtn todo-del" type="button" data-tododel="${esc(i.id)}" aria-label="Delete: ${label}" title="Delete">×</button>`}</li>`;
  }

  function html(p) {
    const rec = read(p.key);
    const open = rec.items.filter((i) => !i.done && !i.parked), done = rec.items.filter((i) => i.done);  // parked ones are in the Parked section
    const away = rec.items.some((i) => !i.done && i.parked);
    const draft = ui.drafts.get(p.key) || "";
    const head = `<h4 class="grp-h"><span class="nm">To-do</span><span class="ct">${rec.loaded ? open.length : ""}</span></h4>
      <form class="todo-add" data-todoadd="${esc(p.key)}"><input id="todo-new" class="todo-input" type="text" maxlength="200" autocomplete="off" value="${esc(draft)}" aria-label="Add to-do" placeholder="Add a to-do and press Enter"><button class="btn sm primary" type="submit">Add</button></form>`;
    if (!rec.loaded) return `<section class="ptodo" aria-label="To-do">${head}<p class="note">${rec.failed ? esc(rec.message || "Couldn't read the to-do list for this project.") : "Loading the to-do list…"}</p></section>`;
    const doneOpen = ui.doneOpen.has(p.key);
    return `<section class="ptodo" aria-label="To-do">${head}
      ${open.length ? `<ul class="todo-list" aria-label="Open to-dos">${open.map((i) => item(p.key, i)).join("")}</ul>`
        : `<p class="note">${done.length || away ? "Nothing left to do here." : "Nothing on the to-do list yet. Add one above, or in a chat in this project type /todo add and what needs doing."}</p>`}
      ${done.length ? `<h4 class="grp-h"><button class="dimlink" type="button" data-tododonetoggle="${esc(p.key)}" aria-expanded="${doneOpen}">Done (${done.length})</button></h4>
        ${doneOpen ? `<ul class="todo-list" aria-label="Done to-dos">${done.map((i) => item(p.key, i)).join("")}</ul>` : ""}` : ""}</section>`;
  }

  const DASHES = /\s[-–—]\s/;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const showDate = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ""); return m && MONTHS[+m[2] - 1] ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : iso || ""; };

  // The project's own parked to-dos as cards for its Parked section, made from the list already read so an item moves
  // there the moment it is parked. null until the list has been read. Same shape as the app's cards (caezen_todo_parked).
  function parkedCards(p) {
    const rec = seen.get(p.key);
    if (!rec || !rec.loaded) return null;
    return rec.items.filter((i) => !i.done && i.parked).map((i) => {
      const w = i.waiting || "", m = w.trim() ? DASHES.exec(w) : null;  // split on the first dash only, as the app does
      const parts = !w.trim() ? null : m ? [w.slice(0, m.index), w.slice(m.index + m[0].length)] : [w];
      return { kind: "todo", section: "parked", path: `${p.key}#${i.id || i.title}`, folder: "", project: p.name, project_key: p.key, project_path: [p.name], own: true,
        slug: "todo", todo_id: i.id, thread: i.title || "(no title)", parked: showDate(i.added), sort: i.added || "", summary: i.title,
        waiting: parts ? [{ who: parts[0].trim(), what: (parts[1] || "").trim(), since: "" }] : [], next: i.next, added: i.added, from: i.from, readonly: i.readonly };
    });
  }

  // A to-do item as a card on the To-do page and a parked one on a project's Parked section; park notes keep their own
  // card (parked.js). An open item (section "todo") offers Park and Done, a parked one Unpark and Done.
  function parkedCard(c) {
    const waiting = c.waiting.length ? `<ul class="parked-wait">${c.waiting.map((w) => `<li>${esc([w.who, w.what].filter(Boolean).join(" · "))}</li>`).join("")}</ul>` : "";
    const can = c.project_key && c.todo_id && !c.readonly;
    const unpark = c.section !== "todo";
    const acts = can ? `<button class="btn sm ghost" type="button" data-todopact="${unpark ? "unpark" : "park"}" data-todopk="${esc(c.project_key)}" data-todopid="${esc(c.todo_id)}" aria-label="${unpark ? "Unpark" : "Park"} ${esc(c.thread)}">${unpark ? "Unpark" : "Park"}</button>
        <button class="btn sm ghost" type="button" data-todopact="done" data-todopk="${esc(c.project_key)}" data-todopid="${esc(c.todo_id)}" aria-label="Mark done: ${esc(c.thread)}">Done</button>`
      : `<span class="note">Open its project to change it.</span>`;
    return `<section class="mcard parked-card todo-pcard"><div class="mhead todo-phead">
        <span class="mname">${esc(c.thread)}</span><span class="mtype todo-tag">to-do</span>${c.parked ? `<span class="mtype">added ${esc(c.parked)}</span>` : ""}
        ${waiting ? `<span class="mdesc"><strong>Waiting on</strong>${waiting}</span>` : ""}
        ${c.next ? `<span class="mdesc"><strong>Next</strong> ${esc(c.next)}</span>` : ""}</div>
      <div class="mactions">${acts}</div></section>`;
  }

  // ----- changing -----

  const main = CZ.$("main");
  const key = () => CZ.getView();

  // Takes the app's answer: shows its list, says why when refused, and has the Parked counts and page read again.
  function took(k, r, draw = true) {
    const rec = seen.get(k) || { items: [], at: 0, seq: 0, loaded: false, failed: false };
    seen.set(k, rec);
    rec.seq++;  // an older read still on its way must not undo this
    if (r && Array.isArray(r.items)) Object.assign(rec, { items: r.items, loaded: true, failed: false, at: Date.now() });
    if (r && r.message && (!r.ok || !draw)) CZ.toast(r.message);
    if (CZ.parkedProject) CZ.parkedProject.stale();  // the Parked counts may have moved
    if (draw) CZ.live.redraw();
  }

  async function act(k, run) {
    if (ui.working) return;
    ui.working = true;
    try { return await run(); } catch (e) { CZ.toast(`Something went wrong: ${e && e.message ? e.message : e}`); } finally { ui.working = false; }
  }

  function add(form) {
    const k = form.dataset.todoadd, input = form.querySelector("input");
    const title = input.value;
    return act(k, async () => {
      const r = await api.add(k, title);
      if (r && r.ok) ui.drafts.delete(k);
      took(k, r);
    });
  }

  function setDone(box) {
    const k = key(), id = box.dataset.tododone;
    if (ui.working) { box.checked = !box.checked; return; }  // a change is still being saved: show no state the file lacks
    return act(k, async () => took(k, await api.done(k, id, box.checked)));
  }

  function setParked(button) {
    const k = key(), id = button.dataset.todopark;
    return act(k, async () => took(k, await api.park(k, id, button.getAttribute("aria-checked") !== "true")));
  }

  async function remove(button) {
    const k = key(), id = button.dataset.tododel;
    const found = (seen.get(k) || { items: [] }).items.find((i) => i.id === id);
    const ok = await CZ.chats.confirmAction("Delete this to-do?", `“${found ? found.title : "This item"}” is removed from the list. A backup of the file is kept.`, "Delete");
    if (ok) return act(k, async () => took(k, await api.del(k, id)));
  }

  function beginEdit(button) {
    const k = key(), id = button.dataset.todoedit;
    const found = (seen.get(k) || { items: [] }).items.find((i) => i.id === id);
    if (!found || ui.working) return;
    ui.editing = { key: k, id, text: found.title };
    CZ.render();
    const input = document.querySelector(".todo-edit");
    if (input) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
  }

  function endEdit(save) {
    const e = ui.editing;
    if (!e) return;
    ui.editing = null;
    const found = (seen.get(e.key) || { items: [] }).items.find((i) => i.id === e.id);
    if (save && found && e.text.trim() && e.text.trim() !== found.title) {
      act(e.key, async () => took(e.key, await api.edit(e.key, e.id, e.text))).then(() => titleFocus(e.id));
    } else { CZ.live.redraw(); titleFocus(e.id); }
  }
  const titleFocus = (id) => { const b = [...main.querySelectorAll("[data-todoedit]")].find((x) => x.dataset.todoedit === id); if (b) b.focus({ preventScroll: true }); };

  // The Parked page's Unpark and Done: the card's project is named on the button, so it works from the tree and the tab.
  async function parkedAction(button) {
    const { todopk: k, todopid: id, todopact: what } = button.dataset;
    await act(k, async () => {
      const r = await (what === "done" ? api.done(k, id, true) : api.park(k, id, what === "park"));
      took(k, r, false);
      if (CZ.getView() === "parked") CZ.parked.enter(); else CZ.render();
    });
  }

  main.addEventListener("submit", (e) => {
    const form = e.target.closest("[data-todoadd]");
    if (form) { e.preventDefault(); add(form); }
  });
  main.addEventListener("change", (e) => { if (e.target.matches && e.target.matches("[data-tododone]")) setDone(e.target); });
  main.addEventListener("input", (e) => {
    if (e.target.id === "todo-new") ui.drafts.set(key(), e.target.value);
    else if (e.target.classList && e.target.classList.contains("todo-edit") && ui.editing) ui.editing.text = e.target.value;
  });
  main.addEventListener("keydown", (e) => {
    if (!e.target.classList || !e.target.classList.contains("todo-edit")) return;
    if (e.key === "Enter") { e.preventDefault(); endEdit(true); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); endEdit(false); }
  });
  main.addEventListener("focusout", (e) => {
    if (e.target.classList && e.target.classList.contains("todo-edit") && ui.editing && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest(".todo-edit"))) endEdit(true);
  });
  main.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.todoedit) beginEdit(b);
    else if (b.dataset.todopark) setParked(b);
    else if (b.dataset.tododel) remove(b);
    else if (b.dataset.tododonetoggle) {
      const k = b.dataset.tododonetoggle;
      if (ui.doneOpen.has(k)) ui.doneOpen.delete(k); else ui.doneOpen.add(k);
      CZ.render();
      const again = main.querySelector("[data-tododonetoggle]");
      if (again) again.focus();
    } else if (b.dataset.todopact) parkedAction(b);
  });

  CZ.todo = { html, count, reset, parkedCard, parkedCards };
})();
