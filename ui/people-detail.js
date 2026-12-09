/* The People page's detail panel: a person (rendered note, where they sit, who mentions them, Edit, Delete with an
   inline "Are you sure?") and the edit forms for a person (name, description, note text, company, role, reports-to,
   extra roles) and for a company (name, parent, lead, about). Forms keep their draft in S.panel.draft, so a redraw of
   the page never loses typing. Saves go through P.call (the app, or the preview backend); each answer's message is shown
   in the panel. Note text is escaped by CZ.memory.md; [[slug]] links open that person. */
(() => {
  const P = window.CZPeople, S = P.S, esc = P.esc;
  const row = (label, input, help) => `<label class="pp-f"><span class="pp-fl">${label}</span>${input}${help ? `<span class="shelp">${help}</span>` : ""}</label>`;
  const field = (name, value, attrs = "") => `<input type="text" data-ppf="${name}" value="${esc(value)}" ${attrs}>`;

  // ----- pickers -----

  const coOptions = (ix, selected, skip, blank) => `<option value="">${esc(blank)}</option>` + P.flat(ix, skip).map((c) =>
    `<option value="${esc(c.id)}"${c.id === selected ? " selected" : ""}>${"  ".repeat(c.depth)}${c.depth ? "└ " : ""}${esc(c.name)}</option>`).join("");

  function personOptions(selected, filter, exclude) {
    const toks = P.tokens(filter);
    const list = S.data.people.filter((p) => !p.company_note && p.slug !== exclude && (p.slug === selected || toks.every((t) => (p.name + " " + p.description).toLowerCase().includes(t))));
    list.sort((a, b) => a.name.localeCompare(b.name));
    return `<option value="">(no one)</option>` + list.map((p) => `<option value="${esc(p.slug)}"${p.slug === selected ? " selected" : ""}>${esc(p.name)}</option>`).join("");
  }
  const picker = (name, label, selected, exclude) => `<div class="pp-pick" data-pp-pick="${name}" data-exclude="${esc(exclude)}"><input type="search" data-pp-picksearch placeholder="Search people" aria-label="Search people for ${esc(label)}">
    <select size="4" data-ppf="${name}" aria-label="${esc(label)}">${personOptions(selected, "", exclude)}</select></div>`;

  // ----- viewing -----

  const nameOf = (slug) => ((S.data.people.find((p) => p.slug === slug)) || {}).name || slug;
  const link = (slug) => `<button class="mlink" type="button" data-pp-act="open-person" data-slug="${esc(slug)}">${esc(nameOf(slug))}</button>`;

  function placement(ix, p) {
    const pl = p.placement;
    if (!pl || !ix.byId.has(pl.company)) return `<p class="note">Not placed yet. Edit to choose a company and role.</p>`;
    const reports = S.data.people.filter((o) => o.placement && o.placement.reports_to === p.slug);
    const also = (pl.also || []).filter((a) => ix.byId.has(a.company)).map((a) => `${esc(P.companyName(ix, a.company))}${a.role ? ` (${esc(a.role)})` : ""}`);
    return `<dl class="pp-place"><dt>Company</dt><dd>${esc(P.companyName(ix, pl.company))}</dd>${pl.role ? `<dt>Role</dt><dd>${esc(pl.role)}</dd>` : ""}
      ${pl.reports_to ? `<dt>Reports to</dt><dd>${link(pl.reports_to)}</dd>` : ""}${reports.length ? `<dt>Manages</dt><dd>${reports.map((o) => link(o.slug)).join(", ")}</dd>` : ""}
      ${also.length ? `<dt>Also in</dt><dd>${also.join(", ")}</dd>` : ""}</dl>`;
  }

  // Email and phone as mailto:/tel: links with their label and a Copy button; only plain-looking values become links.
  function contacts(c) {
    const item = (kind, x) => {
      const href = kind === "Email" ? (/^[^\s"<>]+$/.test(x.value) ? `mailto:${encodeURI(x.value.split("?")[0])}` : "") : `tel:${x.value.replace(/\(0\)/g, "").replace(/[^0-9+]/g, "")}`;
      return `<dt>${kind}</dt><dd>${href ? `<a class="mlink" href="${esc(href)}">${esc(x.value)}</a>` : esc(x.value)}${x.label ? ` <span class="note">(${esc(x.label)})</span>` : ""}
        <button class="btn sm ghost" type="button" data-pp-act="copy" data-text="${esc(x.value)}" aria-label="Copy ${kind.toLowerCase()} ${esc(x.value)}">Copy</button></dd>`;
    };
    const list = [...c.emails.map((x) => item("Email", x)), ...c.phones.map((x) => item("Phone", x))];
    return list.length ? `<dl class="pp-place pp-contact" aria-label="Contact details">${list.join("")}</dl>` : "";
  }

  function view(ix, pn) {
    const p = ix.person.get(pn.slug);
    if (!p) return `<p class="note">That person isn't in the list any more.</p>`;
    const got = S.notes.get(pn.slug);
    const slugs = S.data.people.map((o) => o.slug);
    const body = !got ? `<p class="note">Loading the note…</p>` : got.error ? `<p class="err">${esc(got.error)}</p>`
      : `<div class="mdetail pp-note">${got.note.body.trim() ? CZ.memory.md(got.note.body, (s) => slugs.indexOf(s)).replace(/data-memlink="(\d+)"/g, (_, i) => `data-pp-act="open-person" data-slug="${esc(slugs[+i])}"`) : `<p class="note">This note is empty.</p>`}</div>`;
    const ro = (got && got.note && got.note.readonly) || p.readonly || "";
    const by = (got && got.backlinks) || (S.data.backlinks[pn.slug] || []);
    return `<h3 class="pp-ptitle">${esc(p.name)}</h3>${p.description ? `<p class="pp-desc">${esc(p.description)}</p>` : ""}${placement(ix, p)}${contacts({ emails: (got && got.note ? got.note.emails : p.emails) || [], phones: (got && got.note ? got.note.phones : p.phones) || [] })}${body}
      <h4 class="pp-subh">Mentioned by</h4>${by.length ? `<p class="pp-by">${by.map(link).join(" ")}</p>` : `<p class="note">No other notes link here.</p>`}
      ${ro ? `<p class="note" role="note">${esc(ro)}</p>` : ""}
      <div class="pp-actions"><button class="btn sm" type="button" data-pp-act="edit"${ro ? " disabled" : ""}>Edit</button></div>`;
  }

  // ----- the person form -----

  const errBlock = (pn) => (pn.err ? `<p class="err" role="alert" tabindex="-1">${esc(pn.err)}${pn.conflict ? ` <button class="btn sm" type="button" data-pp-act="reload-note">Reload</button>` : ""}</p>` : "");
  const alsoRow = (ix, a, i) => `<div class="pp-also"><select data-ppf="also-company" data-ppi="${i}" aria-label="Extra role ${i + 1} company">${coOptions(ix, a.company, new Set(), "Choose a company")}</select>
    <input type="text" data-ppf="also-role" data-ppi="${i}" value="${esc(a.role)}" placeholder="Role" aria-label="Extra role ${i + 1} title">
    <button class="btn sm ghost" type="button" data-pp-act="also-del" data-i="${i}" aria-label="Remove extra role ${i + 1}">Remove</button></div>`;

  const contactRow = (kind, x, i) => `<div class="pp-also pp-crow2"><input type="text" data-ppf="c-value" data-kind="${kind}" data-ppi="${i}" value="${esc(x.value)}" placeholder="${kind === "emails" ? "name@example.com" : "Phone number"}" aria-label="${kind === "emails" ? "Email" : "Phone"} ${i + 1}">
    <input type="text" data-ppf="c-label" data-kind="${kind}" data-ppi="${i}" value="${esc(x.label)}" maxlength="30" placeholder="Label (work, mobile…)" aria-label="Label for ${kind === "emails" ? "email" : "phone"} ${i + 1}">
    <button class="btn sm ghost" type="button" data-pp-act="contact-del" data-kind="${kind}" data-i="${i}" aria-label="Remove ${kind === "emails" ? "email" : "phone"} ${i + 1}">Remove</button></div>`;
  const contactBlock = (d) => `<fieldset class="pp-fs"><legend>Contact</legend>
    <div class="pp-f"><span class="pp-fl">Emails</span>${d.emails.map((x, i) => contactRow("emails", x, i)).join("")}<button class="btn sm" type="button" data-pp-act="contact-add" data-kind="emails"${d.emails.length >= 10 ? " disabled" : ""}>Add email</button></div>
    <div class="pp-f"><span class="pp-fl">Phones</span>${d.phones.map((x, i) => contactRow("phones", x, i)).join("")}<button class="btn sm" type="button" data-pp-act="contact-add" data-kind="phones"${d.phones.length >= 10 ? " disabled" : ""}>Add phone</button></div></fieldset>`;

  function personForm(ix, pn) {
    const d = pn.draft, adding = pn.mode === "new";
    const del = adding ? "" : pn.confirm ? `<span class="pp-confirm" role="alert">Are you sure? This deletes the note.
      <button class="btn sm" type="button" data-pp-act="delete-yes">Yes, delete</button><button class="btn sm ghost" type="button" data-pp-act="delete-no">Keep</button></span>`
      : `<button class="btn sm ghost" type="button" data-pp-act="delete">Delete person</button>`;
    return `<h3 class="pp-ptitle">${adding ? "Add person" : `Edit ${esc(pn.title)}`}</h3>
      ${row("Name", field("name", d.name, 'maxlength="120" required'))}
      ${row("Description", field("description", d.description, 'maxlength="300"'), "One line, shown in the list and in the index.")}
      ${row("Note", `<textarea data-ppf="body" rows="10" spellcheck="true">${esc(d.body)}</textarea>`, "Markdown. Link someone with [[their-name]].")}
      ${contactBlock(d)}
      <fieldset class="pp-fs"><legend>Where they sit</legend>
        ${row("Company", `<select data-ppf="company">${coOptions(ix, d.company, new Set(), "Not placed yet")}</select>`)}
        ${row("Role", field("role", d.role, 'maxlength="120"'))}
        <div class="pp-f"><span class="pp-fl">Reports to</span>${picker("reports_to", "Reports to", d.reports_to, pn.slug)}</div>
        <div class="pp-f"><span class="pp-fl">Extra roles</span>${d.also.map((a, i) => alsoRow(ix, a, i)).join("")}
          <button class="btn sm" type="button" data-pp-act="also-add"${d.also.length >= 10 ? " disabled" : ""}>Add another role</button></div></fieldset>
      ${errBlock(pn)}
      <div class="pp-actions"><button class="btn sm primary" type="button" data-pp-act="save"${pn.busy ? " disabled" : ""}>Save</button>
        <button class="btn sm" type="button" data-pp-act="cancel">Cancel</button>${del}</div>`;
  }

  // ----- the company form -----

  function companyForm(ix, pn) {
    const d = pn.draft, adding = !pn.id;
    const del = adding ? "" : pn.confirm ? `<span class="pp-confirm" role="alert">Are you sure? Its people become “Not placed yet”.
      <button class="btn sm" type="button" data-pp-act="company-delete-yes">Yes, delete</button><button class="btn sm ghost" type="button" data-pp-act="delete-no">Keep</button></span>`
      : `<button class="btn sm ghost" type="button" data-pp-act="company-delete">Delete company</button>`;
    return `<h3 class="pp-ptitle">${adding ? "Add company" : `Edit ${esc(pn.title)}`}</h3>
      ${row("Name", field("cname", d.name, 'maxlength="120" required'))}
      ${row("Sits inside", `<select data-ppf="cparent">${coOptions(ix, d.parent, adding ? new Set() : P.below(ix, pn.id), "Nothing (top level)")}</select>`)}
      <div class="pp-f"><span class="pp-fl">Lead</span>${picker("clead", "Lead", d.lead, "")}</div>
      ${row("About", field("cabout", d.about, 'maxlength="500"'))}
      ${errBlock(pn)}
      <div class="pp-actions"><button class="btn sm primary" type="button" data-pp-act="company-save"${pn.busy ? " disabled" : ""}>Save</button>
        <button class="btn sm" type="button" data-pp-act="cancel">Cancel</button>${del}</div>`;
  }

  function html() {
    const pn = S.panel;
    if (!pn) return "";
    const ix = P.ix();
    const inner = pn.kind === "company" ? companyForm(ix, pn) : pn.mode === "view" ? view(ix, pn) : personForm(ix, pn);
    return `<aside class="pp-panel" id="pp-panel" aria-label="${pn.kind === "company" ? "Company" : "Person"} details"><button class="pp-x" type="button" data-pp-act="close" aria-label="Close details">${CZ.ic("x")}</button>${inner}</aside>`;
  }

  // ----- opening and changing -----

  const draftOf = (slug) => {
    const p = S.data.people.find((o) => o.slug === slug), pl = (p && p.placement) || {};
    const got = S.notes.get(slug);
    return { name: (got && got.note.name) || (p ? p.name : ""), description: (got && got.note.description) || (p ? p.description : ""), body: got ? got.note.body : "",
      company: pl.company || "", role: pl.role || "", reports_to: pl.reports_to || "", also: (pl.also || []).map((a) => ({ company: a.company, role: a.role || "" })),
      emails: ((got && got.note ? got.note.emails : p && p.emails) || []).map((x) => ({ ...x })), phones: ((got && got.note ? got.note.phones : p && p.phones) || []).map((x) => ({ ...x })) };
  };

  async function loadNote(slug) {
    if (S.notes.has(slug)) return;
    const r = await P.call("people_get", slug);
    S.notes.set(slug, r.ok ? { note: r.note, backlinks: r.backlinks } : { error: r.message || "Couldn't read that note." });
    if (S.panel && S.panel.slug === slug) P.drawPanel();
  }
  function openPerson(slug) {
    S.panel = { kind: "person", slug, mode: "view" };
    P.draw();
    loadNote(slug);
  }
  async function edit() {
    const pn = S.panel;
    await loadNote(pn.slug);
    if (!S.panel || S.panel !== pn) return;
    const got = S.notes.get(pn.slug);
    if (got && got.note && got.note.readonly) { pn.err = got.note.readonly; P.drawPanel(); return; }
    S.panel = { ...pn, mode: "edit", title: draftOf(pn.slug).name, draft: draftOf(pn.slug), version: got && got.note ? got.note.version : "", confirm: false, err: "", conflict: false, busy: false };
    P.drawPanel();
  }
  const addPerson = () => { S.panel = { kind: "person", slug: "", mode: "new", title: "", confirm: false, err: "", busy: false,
    draft: { name: "", description: "", body: "", company: S.group && S.group !== P.NONE ? S.group : "", role: "", reports_to: "", also: [], emails: [], phones: [] } }; P.draw(); };
  const companyDraft = (c) => ({ name: c ? c.name : "", parent: c ? c.parent || "" : "", lead: c ? c.lead || "" : "", about: c ? c.about || "" : "" });
  function editCompany(id) {
    const c = id ? P.ix().byId.get(id) : null;
    S.panel = { kind: "company", id: id || "", title: c ? c.name : "", draft: companyDraft(c), confirm: false, err: "", busy: false };
    P.draw();
  }

  async function submit(pn, fn) {
    pn.busy = true; pn.err = ""; P.drawPanel();
    try { await fn(); } catch (e) { pn.err = `Couldn't save: ${e && e.message ? e.message : e}`; }
    pn.busy = false;
    if (S.panel === pn) P.drawPanel(pn.err ? ".err" : undefined);
  }

  async function savePerson() {
    const pn = S.panel, d = pn.draft;
    await submit(pn, async () => {
      if (!d.name.trim()) { pn.err = "A person needs a name."; return; }
      const r = await P.call("people_save_note", pn.slug, d.name, d.description, d.body, d.emails, d.phones, pn.version || "");
      if (!r.ok) {
        pn.err = r.message; pn.conflict = !!r.conflict;
        if (r.saved && r.slug) { pn.slug = r.slug; pn.mode = "edit"; pn.title = d.name; pn.version = ""; await P.reload(); }  // the note is on disk; only the index lagged
        return;
      }
      const r2 = await P.call("people_set_placement", r.slug, d.company, d.role, d.reports_to, d.also.filter((a) => a.company));
      S.notes.delete(r.slug);
      await P.reload();
      if (!r2.ok) { S.panel = { ...pn, slug: r.slug, mode: "edit", title: d.name, err: `The note was saved, but not where they sit: ${r2.message}`, busy: false }; P.drawPanel(); return; }
      S.msg = `Saved ${d.name}`;
      openPerson(r.slug);
    });
  }
  async function deletePerson() {
    const pn = S.panel;
    await submit(pn, async () => {
      const r = await P.call("people_delete_note", pn.slug, pn.version || "");
      if (!r.ok) { pn.err = r.message; pn.confirm = false; pn.conflict = !!r.conflict; return; }
      S.notes.delete(pn.slug); S.panel = null; S.msg = `Deleted ${pn.title}`;
      await P.reload();
    });
  }
  async function saveCompany() {
    const pn = S.panel, d = pn.draft;
    await submit(pn, async () => {
      const r = await P.call("people_save_company", { id: pn.id || undefined, name: d.name, parent: d.parent || null, lead: d.lead || null, about: d.about });
      if (!r.ok) { pn.err = r.message; return; }
      S.panel = null; S.msg = `Saved ${d.name}`;
      await P.reload();
    });
  }
  async function deleteCompany() {
    const pn = S.panel;
    await submit(pn, async () => {
      const r = await P.call("people_delete_company", pn.id);
      if (!r.ok) { pn.err = r.message; pn.confirm = false; return; }
      S.panel = null; S.msg = `Deleted ${pn.title}`;
      await P.reload();
    });
  }

  async function reloadNote() {
    const pn = S.panel;
    S.notes.delete(pn.slug);
    await P.reload();
    await loadNote(pn.slug);
    const got = S.notes.get(pn.slug);
    if (S.panel !== pn || !got || !got.note) return;
    Object.assign(pn, { draft: draftOf(pn.slug), version: got.note.version, err: "", conflict: false, confirm: false });
    P.drawPanel(".pp-ptitle");
  }

  const ACTS = {
    "open-person": (el) => openPerson(el.dataset.slug),
    close: () => { S.panel = null; P.draw(); },
    edit, "add-person": addPerson, "add-company": () => editCompany(""), "edit-company": (el) => editCompany(el.dataset.id),
    cancel: () => { const pn = S.panel; if (pn.kind === "person" && pn.slug) { S.panel = { kind: "person", slug: pn.slug, mode: "view" }; P.drawPanel(); } else { S.panel = null; P.draw(); } },
    save: savePerson, delete: () => { S.panel.confirm = true; P.drawPanel('[data-pp-act="delete-no"]'); }, "delete-no": () => { S.panel.confirm = false; P.drawPanel('[data-pp-act="delete"],[data-pp-act="company-delete"]'); }, "delete-yes": deletePerson,
    "reload-note": reloadNote,
    "company-save": saveCompany, "company-delete": () => { S.panel.confirm = true; P.drawPanel('[data-pp-act="delete-no"]'); }, "company-delete-yes": deleteCompany,
    "contact-add": (el) => { S.panel.draft[el.dataset.kind].push({ value: "", label: "" }); P.drawPanel(`[data-ppf="c-value"][data-kind="${el.dataset.kind}"]`); },
    "contact-del": (el) => { S.panel.draft[el.dataset.kind].splice(+el.dataset.i, 1); P.drawPanel(`[data-pp-act="contact-add"][data-kind="${el.dataset.kind}"]`); },
    copy: (el) => { try { navigator.clipboard.writeText(el.dataset.text).then(() => CZ.toast("Copied"), () => CZ.toast("Couldn't copy")); } catch (e) { CZ.toast("Couldn't copy"); } },
    "also-add": () => { S.panel.draft.also.push({ company: "", role: "" }); P.drawPanel('[data-ppf="also-company"]'); },
    "also-del": (el) => { S.panel.draft.also.splice(+el.dataset.i, 1); P.drawPanel('[data-pp-act="also-add"]'); },
  };
  const act = (name, el) => { if (ACTS[name]) { ACTS[name](el); return true; } return false; };

  // Typing and choosing write into the draft; the pickers' search boxes only narrow their list.
  function input(el) {
    const pn = S.panel;
    if (el.matches("[data-pp-picksearch]")) {
      const box = el.closest("[data-pp-pick]"), sel = box.querySelector("select");
      sel.innerHTML = personOptions(sel.value, el.value, box.dataset.exclude);
      return;
    }
    const f = el.dataset.ppf;
    if (!pn || !pn.draft || !f) return;
    const d = pn.draft, i = +el.dataset.ppi;
    if (f === "c-value" || f === "c-label") d[el.dataset.kind][i][f === "c-value" ? "value" : "label"] = el.value;
    else if (f === "also-company") d.also[i].company = el.value;
    else if (f === "also-role") d.also[i].role = el.value;
    else if (f === "reports_to") d.reports_to = el.value;
    else if (f === "clead") d.lead = el.value;
    else d[{ cname: "name", cparent: "parent", cabout: "about" }[f] || f] = el.value;
  }

  P.detail = { html, act, input, openPerson, loadNote };
})();
