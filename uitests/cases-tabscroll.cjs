/* UI cases for scrolling an overflowing tab strip (ui/tabscroll.js): wheel, edge arrows and the All tabs list. */
const { ok, same } = require("./case-helpers.cjs");

const titles = (n) => Array.from({ length: n }, (_, i) => "Chat number " + (i + 1));

const state = (page) => page.evaluate(() => {
  const vis = (id) => { const e = document.getElementById(id); return e.offsetParent !== null && getComputedStyle(e).visibility === "visible"; };
  const bar = document.getElementById("tabs");
  return { left: vis("tabs-left"), right: vis("tabs-right"), all: vis("tabs-all"), x: Math.round(bar.scrollLeft),
    label: document.getElementById("tabs-all").getAttribute("aria-label"), count: document.getElementById("tabs-count").textContent };
});
const toLeftEnd = async (page) => {
  await page.evaluate(() => { document.getElementById("tabs").scrollLeft = 0; });
  await page.waitForFunction(() => document.getElementById("tabs").scrollLeft === 0 && document.getElementById("tabs-left").classList.contains("off"));
};
// Opens the page in preview mode with n placeholder tabs at the given window width.
const open = async (page, url, n, width) => {
  await page.setViewportSize({ width: width || 1280, height: 700 });
  await page.addInitScript((t) => { window.CAEZEN_SNAPSHOT.preview_tabs = t.map((title) => ({ title })); }, titles(n));
  await page.goto(url);
  await page.waitForSelector(".tab[data-sid]");
};

