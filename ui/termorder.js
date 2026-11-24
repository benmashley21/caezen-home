/* Reordering the in-app terminal tabs (used by term.js, loaded after this file): the pure helpers, Ctrl+Shift+arrow moves
   and dragging a tab with the mouse. term.js hands install() its tab state; it gets back moveTab and afterRender. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const cssEsc = (v) => (typeof CSS !== "undefined" && CSS.escape ? CSS.escape(v) : v);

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

  // host: { tabs (session id -> tab), order() the session ids in tab order, reorder(next) takes a new order, renderTabs(),
  // notify() tells reopen.js }.
  function install(host) {
    // Keyboard: Ctrl+Shift+Left / Right on a chat tab's main button moves it one place.
    const live = document.createElement("div");
    live.setAttribute("aria-live", "polite");
    live.setAttribute("role", "status");
    live.style.cssText = "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap";
    $("tabs").parentNode.appendChild(live);

    function moveTab(sid, toIndex) {
      const order = host.order();
      const next = moveInOrder(order, sid, toIndex);
      if (next.join() === order.join()) return false;
      host.reorder(next);
      host.renderTabs();
      host.notify();
      return true;
    }

    $("tabs").addEventListener("keydown", (e) => {
      const go = e.target.closest && e.target.closest("[data-tab-go]");
      if (!go || !e.ctrlKey || !e.shiftKey || e.altKey || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
      e.preventDefault();
      const sid = go.dataset.tabGo;
      const i = host.order().indexOf(sid);
      if (i < 0) return;
      const moved = moveTab(sid, i + (e.key === "ArrowLeft" ? -1 : 1));
      const again = $("tabs").querySelector(`[data-tab-go="${sid}"]`);
      if (again) again.focus();
      live.textContent = "";  // a repeat of the same text is not announced otherwise
      if (!moved) return;     // already first or last: nothing moved, nothing to announce
      setTimeout(() => { if (host.tabs.has(sid)) live.textContent = `${host.tabs.get(sid).title} moved to position ${host.order().indexOf(sid) + 1} of ${host.order().length}`; }, 30);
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


    // The bar was rebuilt (renderTabs): a drag in progress carries over to the new element.
    function afterRender() {
      if (!drag) return;
      const el = $("tabs").querySelector(`.tab[data-sid="${cssEsc(drag.sid)}"]`);
      if (!el) endDrag(false);
      else { drag.el = el; if (drag.moving) { el.classList.add("dragging"); markDrop(); } }
    }

    return { moveTab, afterRender };
  }

  CZ.termOrder = { moveInOrder, dropIndex, cssEsc, install };
})();
