/* The People page's shared state and its pure helpers (no DOM): the company tree and who is in it, the search filter,
   highlighting, the nested company list for pickers, and the org chart's tree. Draws nothing. people.js, people-org.js
   and people-detail.js build on window.CZPeople (state S and model M). Everything shown from a note is escaped by the
   callers; hl() here escapes too. */
(() => {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const NONE = "__none__";  // the "Not placed yet" group
  const COLOURS = ["#2f7fd1", "#2a9d6f", "#c7821c", "#a64ca6", "#d1503f", "#4f8f9c"];

  // data: the last people_list answer; q: the search text; group: "" (all), a top-level company id or NONE;
  // toggles: company id -> true/false where the person chose; panel: what the detail panel shows (people-detail.js).
  const S = { data: null, loading: false, seq: 0, q: "", group: "", layout: "companies", toggles: {}, qToggles: {}, orgCompany: "", orgClosed: new Set(),
    orgOpenCo: new Set(), zoom: 1, panel: null, notes: new Map(), msg: "", stamp: "" };

  const tokens = (q) => String(q || "").toLowerCase().split(/\s+/).filter(Boolean);

  // Escaped text with every search word marked.
  function hl(text, toks) {
    const raw = String(text == null ? "" : text);
    if (!toks || !toks.length) return esc(raw);
    const re = new RegExp(toks.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "gi");
    let out = "", last = 0, m;
    while ((m = re.exec(raw))) {
      if (!m[0]) { re.lastIndex++; continue; }
      out += esc(raw.slice(last, m.index)) + `<mark>${esc(m[0])}</mark>`;
      last = m.index + m[0].length;
    }
    return out + esc(raw.slice(last));
  }

  // The company tree and who sits where, from the data as it is now. A company whose parent is missing is a top one.
  function index(data) {
    const d = data || { people: [], companies: [] };
    const byId = new Map(d.companies.map((c) => [c.id, c]));
    const kids = new Map(), members = new Map(), person = new Map(d.people.map((p) => [p.slug, p]));
    const roots = [];
    d.companies.forEach((c) => {
      if (c.parent && byId.has(c.parent) && c.parent !== c.id) { if (!kids.has(c.parent)) kids.set(c.parent, []); kids.get(c.parent).push(c); } else roots.push(c);
    });
    const unplaced = [];
    d.people.forEach((p) => {
      if (p.company_note) return;  // a company's own note is not a person
      const at = p.placement && p.placement.company;
      if (at && byId.has(at)) { if (!members.has(at)) members.set(at, []); members.get(at).push(p); } else unplaced.push(p);
    });
    const byName = (a, b) => a.name.localeCompare(b.name);
    members.forEach((list) => list.sort(byName));
    unplaced.sort(byName);
    return { byId, kids, roots, members, unplaced, person };
  }

  const kidsOf = (ix, id) => ix.kids.get(id) || [];
  const topOf = (ix, id) => {
    let cur = ix.byId.get(id), n = 0;
    while (cur && cur.parent && ix.byId.has(cur.parent) && n++ < 50) cur = ix.byId.get(cur.parent);
    return cur ? cur.id : "";
  };
  const colourOf = (ix, id) => COLOURS[Math.max(0, ix.roots.findIndex((r) => r.id === topOf(ix, id))) % COLOURS.length];

  // The people the filters let through: the group chip, then every search word in the person's search text.
  function visible(ix, q, group) {
    const toks = tokens(q), out = new Set();
    ix.person.forEach((p) => {
      if (p.company_note) return;
      const at = p.placement && p.placement.company, placed = at && ix.byId.has(at);
      if (group === NONE ? placed : group && (!placed || topOf(ix, at) !== group)) return;
      if (toks.every((t) => p.search.includes(t))) out.add(p.slug);
    });
    return out;
  }

  // Number of visible people in a company and everything below it.
  function count(ix, id, vis, seen = new Set()) {
    if (seen.has(id)) return 0;
    seen.add(id);
    return (ix.members.get(id) || []).filter((p) => vis.has(p.slug)).length + kidsOf(ix, id).reduce((n, c) => n + count(ix, c.id, vis, seen), 0);
  }

  // The companies as an indented list for a picker: [{ id, name, depth }], skipping the ids in skip (and what is under them).
  function flat(ix, skip = new Set()) {
    const out = [], seen = new Set();
    const walk = (c, depth) => {
      if (seen.has(c.id) || skip.has(c.id)) return;
      seen.add(c.id);
      out.push({ id: c.id, name: c.name, depth });
      kidsOf(ix, c.id).forEach((k) => walk(k, depth + 1));
    };
    ix.roots.forEach((c) => walk(c, 0));
    return out;
  }
  // A company and every company below it.
  function below(ix, id) {
    const out = new Set(), walk = (c) => { if (out.has(c)) return; out.add(c); kidsOf(ix, c).forEach((k) => walk(k.id)); };
    walk(id);
    return out;
  }

  const companyName = (ix, id) => (ix.byId.get(id) || {}).name || "";
  const placeText = (ix, p) => {
    const pl = p.placement;
    if (!pl || !ix.byId.has(pl.company)) return "";
    return [companyName(ix, pl.company), pl.role].filter(Boolean).join(" · ");
  };

  // The org chart of one company: nodes are { kind: "person"|"company", id, kids: [] }. The lead is the top (or the company
  // itself when it has none); a person reports to their reports_to when that person is in the company, else to the lead;
  // sub-companies hang under the lead too. A person is drawn once.
  function orgTree(ix, companyId) {
    const drawn = new Set();
    const build = (cid) => {
      const c = ix.byId.get(cid);
      const members = (ix.members.get(cid) || []);
      const here = new Set(members.map((p) => p.slug));
      const lead = c.lead && ix.person.has(c.lead) && !ix.person.get(c.lead).company_note ? c.lead : "";
      const subs = kidsOf(ix, cid).map((k) => ({ kind: "company", id: k.id, kids: [] }));
      const under = (slug) => members.filter((p) => !drawn.has(p.slug) && p.slug !== slug && p.placement.reports_to === slug).map((p) => personNode(p.slug));
      const personNode = (slug) => { drawn.add(slug); return { kind: "person", id: slug, kids: [] }; };
      const grow = (node) => { if (node.kind === "person") node.kids = under(node.id).map((k) => grow(k)); return node; };
      if (lead) {
        drawn.add(lead);
        const top = { kind: "person", id: lead, kids: [] };
        const reports = members.filter((p) => p.slug !== lead && !drawn.has(p.slug) && (p.placement.reports_to === lead || !here.has(p.placement.reports_to) || p.placement.reports_to === p.slug));
        reports.forEach((p) => { if (!drawn.has(p.slug)) top.kids.push(grow(personNode(p.slug))); });
        members.forEach((p) => { if (!drawn.has(p.slug)) top.kids.push(grow(personNode(p.slug))); });  // anything left over (a chain that did not reach the lead)
        top.kids.push(...subs);
        return top;
      }
      const top = { kind: "company", id: cid, root: true, kids: [] };
      members.filter((p) => !here.has(p.placement.reports_to) || p.placement.reports_to === p.slug).forEach((p) => { if (!drawn.has(p.slug)) top.kids.push(grow(personNode(p.slug))); });
      members.forEach((p) => { if (!drawn.has(p.slug)) top.kids.push(grow(personNode(p.slug))); });
      top.kids.push(...subs);
      return top;
    };
    return ix.byId.has(companyId) ? build(companyId) : null;
  }

  window.CZPeople = { S, esc, NONE, tokens, hl, index, kidsOf, topOf, colourOf, visible, count, flat, below, companyName, placeText, orgTree };
})();