module.exports = [
  { name: "tab scroll: with few tabs the arrows and the All tabs button stay hidden", async run({ page, url }) {
    await open(page, url, 2, 1280);
    same(await state(page), { left: false, right: false, all: false, x: 0, label: "All open tabs (2)", count: "2" }, "controls with 2 tabs");
  } },
  { name: "tab scroll: the right arrow shows when tabs overflow, scrolls the strip, and the left arrow follows", async run({ page, url }) {
    await open(page, url, 9);
    await toLeftEnd(page);
    const s = await state(page);
    ok(s.right && !s.left && s.all, "expected only the right arrow and the list button, got " + JSON.stringify(s));
    ok(await page.getAttribute("#tabs-right", "aria-label") === "Scroll tabs right" && await page.getAttribute("#tabs-left", "aria-label") === "Scroll tabs left", "arrow labels");
    await page.click("#tabs-right");
    await page.waitForFunction(() => document.getElementById("tabs").scrollLeft > 50 && !document.getElementById("tabs-left").classList.contains("off"));
    // to the far end: the right arrow goes, and the last tab's close button is reachable (the arrows sit beside the strip, not over it)
    await page.evaluate(() => { document.getElementById("tabs").scrollLeft = 1e6; });
    await page.waitForFunction(() => document.getElementById("tabs-right").classList.contains("off"));
    const hit = await page.evaluate(() => {
      const x = [...document.querySelectorAll("[data-close-tab]")].pop();
      const r = x.getBoundingClientRect();
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return { inside: x.contains(top), within: r.right <= document.getElementById("tabs").getBoundingClientRect().right + 1 };
    });
    ok(hit.inside && hit.within, "last tab's close button not clickable: " + JSON.stringify(hit));
    await page.click("#tabs-left");
    await page.waitForFunction(() => !document.getElementById("tabs-right").classList.contains("off"));
  } },
  { name: "tab scroll: a vertical mouse wheel over the strip scrolls it sideways", async run({ page, url }) {
    await open(page, url, 9);
    await toLeftEnd(page);
    const b = await page.evaluate(() => { const r = document.getElementById("tabs").getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
    await page.mouse.move(b.x, b.y);
    await page.mouse.wheel(0, 150);
    await page.waitForFunction(() => document.getElementById("tabs").scrollLeft > 20);
    await page.mouse.wheel(0, -1000);
    await page.waitForFunction(() => document.getElementById("tabs").scrollLeft === 0);
  } },
  { name: "tab scroll: the All tabs list counts the tabs, lists them in order, and picking one brings it fully into view", async run({ page, url }) {
    await open(page, url, 9);
    await page.locator("[data-tab-go]").last().click();  // preview tabs start with Home in front
    await toLeftEnd(page);
    same(await state(page), { left: false, right: true, all: true, x: 0, label: "All open tabs (9)", count: "9" }, "list button");
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    same(await page.$$eval("#tabmenu .ritem .nm", (e) => e.map((x) => x.textContent.trim())), titles(9), "list in strip order");
    same(await page.$$eval("#tabmenu [aria-current]", (e) => e.map((x) => x.textContent.trim())), ["Chat number 9"], "the active tab is marked");
    same(await page.getAttribute("#tabs-all", "aria-expanded"), "true", "aria-expanded");
    // arrow keys move through the list
    ok(await page.evaluate(() => document.activeElement.textContent.trim()) === "Chat number 9", "focus starts on the active tab");
    await page.keyboard.press("ArrowUp");
    ok(await page.evaluate(() => document.activeElement.textContent.trim()) === "Chat number 8", "ArrowUp moves up");
    await page.keyboard.press("Home");
    ok(await page.evaluate(() => document.activeElement.textContent.trim()) === "Chat number 1", "Home goes to the first");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.getElementById("tabmenu").hidden);
    same(await page.$$eval('#tabs .tab[aria-selected="true"] .tt', (e) => e.map((x) => x.textContent.trim())), ["Chat number 1"], "the picked tab is in front");
    await page.waitForTimeout(300);
    const m = await page.evaluate(() => {
      const b = document.getElementById("tabs").getBoundingClientRect(), r = document.querySelector('.tab[data-sid][aria-selected="true"]').getBoundingClientRect();
      const pinned = [...document.querySelectorAll("#tabs-pinned .tab.home, #tabs-pinned .rail-toggle")].reduce((x, e) => Math.max(x, e.getBoundingClientRect().right), 0);
      return { left: r.left, right: r.right, pinned, barRight: b.right, sl: document.getElementById("tabs").scrollLeft };
    });
    ok(m.left >= m.pinned - 1 && m.right <= m.barRight + 1, "picked tab not fully visible: " + JSON.stringify(m));
    // a tab far from the front: pick the last one with the mouse
    await page.click("#tabs-all");
    await page.locator("#tabmenu .ritem", { hasText: "Chat number 9" }).click();
    await page.waitForFunction(() => {
      const b = document.getElementById("tabs").getBoundingClientRect(), r = document.querySelector('.tab[data-sid][aria-selected="true"]').getBoundingClientRect();
      return document.querySelector('.tab[data-sid][aria-selected="true"] .tt').textContent.trim() === "Chat number 9" && r.right <= b.right + 1;
    });
  } },
  { name: "tab scroll: Escape closes the All tabs list and returns focus to its button; a click outside closes it too", async run({ page, url }) {
    await open(page, url, 9);
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.getElementById("tabmenu").hidden);
    ok(await page.evaluate(() => document.activeElement.id) === "tabs-all", "focus did not return to the list button");
    same(await page.getAttribute("#tabs-all", "aria-expanded"), "false", "aria-expanded after Escape");
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    await page.mouse.click(5, 650);
    await page.waitForFunction(() => document.getElementById("tabmenu").hidden);
  } },
  { name: "tab scroll: at the 760px minimum width the title bar still does not overflow with 12 tabs", async run({ page, url }) {
    await open(page, url, 12, 760);
    await toLeftEnd(page);
    const m = await page.evaluate(() => { const b = document.querySelector(".bar"); return { sw: b.scrollWidth, cw: b.clientWidth, all: !document.getElementById("tabs-all").hidden }; });
    ok(m.all && m.sw <= m.cw, "title bar overflows: " + JSON.stringify(m));
  } },
  { name: "tab scroll: the open list follows the tab in front (Ctrl+Tab) and never shows the old one as current", async run({ page, url }) {
    await open(page, url, 9);
    await page.locator("[data-tab-go]").nth(3).click();
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    same(await page.$$eval("#tabmenu [aria-current]", (e) => e.map((x) => x.textContent.trim())), ["Chat number 4"], "current before");
    await page.keyboard.press("Control+Tab");
    await page.waitForFunction(() => [...document.querySelectorAll("#tabmenu [aria-current]")].map((x) => x.textContent.trim()).join() === "Chat number 5");
    ok(await page.evaluate(() => document.getElementById("tabmenu").contains(document.activeElement)), "focus left the open list");
  } },
  { name: "tab scroll: a tab closed while the list is open disappears from it, and the count follows", async run({ page, url }) {
    await open(page, url, 9);
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    await page.evaluate(() => CZ.term.close(CZ.term.order()[2]));
    await page.waitForFunction(() => document.querySelectorAll("#tabmenu .ritem").length === 8);
    ok(!(await page.$$eval("#tabmenu .nm", (e) => e.map((x) => x.textContent.trim()))).includes("Chat number 3"), "closed tab still listed");
    same(await page.textContent("#tabs-count"), "8", "count");
    ok(await page.evaluate(() => document.getElementById("tabmenu").contains(document.activeElement)), "focus left the open list");
  } },
  { name: "tab scroll: focus on an arrow that reaches the end moves to a usable control, not the page", async run({ page, url }) {
    await open(page, url, 9);
    await toLeftEnd(page);
    await page.focus("#tabs-right");
    for (let i = 0; i < 30 && !(await page.evaluate(() => document.getElementById("tabs-right").classList.contains("off"))); i++) {
      await page.keyboard.press("Enter");
      await page.waitForTimeout(250);
    }
    ok(await page.evaluate(() => document.getElementById("tabs-right").classList.contains("off")), "never reached the end");
    const a = await page.evaluate(() => { const e = document.activeElement; return { id: e.id, body: e === document.body, vis: getComputedStyle(e).visibility }; });
    ok(!a.body && a.vis === "visible" && (a.id === "tabs-left" || a.id === "tabs-all"), "focus lost: " + JSON.stringify(a));
  } },
  { name: "tab scroll: picking the tab already in front, scrolled out of view, brings it fully into view", async run({ page, url }) {
    await open(page, url, 9);
    await page.locator("[data-tab-go]").last().click();
    await toLeftEnd(page);
    await page.click("#tabs-all");
    await page.locator("#tabmenu .ritem", { hasText: "Chat number 9" }).click();
    await page.waitForTimeout(300);
    const r = await page.evaluate(() => {
      const b = document.getElementById("tabs").getBoundingClientRect(), t = document.querySelector('.tab[data-sid][aria-selected="true"]').getBoundingClientRect();
      return { right: t.right, barRight: b.right };
    });
    ok(r.right <= r.barRight + 1, "tab still out of view: " + JSON.stringify(r));
  } },
  { name: "tab scroll: at 760px with 12 tabs Home and the panel toggle stay visible and the strip fits a whole tab", async run({ page, url }) {
    await open(page, url, 12, 760);
    await toLeftEnd(page);
    const m = await page.evaluate(() => {
      const b = document.getElementById("tabs").getBoundingClientRect();
      const hit = (el) => { const r = el.getBoundingClientRect(); const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return r.width > 0 && el.contains(t); };
      const pinned = Math.max(...[...document.querySelectorAll("#tabs-pinned .tab.home, #tabs-pinned .rail-toggle")].map((e) => e.getBoundingClientRect().right));
      const tab = document.querySelector(".tab[data-sid]").getBoundingClientRect();
      return { home: hit(document.querySelector(".tab.home")), toggle: hit(document.querySelector(".rail-toggle")), room: b.width, tab: tab.width };
    });
    ok(m.home && m.toggle && m.room >= m.tab, "strip too cramped: " + JSON.stringify(m));
  } },
  { name: "tab scroll: in the dark theme the controls and the list still work", async run({ page, url }) {
    await open(page, url, 9);
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
    await toLeftEnd(page);
    same((await state(page)).all, true, "list button shown");
    await page.click("#tabs-all");
    await page.waitForFunction(() => !document.getElementById("tabmenu").hidden);
    same(await page.$$eval("#tabmenu .ritem", (e) => e.length), 9, "items");
  } },
];
