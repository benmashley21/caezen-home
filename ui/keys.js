/* Keyboard for Caezen Home: Ctrl+K search, Ctrl+N new chat (the project on screen, or Misc), Ctrl+, opens Settings (Escape goes back), Ctrl+W closes the open
   terminal tab, F5 refreshes, arrow keys move between chat rows and Enter opens one. Escape closes menus. */
(() => {
  const $ = (id) => document.getElementById(id);
  document.addEventListener("keydown", (e) => {
    const view = CZ.getView();
    if (e.key === "Escape") {
      const popover = !$("menu").hidden || ($("upop") && !$("upop").hidden); // one Escape closes it and nothing else
      $("menu").hidden = true;
      if (e.target === $("q")) $("q").blur(); // folds the narrow-window search overlay / scope dropdown
      else if (view === "settings" && !popover && CZ.settings.escape(e)) e.preventDefault(); // back to where you were
      return;
    }
    if (e.key === "F5") { e.preventDefault(); CZ.load(true); CZ.usage.refresh(); return; }
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    if (mod && k === ",") { e.preventDefault(); CZ.settings.open(); return; }
    if (mod && k === "k") { e.preventDefault(); $("q").focus(); $("q").select(); return; }
    if (mod && k === "n") { e.preventDefault(); if (!document.querySelector("dialog[open]")) CZ.newChatFromHere($("newchat")); return; }
    if (mod && k === "w" && view.startsWith("term:")) {
      e.preventDefault();
      const close = document.querySelector(`[data-close-tab="${view.slice(5)}"]`);
      if (close) close.click();
      return;
    }
    const rowEl = e.target.closest && e.target.closest(".row[data-openrow]");
    if (!rowEl) return;
    if (e.key === "Enter") {
      if (e.target !== rowEl && e.target.closest("button, a, input, select, textarea")) return;  // a button inside the row (its ⋯ menu) keeps its own Enter
      const c = CZ.getData().chats.find((x) => x.id === rowEl.dataset.openrow);
      if (c) CZ.openChat(c);
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const rows = [...document.querySelectorAll(".row[data-openrow]")];
      const at = rows.indexOf(rowEl) + (e.key === "ArrowDown" ? 1 : -1);
      if (rows[at]) { rows[at].focus(); e.preventDefault(); }
    }
  });
})();
