/* Caezen Home page logic: rail, Home, project view and the shared helpers on window.CZ.
   In the app, window.pywebview.api supplies data and runs actions. In the preview, the snapshot
   stands in and projects.js keeps its changes in memory. */
const CZ = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const DAYS = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];

  let data = { projects: [], chats: [], live: {}, suggestions: [], now: Date.now() };
  let view = "home", query = "", toastT = 0, archivedOpen = false, projTab = "chats";

  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const preview = (msg) => ({ ok: true, message: msg + " (preview: the app will do this)" });
  const api = {
    get: async () => isApp() ? window.pywebview.api.get_data() : window.CAEZEN_SNAPSHOT,
    open: async (c) => isApp() ? window.pywebview.api.open_chat(c.id) : preview(`Opening “${c.title}” in a Windows Terminal tab`),
    newChat: async (p) => isApp() ? window.pywebview.api.new_chat(p.key) : preview(`Starting a new ${p.name} chat in ${p.path}`),
    folder: async (p) => isApp() ? window.pywebview.api.open_folder(p.key) : preview(`Opening ${p.path} in Explorer`),
    move: async (c, p) => {
      if (isApp()) return window.pywebview.api.move_chat(c.id, p.key);
      c.project = p.key; return { ok: true, message: `Moved “${c.title}” to ${p.name}`, data };
    },
    refresh: async () => isApp() ? window.pywebview.api.refresh() : window.CAEZEN_SNAPSHOT,
  };

  function ago(ms) {
    const m = Math.max(0, (data.now - ms) / 60000);
    if (m < 60) return `${Math.max(1, Math.round(m))}m ago`;
    if (m < 1440) return `${Math.round(m / 60)}h ago`;
    const d = Math.round(m / 1440);
    if (d < 14) return `${d}d ago`;
    const dt = new Date(ms); return `${dt.getDate()} ${MONTHS[dt.getMonth()]}`;
  }
  const proj = (key) => data.projects.find((p) => p.key === key) || data.projects.find((p) => p.misc);
  const isArchived = (p) => !!(p && p.archived);
  const chatsOf = (key) => data.chats.filter((c) => c.project === key).sort((a, b) => b.mtime - a.mtime);
  const liveOf = (c) => data.live[c.id];
  const pill = (c) => { const l = liveOf(c); return l ? `<span class="pill ${l.status === "busy" ? "busy" : "open"}">${l.status === "busy" ? "Working" : "Open"}</span>` : ""; };
  const matches = (c) => !query || c.title.toLowerCase().includes(query) || proj(c.project).name.toLowerCase().includes(query);
  const visible = (c) => !isArchived(proj(c.project)) && matches(c);
  function ordered() {
    const latest = (p) => chatsOf(p.key)[0]?.mtime || 0;
    const live = data.projects.filter((p) => !p.archived);
    const act = live.filter((p) => !p.misc && chatsOf(p.key).length).sort((a, b) => latest(b) - latest(a));
    const idle = live.filter((p) => !p.misc && !chatsOf(p.key).length);
    return { act, idle, misc: data.projects.filter((p) => p.misc && !p.archived) };
  }
  const archivedProjects = () => data.projects.filter((p) => p.archived && !p.misc);

  function toast(msg) {
    const t = $("toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), 4200);
  }
  async function run(promise) {
    try { const r = await promise; if (r && r.message) toast(r.message); if (r && r.data) { data = r.data; render(); } }
    catch (e) { toast("Something went wrong: " + (e && e.message ? e.message : e)); }
  }

  function renderRail() {
    const { act, idle, misc } = ordered();
    const archived = archivedProjects();
    const item = (p) => `<button class="ritem${chatsOf(p.key).length ? "" : " idle"}" type="button" data-view="${p.key}" style="--c:${p.color}" aria-current="${view === p.key}"><span class="dot"></span><span class="nm">${esc(p.name)}</span><span class="ct">${chatsOf(p.key).length || ""}</span></button>`;
    $("rail").innerHTML =
      `<button class="ritem" type="button" data-view="home" aria-current="${view === "home"}" style="--c:var(--brand)"><span class="dot"></span><span class="nm">Home</span><span class="ct">${data.chats.length}</span></button>` +
      `<h3>PROJECTS</h3>${act.map(item).join("")}` +
      `<button class="ritem ritem-add" type="button" data-add-project>＋ Add project</button>` +
      (idle.length ? `<h3>NO CHATS YET</h3>${idle.map(item).join("")}` : "") +
      `<h3>EVERYTHING ELSE</h3>${misc.map(item).join("")}` +
      `<button class="rail-h" type="button" data-rail="archived" aria-expanded="${archivedOpen}"><span>Archived (${archived.length})</span><span aria-hidden="true">${archivedOpen ? "▾" : "▸"}</span></button>` +
      (archivedOpen ? (archived.map(item).join("") || `<p class="note rail-note">Nothing archived.</p>`) : "");
  }

  function chatLi(c) {
    return `<li><span class="t" title="${esc(c.title)}">${esc(c.title)}</span>${pill(c)}<span class="w">${ago(c.mtime)}</span><button class="btn sm" type="button" data-open="${c.id}">Open</button></li>`;
  }

  function renderSuggestions() {
    const found = data.suggestions || [];
    if (!found.length) return "";
    return `<div class="sect"><h4>Suggested projects</h4><span class="note">Folders in Apps with no project yet</span></div>
      <div class="cards">${found.map((s, i) => `
        <article class="card" style="--c:var(--ink-3)">
          <div class="top"><span class="dot"></span>Folder without a project</div>
          <div class="ttl" title="${esc(s.name)}">${esc(s.name)}</div>
          <div class="path">${esc(s.path)}</div>
          <div class="act"><button class="btn primary sm" type="button" data-suggest="${i}">Add</button></div>
        </article>`).join("")}</div>`;
  }

  function renderHome() {
    const recent = [...data.chats].filter(visible).sort((a, b) => b.mtime - a.mtime).slice(0, 3);
    const { act, idle, misc } = ordered();
    const tiles = [...act, ...misc, ...idle].map((p) => {
      const cs = chatsOf(p.key).filter(matches);
      if (query && !cs.length) return "";
      return `<article class="ptile" style="--c:${p.color}">
        <header><span class="dot"></span><button class="name" type="button" data-view="${p.key}">${esc(p.name)}</button><span class="meta">${cs.length ? `${cs.length} chat${cs.length > 1 ? "s" : ""}` : "No chats yet"}${p.memory_count ? ` · ${p.memory_count} ${p.memory_count === 1 ? "memory" : "memories"}` : ""}</span></header>
        ${cs.length ? `<ul>${cs.slice(0, 3).map(chatLi).join("")}</ul>` : `<div class="empty">${p.misc ? "Laptop jobs and ad-hoc work land here." : "Start the first chat for this project."}</div>`}
        <footer><button class="btn sm primary" type="button" data-new="${p.key}">＋ New chat</button><button class="btn sm ghost" type="button" data-folder="${p.key}">Open folder</button>${cs.length > 3 ? `<button class="btn sm ghost" type="button" data-view="${p.key}">All ${cs.length} →</button>` : ""}</footer>
      </article>`;
    }).join("");
    $("main").innerHTML = `
      <div class="sect"><h4>Continue where you left off</h4></div>
      <div class="cards">${recent.map((c) => { const p = proj(c.project); return `
        <article class="card" style="--c:${p.color}">
          <div class="top"><span class="dot"></span>${esc(p.name)}<span style="flex:1"></span>${pill(c)}</div>
          <div class="ttl" title="${esc(c.title)}">${esc(c.title)}</div>
          <div class="act"><button class="btn primary sm" type="button" data-open="${c.id}">Open</button><span class="note">${ago(c.mtime)} · ${c.msgs} prompts</span></div>
        </article>`; }).join("") || `<p class="note">No chats match “${esc(query)}”.</p>`}</div>
      <div class="sect"><h4>Projects</h4></div>
      <div class="cards">${tiles}</div>
      ${query ? "" : renderSuggestions()}`;
  }

  function renderProject(p) {
    const cs = chatsOf(p.key).filter(matches);
    const archived = isArchived(p);
    const banner = archived ? `<div class="banner" style="--c:${p.color}"><span>This project is archived. Its chats are hidden from Home.</span><span class="grow"></span><button class="btn primary sm" type="button" data-unarchive="${p.key}">Unarchive</button></div>` : "";
    const archiveBtn = p.misc || archived ? "" : `<button class="btn" type="button" data-archive="${p.key}">Archive</button>`;
    const tabs = `<nav class="ptabs" role="tablist" aria-label="Project sections">
        <button class="ptab" role="tab" type="button" data-ptab="chats" aria-selected="${projTab === "chats"}">Chats (${chatsOf(p.key).length})</button>
        <button class="ptab" role="tab" type="button" data-ptab="memory" aria-selected="${projTab === "memory"}">Memory (${p.memory_count || 0})${p.has_claude_md ? `<span class="tdot" title="Has project instructions (CLAUDE.md)"></span>` : ""}</button>
      </nav>`;
    const chatList = cs.length ? `<div class="list">${cs.map((c) => `
        <div class="row"><div style="min-width:0"><div class="t" title="${esc(c.title)}">${esc(c.title)}</div><div class="sub">${c.msgs} prompts</div></div>
          <span class="pillcell">${pill(c)}</span><span class="w">${ago(c.mtime)}</span>
          <span class="acts"><button class="btn sm primary" type="button" data-open="${c.id}">Open</button><button class="btn sm ghost" type="button" data-move="${c.id}">Move…</button></span></div>`).join("")}</div>`
      : `<p class="note">${query ? `No chats match “${esc(query)}”.` : "No chats yet. Use New chat to start one in this project's folder."}</p>`;
    $("main").innerHTML = `${banner}
      <div class="phead" style="--c:${p.color}"><span class="dot"></span><h2>${esc(p.name)}</h2><span class="grow"></span>
        <button class="btn" type="button" data-edit="${p.key}">Edit</button>${archiveBtn}
        <button class="btn" type="button" data-folder="${p.key}">Open folder</button><button class="btn primary" type="button" data-new="${p.key}">＋ New chat</button>
        <div class="path">${esc(p.path)}</div></div>
      ${tabs}
      ${projTab === "memory" ? CZ.memory.html(p) : chatList}`;
  }

  // The project the user is looking at: a project key, "home", or the project of the open terminal tab.
  const currentProjectKey = () => (view.startsWith("term:") ? (CZ.term.projectOf(view.slice(5)) || "home") : view);
  const openChat = (c) => CZ.term.open("chat", c.id, { title: c.title, color: proj(c.project).color, projectKey: c.project });
  const openNew = (p) => CZ.term.open("new", p.key, { title: p.name, color: p.color, projectKey: p.key });

  function render() {
    const d = new Date(data.now);
    $("date").textContent = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
    renderRail();
    const termKey = view.startsWith("term:") ? view.slice(5) : "";
    if (termKey && CZ.term.has(termKey)) {
      $("main").hidden = true;
      CZ.term.show(termKey);
    } else {
      if (termKey) view = "home";  // the tab was closed or the page reloaded
      $("main").hidden = false;
      CZ.term.hide();
      if (view === "home") renderHome(); else renderProject(proj(view));
    }
    CZ.term.renderTabs();
    const live = Object.values(data.live || {});
    $("foot").innerHTML = `<span>${data.chats.length} chats · ${data.projects.length} projects</span>` +
      (live.length ? `<span class="live">● ${live.length} running in the background</span>` : "") +
      `<span>Open starts Claude Code in a tab here</span>`;
  }

  function showMenu(anchor, label, items, onPick) {
    const m = $("menu");
    m.innerHTML = `<div class="lbl">${esc(label)}</div>` + items.map((p, i) => `<button class="ritem" type="button" data-i="${i}" style="--c:${p.color}"><span class="dot"></span><span class="nm">${esc(p.name)}</span></button>`).join("");
    m.hidden = false;
    const r = anchor.getBoundingClientRect();
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 10) + "px";
    m.style.left = Math.max(10, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 10)) + "px";
    m.onclick = (e) => { const b = e.target.closest("[data-i]"); if (b) { m.hidden = true; onPick(items[+b.dataset.i]); } };
    const first = m.querySelector("button"); if (first) first.focus();
  }

  document.addEventListener("click", (e) => {
    const m = $("menu");
    if (!m.hidden && !e.target.closest("#menu") && !e.target.closest("[data-move]") && !e.target.closest("#newchat")) m.hidden = true;
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.ptab) { projTab = b.dataset.ptab; render(); return; }
    if (b.dataset.view) {
      if (b.dataset.view !== view) projTab = "chats";
      view = b.dataset.view; render(); $("main").scrollTop = 0; return;
    }
    if (b.dataset.open) { const c = data.chats.find((x) => x.id === b.dataset.open); if (c) openChat(c); return; }
    if (b.dataset.new) { openNew(proj(b.dataset.new)); return; }
    if (b.dataset.folder) { run(api.folder(proj(b.dataset.folder))); return; }
    if (b.dataset.move) {
      const c = data.chats.find((x) => x.id === b.dataset.move);
      showMenu(b, "Move to project", data.projects.filter((p) => p.key !== c.project && !p.archived), (p) => run(api.move(c, p)).then(render));
      return;
    }
    if (b.dataset.rail === "archived") { archivedOpen = !archivedOpen; renderRail(); return; }
    if (b.hasAttribute("data-add-project")) { CZ.projects.openAdd(); return; }
    if (b.dataset.edit) { CZ.projects.openEdit(proj(b.dataset.edit)); return; }
    if (b.dataset.archive) { CZ.projects.setArchived(b.dataset.archive, true); return; }
    if (b.dataset.unarchive) { CZ.projects.setArchived(b.dataset.unarchive, false); return; }
    if (b.dataset.suggest !== undefined) { CZ.projects.openSuggestion(+b.dataset.suggest); return; }
    if (b.id === "newchat") {
      const key = currentProjectKey();
      if (key !== "home") { openNew(proj(key)); return; }
      const { act, idle, misc } = ordered();
      showMenu(b, "New chat in…", [...act, ...idle, ...misc], openNew);
      return;
    }
    if (b.id === "refresh") { load(true); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("menu").hidden = true; });
  $("q").addEventListener("input", (e) => { query = e.target.value.trim().toLowerCase(); render(); });

  async function load(isRefresh) {
    if (isRefresh) CZ.memory.reset();
    try {
      const d = await (isRefresh ? api.refresh() : api.get());
      if (d) { data = d; if (!data.now) data.now = Date.now(); }
      render();
      if (d && d.ok === false) toast("Couldn't load chats: " + (d.message || "unknown error"));
      else if (isRefresh) toast("Chats refreshed");
    } catch (e) { toast("Couldn't load chats: " + (e && e.message ? e.message : e)); render(); }
  }
  // Start once the other page scripts have run, so CZ.term exists before the first render.
  const start = () => {
    if (isApp()) load(false);
    else if (window.CAEZEN_SNAPSHOT) load(false);
    else window.addEventListener("pywebviewready", () => load(false));
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();

  return {
    $, esc, ago, api, isApp, toast, run, render, load,
    getData: () => data,
    setData: (d) => { data = d; },
    getView: () => view,
    setView: (v) => { view = v; },
  };
})();
window.CZ = CZ;
