/* The two switches, To-do and Parked, and the project tab built on them: one "To-do (N)" tab holding the To-do section
   (todo.js) with the Parked section (parkedproject.js) below it. The same switches sit at the top of the To-do page, so
   the state is shared: one localStorage key, caezen.todoParkedShow, as {todo, parked}; every read and write is
   guarded and falls back to both on. A group has no to-do list, so its tab has only the Parked switch and section. */
(() => {
  const CZ = window.CZ;
  const LS = "caezen.todoParkedShow";
  const show = { todo: true, parked: true };
  try {
    const v = JSON.parse(localStorage.getItem(LS) || "null");
    if (v && typeof v === "object") { if (v.todo === false) show.todo = false; if (v.parked === false) show.parked = false; }
  } catch (e) { /* both on */ }
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(show)); } catch (e) { /* in memory only */ } };

  const sw = (name, label, on) => `<span class="todo-park"><span class="note" aria-hidden="true">${label}</span><button class="skill-sw" type="button" role="switch" aria-checked="${on}" aria-label="Show ${label}" data-tpshow="${name}"></button></span>`;
  // group: no to-do list, so no To-do switch.
  const switches = (group) => `<div class="tp-switches" role="group" aria-label="Show">${group ? "" : sw("todo", "To-do", show.todo)}${sw("parked", "Parked", show.parked)}</div>`;
  const hint = `<p class="note tp-hint">Both are switched off. Turn on To-do or Parked above to see them.</p>`;

  // The tab's number: open to-do items (parked ones included) plus the park notes and sub-projects' parked items shown.
  // null until both reads have come back, so a tab not yet read is never taken for an empty one.
  function count(p) {
    const group = !!p.is_group || !p.path;
    const todos = group ? 0 : CZ.todo.count(p);
    const parked = CZ.parkedProject.count(p, group ? [] : CZ.todo.parkedCards(p));
    return todos === null || parked === null ? null : todos + parked;
  }

  function html(p) {
    const group = !!p.is_group || !p.path;
    const todo = !group && show.todo ? CZ.todo.html(p) : "";
    const parked = show.parked ? CZ.parkedProject.html(p, group ? [] : CZ.todo.parkedCards(p)) : "";
    return `<div class="tp">${switches(group)}${todo}${parked}${todo || parked ? "" : hint}</div>`;
  }

  CZ.$("main").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tpshow]");
    if (!b) return;
    const name = b.dataset.tpshow;
    show[name] = !show[name];
    save();
    CZ.render();
    const again = [...CZ.$("main").querySelectorAll("[data-tpshow]")].find((x) => x.dataset.tpshow === name);
    if (again) again.focus();
  });

  CZ.todoParked = { show: () => ({ ...show }), switches, hint, count, html };
})();
