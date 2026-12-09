/* People: the People page (rail; its view id is "people"). Ben's person notes (one markdown note each) and the company
   structure they sit in. The header has a search box (instant, marks the matches and opens the branches that hold them),
   group chips (top-level companies and "Not placed yet") and a layout switch: Companies (a cascading tree like the
   Projects rail, the default), Org chart and Cards (people-org.js). Clicking a person opens the detail panel on the right
   (people-detail.js), where notes and where people sit are edited. The layout and the open/closed branches are remembered
   (CZPrefs people_layout, people_open). The page re-reads when entered, on Refresh, and every few seconds while shown
   when the app says a note or the structure file changed. A browser preview uses people-preview.js's invented people.
   Pieces: people-model.js (state, helpers), people-org.js, people-detail.js. */
(() => {
  const CZ = window.CZ, P = window.CZPeople, S = P.S, esc = P.esc, $ = CZ.$;
  const POLL_MS = 5000;
  const LAYOUTS = [["companies", "Companies"], ["orgchart", "Org chart"], ["cards", "Cards"]];
  let started = false, ixCache = null, ixFor = null;

  P.call = async (name, ...args) => {
    try {
      if (!CZ.isApp()) return await window.CZPeoplePreview.call(name, ...args);
      const fn = window.pywebview.api[name];
      return typeof fn === "function" ? await fn(...args) : { ok: false, message: "This version of the app can't do that." };
    } catch (e) { return { ok: false, message: `Something went wrong: ${e && e.message ? e.message : e}` }; }
  };
  P.ix = () => { if (ixFor !== S.data) { ixCache = P.index(S.data); ixFor = S.data; } return ixCache; };

  function init() {
    if (started) return;
    started = true;
    S.layout = CZPrefs.get("people_layout");
    CZPrefs.get("people_open").forEach((k) => { S.toggles[k.slice(1)] = k[0] === "+"; });
  }
  const saveOpen = () => CZPrefs.set("people_open", Object.entries(S.toggles).map(([k, v]) => (v ? "+" : "-") + k));

  // ----- loading -----

  async function reload() {
    const id = ++S.seq;
    S.loading = true;
    const r = await P.call("people_list");
    if (id !== S.seq) return;
    S.loading = false;
    if (r && r.ok) { S.data = r; S.stamp = r.stamp; S.error = ""; S.notes.clear(); } else S.error = (r && r.message) || "No reply from the app.";
    const pn = S.panel;
    if (S.data && pn && pn.kind === "person" && pn.mode === "view") { if (!S.data.people.some((p) => p.slug === pn.slug)) S.panel = null; else P.detail.loadNote(pn.slug); }
    draw();
  }

  // ----- drawing -----

  const chev = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;
  // While searching, branches open to show matches; folding one then lasts only for that search (S.qToggles).
  const has = (o, id) => Object.prototype.hasOwnProperty.call(o, id);
  const isOpen = (id, depth, searching) => (searching ? (has(S.qToggles, id) ? !!S.qToggles[id] : true) : has(S.toggles, id) ? !!S.toggles[id] : depth === 0);
  const allBar = () => `<span class="pp-all" role="group" aria-label="Open or close every branch"><button class="btn sm ghost" type="button" data-pp-act="expand-all">Expand all</button><button class="btn sm ghost" type="button" data-pp-act="collapse-all">Collapse all</button></span>`;
  P.allBar = allBar;

  // Expand all / Collapse all: the tree's company branches (and "Not placed yet"), or the org chart's sub-companies and folds.
  function setAll(open) {
    const ix = P.ix();
    if (S.layout === "orgchart") {
      S.orgClosed.clear();
      S.orgOpenCo.clear();
      if (open) ix.byId.forEach((_, id) => S.orgOpenCo.add(id));
      else ix.person.forEach((_, slug) => S.orgClosed.add(`p:${slug}`));
    } else {
      const target = S.q.trim() ? S.qToggles : S.toggles;
      [...ix.byId.keys(), P.NONE].forEach((id) => { target[id] = open; });
      if (target === S.toggles) saveOpen();
    }
    draw();
  }
  const current = (slug) => !!(S.panel && S.panel.kind === "person" && S.panel.slug === slug);

  function personRow(ix, p, c, toks) {
    const pl = p.placement || {};
    const also = (pl.also || []).filter((a) => ix.byId.has(a.company));
    const tags = (c && c.lead === p.slug ? `<span class="chip-s pp-tag">Lead</span>` : "") + also.slice(0, 2).map((a) => `<span class="chip-s pp-tag" title="${esc(a.role || "")}">also in ${esc(P.companyName(ix, a.company))}</span>`).join("") + (also.length > 2 ? `<span class="chip-s pp-tag">+${also.length - 2}</span>` : "");
    return `<div class="pp-prow"><button class="pp-person" type="button" data-pp-act="open-person" data-slug="${esc(p.slug)}" data-pp-key="p:${esc(p.slug)}" data-pp-nav aria-current="${current(p.slug)}">
      <span class="pp-name">${P.hl(p.name, toks)}</span>${pl.role ? `<span class="pp-role">${P.hl(pl.role, toks)}</span>` : ""}<span class="pp-tags">${tags}</span></button></div>`;
  }

  function companyRow(ix, c, depth, open, n, toks) {
    const lead = c.lead && ix.person.get(c.lead) ? ix.person.get(c.lead).name : "";
    const note = ix.person.has(c.id) && ix.person.get(c.id).company_note ? `<button class="btn sm ghost" type="button" data-pp-act="open-person" data-slug="${esc(c.id)}" aria-label="Open the note about ${esc(c.name)}">Note</button>` : "";
    return `<div class="trow ptrow pp-crow" style="--d:${Math.min(depth, 5)}"><button class="ritem" type="button" data-pp-toggle="${esc(c.id)}" data-pp-key="t:${esc(c.id)}" data-pp-nav aria-expanded="${open}" style="--c:${P.colourOf(ix, c.id)}">${chev(open)}<span class="dot"></span>
      <span class="nm">${P.hl(c.name, toks)}</span>${lead ? `<span class="pp-lead">Lead ${esc(lead)}</span>` : ""}<span class="ct" aria-label="${n} people">${n}</span></button>${note}
      <button class="btn sm ghost pp-edit" type="button" data-pp-act="edit-company" data-id="${esc(c.id)}" aria-label="Edit ${esc(c.name)}">Edit</button></div>`;
  }

  function treeHtml(ix, vis, toks) {
    const filtering = !!(toks.length || S.group);
    const rows = (list, depth, seen) => list.map((c) => {
      if (seen.has(c.id)) return "";
      const n = P.count(ix, c.id, vis);
      if (!n && filtering) return "";
      const open = isOpen(c.id, depth, !!toks.length);
      const mine = (ix.members.get(c.id) || []).filter((p) => vis.has(p.slug));
      const body = open ? `${mine.length ? `<div class="ptbody pp-pbody" style="--d:${Math.min(depth + 1, 6)}">${mine.map((p) => personRow(ix, p, c, toks)).join("")}</div>` : ""}${rows(P.kidsOf(ix, c.id), depth + 1, new Set([...seen, c.id]))}` : "";
      return companyRow(ix, c, depth, open, n, toks) + body;
    }).join("");
    const roots = S.group && S.group !== P.NONE ? ix.roots.filter((c) => c.id === S.group) : S.group === P.NONE ? [] : ix.roots;
    const un = ix.unplaced.filter((p) => vis.has(p.slug));
    const showNone = (!S.group || S.group === P.NONE) && un.length;
    const noneOpen = isOpen(P.NONE, 0, !!toks.length);
    const none = !showNone ? "" : `<div class="trow ptrow pp-crow" style="--d:0"><button class="ritem" type="button" data-pp-toggle="${P.NONE}" data-pp-key="t:${P.NONE}" data-pp-nav aria-expanded="${noneOpen}" style="--c:var(--ink-3)">${chev(noneOpen)}<span class="dot"></span><span class="nm">Not placed yet</span><span class="ct">${un.length}</span></button></div>`
      + (noneOpen ? `<div class="ptbody pp-pbody" style="--d:1">${un.map((p) => personRow(ix, p, null, toks)).join("")}</div>` : "");
    const html = rows(roots, 0, new Set()) + none;
    return `${html ? `<div class="pp-treebar">${allBar()}</div>` : ""}<div class="parked-tree pp-tree" aria-label="Companies and people">${html || `<p class="note">${filtering ? "Nobody matches." : "No companies or people yet."}</p>`}</div>`;
  }

  function chipsHtml(ix) {
    const chip = (v, label, n) => `<button class="btn sm pp-chip" type="button" data-pp-chip="${esc(v)}" aria-pressed="${S.group === v}">${esc(label)}<span class="num">${n}</span></button>`;
    const all = [...ix.person.values()].filter((p) => !p.company_note);
    const inTop = (id) => P.count(ix, id, new Set(all.map((p) => p.slug)));
    return chip("", "All", all.length) + ix.roots.map((c) => chip(c.id, c.name, inTop(c.id))).join("") + (ix.unplaced.length ? chip(P.NONE, "Not placed yet", ix.unplaced.length) : "");
  }

  function mainHtml(ix) {
    const toks = P.tokens(S.q), vis = P.visible(ix, S.q, S.group);
    if (S.layout === "orgchart") return P.org.html(ix, vis, toks);
    if (S.layout === "cards") return P.org.cards(ix, vis, toks);
    return treeHtml(ix, vis, toks);
  }

  function countText(ix) {
    const total = [...ix.person.values()].filter((p) => !p.company_note).length, shown = P.visible(ix, S.q, S.group).size;
    const base = `${total} ${total === 1 ? "person" : "people"} · ${S.data.companies.length} ${S.data.companies.length === 1 ? "company" : "companies"}`;
    return shown === total ? base : `${shown} of ${base}`;
  }

  const slot = () => $("pp-panelslot");
  function shell() {
    const bar = `<div class="pp-tools"><label class="sfind pp-find"><svg class="i" aria-hidden="true"><use href="#i-search"/></svg><input id="pp-q" type="search" placeholder="Search people" aria-label="Search people" value="${esc(S.q)}" autocomplete="off"></label>
      <div class="seg pp-layout" role="radiogroup" aria-label="Layout">${LAYOUTS.map(([v, l]) => `<label class="seg-opt"><input type="radio" name="pp-layout" value="${v}" data-pp-layout${S.layout === v ? " checked" : ""}><span>${l}</span></label>`).join("")}</div></div>`;
    const head = `<header class="ahead"><h2>People</h2><span class="note" id="pp-count"></span><span class="pp-top"><button class="btn sm" type="button" data-pp-act="add-person">Add person</button>
      <button class="btn sm" type="button" data-pp-act="add-company">Add company</button><button class="btn sm ghost" type="button" data-pp-act="refresh" aria-label="Refresh people">Refresh</button></span></header>`;
    return `<div class="agents-page people-page" id="pp">${head}${bar}<div class="pp-chips" id="pp-chips" role="group" aria-label="Filter by group"></div>
      <p class="note pp-msg" id="pp-msg" role="status"></p><div class="pp-cols" id="pp-cols"><div class="pp-mainc" id="pp-main"></div><div id="pp-panelslot"></div></div></div>`;
  }

  // Redraws the parts that change (never the search box), keeping focus on the same row.
  function keepFocus(fn) {
    const a = document.activeElement, key = a && a.dataset ? a.dataset.ppKey : "";
    fn();
    const inPanel = document.activeElement && document.activeElement.closest && document.activeElement.closest("#pp-panel");
    if (key && !inPanel) { const again = [...document.querySelectorAll("[data-pp-key]")].find((x) => x.dataset.ppKey === key); if (again && again !== document.activeElement) again.focus(); }
  }
  let lastKey = "";
  // A selector that finds the same control again after the panel is redrawn.
  const same = (el) => (el.classList.contains("pp-ptitle") ? ".pp-ptitle" : el.classList.contains("err") ? ".err"
    : el.tagName.toLowerCase() + ["ppf", "ppi", "kind", "ppAct", "i"].filter((k) => el.dataset[k] !== undefined).map((k) => `[data-${k.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())}="${CSS.escape(el.dataset[k])}"]`).join(""));
  // Redraws the panel. focus is a selector for the control to keep the keyboard on (the last match); without one, focus
  // moves into the panel only when it has just opened or changed to another person or mode.
  function drawPanel(focus) {
    const s = slot();
    if (!s) return;
    const had = s.querySelector("#pp-panel"), top = had ? had.scrollTop : 0, pn = S.panel;
    const a = document.activeElement, held = had && a && had.contains(a) ? same(a) : "";  // a control in the panel that has focus now
    s.innerHTML = P.detail.html();
    $("pp-cols").classList.toggle("has-panel", !!pn);
    const now = s.querySelector("#pp-panel");
    if (now && had) now.scrollTop = top;
    const key = pn ? `${pn.kind}|${pn.mode || ""}|${pn.slug || pn.id || ""}` : "";
    let target = null;
    if (now && focus) target = [...now.querySelectorAll(focus)].pop() || null;
    else if (now && held && key === lastKey) target = now.querySelector(held);
    else if (now && key !== lastKey) target = pn.mode === "view" ? now.querySelector(".pp-ptitle") : now.querySelector("[data-ppf]");
    lastKey = key;
    if (target) { if (!target.matches("input, select, textarea, button, a")) target.tabIndex = -1; target.focus(); }
  }
  function draw() {
    if (!$("pp")) { if (CZ.getView() === "people") CZ.render(); return; }
    if (!S.data) {
      $("pp-main").innerHTML = S.error ? `<p class="err">${esc(S.error)}</p>` : `<p class="note">Loading people…</p>`;
      return;
    }
    const ix = P.ix();
    keepFocus(() => {
      $("pp-count").textContent = countText(ix);
      $("pp-chips").innerHTML = chipsHtml(ix);
      $("pp-main").innerHTML = (S.data.problem ? `<p class="err" role="alert">${esc(S.data.problem)}</p>` : "") + mainHtml(ix);
      $("pp-msg").textContent = S.msg;
      drawPanel();
    });
    document.querySelectorAll("[data-pp-layout]").forEach((r) => { r.checked = r.value === S.layout; });
  }

  function page() {
    init();
    if (!S.data && !S.loading) reload();
    queueMicrotask(draw);  // CZ.render puts this shell in the page right after we return; fill it then
    return shell();
  }

  const reset = () => { S.seq++; S.data = null; S.loading = false; S.notes.clear(); };
  const enter = () => { reload(); };

  // ----- events -----

  const main = $("main");
  main.addEventListener("click", (e) => {
    const el = e.target.closest("[data-pp-toggle],[data-pp-act],[data-pp-chip],[data-pp-org],[data-pp-zoom]");
    if (!el || !el.closest("#pp")) return;
    const d = el.dataset;
    if (d.ppToggle !== undefined) {
      const open = el.getAttribute("aria-expanded") !== "true";
      if (S.q.trim()) S.qToggles[d.ppToggle] = open; else { S.toggles[d.ppToggle] = open; saveOpen(); }
      draw();
      return;
    }
    if (d.ppAct === "expand-all" || d.ppAct === "collapse-all") { setAll(d.ppAct === "expand-all"); return; }
    if (d.ppChip !== undefined) { S.group = d.ppChip; if (S.group && S.group !== P.NONE) S.orgCompany = ""; draw(); return; }
    if (d.ppOrg) { const set = d.ppOrg[0] === "p" ? S.orgClosed : S.orgOpenCo, k = d.ppOrg[0] === "p" ? d.ppOrg : d.ppOrg.slice(2); if (set.has(k)) set.delete(k); else set.add(k); draw(); return; }
    if (d.ppZoom) { P.org.zoom(d.ppZoom); return; }
    if (d.ppAct === "refresh") { S.msg = ""; reload().then(() => CZ.toast("People refreshed")); return; }
    if (d.ppAct) P.detail.act(d.ppAct, el);
  });
  main.addEventListener("input", (e) => {
    const t = e.target;
    if (!t.closest || !t.closest("#pp")) return;
    if (t.id === "pp-q") { S.q = t.value; S.qToggles = {}; if (S.data) { const ix = P.ix(); $("pp-count").textContent = countText(ix); $("pp-main").innerHTML = (S.data.problem ? `<p class="err" role="alert">${esc(S.data.problem)}</p>` : "") + mainHtml(ix); } return; }
    P.detail.input(t);
  });
  main.addEventListener("change", (e) => {
    const t = e.target;
    if (!t.closest || !t.closest("#pp")) return;
    if (t.matches("[data-pp-layout]")) { S.layout = t.value; CZPrefs.set("people_layout", S.layout); draw(); return; }
    if (t.matches("[data-pp-orgco]")) { S.orgCompany = t.value; S.orgClosed.clear(); draw(); return; }
    P.detail.input(t);
  });
  // Arrows walk the tree like the Projects rail: Up/Down move between rows, Right opens a company, Left closes it.
  main.addEventListener("keydown", (e) => {
    const el = e.target.closest ? e.target.closest("[data-pp-nav]") : null;
    if (e.key === "Escape" && S.panel && S.panel.mode === "view" && e.target.closest && e.target.closest("#pp-panel")) { S.panel = null; draw(); return; }
    if (!el || !el.closest(".pp-tree")) return;
    const rows = [...document.querySelectorAll(".pp-tree [data-pp-nav]")], i = rows.indexOf(el);
    const open = el.getAttribute("aria-expanded");
    if (e.key === "ArrowDown" && rows[i + 1]) rows[i + 1].focus();
    else if (e.key === "ArrowUp" && rows[i - 1]) rows[i - 1].focus();
    else if (e.key === "ArrowRight" && open === "false") el.click();
    else if (e.key === "ArrowLeft" && open === "true") el.click();
    else return;
    e.preventDefault();
  });

  // While the page is shown, notice a note or the structure file changing (Claude edits notes; another window may edit).
  async function poll() {
    if (CZ.getView() !== "people" || document.hidden || !CZ.isApp() || S.loading) return;
    const busy = S.panel && (S.panel.mode === "edit" || S.panel.mode === "new" || S.panel.kind === "company");
    const a = document.activeElement;
    if (busy || (a && a.matches && a.matches("input, textarea, select") && main.contains(a))) return;
    const r = await P.call("people_stamp");
    if (r && r.ok && S.data && r.stamp !== S.stamp) reload();
  }
  setInterval(poll, POLL_MS);

  Object.assign(P, { reload, draw, drawPanel });
  CZ.people = { page, reset, enter, poll, state: S };
})();
