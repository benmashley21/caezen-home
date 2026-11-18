/* In-app terminal tabs. Claude Code runs in a ConPTY behind the local terminal server: each tab is an
   xterm.js terminal over a WebSocket on 127.0.0.1 that presents the per-launch token. In the preview
   there is no backend, so a tab shows a placeholder. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const THEME = {
    background: "#0d121c", foreground: "#e5ebf5", cursor: "#5b96ad", cursorAccent: "#0d121c",
    selectionBackground: "rgba(0, 98, 204, 0.45)",
  };
  const FONT = '"Cascadia Mono", Consolas, monospace';
  const END_CODE = 4000;

  const tabs = new Map();  // session id -> tab
  let order = [];          // session ids in tab order
  let active = null;       // session id being shown, or null
  let info = null;         // {port, token} from the server, fetched once
  let previewN = 0;
  let resizeT = 0;
  // Per terminal session: true when its project panel is docked open. Kept in localStorage when it is allowed.
  const RAIL_KEY = "caezen.termRail";
  const readRail = () => {
    try { const v = JSON.parse(localStorage.getItem(RAIL_KEY) || "{}"); return v && typeof v === "object" ? v : {}; }
    catch (e) { return {}; }
  };
  const railOpen = readRail();
  function saveRail() {
    for (const sid of Object.keys(railOpen)) if (!tabs.has(sid)) delete railOpen[sid];  // forget closed tabs
    try { localStorage.setItem(RAIL_KEY, JSON.stringify(railOpen)); } catch (e) { /* in-memory only */ }
  }

  // ----- server -----

  async function serverInfo() {
    if (info) return info;
    const r = await window.pywebview.api.term_info();
    if (!r || !r.ok) throw new Error((r && r.message) || "The terminal server is not running.");
    info = { port: r.port, token: r.token };
    return info;
  }

  // ----- tabs -----

  function addTab(meta) {
    const pane = document.createElement("div");
    pane.className = "term-pane";
    pane.hidden = true;
    const tab = { ...meta, pane, term: null, fit: null, ws: null, opened: false, ended: false, closing: false, lastSize: "" };
    if (meta.preview) {
      pane.innerHTML = `<div class="term-note"><p>The terminal opens here in the app.</p></div>`;
    } else {
      const holder = document.createElement("div");
      holder.className = "term-host";
      const endBox = document.createElement("div");
      endBox.className = "term-ended";
      endBox.hidden = true;
      pane.append(holder, endBox);
      tab.holder = holder;
      tab.endBox = endBox;
      tab.term = new Terminal({ fontFamily: FONT, fontSize: 13, cursorBlink: true, scrollback: 5000, theme: THEME });
      tab.fit = new FitAddon.FitAddon();
      tab.term.loadAddon(tab.fit);
      tab.term.onData((data) => send(tab, { type: "input", data }));
    }
    $("termwrap").appendChild(pane);
    tabs.set(meta.sid, tab);
    order.push(meta.sid);
    if (!meta.preview) connect(tab);
    return tab;
  }

  function discard(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    tab.closing = true;
    try { if (tab.ws) tab.ws.close(); } catch (_) { /* already closed */ }
    if (tab.term) tab.term.dispose();
    tab.pane.remove();
    tabs.delete(sid);
    order = order.filter((id) => id !== sid);
    if (active === sid) active = null;
  }

  // ----- connection -----

  function connect(tab) {
    serverInfo().then((conn) => {
      if (tab.closing) return;
      const url = `ws://127.0.0.1:${conn.port}/term/${tab.sid}?token=${encodeURIComponent(conn.token)}`;
      const ws = new WebSocket(url);
      tab.ws = ws;
      ws.onopen = () => sendResize(tab, true);
      ws.onmessage = (e) => { if (typeof e.data === "string" && tab.term) tab.term.write(e.data); };
      ws.onclose = (e) => {
        if (tab.ws !== ws || tab.closing) return;
        tab.ws = null;
        if (e.code === END_CODE) {
          let exit = null;
          try { exit = JSON.parse(e.reason).exit; } catch (_) { /* no exit code */ }
          showEnd(tab, exit === null || exit === undefined ? "Session ended" : `Session ended (exit ${exit})`);
        } else {
          showEnd(tab, "Connection lost");
        }
      };
    }).catch((err) => showEnd(tab, err.message || "The terminal server is not running."));
  }

  function send(tab, msg) {
    if (tab.ws && tab.ws.readyState === WebSocket.OPEN) tab.ws.send(JSON.stringify(msg));
  }

  // The panel docking or closing changes the terminal's width. Wait for the layout to settle, then fit once.
  function scheduleResize() {
    clearTimeout(resizeT);
    resizeT = setTimeout(() => { if (active) sendResize(tabs.get(active), false); }, 80);
  }

  function sendResize(tab, force) {
    if (!tab.term || !tab.opened || tab.ended || tab.pane.hidden) return;
    try { tab.fit.fit(); } catch (_) { return; }
    const size = `${tab.term.cols}x${tab.term.rows}`;
    if (force || size !== tab.lastSize) {
      tab.lastSize = size;
      send(tab, { type: "resize", cols: tab.term.cols, rows: tab.term.rows });
    }
  }

  function showEnd(tab, note) {
    tab.ended = true;
    if (tab.endBox) {
      tab.endBox.innerHTML = `<span>${esc(note)}</span><span class="grow"></span>
        <button class="btn sm" type="button" data-term-close="${tab.sid}">Close</button>
        <button class="btn sm primary" type="button" data-term-reopen="${tab.sid}">Reopen</button>`;
      tab.endBox.hidden = false;
    }
    renderTabs();
  }

  // ----- actions -----

  // The live tab for a chat or project, if one is open: focusExisting callers show it rather than attach again.
  function tabFor(kind, ident) {
    for (const tab of tabs.values()) if (tab.kind === kind && tab.ident === ident && !tab.ended) return tab;
    return null;
  }

  async function open(kind, ident, meta) {
    // kind "chat": ident is the chat id. kind "new": ident is the project key.
    if (meta.focusExisting) {
      const existing = tabFor(kind, ident);
      if (existing) { CZ.setView(`term:${existing.sid}`); CZ.render(); return; }
    }
    let r;
    if (CZ.isApp()) {
      r = await window.pywebview.api.term_open(kind, ident);
    } else {
      previewN += 1;
      r = { ok: true, session_id: `preview-${previewN}`, title: meta.title, attached: false };
    }
    if (!r || !r.ok) { CZ.toast((r && r.message) || "Couldn't open the terminal."); return; }
    const tab = addTab({
      sid: r.session_id, kind, ident, title: r.title || meta.title, color: meta.color,
      projectKey: meta.projectKey, attached: !!r.attached, preview: !CZ.isApp(),
    });
    CZ.setView(`term:${tab.sid}`);
    CZ.render();
  }

  async function close(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    if (CZ.isApp() && !tab.preview && !tab.ended) {
      const r = await window.pywebview.api.term_close(sid);
      if (r && r.message) CZ.toast(r.message);
    }
    discard(sid);
    if (CZ.getView() === `term:${sid}`) CZ.setView("home");
    CZ.render();
  }

  async function reopen(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    const meta = { title: tab.title, color: tab.color, projectKey: tab.projectKey };
    const { kind, ident } = tab;
    discard(sid);
    await open(kind, ident, meta);
  }

  async function popOut(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    let r;
    if (tab.kind === "chat") {
      r = await CZ.api.open({ id: tab.ident, title: tab.title });
    } else {
      const project = CZ.getData().projects.find((p) => p.key === tab.projectKey) || { key: tab.projectKey, name: tab.title, path: "" };
      r = await CZ.api.newChat(project);  // a new tab has no chat id yet, so Windows Terminal starts a new chat too
    }
    if (r && r.message) CZ.toast(r.message);
  }

  // ----- showing -----

  function has(sid) { return tabs.has(sid); }

  function projectOf(sid) {
    const tab = tabs.get(sid);
    return tab ? tab.projectKey : null;
  }

  function show(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    const changed = active !== sid;
    active = sid;
    reportFocus(sid);
    $("termwrap").hidden = false;
    $("shell").classList.add("term-mode");
    $("shell").classList.toggle("rail-show", !!railOpen[sid]);
    for (const t of tabs.values()) t.pane.hidden = t.sid !== sid;
    if (!tab.preview && !tab.opened) {
      tab.term.open(tab.holder);
      tab.opened = true;
    }
    if (!tab.preview) {
      requestAnimationFrame(() => {
        sendResize(tab, false);
        if (changed) tab.term.focus();
      });
    }
  }

  // The tab in front is not toasted by the alerts; the app learns which one it is here.
  function reportFocus(sid) {
    try { if (window.pywebview && window.pywebview.api) window.pywebview.api.term_focus(sid || null); }
    catch (e) { /* not in the app */ }
  }

  function hide() {
    active = null;
    reportFocus(null);
    $("termwrap").hidden = true;
    $("shell").classList.remove("term-mode", "rail-show");
    for (const t of tabs.values()) t.pane.hidden = true;
  }

  function tooltip(tab) {
    return tab.attached
      ? "Closing this tab detaches. The Claude session keeps running in the background."
      : "Closing this tab ends the Claude session.";
  }

  function renderTabs() {
    const onTerminal = CZ.getView().startsWith("term:");
    const items = order.map((sid) => tabs.get(sid)).map((t) => `
      <div class="tab" role="tab" aria-selected="${t.sid === active}" style="--c:${t.color}">
        <button class="tab-main" type="button" data-tab-go="${t.sid}" title="${esc(tooltip(t))}">
          <span class="dot"></span><span class="tt">${esc(t.title)}${t.ended ? " · ended" : ""}</span></button>
        ${t.preview ? "" : `<button class="tab-btn pop" type="button" data-pop="${t.sid}" title="Open this chat in Windows Terminal" aria-label="Pop out"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-external"/></svg></button>`}
        <button class="tab-btn" type="button" data-close-tab="${t.sid}" aria-label="Close ${esc(t.title)}" title="${esc(tooltip(t))}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-x"/></svg></button>
      </div>`).join("");
    $("tabs").innerHTML =
      `<button class="tab home" type="button" data-view="home" role="tab" aria-selected="${!onTerminal}">Home</button>` +
      items +
      (active ? `<button class="btn ghost sm tab-rail" type="button" data-rail-show><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-sliders"/></svg>Projects</button>` : "");
  }

  // ----- events -----

  $("tabs").addEventListener("click", (e) => {
    const go = e.target.closest("[data-tab-go]");
    if (go) { CZ.setView(`term:${go.dataset.tabGo}`); CZ.render(); return; }
    const pop = e.target.closest("[data-pop]");
    if (pop) { popOut(pop.dataset.pop); return; }
    const x = e.target.closest("[data-close-tab]");
    if (x) { close(x.dataset.closeTab); return; }
    if (e.target.closest("[data-rail-show]") && active) {
      railOpen[active] = !$("shell").classList.contains("rail-show");
      saveRail();
      $("shell").classList.toggle("rail-show", railOpen[active]);
      scheduleResize();
    }
  });

  $("termwrap").addEventListener("click", (e) => {
    const c = e.target.closest("[data-term-close]");
    if (c) { close(c.dataset.termClose); return; }
    const r = e.target.closest("[data-term-reopen]");
    if (r) reopen(r.dataset.termReopen);
  });

  // Keys typed in a terminal belong to the terminal: the page's own key handlers never see them.
  $("termwrap").addEventListener("keydown", (e) => e.stopPropagation());

  if (window.ResizeObserver) {
    new ResizeObserver(scheduleResize).observe($("termwrap"));
  }

  CZ.term = { open, close, reopen, popOut, has, show, hide, renderTabs, projectOf, tabFor };
})();
