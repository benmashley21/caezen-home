/* The People page's pretend backend for a browser preview and the UI tests (no app behind the page): fifteen invented
   people in three invented companies, one with a sub-company, kept in memory and answering like the app's people_*
   methods (same shapes, same plain-English refusals, simplified checks). CZPeoplePreview.reset() restores the sample. */
(() => {
  const note = (name, role, text) => ({ name, description: role, body: text });
  const seed = () => ({
    stamp: 1,
    companies: [
      { id: "harbor-group", name: "Harbor Group", parent: null, lead: "iris-vale", about: "Holding company: executive and finance" },
      { id: "harbor-freight", name: "Harbor Freight", parent: "harbor-group", lead: "omar-reed", about: "Shipping and haulage" },
      { id: "lumen-labs", name: "Lumen Labs", parent: null, lead: "nora-quill", about: "Product studio" },
      { id: "copper-bakery", name: "Copper Bakery", parent: null, lead: "finn-ash", about: "Bakery and cafe" },
    ],
    people: [
      ["iris-vale", "harbor-group", "Chief Executive", null, []], ["lena-ford", "harbor-group", "Finance Director", "iris-vale", []],
      ["sam-ito", "harbor-group", "Accountant", "lena-ford", []], ["omar-reed", "harbor-freight", "Managing Director", "iris-vale", [{ company: "harbor-group", role: "Board member" }]],
      ["pia-lund", "harbor-freight", "Operations Manager", "omar-reed", []], ["kai-moss", "harbor-freight", "Dispatcher", "pia-lund", []],
      ["nora-quill", "lumen-labs", "Founder", null, []], ["theo-park", "lumen-labs", "Engineer", "nora-quill", []],
      ["ruby-chen", "lumen-labs", "Designer", "nora-quill", []], ["vic-ross", "lumen-labs", "Intern", "theo-park", []],
      ["finn-ash", "copper-bakery", "Head Baker", null, []], ["mae-wells", "copper-bakery", "Counter Lead", "finn-ash", []],
      ["dan-gray", "copper-bakery", "Delivery Driver", "finn-ash", [{ company: "harbor-freight", role: "Contract driver" }]],
    ].map(([slug, company, role, reports_to, also]) => ({ slug, company, role, reports_to, also })),
    notes: {
      "iris-vale": note("Iris Vale", "Runs Harbor Group", "Chief executive. Works closely with [[lena-ford]] and [[omar-reed]].\n\n- Prefers email\n- Away in August"),
      "lena-ford": note("Lena Ford", "Finance director", "Signs off budgets. Reports to [[iris-vale]]."),
      "sam-ito": note("Sam Ito", "Accountant", "Month-end close. Asks [[lena-ford]] for approvals."),
      "omar-reed": note("Omar Reed", "Runs the freight business", "Managing director of Harbor Freight. See [[pia-lund]]."),
      "pia-lund": note("Pia Lund", "Operations manager", "Schedules the fleet with [[kai-moss]]."),
      "kai-moss": note("Kai Moss", "Dispatcher", "Night shift dispatcher."),
      "nora-quill": note("Nora Quill", "Founded Lumen Labs", "Founder. Hired [[theo-park]] and [[ruby-chen]]."),
      "theo-park": note("Theo Park", "Engineer", "Builds the prototypes. Mentors [[vic-ross]]."),
      "ruby-chen": note("Ruby Chen", "Designer", "Designs the interface."),
      "vic-ross": note("Vic Ross", "Intern", "Summer intern in engineering."),
      "finn-ash": note("Finn Ash", "Head baker", "Opens at 5am. Works with [[mae-wells]] and [[dan-gray]]."),
      "mae-wells": note("Mae Wells", "Counter lead", "Front of house."),
      "dan-gray": note("Dan Gray", "Delivery driver", "Also drives for [[omar-reed]]."),
      "zed-holt": note("Zed Holt", "Adviser, not placed yet", "Occasional adviser to [[nora-quill]]."),
      "uma-pike": note("Uma Pike", "New contact", "Met at a trade fair. Text that tries to be markup stays text: <img src=x onerror=\"window.__xss=1\"> and [[x\" onmouseover=\"window.__xss=2]] and [a](javascript:window.__xss=3)."),
    },
  });
  // Invented contact details for a few people (example.com addresses, Ofcom drama-range numbers).
  const CONTACTS = {
    "iris-vale": [[["iris@example.com", "work"], ["iris.vale@example.org", "personal"]], [["07700 900101", "mobile"], ["01632 960001", "office"]]],
    "omar-reed": [[["omar@example.com", "work"]], [["07700 900102", "mobile"]]],
    "nora-quill": [[["nora@example.com", ""]], []],
    "finn-ash": [[], [["07700 900103", "shop"]]],
  };
  const withContacts = (d) => { Object.entries(CONTACTS).forEach(([slug, [e, p]]) => { d.notes[slug].emails = e.map(([value, label]) => ({ value, label })); d.notes[slug].phones = p.map(([value, label]) => ({ value, label })); }); return d; };
  let db = withContacts(seed());

  const CHANGED = "This note changed elsewhere — reload to see the new version.";
  const ok = (more) => ({ ok: true, message: "", ...more });
  const fail = (message) => ({ ok: false, message });
  const links = () => {
    const out = {};
    Object.entries(db.notes).forEach(([slug, n]) => {
      [...new Set([...n.body.matchAll(/\[\[([^\]\n|#]+)\]\]/g)].map((m) => m[1].trim().toLowerCase()))].forEach((t) => {
        if (db.notes[t] && t !== slug) (out[t] = out[t] || []).push(slug);
      });
    });
    Object.values(out).forEach((l) => l.sort());
    return out;
  };
  const bump = () => { db.stamp += 1; };
  const slugOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  const ids = /^[a-z0-9][a-z0-9-]{0,79}$/;

  const calls = {
    people_list() {
      const byId = Object.fromEntries(db.companies.map((c) => [c.id, c]));
      const people = Object.entries(db.notes).map(([slug, n]) => {
        const pl = db.people.find((p) => p.slug === slug) || null;
        const co = pl && byId[pl.company] ? byId[pl.company].name : "";
        return { slug, name: n.name, description: n.description, type: "reference", mtime: 0,
          placement: pl ? { company: pl.company, role: pl.role, reports_to: pl.reports_to, also: pl.also } : null, company_note: "",
          emails: n.emails || [], phones: n.phones || [],
          search: [n.name, n.description, pl ? pl.role : "", co, n.body, ...(n.emails || []).map((x) => x.value), ...(n.phones || []).map((x) => x.value)].join(" ").toLowerCase() };
      });
      return ok({ people, companies: db.companies.map((c) => ({ ...c })), backlinks: links(), problem: "", stamp: String(db.stamp) });
    },
    people_get(slug) {
      const n = db.notes[slug];
      return n ? ok({ note: { slug, name: n.name, description: n.description, type: "reference", body: n.body, emails: n.emails || [], phones: n.phones || [], mtime: 0, version: String(n.v || 0), readonly: "" }, backlinks: links()[slug] || [] })
        : fail("That person's note isn't there any more. Refresh and try again.");
    },
    people_save_note(slug, name, description, body, emails, phones, version) {
      if (slug && version && db.notes[slug] && String(db.notes[slug].v || 0) !== String(version)) return { ok: false, message: CHANGED, conflict: true };
      const check = (list, kind) => {
        const out = [];
        for (const it of list || []) {
          const value = String((it && it.value) || "").trim(), label = String((it && it.label) || "").trim();
          if (!value && !label) continue;
          if (kind === "email" ? !/^[^@\s()<>,;]+@[^@\s()<>,;]+\.[^@\s()<>,;]+$/.test(value) : !/^[0-9+() .-]{6,25}$/.test(value))
            return { error: kind === "email" ? `“${value}” doesn't look like an email address.` : `“${value}” doesn't look like a phone number (digits, + ( ) . - and spaces, 6 to 25 characters).` };
          if (label.length > 30 || /[()]/.test(label)) return { error: "A label is at most 30 characters and has no brackets." };
          out.push({ value, label });
        }
        return out.length > 10 ? { error: `At most 10 ${kind} entries.` } : { list: out };
      };
      const e = emails == null ? null : check(emails, "email"), ph = phones == null ? null : check(phones, "phone");
      if ((e && e.error) || (ph && ph.error)) return fail((e && e.error) || ph.error);
      name = String(name || "").trim();
      if (!name) return fail("A person needs a name of at most 120 characters.");
      let at = slug;
      if (!at) { at = slugOf(name); if (!at || db.notes[at]) return fail(`There is already a note called ${at}, so nothing was saved.`); }
      else if (!db.notes[at]) return fail("That person's note isn't there any more, so nothing was saved.");
      const old = db.notes[at] || {};
      db.notes[at] = { name, description: String(description || "").trim() || `Note about ${name}`, body: String(body || ""),
        emails: e ? e.list : old.emails || [], phones: ph ? ph.list : old.phones || [], v: (old.v || 0) + 1 };
      bump();
      return ok({ message: `Saved ${at}`, slug: at });
    },
    people_delete_note(slug, version) {
      if (version && db.notes[slug] && String(db.notes[slug].v || 0) !== String(version)) return { ok: false, message: CHANGED, conflict: true };
      if (!db.notes[slug]) return fail("That person's note isn't there any more, so nothing was changed.");
      delete db.notes[slug];
      db.people = db.people.filter((p) => p.slug !== slug);
      db.people.forEach((p) => { if (p.reports_to === slug) p.reports_to = null; });
      db.companies.forEach((c) => { if (c.lead === slug) c.lead = null; });
      bump();
      return ok({ message: "Deleted" });
    },
    people_set_placement(slug, company, role, reports_to, also) {
      if (!ids.test(slug || "")) return fail("That isn't a usable person name.");
      if (reports_to === slug) return fail("A person can't report to themselves.");
      for (let cur = reports_to, n = 0; cur && n < 100; n++) {
        if (cur === slug) return fail("That would make a loop: they already report, directly or not, to this person.");
        cur = (db.people.find((p) => p.slug === cur) || {}).reports_to;
      }
      const known = new Set(db.companies.map((c) => c.id));
      const extra = (also || []).filter((a) => a && a.company).map((a) => ({ company: a.company, role: String(a.role || "").trim() }));
      if ([company, ...extra.map((a) => a.company)].some((c) => c && !known.has(c))) return fail("That company isn't there any more. Refresh and try again.");
      db.people = db.people.filter((p) => p.slug !== slug);
      if (company || role || reports_to || extra.length) db.people.push({ slug, company: company || null, role: String(role || "").trim(), reports_to: reports_to || null, also: extra });
      bump();
      return ok({ message: "Saved" });
    },
    people_save_company(f) {
      const name = String((f && f.name) || "").trim();
      if (!name) return fail("A company needs a name.");
      const id = f.id || (slugOf(name) + (db.companies.some((c) => c.id === slugOf(name)) ? "-2" : ""));
      for (let cur = f.parent, n = 0; cur && n < 100; n++) {
        if (cur === id) return fail("A company can't sit inside itself or one of its own sub-companies.");
        cur = (db.companies.find((c) => c.id === cur) || {}).parent;
      }
      if (f.parent && !db.companies.some((c) => c.id === f.parent)) return fail("That parent company isn't there any more. Refresh and try again.");
      const row = { id, name, parent: f.parent || null, lead: f.lead || null, about: String(f.about || "").trim() };
      const at = db.companies.findIndex((c) => c.id === id);
      if (at >= 0) db.companies[at] = row; else db.companies.push(row);
      bump();
      return ok({ message: "Saved", id });
    },
    people_delete_company(id) {
      if (!db.companies.some((c) => c.id === id)) return fail("That company isn't there any more. Refresh and try again.");
      if (db.companies.some((c) => c.parent === id)) return fail("This company has sub-companies. Move or delete them first.");
      db.companies = db.companies.filter((c) => c.id !== id);
      db.people.forEach((p) => { if (p.company === id) p.company = null; p.also = p.also.filter((a) => a.company !== id); });
      bump();
      return ok({ message: "Deleted" });
    },
    people_stamp: () => ok({ stamp: String(db.stamp) }),
  };

  window.CZPeoplePreview = {
    call: (name, ...args) => Promise.resolve(JSON.parse(JSON.stringify(calls[name](...args)))),
    reset: () => { db = withContacts(seed()); },
  };
})();
