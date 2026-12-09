/* The People page's Org chart and Cards layouts. The chart is one company drawn top-down from who reports to whom (the
   lead at the top, people with no boss under the lead); every branch can fold, sub-companies are boxes under the lead
   that open in place, and zoom/Fit keep a wide tree readable (the chart scrolls when it is still wider than the page).
   The cards are a grid of the people the search and group chips let through. Names are escaped; matches are marked. */
(() => {
  const P = window.CZPeople, S = P.S, esc = P.esc;
  const chev = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;

  // The company the chart shows: the person's choice, else the group chip, else the first top-level company.
  function current(ix) {
    if (S.orgCompany && ix.byId.has(S.orgCompany)) return S.orgCompany;
    if (S.group && ix.byId.has(S.group)) return S.group;
    return ix.roots.length ? ix.roots[0].id : "";
  }

  function personBox(ix, id, vis, toks) {
    const p = ix.person.get(id), pl = p.placement || {};
    return `<button class="pp-box${vis.has(id) ? "" : " pp-dim"}${toks.length && vis.has(id) ? " pp-hit" : ""}" type="button" data-pp-act="open-person" data-slug="${esc(id)}" aria-label="${esc(p.name)}${pl.role ? `, ${esc(pl.role)}` : ""}">
      <span class="pp-bname">${P.hl(p.name, toks)}</span>${pl.role ? `<span class="pp-brole">${P.hl(pl.role, toks)}</span>` : ""}</button>`;
  }

  function node(ix, n, vis, toks) {
    let box, key, kids = n.kids;
    if (n.kind === "person") { key = `p:${n.id}`; box = personBox(ix, n.id, vis, toks); }
    else {
      const c = ix.byId.get(n.id), open = n.root || S.orgOpenCo.has(n.id);
      key = `c:${n.id}`;
      const lead = c.lead && ix.person.get(c.lead) ? ix.person.get(c.lead).name : "";
      if (n.root) box = `<div class="pp-box pp-cobox"><span class="pp-bname">${esc(c.name)}</span>${c.about ? `<span class="pp-brole">${esc(c.about)}</span>` : ""}</div>`;
      else {
        box = `<button class="pp-box pp-cobox pp-sub" type="button" data-pp-org="${esc(key)}" aria-expanded="${open}">${chev(open)}<span class="pp-bname">${P.hl(c.name, toks)}</span>
          <span class="pp-brole">${lead ? `Lead ${esc(lead)} · ` : ""}${P.count(ix, n.id, vis)} ${P.count(ix, n.id, vis) === 1 ? "person" : "people"}</span></button>`;
        const t = open ? P.orgTree(ix, n.id) : null;
        kids = t ? (t.root ? t.kids : [t]) : [];
        return `<li>${box}${kids.length ? `<ul>${kids.map((k) => node(ix, k, vis, toks)).join("")}</ul>` : ""}</li>`;
      }
    }
    const folded = S.orgClosed.has(key), hasKids = kids.length > 0 && n.kind === "person";
    const toggle = hasKids ? `<button class="pp-tg" type="button" data-pp-org="${esc(key)}" aria-expanded="${!folded}" aria-label="${folded ? "Show" : "Hide"} ${kids.length} direct ${kids.length === 1 ? "report" : "reports"} of ${esc(ix.person.get(n.id).name)}">${chev(!folded)}<span class="num">${kids.length}</span></button>` : "";
    return `<li><div class="pp-nodebox">${box}${toggle}</div>${kids.length && !folded ? `<ul>${kids.map((k) => node(ix, k, vis, toks)).join("")}</ul>` : ""}</li>`;
  }

  function orgHtml(ix, vis, toks) {
    const id = current(ix);
    if (!id) return `<p class="note">No companies yet. Use Add company to start the chart.</p>`;
    const tree = P.orgTree(ix, id);
    const options = P.flat(ix).map((c) => `<option value="${esc(c.id)}"${c.id === id ? " selected" : ""}>${"  ".repeat(c.depth)}${esc(c.name)}</option>`).join("");
    const empty = !tree.kids.length && tree.kind === "company" ? `<p class="note">Nobody is placed in ${esc(P.companyName(ix, id))} yet.</p>` : "";
    return `<div class="pp-orgbar"><label class="pp-orgsel">Company <select data-pp-orgco aria-label="Company to draw">${options}</select></label>
      <span class="pp-zoom" role="group" aria-label="Zoom"><button class="btn sm" type="button" data-pp-zoom="out" aria-label="Zoom out">−</button><button class="btn sm" type="button" data-pp-zoom="fit">Fit</button>
      <button class="btn sm" type="button" data-pp-zoom="in" aria-label="Zoom in">+</button></span>${P.allBar ? P.allBar() : ""}</div>
      <div class="pp-orgwrap" tabindex="0" aria-label="Org chart of ${esc(P.companyName(ix, id))}"><div class="pp-org-scale" style="zoom:${S.zoom}"><ul class="pp-org">${node(ix, tree, vis, toks)}</ul></div></div>${empty}`;
  }

  function cardsHtml(ix, vis, toks) {
    const list = [...ix.person.values()].filter((p) => vis.has(p.slug)).sort((a, b) => a.name.localeCompare(b.name));
    if (!list.length) return `<p class="note">${toks.length ? "Nobody matches that search." : "Nobody here yet."}</p>`;
    return `<div class="pp-cards">${list.map((p) => {
      const pl = p.placement || {}, co = ix.byId.has(pl.company) ? P.companyName(ix, pl.company) : "Not placed yet";
      return `<button class="pp-card" type="button" data-pp-act="open-person" data-slug="${esc(p.slug)}"><span class="pp-cname">${P.hl(p.name, toks)}</span>
        ${pl.role ? `<span class="pp-crole">${P.hl(pl.role, toks)}</span>` : ""}<span class="pp-cco">${P.hl(co, toks)}</span>${(p.emails || [])[0] ? `<span class="pp-cmail">${P.hl(p.emails[0].value, toks)}</span>` : ""}${(p.phones || [])[0] ? `<span class="pp-cmail">${P.hl(p.phones[0].value, toks)}</span>` : ""}${p.description ? `<span class="pp-cdesc">${P.hl(p.description, toks)}</span>` : ""}</button>`;
    }).join("")}</div>`;
  }

  function fit() {
    const wrap = document.querySelector(".pp-orgwrap"), scale = document.querySelector(".pp-org-scale");
    if (!wrap || !scale) return;
    scale.style.zoom = 1;
    S.zoom = Math.max(0.3, Math.min(1, +(wrap.clientWidth / Math.max(1, scale.scrollWidth)).toFixed(2)));
    scale.style.zoom = S.zoom;
  }
  function zoom(how) {
    if (how === "fit") { fit(); return; }
    S.zoom = Math.max(0.3, Math.min(1.6, +(S.zoom + (how === "in" ? 0.15 : -0.15)).toFixed(2)));
    const scale = document.querySelector(".pp-org-scale");
    if (scale) scale.style.zoom = S.zoom;
  }

  P.org = { html: orgHtml, cards: cardsHtml, zoom, fit, current };
})();
