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
  let moves = 0;           // how many times the tab order was changed by moving a tab (reopen.js leaves a moved order alone)
  let lastChat = null;     // chat id of the chat tab last in front, kept when the view goes Home (for reopen.js)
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

  // reopen.js remembers the open chat tabs: it is told whenever they change (opened, closed, moved, ended, brought to front).
  // kind "open" or "close": a chat opened or closed on purpose. Anything else (switching, moving, ending) is a lesser change.
  const notifyChange = (kind) => { if (CZ.reopen) CZ.reopen.changed(kind); };

  // What is worth reopening next start: chat tabs in order (not new chats without an id, or previews). An ended tab stays
  // in the list until the person closes it: a lost connection or a crashed Claude is not a decision to forget the chat.
  // The chat a tab is: its own for a chat tab; for a New chat tab (started with --session-id, so its id is known) once that
  // chat has a transcript and so a row in the data. Until then, or with no id, a new tab is no chat yet.
  const chatExists = (id) => ((CZ.getData() || {}).chats || []).some((c) => c.id === id);
  const chatIdOf = (t) => (t.kind === "chat" ? t.ident : t.kind === "new" && t.chatId && chatExists(t.chatId) ? t.chatId : null);

  function snapshot() {
    const ids = [];
    for (const sid of order) {
      const t = tabs.get(sid);
      const id = t && !t.preview ? chatIdOf(t) : null;
      if (id && !ids.includes(id)) ids.push(id);
    }
    return { ids, active: ids.includes(lastChat) ? lastChat : null };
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
    if (tabs.has(meta.sid)) return tabs.get(meta.sid);  // the same session reported twice (adopted, then answered by term_open)
    const pane = document.createElement("div");
    pane.className = "term-pane";
    pane.hidden = true;
    const tab = { ...meta, pane, term: null, fit: null, ws: null, opened: false, ended: false, closing: false,
      lastSize: meta.size ? `${meta.size.cols}x${meta.size.rows}` : "" };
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
      // An adopted session replays output drawn for the pty's own size, so the terminal starts at that size; the fit
      // on first show then resizes it, which makes Claude repaint.
      const size = meta.size ? { cols: meta.size.cols, rows: meta.size.rows } : {};
      tab.term = new Terminal({ fontFamily: FONT, fontSize: 13, cursorBlink: true, scrollback: 5000, theme: THEME, ...size });
      tab.fit = new FitAddon.FitAddon();
      tab.term.loadAddon(tab.fit);
      tab.term.onData((data) => send(tab, { type: "input", data }));
    }
    $("termwrap").appendChild(pane);
    tabs.set(meta.sid, tab);
    order.push(meta.sid);
    if (!meta.preview) connect(tab);
    if (!meta.adopted) notifyChange("open");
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
    if (lastChat && lastChat === chatIdOf(tab)) lastChat = null;
    notifyChange("close");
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
    for (const tab of tabs.values()) if (!tab.ended && (tab.kind === kind && tab.ident === ident || kind === "chat" && chatIdOf(tab) === ident)) return tab;
    return null;
  }

  async function open(kind, ident, meta) {
    // kind "chat": ident is the chat id. kind "new": ident is the project key; meta.name is the name given to the new chat.
    // meta.background: add the tab without bringing it to the front (reopen.js, restoring several at once).
    if (meta.focusExisting) {
      const existing = tabFor(kind, ident);
      if (existing) { if (!meta.background) { CZ.setView(`term:${existing.sid}`); CZ.render(); } return existing; }
    }
    let r;
    if (CZ.isApp()) {
      r = await window.pywebview.api.term_open(kind, ident, meta.name || "");
    } else {
      previewN += 1;
      r = { ok: true, session_id: `preview-${previewN}`, title: meta.title, attached: false };
    }
    if (!r || !r.ok) { CZ.toast((r && r.message) || "Couldn't open the terminal."); return null; }
    const tab = addTab({
      sid: r.session_id, kind, ident, title: r.title || meta.title, name: CZ.isApp() ? r.name || "" : meta.name || "", chatId: r.chat_id || "", color: meta.color,
      projectKey: meta.projectKey, attached: !!r.attached, preview: !CZ.isApp(),
    });
    if (meta.background) renderTabs();
    else { CZ.setView(`term:${tab.sid}`); CZ.render(); }
    return tab;
  }

  // Puts the chat tabs in the order of `ids` (chat ids); tabs not in it keep their relative order after them.
  function applyOrder(ids) {
    const rank = (sid) => { const t = tabs.get(sid); const i = t ? ids.indexOf(chatIdOf(t)) : -1; return i < 0 ? ids.length : i; };
    order = order.map((sid, i) => [sid, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map((x) => x[0]);
    renderTabs();
  }

  // After a page reload the terminals are still running in the app but the page has no tabs for them. Take each running
  // one back as a tab (the socket replays its output), so it is neither lost nor started a second time.
  // `saved` ({order, active}, from the saved list) puts the tabs back in their old order and active chat.
  async function adopt(saved) {
    if (!CZ.isApp()) return 0;
    let r;
    try { r = await window.pywebview.api.term_list(); } catch (e) { return 0; }
    if (!r || !r.ok) return 0;
    const projects = (CZ.getData() || {}).projects || [];
    const chats = (CZ.getData() || {}).chats || [];
    let n = 0;
    for (const row of r.data || []) {
      if (row.status !== "running" || tabs.has(row.session_id) || (row.kind !== "chat" && row.kind !== "new")) continue;
      const chat = row.kind === "chat" ? chats.find((c) => c.id === row.ident) : null;
      const key = chat ? chat.project : row.kind === "new" ? row.ident : null;
      const proj = projects.find((p) => p.key === key);
      addTab({ sid: row.session_id, kind: row.kind, ident: row.ident, title: row.title, name: row.name || "", chatId: row.chat_id || "", color: proj ? proj.color : "#5b96ad",
        projectKey: key, attached: !!row.attached, preview: false, adopted: true,
        size: row.cols > 0 && row.rows > 0 ? { cols: row.cols, rows: row.rows } : null });
      n += 1;
    }
    if (n && saved && Array.isArray(saved.order)) {
      applyOrder(saved.order);
      if (saved.active && tabFor("chat", saved.active)) lastChat = saved.active;
    }
    if (n) renderTabs();
    return n;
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
    const meta = { title: tab.title, name: tab.name, color: tab.color, projectKey: tab.projectKey };
    const chat = chatIdOf(tab);  // a New chat tab whose chat has begun comes back as that chat, not as another blank one
    const kind = chat ? "chat" : tab.kind, ident = chat || tab.ident;
    const at = order.indexOf(sid);
    discard(sid);
    const before = new Set(order);
    await open(kind, ident, meta);
    const fresh = order.find((id) => !before.has(id));  // none when the open failed
    if (fresh && at >= 0) moveTab(fresh, at);  // the new tab takes the old place
  }

  async function popOut(sid) {
    const tab = tabs.get(sid);
    if (!tab) return;
    let r;
    if (tab.kind === "chat") {
      r = await CZ.api.open({ id: tab.ident, title: tab.title });
    } else {
      const project = CZ.getData().projects.find((p) => p.key === tab.projectKey) || { key: tab.projectKey, name: tab.title, path: "" };
      r = await CZ.api.newChat(project, tab.name);  // a new tab has no chat id yet, so Windows Terminal starts a new chat too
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
    if (changed) { lastChat = chatIdOf(tab); notifyChange(); }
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

  const REORDER_HINT = "Drag to reorder (Ctrl+Shift+← →)";

  // ----- reordering -----
  // Pure helpers. Home is not in `order`, so it can never be moved or be moved past.

  // A copy of `list` with `sid` moved so it ends at index `toIndex` of the result (clamped). Unknown id: unchanged.
  function moveInOrder(list, sid, toIndex) {
    const from = list.indexOf(sid);
    if (from < 0) return list.slice();
    const rest = list.filter((id) => id !== sid);
    rest.splice(Math.max(0, Math.min(rest.length, toIndex)), 0, sid);
    return rest;
  }

  // Where a dragged tab lands among the others: how many of their centres are left of the pointer.
  function dropIndex(centres, x) {
    let n = 0;
    while (n < centres.length && centres[n] < x) n += 1;
    return n;
  }

  const cssEsc = (v) => (typeof CSS !== "undefined" && CSS.escape ? CSS.escape(v) : v);

  // The button inside #tabs that has focus, as [attribute, value], so focus can follow it across a rebuild.
  function focusedInBar() {
    const a = document.activeElement;
    if (!a || !a.dataset || !$("tabs").contains(a)) return null;
    if (a.hasAttribute && a.hasAttribute("data-rail-show")) return ["data-rail-show", ""];
    for (const k of ["tabGo", "pop", "closeTab"]) if (a.dataset[k]) return [k === "tabGo" ? "data-tab-go" : k === "pop" ? "data-pop" : "data-close-tab", a.dataset[k]];
    return null;
  }

  // Scrolls the strip so the active tab is fully visible, and not under the pinned Home and panel toggle at its left end.
  let revealed = null;
  function revealActive() {
    const bar = $("tabs");
    const el = active && bar.querySelector ? bar.querySelector(`.tab[data-sid="${cssEsc(active)}"]`) : null;
    if (!el || !el.getBoundingClientRect) return;
    const b = bar.getBoundingClientRect(), r = el.getBoundingClientRect();
    let pinned = b.left;
    for (const p of bar.querySelectorAll(".tab.home, .rail-toggle")) pinned = Math.max(pinned, p.getBoundingClientRect().right);
    if (r.left < pinned) bar.scrollLeft -= pinned - r.left + 4;
    else if (r.right > b.right) bar.scrollLeft += Math.min(r.right - b.right + 4, r.left - pinned - 4);
  }

  function renderTabs() {
    const focused = focusedInBar();
    const onTerminal = CZ.getView().startsWith("term:");
    const items = order.map((sid) => tabs.get(sid)).map((t) => `
      <div class="tab" role="tab" data-sid="${t.sid}" aria-selected="${t.sid === active}" style="--c:${t.color}">
        <button class="tab-main" type="button" data-tab-go="${t.sid}" title="${esc(`${tooltip(t)}\n${REORDER_HINT}`)}">
          <span class="dot"></span><span class="tt">${esc(t.title)}${t.ended ? " · ended" : ""}</span></button>
        ${t.preview ? "" : `<button class="tab-btn pop" type="button" data-pop="${t.sid}" title="Open this chat in Windows Terminal" aria-label="Pop out"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-external"/></svg></button>`}
        <button class="tab-btn" type="button" data-close-tab="${t.sid}" aria-label="Close ${esc(t.title)}" title="${esc(tooltip(t))}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-x"/></svg></button>
      </div>`).join("");
    // Sidebar toggle straight after Home, in a chat tab only (Home always shows the projects panel). Not a .tab, so it never takes part in drag or reorder.
    let rail = "";
    if (active) {
      const shown = !!railOpen[active], label = shown ? "Hide projects panel" : "Show projects panel";  // aria-label stays fixed; aria-pressed carries the state
      rail = `<button class="rail-toggle" type="button" data-rail-show aria-label="Projects panel" aria-pressed="${shown}" title="${label} (chat list beside the terminal)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-panel"/></svg></button>`;
    }
    $("tabs").innerHTML =
      `<button class="tab home" type="button" data-view="home" role="tab" aria-selected="${!onTerminal}">Home</button>` + rail + items;
    if (focused) { const f = $("tabs").querySelector(`[${focused[0]}="${cssEsc(focused[1])}"]`); if (f) f.focus({ preventScroll: true }); }
    if (active !== revealed) { revealed = active; revealActive(); }  // a newly active tab comes into view; a manual scroll is left alone
    if (drag) {  // the bar was rebuilt under a drag: carry the drag onto the new element
      const el = $("tabs").querySelector(`.tab[data-sid="${cssEsc(drag.sid)}"]`);
      if (!el) endDrag(false);
      else { drag.el = el; if (drag.moving) { el.classList.add("dragging"); markDrop(); } }
    }
  }

  // ----- events -----

  $("tabs").addEventListener("click", (e) => {
    const go = e.target.closest("[data-tab-go]");
    if (go) {
      CZ.setView(`term:${go.dataset.tabGo}`); CZ.render();
      const again = $("tabs").querySelector(`[data-tab-go="${cssEsc(go.dataset.tabGo)}"]`);  // the bar was rebuilt: keep keyboard focus on this tab
      if (again && document.activeElement !== again) again.focus();
      return;
    }
    const pop = e.target.closest("[data-pop]");
    if (pop) { popOut(pop.dataset.pop); return; }
    const x = e.target.closest("[data-close-tab]");
    if (x) { close(x.dataset.closeTab); return; }
    if (e.target.closest("[data-rail-show]") && active) {
      railOpen[active] = !$("shell").classList.contains("rail-show");
      saveRail();
      $("shell").classList.toggle("rail-show", railOpen[active]);
      renderTabs();
      scheduleResize();
    }
  });

  // Keyboard: Ctrl+Shift+Left / Right on a chat tab's main button moves it one place.
  const live = document.createElement("div");
  live.setAttribute("aria-live", "polite");
  live.setAttribute("role", "status");
  live.style.cssText = "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap";
  $("tabs").parentNode.appendChild(live);

  function moveTab(sid, toIndex) {
    const next = moveInOrder(order, sid, toIndex);
    if (next.join() === order.join()) return false;
    order = next;
    moves += 1;
    renderTabs();
    notifyChange();
    return true;
  }

  $("tabs").addEventListener("keydown", (e) => {
    const go = e.target.closest && e.target.closest("[data-tab-go]");
    if (!go || !e.ctrlKey || !e.shiftKey || e.altKey || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    e.preventDefault();
    const sid = go.dataset.tabGo;
    const i = order.indexOf(sid);
    if (i < 0) return;
    const moved = moveTab(sid, i + (e.key === "ArrowLeft" ? -1 : 1));
    const again = $("tabs").querySelector(`[data-tab-go="${sid}"]`);
    if (again) again.focus();
    live.textContent = "";  // a repeat of the same text is not announced otherwise
    if (!moved) return;     // already first or last: nothing moved, nothing to announce
    setTimeout(() => { if (tabs.has(sid)) live.textContent = `${tabs.get(sid).title} moved to position ${order.indexOf(sid) + 1} of ${order.length}`; }, 30);
  });

  // Mouse: pointer events rather than HTML5 drag and drop. The tab holds buttons, which drag poorly, and pointer
  // events give a click threshold, edge auto-scroll and a cancel on Escape or leaving the bar, all in plain code.
  const DRAG_PX = 5;
  const STICKY_PX = 100;  // Home and the panel toggle stay pinned over the strip's left end: auto-scroll starts beyond them
  let drag = null;

  function dragCentres() {
    return [...$("tabs").querySelectorAll(".tab[data-sid]")]
      .filter((t) => t.dataset.sid !== drag.sid)
      .map((t) => { const r = t.getBoundingClientRect(); return { sid: t.dataset.sid, el: t, mid: r.left + r.width / 2 }; });
  }

  function markDrop() {
    for (const t of $("tabs").querySelectorAll(".drop-before, .drop-after")) t.classList.remove("drop-before", "drop-after");
    if (drag.index === null) return;
    const others = dragCentres();
    if (drag.index < others.length) others[drag.index].el.classList.add("drop-before");
    else if (others.length) others[others.length - 1].el.classList.add("drop-after");
  }

  // The click that follows a drag must not switch tabs. It is swallowed only when a pointerup (or its click) can still
  // follow: a release, or Escape with the button still held. It is cleared one task after the next pointerup, and by
  // any pointerdown or keydown, so a cancelled drag, a keyboard activation or a script's click() is never eaten.
  let swallow = false;
  document.addEventListener("click", (e) => { if (swallow) { swallow = false; e.stopPropagation(); e.preventDefault(); } }, true);
  document.addEventListener("pointerdown", () => { swallow = false; }, true);
  document.addEventListener("keydown", () => { swallow = false; }, true);
  document.addEventListener("pointerup", () => { if (swallow) setTimeout(() => { swallow = false; }, 0); });

  function endDrag(commit, arm, fromUp) {
    const d = drag;
    drag = null;
    clearInterval(d.scroller);
    document.removeEventListener("pointermove", onDragMove);
    document.removeEventListener("pointerup", onDragUp);
    document.removeEventListener("pointercancel", onDragCancel);
    document.removeEventListener("keydown", onDragKey, true);
    window.removeEventListener("blur", onBlur);
    for (const t of $("tabs").querySelectorAll(".dragging, .drop-before, .drop-after")) t.classList.remove("dragging", "drop-before", "drop-after");
    if (!d.moving) return;
    if (commit && d.index !== null) moveTab(d.sid, d.index);
    if (!arm) return;
    swallow = true;
    if (fromUp) setTimeout(() => { swallow = false; }, 0);
  }

  function onDragMove(e) {
    if (!drag || e.pointerId !== drag.pid) return;
    if (e.buttons === 0) { endDrag(false); return; }  // the release was missed (focus lost, pointer taken away)
    if (!drag.moving) {
      if (Math.abs(e.clientX - drag.x0) < DRAG_PX) return;
      drag.moving = true;
      drag.el.classList.add("dragging");
    }
    const bar = $("tabs").getBoundingClientRect();
    const outside = e.clientY < bar.top - 30 || e.clientY > bar.bottom + 30;
    drag.index = outside ? null : dropIndex(dragCentres().map((c) => c.mid), e.clientX);
    drag.edge = e.clientX < bar.left + STICKY_PX + 36 ? -12 : e.clientX > bar.right - 36 ? 12 : 0;
    markDrop();
  }

  function onDragUp(e) { if (drag && e.pointerId === drag.pid) endDrag(true, true, true); }
  function onDragCancel(e) { if (drag && e.pointerId === drag.pid) endDrag(false); }
  function onBlur() { if (drag) endDrag(false); }
  function onDragKey(e) { if (e.key === "Escape") { e.stopPropagation(); endDrag(false, true); } }

  $("tabs").addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !e.target.closest) return;
    const main = e.target.closest("[data-tab-go]");
    if (!main || drag) return;
    const el = main.closest(".tab");
    drag = { sid: main.dataset.tabGo, el, pid: e.pointerId, x0: e.clientX, moving: false, index: null, edge: 0 };
    drag.scroller = setInterval(() => { if (drag && drag.moving && drag.edge) { $("tabs").scrollLeft += drag.edge; markDrop(); } }, 16);
    document.addEventListener("pointermove", onDragMove);
    document.addEventListener("pointerup", onDragUp);
    document.addEventListener("pointercancel", onDragCancel);
    document.addEventListener("keydown", onDragKey, true);
    window.addEventListener("blur", onBlur);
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

  // Preview only: window.CAEZEN_SNAPSHOT.preview_tabs = [{title, color}] opens placeholder tabs, to check the tab bar.
  const fake = window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.preview_tabs;
  if (Array.isArray(fake) && !CZ.isApp()) fake.forEach((f, i) => addTab({ sid: `preview-fake-${i + 1}`, kind: "chat", ident: `p${i}`, title: f.title, color: f.color || "#5b96ad", preview: true }));

  // True while a chat started from New chat is running in a tab and has no row in the data yet (its first message comes later).
  const awaitingChat = () => [...tabs.values()].some((t) => t.kind === "new" && !t.ended && !chatIdOf(t));

  // Fresh data may hold the chat of a New chat tab for the first time: from then on the tab counts as that chat (the list to
  // reopen, the open-chat lookups). True when one did.
  function linkNew() {
    let linked = false;
    for (const t of tabs.values()) {
      if (t.kind !== "new" || t.preview || !t.chatId || t.linked || !chatExists(t.chatId)) continue;
      t.linked = linked = true;
      if (active === t.sid) lastChat = t.chatId;
    }
    if (linked) notifyChange();
    return linked;
  }

  CZ.term = { awaitingChat, linkNew, open, close, reopen, popOut, has, show, hide, renderTabs, projectOf, tabFor, snapshot, adopt, applyOrder, moves: () => moves, moveInOrder, dropIndex };
})();
