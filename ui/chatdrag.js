/* Drag a chat onto a project in the rail to move it there. Sources are the chat rows (the rail's, from railchats.js, and the
   list rows from app.js chatRow): both carry draggable="true" and data-dragchat. Targets are the project rows in the rail's
   tree (not the Archived section, "All chats" or the other links). A drop runs the same path as the chat's ⋯ → Move…, so the
   question about moving its history and the toasts are the same. This uses HTML5 drag and drop, like railorder.js; it tells
   the two apart by dragId, which only a chat drag sets (railorder acts only while its own dragKey is set). Tab dragging in
   termorder.js uses pointer events and never starts a drag of this kind. The browser starts a drag only after the pointer
   has moved a little and sends no click after one, so clicking a row still opens the chat. Escape cancels a drag natively;
   dragend clears the highlight either way. Loaded after railchats.js. */
(() => {
  const CZ = window.CZ;
  const rail = CZ.$("rail");
  let dragId = null;

  const chatOf = (id) => CZ.getData().chats.find((c) => c.id === id);
  // The tree row under the pointer when it is a project the chat could move to; null for the chat's own project.
  function targetOf(e) {
    const c = dragId && chatOf(dragId);
    const btn = c && e.target.closest && e.target.closest(".rail-scroll .trow > .ritem[data-view]");
    const p = btn && !btn.hasAttribute("data-railmore") && CZ.tree.byKey(btn.dataset.view);
    return p && !p.hidden && p.key !== c.project ? { p, row: btn.parentElement } : null;
  }
  function mark(row) {
    rail.querySelectorAll(".chat-drop").forEach((el) => { if (el !== row) el.classList.remove("chat-drop"); });
    if (row) row.classList.add("chat-drop");
  }

  document.addEventListener("dragstart", (e) => {
    const src = e.target.closest && e.target.closest("[data-dragchat]");
    dragId = src ? src.dataset.dragchat : null;
    if (!src) return;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragId);  // some engines need data to start a drag
  });
  rail.addEventListener("dragover", (e) => {
    if (!dragId) return;
    const t = targetOf(e);
    if (t) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }
    else e.dataTransfer.dropEffect = "none";
    mark(t && t.row);
  });
  rail.addEventListener("dragleave", (e) => { if (!e.relatedTarget || !rail.contains(e.relatedTarget)) mark(null); });
  rail.addEventListener("drop", (e) => {
    const t = targetOf(e), c = dragId && chatOf(dragId);
    mark(null);
    dragId = null;
    if (!t || !c) return;
    e.preventDefault();
    const p = t.p;
    CZ.chats.moveTo(c, p, () => CZ.run(CZ.api.move(c, p)).then(CZ.render));  // as ⋯ → Move… (app.js moveChat)
  });
  document.addEventListener("dragend", () => { dragId = null; mark(null); });  // also after Escape
})();
