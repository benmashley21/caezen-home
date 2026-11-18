/* Caezen Home page logic: rail, Home, project view and the shared helpers on window.CZ.
   In the app, window.pywebview.api supplies data and runs actions. In the preview, the snapshot
   stands in and projects.js keeps its changes in memory. */
const CZ = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const DAYS = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];
  const COLLAPSED_KEY = "caezen.railCollapsed";

  let data = { projects: [], chats: [], live: {}, suggestions: [], now: Date.now() };
  let view = "home", query = "", toastT = 0, archivedOpen = false, projTab = "chats";
  // Rail projects the user has folded up. Kept in memory, and in localStorage when the browser allows it.
  const collapsed = new Set(readCollapsed());
  function readCollapsed() {
    try { const v = JSON.parse(localStorage.getItem(COLLAPSED_KEY) || "[]"); return Array.isArray(v) ? v : []; }
    catch (e) { return []; }
  }
  function saveCollapsed() {
    try { localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...collapsed])); } catch (e) { /* in-memory only */ }
  }
  // Project order: custom (projects.json), recent activity, or A–Z. Remembered per viewer; recent until a custom order is made.
  const SORT_KEY = "caezen.projectSort";
  let sortMode = (() => {
    try { const v = localStorage.getItem(SORT_KEY); return CZSort.MODES.includes(v) ? v : "recent"; } catch (e) { return "recent"; }
  })();
  function setSortMode(mode) {
    sortMode = mode;
    try { localStorage.setItem(SORT_KEY, mode); } catch (e) { /* not remembered */ }
  }
  // Collapse all folds every project that has sub-projects; Expand all opens them all.
  function setFolds(collapse) {
    collapsed.clear();
    CZSort.foldState(data.projects, collapse).forEach((k) => collapsed.add(k));
    saveCollapsed();
    renderRail();
  }

  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const preview = (msg) => ({ ok: true, message: msg + " (preview: the app will do this)" });
  const api = {
    get: async () => isApp() ? window.pywebview.api.get_data() : sampleGit(window.CAEZEN_SNAPSHOT),
    open: async (c) => isApp() ? window.pywebview.api.open_chat(c.id) : preview(`Opening “${c.title}” in a Windows Terminal tab`),
    newChat: async (p) => isApp() ? window.pywebview.api.new_chat(p.key) : preview(`Starting a new ${p.name} chat in ${p.path}`),
    folder: async (p) => isApp() ? window.pywebview.api.open_folder(p.key) : preview(`Opening ${p.path} in Explorer`),
    move: async (c, p) => {
      if (isApp()) return window.pywebview.api.move_chat(c.id, p.key);
      c.project = p.key; return { ok: true, message: `Moved “${c.title}” to ${p.name}`, data };
    },
    refresh: async () => isApp() ? window.pywebview.api.refresh() : sampleGit(window.CAEZEN_SNAPSHOT),
    reorder: async (key, before) => isApp() ? window.pywebview.api.reorder_project(key, before || "") : preview("Moved project (preview: the app keeps the order)"),
    projectGit: async (p) => isApp() ? window.pywebview.api.project_git(p.key) : previewGit(p),
    openUrl: async (url) => isApp() ? window.pywebview.api.open_url(url) : preview(`Opening ${url} in your browser`),
  };

  // Preview only: sample repo facts, so the Git lines show without the app.
  const SAMPLE_GIT = { is_repo: true, toplevel: "(preview)", branch: "main", host: "github.com", owner: "benmashley21", repo: "sample-repo", web_url: "https://github.com/benmashley21/sample-repo", visibility: "PRIVATE", remote_display: "https://github.com/benmashley21/sample-repo.git" };
  // Preview only: sample pinned, archived and finished-background chats, so those views render without the app.
  function sampleStates(d) {
    if (d.chats.some((c) => c.pinned !== undefined)) return;
    d.chats.forEach((c) => Object.assign(c, { pinned: false, archived: false, job: null }));
    if (d.chats[0]) d.chats[0].pinned = true;
    if (d.chats[1]) d.chats[1].archived = true;
    if (d.chats[2]) d.chats[2].job = { id: "9fc45b77", status: "", state: "done" };
  }
  const sampleGit = (d) => {
    if (!d) return d;
    sampleStates(d);
    relink(d);
    d.projects.forEach((p) => { if (!p.misc && !p.is_group && !p.git) p.git = SAMPLE_GIT; });
    const withAgents = d.projects.find((p) => p.path && !p.misc && !p.is_group); // preview: agents.js samples this one
    d.projects.forEach((p) => { p.agent_count = p === withAgents ? 2 : 0; });
    return d;
  };
  const previewGit = (p) => ({ ok: true, message: "", git: p.misc || p.is_group ? { is_repo: false } : SAMPLE_GIT });

  // Preview only: the app computes these tree fields in Python, so sample data gets them here.
  function relink(d) {
    const by = Object.fromEntries(d.projects.map((p) => [p.key, p]));
    const above = (p) => {
      const out = [];
      for (let cur = by[p.parent]; cur && !out.includes(cur.key); cur = by[cur.parent]) out.push(cur.key);
      return out;
    };
    const ups = Object.fromEntries(d.projects.map((p) => [p.key, above(p)]));
    d.projects.forEach((p) => {
      p.parent = p.parent || "";
      p.is_group = !p.path;
      p.depth = ups[p.key].length;
      p.children = d.projects.filter((c) => c.parent === p.key).map((c) => c.key);
      p.hidden = !!p.archived || ups[p.key].some((k) => !!by[k].archived);
    });
    d.projects.forEach((p) => {
      const inside = d.projects.filter((c) => ups[c.key].includes(p.key));
      p.total_chats = d.chats.filter((c) => !c.archived && (c.project === p.key || inside.some((k) => k.key === c.project))).length;
      p.total_memory = (p.memory_count || 0) + inside.reduce((n, c) => n + (c.memory_count || 0), 0);
    });
    return d;
  }

  function ago(ms) {
    const m = Math.max(0, (data.now - ms) / 60000);
    if (m < 60) return `${Math.max(1, Math.round(m))}m ago`;
    if (m < 1440) return `${Math.round(m / 60)}h ago`;
    const d = Math.round(m / 1440);
    if (d < 14) return `${d}d ago`;
    const dt = new Date(ms); return `${dt.getDate()} ${MONTHS[dt.getMonth()]}`;
  }

  // ----- the tree: each project knows its parent, children and rolled-up totals -----

  const proj = (key) => data.projects.find((p) => p.key === key) || data.projects.find((p) => p.misc);
  const byKey = (key) => data.projects.find((p) => p.key === key);
  const isHidden = (p) => !!(p && p.hidden);
  const latestOf = (p) => subChats(p.key)[0]?.mtime || 0;
  const childrenOf = (p) => CZSort.sortSiblings((p.children || []).map(byKey).filter((c) => c && !c.misc), sortMode, latestOf);
  const subtreeKeys = (key) => {
    const p = byKey(key);
    return [key, ...(p ? p.children || [] : []).flatMap(subtreeKeys)];
  };
  // The chats of a project and of everything under it: pinned first, then newest. Archived chats are left out.
  const byPinnedThenNewest = (a, b) => (b.pinned - a.pinned) || (b.mtime - a.mtime);
  const subChats = (key) => {
    const keys = new Set(subtreeKeys(key));
    return data.chats.filter((c) => keys.has(c.project) && !c.archived).sort(byPinnedThenNewest);
  };
  const liveOf = (c) => data.live[c.id];
  const pill = (c) => {
    const l = liveOf(c);
    if (l) return `<span class="pill ${l.status === "busy" ? "busy" : "open"}">${l.status === "busy" ? "Working" : "Open"}</span>`;
    return c.job ? `<span class="pill stopped">${c.job.state === "done" ? "Done" : "Stopped"}</span>` : "";
  };
  const pinGlyph = (c) => (c.pinned ? `<svg class="pin" viewBox="0 0 16 16" width="12" height="12" role="img" aria-label="Pinned" focusable="false" fill="currentColor"><path d="M5 1h6v1.5L10 4v4l2 2v1H8.5v4h-1v-4H4v-1l2-2V4L5 2.5z"/></svg>` : "");
  const moreBtn = (c) => `<button class="more" type="button" data-chatmenu="${c.id}" aria-haspopup="menu" aria-label="Actions for ${esc(c.title)}" title="Chat actions">⋯</button>`;
  const matches = (c) => !query || c.title.toLowerCase().includes(query) || proj(c.project).name.toLowerCase().includes(query);
  const visible = (c) => !c.archived && !isHidden(proj(c.project)) && matches(c);
  // The projects in list and, under each, its visible sub-projects, depth first. level is the indent.
  const flatten = (list, shown = (c) => !c.hidden, level = 0) =>
    list.flatMap((p) => [{ ...p, level }, ...flatten(childrenOf(p).filter(shown), shown, level + 1)]);
  // Top-level projects for the two Home sections, plus Misc. Sections count each whole subtree.
  function ordered() {
    const shown = data.projects.filter((p) => !p.hidden);
    const roots = shown.filter((p) => !p.misc && !p.parent);
    return {
      act: CZSort.sortSiblings(roots.filter((p) => p.total_chats), sortMode, latestOf),
      idle: CZSort.sortSiblings(roots.filter((p) => !p.total_chats), sortMode, latestOf),
      misc: shown.filter((p) => p.misc),
    };
  }
  // The top of each archived subtree. The Archived rail section shows these with their sub-projects beneath.
  const archivedRoots = () => data.projects.filter((p) => p.hidden && !p.misc && !(byKey(p.parent) || {}).hidden);

  function toast(msg) {
    const t = $("toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), 4200);
  }
  async function run(promise) {
    try { const r = await promise; if (r && r.message) toast(r.message); if (r && r.data) { data = r.data; render(); CZAlerts.sync(); } }
    catch (e) { toast("Something went wrong: " + (e && e.message ? e.message : e)); }
  }

  // Rows for a list of projects and their visible sub-projects, depth first. A folded project keeps its caret but hides its rows.
  function treeRows(list, shown, depth = 0) {
    return list.map((p) => {
      const kids = childrenOf(p).filter(shown);
      const open = !collapsed.has(p.key);
      const caret = kids.length
        ? `<button class="caret" type="button" data-toggle="${p.key}" aria-expanded="${open}" aria-label="${open ? "Fold" : "Unfold"} ${esc(p.name)}">${open ? "▾" : "▸"}</button>`
        : `<span class="caret-sp" aria-hidden="true"></span>`;
      const row = `<div class="trow" style="--d:${Math.min(depth, 5)}"${CZRail.rowAttrs(p, sortMode)}>${caret}<button class="ritem${p.total_chats ? "" : " idle"}" type="button" data-view="${p.key}" style="--c:${p.color}" aria-current="${view === p.key}"><span class="dot"></span><span class="nm">${esc(p.name)}</span><span class="need-dot" data-dot="${p.key}" hidden></span><span class="ct">${p.total_chats || ""}</span></button>${CZRail.moreBtn(p, sortMode)}</div>`;
      return row + (kids.length && open ? treeRows(kids, shown, depth + 1) : "");
    }).join("");
  }

  function renderRail() {
    const { act, idle, misc } = ordered();
    const archived = archivedRoots();
    const notHidden = (c) => !c.hidden;
    $("rail").innerHTML =
      `<button class="ritem" type="button" data-view="home" aria-current="${view === "home"}" style="--c:var(--brand)"><span class="dot"></span><span class="nm">Home</span><span class="ct">${data.chats.filter((c) => !c.archived).length}</span></button>` +
      `<h3>PROJECTS</h3>${CZRail.toolbar(sortMode)}${treeRows(act, notHidden)}` +
      `<button class="ritem ritem-add" type="button" data-add-project>＋ Add project</button>` +
      (idle.length ? `<h3>NO CHATS YET</h3>${treeRows(idle, notHidden)}` : "") +
      `<h3>EVERYTHING ELSE</h3>${treeRows(misc, notHidden)}` +
      `<button class="rail-h" type="button" data-rail="archived" aria-expanded="${archivedOpen}"><span>Archived (${archived.length})</span><span aria-hidden="true">${archivedOpen ? "▾" : "▸"}</span></button>` +
      (archivedOpen ? (treeRows(archived, (c) => c.hidden) || `<p class="note rail-note">Nothing archived.</p>`) : "") +
      `<button class="ritem rail-arch" type="button" data-view="archived" aria-current="${view === "archived"}"><span class="dot"></span><span class="nm">Archived chats</span><span class="ct">${data.chats.filter((c) => c.archived).length}</span></button>` +
      `<button class="ritem" type="button" data-view="agents" aria-current="${view === "agents"}" style="--c:var(--ink-3)"><span class="dot"></span><span class="nm">Agents</span></button>`;
  }

  // A chat row. from is the project the row sits under; a chat from a sub-project says which one.
  function chatLi(c, from) {
    const inside = from && c.project !== from ? `<span class="in">in ${esc(proj(c.project).name)}</span>` : "";
    return `<li><span class="t" title="${esc(c.title)}">${pinGlyph(c)}${esc(c.title)}${inside}</span>${pill(c)}<span class="w">${ago(c.mtime)}</span><button class="btn sm" type="button" data-open="${c.id}">Open</button>${moreBtn(c)}</li>`;
  }

  // Git facts. A tile shows its repo in one dim line; the project header has a Repository row with actions.
  const GH_MARK = `<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false" fill="currentColor"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>`;
  const repoName = (g) => `${g.host === "github.com" ? "" : `${esc(g.host)} · `}${esc(g.owner)} / ${esc(g.repo)}`;
  const repoChip = (text) => `<span class="chip-s">${text}</span>`;
  const openLabel = (g) => g.host === "github.com" ? "Open on GitHub" : g.host === "dev.azure.com" ? "Open in Azure DevOps" : `Open on ${esc(g.host)}`;

  // Project health (caezen_health): uncommitted changes, ahead and behind the upstream, open pull requests.
  // Shown as one line on a tile; the project page adds the pull requests with links.
  function healthParts(h) {
    if (!h || h.pending) return [];
    const parts = [];
    if (h.changes) parts.push(`● ${h.changes} change${h.changes === 1 ? "" : "s"}`);
    if (h.ahead) parts.push(`↑${h.ahead}`);
    if (h.behind) parts.push(`↓${h.behind}`);
    if (h.prs && h.prs.length) parts.push(`${h.prs.length} PR${h.prs.length === 1 ? "" : "s"}`);
    return parts;
  }
  const healthLine = (h) => { const parts = healthParts(h); return parts.length ? `<div class="health">${esc(parts.join(" · "))}</div>` : ""; };
  function healthSection(h) {
    if (!h || h.pending) return "";
    const prs = h.prs || [];
    const summary = healthParts(h).filter((t) => !/PR/.test(t)).join(" · ");
    if (!summary && !prs.length) return "";
    const list = prs.length ? `<ul class="prs">${prs.map((pr) => `<li><span>#${pr.number} ${esc(pr.title)}${pr.draft ? ` <span class="chip-s">draft</span>` : ""}</span>
        <button class="btn sm" type="button" data-openurl="${esc(pr.url)}">Open on GitHub</button></li>`).join("")}</ul>` : "";
    return `<div class="health-sect"><h4>Health</h4>${summary ? `<p class="note">${esc(summary)}</p>` : ""}${list}</div>`;
  }

  function repoTag(git) {
    if (!git || !git.is_repo || !git.owner) return "";
    return `<div class="repo" title="${esc(git.remote_display || "")}">${git.host === "github.com" ? GH_MARK : ""}<span>${repoName(git)}</span>${git.visibility === "PRIVATE" ? repoChip("private") : ""}</div>`;
  }

  // A small repo chip for a sub-project tile.
  const repoBadge = (git) => (git && git.owner ? `<span class="chip-s" title="${esc(git.remote_display || "")}">${repoName(git)}</span>` : "");

  function repoRow(git) {
    const head = `<span class="repo-k">Repository</span>`;
    if (!git || git.pending) return `<div class="repo-row">${head}<span class="note">Checking Git…</span></div>`;
    if (!git.is_repo) return `<div class="repo-row">${head}<span class="note">Not a Git repository</span></div>`;
    const branch = git.branch ? repoChip(esc(git.branch)) : "";
    if (!git.owner) return `<div class="repo-row">${head}<span class="note">No remote</span>${branch}</div>`;
    const link = esc(git.web_url || "");
    const name = git.web_url ? `<button class="mlink" type="button" data-openurl="${link}">${repoName(git)}</button>` : `<span>${repoName(git)}</span>`;
    const open = git.web_url ? `<button class="btn sm" type="button" data-openurl="${link}">${openLabel(git)}</button>` : "";
    return `<div class="repo-row">${head}${git.host === "github.com" ? GH_MARK : ""}${name}${branch}${git.visibility === "PRIVATE" ? repoChip("private") : ""}${open}</div>`;
  }

  // The project page asks for its Git facts when it opens, so they are fresh. Until they arrive it uses the tile's copy.
  const gitPage = { key: null, seq: 0, git: null };
  function gitFor(p) {
    if (gitPage.key !== p.key) {
      const id = ++gitPage.seq;
      Object.assign(gitPage, { key: p.key, git: null });
      api.projectGit(p).then((r) => {
        if (id !== gitPage.seq || !r || !r.ok) return;
        gitPage.git = r.git;
        render();
      }, () => {});
    }
    return gitPage.git || p.git;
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

  const emptyText = (p) => p.is_group ? "Group · add a folder in Edit to start chats here."
    : p.misc ? "Laptop jobs and ad-hoc work land here." : "Start the first chat for this project.";

  // One Home card for a chat. The Pinned row and Continue share it.
  const homeCard = (c) => { const p = proj(c.project); return `
        <article class="card" style="--c:${p.color}">
          <div class="top"><span class="dot"></span>${esc(p.name)}<span style="flex:1"></span>${pill(c)}</div>
          <div class="ttl" title="${esc(c.title)}">${pinGlyph(c)}${esc(c.title)}</div>
          <div class="act"><button class="btn primary sm" type="button" data-open="${c.id}">Open</button><span class="note">${ago(c.mtime)} · ${c.msgs} prompts</span>${moreBtn(c)}</div>
        </article>`; };

  function renderHome() {
    const shown = data.chats.filter(visible).sort(byPinnedThenNewest);
    const pinned = shown.filter((c) => c.pinned);
    const recent = shown.filter((c) => !c.pinned).slice(0, 3);
    const { act, idle, misc } = ordered();
    const tiles = [...act, ...idle, ...misc].map((p) => {
      const cs = subChats(p.key).filter(matches);
      if (query && !cs.length) return "";
      const kids = childrenOf(p).filter((c) => !c.hidden);
      return `<article class="ptile" style="--c:${p.color}">
        <header><span class="dot"></span><button class="name" type="button" data-view="${p.key}">${esc(p.name)}</button><span class="need-dot" data-dot="${p.key}" hidden></span><span class="meta">${cs.length ? `${cs.length} chat${cs.length > 1 ? "s" : ""}` : "No chats yet"}${p.memory_count ? ` · ${p.memory_count} ${p.memory_count === 1 ? "memory" : "memories"}` : ""}</span></header>
        ${repoTag(p.git)}
        ${healthLine(p.health)}
        ${kids.length ? `<div class="kids">${kids.map((k) => `<button class="kid" type="button" data-view="${k.key}" style="--c:${k.color}"><span class="dot"></span>${esc(k.name)}</button>`).join("")}</div>` : ""}
        ${cs.length ? `<ul>${cs.slice(0, 3).map((c) => chatLi(c, p.key)).join("")}</ul>` : `<div class="empty">${emptyText(p)}</div>`}
        <footer>${p.is_group ? "" : `<button class="btn sm primary" type="button" data-new="${p.key}">＋ New chat</button><button class="btn sm ghost" type="button" data-folder="${p.key}">Open folder</button><button class="btn sm ghost" type="button" data-task-toggle="${p.key}">＋ Task</button>`}${cs.length > 3 ? `<button class="btn sm ghost" type="button" data-view="${p.key}">All ${cs.length} →</button>` : ""}</footer>
        ${CZTasks.formHtml(p, true)}
      </article>`;
    }).join("");
    $("main").innerHTML = `
      ${CZAlerts.needsHtml()}
      ${pinned.length ? `<div class="sect"><h4>Pinned</h4></div><div class="cards">${pinned.map(homeCard).join("")}</div>` : ""}
      ${recent.length || !pinned.length ? `<div class="sect"><h4>Continue where you left off</h4></div>
      <div class="cards">${recent.map(homeCard).join("") || `<p class="note">No chats match “${esc(query)}”.</p>`}</div>` : ""}
      <div class="sect"><h4>Projects</h4></div>
      <div class="cards">${tiles}</div>
      ${query ? "" : renderSuggestions()}`;
  }

  // Breadcrumbs: Home, then each project above this one, then this one (not a link).
  function crumbs(p) {
    const trail = [];
    for (let up = byKey(p.parent); up && trail.length < 64; up = byKey(up.parent)) trail.unshift(up);
    return `<nav class="crumbs" aria-label="Breadcrumb"><button class="crumb" type="button" data-view="home">Home</button>` +
      trail.map((t) => `<span class="sep" aria-hidden="true">›</span><button class="crumb" type="button" data-view="${t.key}">${esc(t.name)}</button>`).join("") +
      `<span class="sep" aria-hidden="true">›</span><span class="crumb cur" aria-current="page">${esc(p.name)}</span></nav>`;
  }

  // "n archived" under a project's chats, opening the Archived page filtered to it.
  const archivedLink = (p) => {
    const n = data.chats.filter((c) => c.archived && c.project === p.key).length;
    return n ? `<p class="note"><button class="dimlink" type="button" data-archived-view="${p.key}">${n} archived</button></p>` : "";
  };

  function renderProject(p) {
    const group = !!p.is_group;
    if (group && projTab === "memory") projTab = "chats";
    if ((group || !p.agent_count) && projTab === "agents") projTab = "chats";
    const cs = subChats(p.key).filter(matches);
    const banner = !p.hidden ? "" : p.archived
      ? `<div class="banner" style="--c:${p.color}"><span>This project is archived. Its chats are hidden from Home.</span><span class="grow"></span><button class="btn primary sm" type="button" data-unarchive="${p.key}">Unarchive</button></div>`
      : `<div class="banner" style="--c:${p.color}"><span>Hidden because a project above it is archived. Unarchive that project to show this one.</span></div>`;
    const archiveBtn = p.misc || p.hidden ? "" : `<button class="btn" type="button" data-archive="${p.key}">Archive</button>`;
    const subBtn = p.misc || p.hidden ? "" : `<button class="btn" type="button" data-subadd="${p.key}">＋ Sub-project</button>`;
    const kids = childrenOf(p).filter((c) => !c.hidden);
    const subs = !kids.length ? "" : `<div class="sect"><h4>Sub-projects</h4><span class="note">${kids.length} inside ${esc(p.name)}</span></div>
      <div class="cards">${kids.map((k) => `
        <article class="card" style="--c:${k.color}">
          <div class="top"><span class="dot"></span>${k.is_group ? "Group" : "Project"}</div>
          <div class="ttl" title="${esc(k.name)}">${esc(k.name)}</div>
          ${repoBadge(k.git)}
          <div class="act"><span class="note">${k.total_chats} ${k.total_chats === 1 ? "chat" : "chats"}</span><span style="flex:1"></span>
            ${k.is_group ? "" : `<button class="btn sm primary" type="button" data-new="${k.key}">＋ New chat</button>`}
            <button class="btn sm ghost" type="button" data-view="${k.key}">Open</button></div>
        </article>`).join("")}</div>`;
    const tabs = group ? "" : `<nav class="ptabs" role="tablist" aria-label="Project sections">
        <button class="ptab" role="tab" type="button" data-ptab="chats" aria-selected="${projTab === "chats"}">Chats (${p.total_chats})</button>
        <button class="ptab" role="tab" type="button" data-ptab="memory" aria-selected="${projTab === "memory"}">Memory (${p.memory_count || 0})${p.has_claude_md ? `<span class="tdot" title="Has project instructions (CLAUDE.md)"></span>` : ""}</button>
        ${p.agent_count ? `<button class="ptab" role="tab" type="button" data-ptab="agents" aria-selected="${projTab === "agents"}">Agents (${p.agent_count})</button>` : ""}
      </nav>`;
    const chatList = cs.length ? `<div class="list">${cs.map((c) => `
        <div class="row"><div style="min-width:0"><div class="t" title="${esc(c.title)}">${pinGlyph(c)}${esc(c.title)}</div><div class="sub">${c.msgs} prompts${c.project !== p.key ? ` · <span class="in">in ${esc(proj(c.project).name)}</span>` : ""}</div></div>
          <span class="pillcell">${pill(c)}</span><span class="w">${ago(c.mtime)}</span>
          <span class="acts"><button class="btn sm primary" type="button" data-open="${c.id}">Open</button>${moreBtn(c)}</span></div>`).join("")}</div>`
      : `<p class="note">${query ? `No chats match “${esc(query)}”.` : group ? "No chats yet. Start one in a sub-project, or add a folder in Edit." : "No chats yet. Use New chat to start one in this project's folder."}</p>`;
    const folderBtns = group ? "" : `<button class="btn" type="button" data-folder="${p.key}">Open folder</button><button class="btn primary" type="button" data-new="${p.key}">＋ New chat</button>`;
    const where = group ? `<div class="path">Group · add a folder in Edit to start chats here</div>`
      : `<div class="path">${esc(p.path)}</div>${repoRow(gitFor(p))}${healthSection(p.health)}`;
    $("main").innerHTML = `${crumbs(p)}${banner}
      <div class="phead" style="--c:${p.color}"><span class="dot"></span><h2>${esc(p.name)}</h2><span class="grow"></span>
        <button class="btn" type="button" data-edit="${p.key}">Edit</button>${subBtn}${archiveBtn}${folderBtns}
        ${where}</div>
      ${CZTasks.formHtml(p)}
      ${subs}
      ${tabs}
      ${!group && projTab === "memory" ? CZ.memory.html(p) : projTab === "agents" ? CZ.agents.projectHtml(p) : chatList + archivedLink(p)}`;
  }

  // The project the user is looking at: a project key, "home", or the project of the open terminal tab.
  const currentProjectKey = () => (view.startsWith("term:") ? (CZ.term.projectOf(view.slice(5)) || "home") : CZ.chats.onArchived(view) || view === "agents" ? "home" : view);
  const openChat = (c) => CZ.term.open("chat", c.id, { title: c.title, color: proj(c.project).color, projectKey: c.project });
  const openNew = (p) => CZ.term.open("new", p.key, { title: p.name, color: p.color, projectKey: p.key });
  // Move a chat to another project. The picker opens from the chat's ⋯ menu.
  const moveChat = (anchorEl, c) => {
    const { act, idle, misc } = ordered();
    showMenu(anchorEl, "Move to project", flatten([...act, ...idle, ...misc]).filter((p) => p.key !== c.project),
      (p) => CZ.chats.moveTo(c, p, () => run(api.move(c, p)).then(render)));
  };

  function render() {
    const d = new Date(data.now);
    $("date").textContent = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
    renderRail();
    if (window.CZSearch && CZSearch.takes()) { CZSearch.render(); return; } // "Inside chats" results replace the view
    const termKey = view.startsWith("term:") ? view.slice(5) : "";
    if (termKey && CZ.term.has(termKey)) {
      $("main").hidden = true;
      CZ.term.show(termKey);
    } else {
      if (termKey) view = "home";  // the tab was closed or the page reloaded
      $("main").hidden = false;
      CZ.term.hide();
      if (view === "home") renderHome();
      else if (CZ.chats.onArchived(view)) $("main").innerHTML = CZ.chats.archivedPage();
      else if (view === "agents") $("main").innerHTML = CZ.agents.page();
      else renderProject(proj(view));
    }
    CZ.term.renderTabs();
    const live = Object.values(data.live || {});
    $("foot").innerHTML = `<span>${data.chats.filter((c) => !c.archived).length} chats · ${data.projects.length} projects</span>` +
      (live.length ? `<span class="live">● ${live.length} running in the background</span>` : "") +
      `<span>Open starts Claude Code in a tab here</span>`;
  }

  function showMenu(anchor, label, items, onPick) {
    const m = $("menu");
    m.innerHTML = `<div class="lbl">${esc(label)}</div>` + items.map((p, i) => `<button class="ritem" type="button" data-i="${i}" style="--c:${p.color};padding-left:${10 + (p.level || 0) * 14}px"><span class="dot"></span><span class="nm">${esc(p.name)}</span></button>`).join("");
    m.hidden = false;
    const r = anchor.getBoundingClientRect();
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 10) + "px";
    m.style.left = Math.max(10, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 10)) + "px";
    m.onclick = (e) => { const b = e.target.closest("[data-i]"); if (b) { m.hidden = true; onPick(items[+b.dataset.i]); } };
    const first = m.querySelector("button"); if (first) first.focus();
  }

  function toggleFold(key) {
    if (collapsed.has(key)) collapsed.delete(key); else collapsed.add(key);
    saveCollapsed();
    renderRail();
  }

  document.addEventListener("click", (e) => {
    const m = $("menu");
    if (!m.hidden && !e.target.closest("#menu") && !e.target.closest("[data-chatmenu]") && !e.target.closest("#newchat")) m.hidden = true;
    const t = e.target.closest("[data-toggle]");
    if (t) { toggleFold(t.dataset.toggle); return; }
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.ptab) { projTab = b.dataset.ptab; render(); return; }
    if (b.dataset.view) {
      if (b.dataset.view !== view) projTab = "chats";
      view = b.dataset.view; render(); $("main").scrollTop = 0; return;
    }
    if (b.dataset.open) { const c = data.chats.find((x) => x.id === b.dataset.open); if (c) openChat(c); return; }
    if (b.dataset.new) { openNew(proj(b.dataset.new)); return; }
    if (b.dataset.folder) { run(api.folder(proj(b.dataset.folder))); return; }
    if (b.dataset.openurl) { run(api.openUrl(b.dataset.openurl)); return; }
    if (b.dataset.rail === "archived") { archivedOpen = !archivedOpen; renderRail(); return; }
    if (b.dataset.fold) { setFolds(b.dataset.fold === "collapse"); return; }
    if (b.dataset.projmenu) { CZRail.projectMenu(b, b.dataset.projmenu); return; }
    if (b.hasAttribute("data-add-project")) { CZ.projects.openAdd(); return; }
    if (b.dataset.edit) { CZ.projects.openEdit(proj(b.dataset.edit)); return; }
    if (b.dataset.subadd) { CZ.projects.openAdd({ parent: b.dataset.subadd }); return; }
    if (b.dataset.archive) { CZ.projects.setArchived(b.dataset.archive, true); return; }
    if (b.dataset.unarchive) { CZ.projects.setArchived(b.dataset.unarchive, false); return; }
    if (b.dataset.suggest !== undefined) { CZ.projects.openSuggestion(+b.dataset.suggest); return; }
    if (b.id === "newchat") {
      const key = currentProjectKey();
      if (key !== "home" && !proj(key).is_group) { openNew(proj(key)); return; }
      const { act, idle, misc } = ordered();
      showMenu(b, "New chat in…", flatten([...act, ...idle, ...misc]).filter((p) => !p.is_group), openNew);
      return;
    }
    if (b.id === "refresh") { load(true); CZ.usage.refresh(); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("menu").hidden = true; });
  $("q").addEventListener("input", (e) => { query = e.target.value.trim().toLowerCase(); if (window.CZSearch) CZSearch.query(e.target.value); render(); });

  async function load(isRefresh) {
    if (isRefresh) { CZ.memory.reset(); CZ.agents.reset(); gitPage.key = null; }
    try {
      const d = await (isRefresh ? api.refresh() : api.get());
      if (d) { data = d; if (!data.now) data.now = Date.now(); }
      render();
      CZAlerts.sync();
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
    $, esc, ago, api, isApp, toast, run, render, load, pill, pinGlyph, moreBtn, moveChat, showMenu, setSortMode,
    getData: () => data,
    setData: (d) => { data = d; },
    getView: () => view,
    setView: (v) => { view = v; },
    tree: { byKey, childrenOf, subtreeKeys, flatten, relink },
  };
})();
window.CZ = CZ;
