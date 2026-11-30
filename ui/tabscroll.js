/* Reaching tabs that overflow the title bar: the mouse wheel scrolls the strip sideways, edge arrows appear when tabs are
   hidden on that side, and an "All tabs" button (a chevron and a count) lists every open tab. Everything reads the strip
   itself (#tabs), so it follows tabs being added, closed or reordered. Switching uses the same path as a tab click. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const bar = $("tabs"), left = $("tabs-left"), right = $("tabs-right"), all = $("tabs-all"), menu = $("tabmenu");
  const EDGE = 1;  // px of slack for fractional scroll positions

  const chatTabs = () => [...bar.querySelectorAll(".tab[data-sid]")];

  function update() {
    const overflow = bar.scrollWidth > bar.clientWidth + EDGE;
    // While tabs overflow both arrows keep their room (visibility, not display), so the strip never changes width as the
    // arrows come and go and a tab just scrolled into view stays in view. A visibility:hidden button is out of the tab order.
    left.hidden = right.hidden = !overflow;
    left.classList.toggle("off", bar.scrollLeft <= EDGE);
    right.classList.toggle("off", bar.scrollLeft + bar.clientWidth >= bar.scrollWidth - EDGE);
    const n = chatTabs().length;
    all.hidden = !overflow || n === 0;
    if ($("tabs-count").textContent !== String(n)) {
      $("tabs-count").textContent = String(n);
      all.setAttribute("aria-label", `All open tabs (${n})`);
      all.title = `All open tabs (${n})`;
    }
    // An arrow that goes dim while it has focus hands the focus on, so it is never left on <body>.
    const a = document.activeElement;
    if ((a === left || a === right) && (a.hidden || a.classList.contains("off"))) {
      const other = a === left ? right : left;
      const next = !other.hidden && !other.classList.contains("off") ? other : !all.hidden ? all : bar.querySelector("[data-tab-go], [data-view]");
      if (next) next.focus({ preventScroll: true });
    }
    if (menu.hidden) return;
    if (all.hidden) closeMenu(menu.contains(document.activeElement)); else renderMenu();
  }

  // The strip's width under the pinned Home and panel toggle, which tabs scroll beneath (as term.js revealActive counts it).
  function visibleWidth() {
    const b = bar.getBoundingClientRect();
    let pinned = b.left;
    for (const p of bar.querySelectorAll(".tab.home, .rail-toggle")) pinned = Math.max(pinned, p.getBoundingClientRect().right);
    return Math.max(40, b.right - pinned);
  }
  function scrollBySide(dir) { bar.scrollBy({ left: dir * Math.round(visibleWidth() * 0.9), behavior: "smooth" }); }
  left.addEventListener("click", () => scrollBySide(-1));
  right.addEventListener("click", () => scrollBySide(1));

  // A vertical wheel turn scrolls the strip sideways; sideways deltas (trackpads, tilt wheels) already do.
  bar.addEventListener("wheel", (e) => {
    if (e.ctrlKey || bar.scrollWidth <= bar.clientWidth + EDGE || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    e.preventDefault();
    bar.scrollLeft += e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * bar.clientWidth : e.deltaY;
  }, { passive: false });

  bar.addEventListener("scroll", update, { passive: true });
  if (window.ResizeObserver) new ResizeObserver(update).observe(bar);
  window.addEventListener("resize", update);
  if (window.MutationObserver) new MutationObserver(update).observe(bar, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["aria-selected"] });

  // ----- the all-tabs list -----
  const items = () => [...menu.querySelectorAll(".ritem")];

  // Draws the list from the strip's tabs. Redrawn whenever the strip changes while the list is open (a tab switched by
  // Ctrl+Tab, closed, added or retitled); focus stays on the same tab's item, else moves to the one in front.
  let drawn = "";
  function renderMenu() {
    const esc = CZ.esc;
    const html = chatTabs().map((t) => {
      const cur = t.getAttribute("aria-selected") === "true";
      return `<button class="ritem" type="button" role="menuitem" data-go="${esc(t.dataset.sid)}" style="--c:${esc(t.style.getPropertyValue("--c"))}"${cur ? ' aria-current="true"' : ""}><span class="dot"></span><span class="nm">${esc(t.querySelector(".tt").textContent.trim())}</span></button>`;
    }).join("");
    if (html === drawn) return null;
    drawn = html;
    const had = menu.contains(document.activeElement), keep = had ? document.activeElement.dataset.go : "";
    menu.innerHTML = html;
    const mine = (keep && menu.querySelector(`[data-go="${CSS.escape(keep)}"]`)) || menu.querySelector("[aria-current]") || items()[0];
    if (had && mine) mine.focus({ preventScroll: true });
    return mine;
  }

  function openMenu() {
    drawn = "";
    const first = renderMenu();
    menu.hidden = false;
    all.setAttribute("aria-expanded", "true");
    const r = all.getBoundingClientRect();
    menu.style.top = Math.min(r.bottom + 6, innerHeight - menu.offsetHeight - 10) + "px";
    menu.style.left = Math.max(10, Math.min(r.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 10)) + "px";
    if (first) first.focus();
  }

  function closeMenu(refocus) {
    menu.hidden = true;
    all.setAttribute("aria-expanded", "false");
    drawn = "";
    const back = all.hidden ? bar.querySelector("[data-tab-go], [data-view]") : all;
    if (refocus && back) back.focus({ preventScroll: true });
  }

  all.addEventListener("click", () => { if (menu.hidden) openMenu(); else closeMenu(true); });

  menu.addEventListener("click", (e) => {
    const b = e.target.closest("[data-go]");
    if (!b) return;
    closeMenu(true);
    CZ.setView(`term:${b.dataset.go}`); CZ.render();
    CZ.term.revealActive();
  });

  menu.addEventListener("keydown", (e) => {
    const list = items(), i = list.indexOf(document.activeElement);
    const to = !list.length ? -1 : e.key === "ArrowDown" ? (i + 1) % list.length : e.key === "ArrowUp" ? (i < 0 ? list.length - 1 : (i - 1 + list.length) % list.length)
      : e.key === "Home" ? 0 : e.key === "End" ? list.length - 1 : -1;
    if (to >= 0) { e.preventDefault(); list[to].focus(); return; }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
    else if (e.key === "Tab") closeMenu(false);
  });

  // composedPath() is fixed when the click starts, so this still counts a click on an item that rebuilt the menu.
  document.addEventListener("click", (e) => {
    if (menu.hidden) return;
    const path = e.composedPath();
    if (!path.includes(menu) && !path.includes(all)) closeMenu(false);
  });
  window.addEventListener("resize", () => { if (!menu.hidden) closeMenu(false); });

  update();
})();
