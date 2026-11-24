/* Keys for the in-app chat tabs: Ctrl+Tab / Ctrl+Shift+Tab step through them (wrapping, Home not included), Ctrl+1…8 jump to
   the Nth, Ctrl+9 to the last, F2 renames the chat in front. A capture listener on document, because term.js stops keys typed
   in a terminal from reaching the page, and xterm would otherwise send them on to Claude. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;

  const typing = (t) => !!(t && t.closest && t.closest("input, textarea, select, [contenteditable]") && !t.closest(".xterm"));

  // The shortcut, as {go: sid} / {rename: true}, or null for any other key. Pure: `sids` is the tab bar order, `front` the sid in front.
  function pick(e, sids, front) {
    if (e.altKey || e.metaKey) return null;
    if (e.key === "F2" && !e.ctrlKey && !e.shiftKey) return { rename: true };
    if (!e.ctrlKey || !sids.length) return null;
    if (e.key === "Tab") {
      const i = sids.indexOf(front);
      if (i < 0) return { go: e.shiftKey ? sids[sids.length - 1] : sids[0] };
      return { go: sids[(i + (e.shiftKey ? -1 : 1) + sids.length) % sids.length] };
    }
    if (e.shiftKey || !/^[1-9]$/.test(e.key)) return null;
    const n = +e.key;
    return { go: n === 9 ? sids[sids.length - 1] : sids[n - 1] };  // Ctrl+3 with two tabs open does nothing
  }

  async function renameFront(sid) {
    const t = CZ.term;
    const c = sid && CZ.getData().chats.find((x) => x.id === t.chatOf(sid));
    if (!c) { CZ.toast("Send a message first, then rename"); return; }
    await CZ.chats.rename(c);
  }

  document.addEventListener("keydown", (e) => {
    const view = CZ.getView();
    const front = view.startsWith("term:") ? view.slice(5) : null;
    const sids = CZ.term ? CZ.term.order() : [];
    const hit = pick(e, sids, front);
    if (!hit || (hit.go === undefined && !hit.rename)) return;
    if (document.querySelector("dialog[open]")) return;
    if (e.key !== "Tab" && typing(e.target)) return;
    if (hit.rename && !front) return;
    e.preventDefault();
    e.stopPropagation();
    if (hit.rename) { renameFront(front); return; }
    if (hit.go && hit.go !== front) { CZ.setView(`term:${hit.go}`); CZ.render(); }
  }, true);

  CZ.tabKeys = { pick };
})();
