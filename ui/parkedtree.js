/* The Parked page's tree: the projects that have parked notes, nested the way the rail nests them (same order, same
   colour dot and indent, a chevron), each with the number of notes in it and below. A project row opens and closes to
   show its own notes, then its sub-projects. Only branches with notes appear: a parent shows only as the path down to a
   project that has some. Notes whose folder matches no project go in "Other" at the bottom. Top-level rows start open,
   deeper ones closed; what you toggle is remembered in this browser (localStorage, optional). Names are escaped. */
(() => {
  const CZ = window.CZ;
  const esc = CZ.esc;
  const LS = "caezen.parkedOpen";
  const OTHER = "\u0000other";
  let toggled = {};  // key -> true (open) / false (closed), only where the user chose
  try { const v = JSON.parse(localStorage.getItem(LS) || "{}"); if (v && typeof v === "object" && !Array.isArray(v)) toggled = v; } catch (e) { /* in memory only */ }
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(toggled)); } catch (e) { /* in memory only */ } };
  const isOpen = (key, depth) => (Object.prototype.hasOwnProperty.call(toggled, key) ? !!toggled[key] : depth === 0);

  // Top-level projects in the rail's order, then the archived ones the rail lists last.
  function roots(data) {
    const { act, idle, misc } = CZ.ordered();
    const listed = new Set([...act, ...idle, ...misc].map((p) => p.key));
    const arch = data.projects.filter((p) => p.hidden && !p.misc && !(CZ.tree.byKey(p.parent) || {}).hidden && !listed.has(p.key));
    return [...act, ...idle, ...misc, ...arch];
  }

  const chev = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;
  const row = (key, depth, color, name, n, open) => `<div class="trow ptrow" style="--d:${Math.min(depth, 5)}"><button class="ritem" type="button" data-parkedtoggle="${esc(key)}" aria-expanded="${open}" style="--c:${color}">${chev(open)}<span class="dot"></span><span class="nm">${esc(name)}</span><span class="ct">${n}</span></button></div>`;

  function html(items, card) {
    const data = CZ.getData();
    const byKey = new Map(data.projects.map((p) => [p.key, p]));
    const own = new Map(), other = [];
    items.forEach((c) => {
      if (byKey.has(c.project_key)) { if (!own.has(c.project_key)) own.set(c.project_key, []); own.get(c.project_key).push(c); } else other.push(c);
    });
    const total = new Map();  // notes in a project and below; a loop in the parent links ends the walk
    const count = (p, seen) => {
      if (total.has(p.key)) return total.get(p.key);
      if (seen.has(p.key)) return 0;
      const s = new Set([...seen, p.key]);
      const n = (own.get(p.key) || []).length + CZ.tree.childrenOf(p).reduce((a, k) => a + count(k, s), 0);
      total.set(p.key, n);
      return n;
    };
    const rows = (list, depth, seen) => list.map((p) => {
      const n = seen.has(p.key) ? 0 : count(p, new Set());
      if (!n) return "";  // nothing parked here or below: no row at all
      const open = isOpen(p.key, depth);
      const body = open ? `<div class="ptbody" style="--d:${Math.min(depth + 1, 6)}">${(own.get(p.key) || []).map(card).join("")}</div>${rows(CZ.tree.childrenOf(p), depth + 1, new Set([...seen, p.key]))}` : "";
      return row(p.key, depth, p.color, p.name, n, open) + body;
    }).join("");
    const tail = !other.length ? "" : row(OTHER, 0, "var(--ink-3)", "Other", other.length, isOpen(OTHER, 0))
      + (isOpen(OTHER, 0) ? `<div class="ptbody" style="--d:1">${other.map(card).join("")}</div>` : "");
    return `<div class="parked-tree">${rows(roots(data), 0, new Set())}${tail}</div>`;
  }

  CZ.$("main").addEventListener("click", (e) => {
    const b = e.target.closest("[data-parkedtoggle]");
    if (!b) return;
    const key = b.dataset.parkedtoggle;
    toggled[key] = b.getAttribute("aria-expanded") !== "true";
    save();
    CZ.render();
    const again = [...CZ.$("main").querySelectorAll("[data-parkedtoggle]")].find((x) => x.dataset.parkedtoggle === key);
    if (again) again.focus();
  });

  CZ.parkedTree = { html };
})();
