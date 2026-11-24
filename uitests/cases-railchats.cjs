/* UI behaviour cases for "Show chats in the sidebar" (ui/railchats.js): the Projects menu toggle, the Settings switch,
   each project's own chats under its row (pinned first, then newest, 8 at most), folding, opening, and the live redraw.
   Same shape as cases.cjs. Fixture: Zeta c01 (pinned) c03 (working), c08 archived; Alpha API c04 c11; Alpha Web c05;
   Mid Site c02 (pinned) c06 c10; Misc c07; Old Stuff (archived project) c09. */
const { ok, same, menu, clickItem } = require("./case-helpers.cjs");

const on = async (page) => { await page.click("[data-railmenu]"); await clickItem(page, "Show chats"); await page.waitForSelector("#rail [data-railchat]"); };
// The rail's rows in order: project keys and chat ids ("+more:key" for a +N more row).
const seq = (page) => page.$$eval("#rail .rail-scroll [data-view], #rail .rail-scroll [data-railchat]", (els) =>
  els.filter((e) => !e.matches(".ritem-add, [data-view=home]")).map((e) => (e.dataset.railmore ? `+more:${e.dataset.railmore}` : e.dataset.railchat || e.dataset.view)));
const chatsUnder = (s, key) => { const out = []; for (let i = s.indexOf(key) + 1; i < s.length && /^[cx]\d+$/.test(s[i]); i++) out.push(s[i]); return out; };
const expectIds = (fixture, project) => fixture.chats.filter((c) => c.project === project && !c.archived)
  .sort((a, b) => (b.pinned - a.pinned) || (b.mtime - a.mtime)).map((c) => c.id);
const rowState = (page, id) => page.$eval(`#rail [data-railchat="${id}"]`, (b) => ({
  text: b.querySelector(".nm").textContent.trim(), title: b.title, icon: !!b.querySelector("svg.i"), current: b.getAttribute("aria-current"),
  dot: !b.querySelector(".need-dot").hidden, spin: !!b.querySelector(".spin") }));
const addChats = (page, n, project = "mid-site") => page.evaluate(([count, key]) => {
  const d = JSON.parse(JSON.stringify(CZ.getData()));
  for (let i = 0; i < count; i++) d.chats.push({ id: `x${i}`, title: `Extra chat ${i}`, mtime: d.now - (i + 1) * 1000, msgs: 1, cwd: "C:/Fixture", project: key, pinned: false, archived: false, job: null });
  d.projects.find((p) => p.key === key).total_chats += count;
  CZ.setData(d); CZ.render();
}, [n, project]);
const fakeApp = (page) => page.evaluate(() => {
  window.__poll = null;
  window.pywebview = { api: new Proxy({}, { get: (_, name) => async () => (name === "poll_data" ? window.__poll : null) }) };
});
const pollWith = (page, change) => page.evaluate((src) => {
  const d = JSON.parse(JSON.stringify(CZ.getData()));
  new Function("d", src)(d);
  window.__poll = d;
  CZ.live.pollNow();
}, change.toString().replace(/^[^{]*\{|\}$/g, ""));

const cases = [
  { name: "rail chats: off by default, the Projects menu offers Show chats", async run({ page }) {
    same(await page.locator("#rail [data-railchat]").count(), 0, "chat rows in the rail");
    await page.click("[data-railmenu]");
    same((await menu(page)).items.slice(-1), ["Show chats"], "last Projects menu item");
  } },
  { name: "rail chats: the menu toggle shows and hides them, saves the setting, and Settings reflects it", async run({ page }) {
    await on(page);
    same(await page.evaluate(() => window.CAEZEN_SNAPSHOT.rail_chats), true, "saved through set_setting");
    await page.click("[data-railmenu]");
    same((await menu(page)).items.slice(-1), ["Hide chats"], "menu item while on");
    await page.keyboard.press("Escape");
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="rail_chats"]');
    ok(await page.isChecked('input[data-setting="rail_chats"]'), "the Settings switch is on");
    ok(await page.locator("#rail [data-railchat]").count() > 0, "the rail lost its chats on the Settings page");
    await page.uncheck('input[data-setting="rail_chats"]');
    await page.waitForFunction(() => document.querySelectorAll("#rail [data-railchat]").length === 0);
    same(await page.evaluate(() => window.CAEZEN_SNAPSHOT.rail_chats), false, "saved");
    await page.click("[data-railmenu]");
    same((await menu(page)).items.slice(-1), ["Show chats"], "menu item after the switch");
  } },
  { name: "rail chats: the saved setting is read at start", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.rail_chats = true; });
    await page.reload();
    await page.waitForSelector("#rail [data-railchat]");
  } },
  { name: "rail chats: each project lists its own chats, pinned first then newest; sub-projects have their own", async run({ page, fixture }) {
    await on(page);
    const s = await seq(page);
    same(chatsUnder(s, "zeta-works"), expectIds(fixture, "zeta-works"), "Zeta Works");
    same(chatsUnder(s, "mid-site"), expectIds(fixture, "mid-site"), "Mid Site");
    same(chatsUnder(s, "alpha-group"), [], "Alpha Group has no chats of its own");
    same(chatsUnder(s, "alpha-api"), expectIds(fixture, "alpha-api"), "Alpha API");
    same(chatsUnder(s, "alpha-web"), expectIds(fixture, "alpha-web"), "Alpha Web");
    same(chatsUnder(s, "misc"), ["c07"], "Misc");
    ok(!s.includes("c08"), "an archived chat is in the rail");
    ok(s.indexOf("c04") > s.indexOf("alpha-api") && s.indexOf("c04") < s.indexOf("alpha-web"), "Alpha API's chats sit under it");
    same(chatsUnder(s, "mid-site")[0], "c02", "the pinned chat first");
  } },
  { name: "rail chats: a project's own chats come before its sub-projects, with a chat icon so a chat is not taken for one", async run({ page }) {
    await on(page);
    await page.evaluate(() => {
      const d = CZ.getData();
      d.chats.push({ id: "c97", title: "Alpha API", mtime: d.now, msgs: 1, cwd: "C:/Fixture", project: "alpha-group", pinned: false, archived: false, job: null });
      CZ.render();
    });
    const s = await seq(page);
    same(s.slice(s.indexOf("alpha-group"), s.indexOf("alpha-group") + 3), ["alpha-group", "c97", "alpha-api"], "own chat, then sub-project");
    ok((await rowState(page, "c97")).icon, "the chat row has an icon");
    same(await page.locator('#rail [data-view="alpha-api"] svg.i').count(), 0, "a sub-project row has no chat icon");
    same(await page.evaluate(() => [document.querySelector('#rail [data-railchat="c97"]'), document.querySelector('#rail [data-view="alpha-api"]')].map((e) => e.closest(".trow").style.getPropertyValue("--d"))), ["1", "1"], "indent");
  } },
  { name: "rail chats: the chat in front shows even past the 8-row cap, as the last row before +N more", async run({ page }) {
    await on(page);
    await addChats(page, 10);
    await page.evaluate(() => CZ.openChat(CZ.getData().chats.find((c) => c.id === "x9")));
    await page.waitForFunction(() => CZ.getView().startsWith("term:"));
    const s = await seq(page);
    const own = chatsUnder(s, "mid-site");
    same([own.length, own[own.length - 1], s[s.indexOf("x9") + 1]], [8, "x9", "+more:mid-site"], "rows");
    same(await page.$eval('#rail [data-railmore="mid-site"]', (b) => b.textContent.trim()), "+5 more", "label");
    same((await rowState(page, "x9")).current, "true", "it is the current row");
  } },
  { name: "rail chats: the front chat's highlight is clearly different from the rail, light and dark", async run({ page }) {
    await on(page);
    await page.click('#rail [data-railchat="c06"]');
    await page.waitForFunction(() => CZ.getView().startsWith("term:"));
    await page.evaluate(() => { document.getElementById("shell").classList.add("rail-show"); });
    for (const scheme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: scheme });
      const r = await page.evaluate(() => {
        const lum = (c) => { const [r, g, b] = c.match(/[\d.]+/g).map(Number).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
        const row = getComputedStyle(document.querySelector('#rail [data-railchat="c06"]')), rail = getComputedStyle(document.getElementById("rail"));
        const a = lum(row.backgroundColor) + 0.05, b = lum(rail.backgroundColor) + 0.05;
        return { ratio: Math.max(a, b) / Math.min(a, b), bar: row.boxShadow };
      });
      ok(r.ratio >= 1.15 && r.bar !== "none", `${scheme}: contrast ${r.ratio.toFixed(2)}, bar ${r.bar}`);
    }
  } },
  { name: "rail chats: the Settings switch follows the Projects menu while Settings is open", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="rail_chats"]');
    ok(!(await page.isChecked('input[data-setting="rail_chats"]')), "off at first");
    await on(page);
    ok(await page.isChecked('input[data-setting="rail_chats"]'), "the switch did not follow the menu");
  } },
  { name: "rail chats: a refused save puts the rows back and says why; the menu stays in step", async run({ page }) {
    await page.evaluate(() => {
      window.pywebview = { api: new Proxy({}, { get: (_, name) => async () => (name === "set_setting" ? { ok: false, message: "Could not save" } : null) }) };
    });
    await page.click("[data-railmenu]"); await clickItem(page, "Show chats");
    await page.waitForFunction(() => { const t = document.getElementById("toast"); return !t.hidden && t.textContent.includes("Could not save"); });
    same(await page.locator("#rail [data-railchat]").count(), 0, "rows after the refusal");
    await page.click("[data-railmenu]");
    same((await menu(page)).items.slice(-1), ["Show chats"], "menu item after the refusal");
  } },
  { name: "rail chats: a title with markup in it is shown as text", async run({ page }) {
    const evil = '<img src=x onerror=alert(1)>"';
    await page.evaluate((t) => { CZ.getData().chats.find((c) => c.id === "c06").title = t; }, evil);
    await on(page);
    const r = await rowState(page, "c06");
    same([r.text, r.title], [evil, evil], "text and title attribute");
    same(await page.locator("#rail img").count(), 0, "an element was injected");
  } },
  { name: "rail chats: a chat that needs you says so to a screen reader", async run({ page }) {
    await page.evaluate(() => { CZ.getData().needs = [{ sid: "c06", kind: "needs_input", title: "x", at: 1 }]; });
    await on(page);
    ok((await page.$eval('#rail [data-railchat="c06"]', (b) => b.innerText)).includes("(needs you)"), "no (needs you) text");
    ok(!(await page.$eval('#rail [data-railchat="c10"]', (b) => b.innerText)).includes("(needs you)"), "another row says it");
  } },
  { name: "rail chats: archived projects show their chats in the Archived list", async run({ page }) {
    await on(page);
    same(await page.locator('#rail [data-railchat="c09"]').count(), 0, "before opening Archived");
    await page.click('[data-rail="archived"]');
    await page.waitForSelector('#rail [data-railchat="c09"]');
  } },
  { name: "rail chats: a row has the full title in its title attribute, a status, and an active highlight", async run({ page }) {
    await on(page);
    const r = await rowState(page, "c06");
    same([r.text, r.title, r.current], ["Write the release notes", "Write the release notes", "false"], "c06 row");
    ok((await rowState(page, "c03")).spin, "a working chat shows the spinner");
    await page.click('#rail [data-railchat="c06"]');
    await page.waitForFunction(() => CZ.getView().startsWith("term:"));
    same((await rowState(page, "c06")).current, "true", "the open chat's row is current");
    same((await rowState(page, "c10")).current, "false", "another row");
  } },
  { name: "rail chats: clicking or pressing Enter opens the chat's tab and never a second one", async run({ page }) {
    await on(page);
    await page.click('#rail [data-railchat="c06"]');
    await page.waitForFunction(() => CZ.getView().startsWith("term:"));
    const view = await page.evaluate(() => CZ.getView());
    await page.evaluate(() => { CZ.setView("home"); CZ.render(); });
    await page.focus('#rail [data-railchat="c06"]');
    await page.keyboard.press("Enter");
    await page.waitForFunction((v) => CZ.getView() === v, view);
    same(await page.locator("#tabs .tab[data-sid]").count(), 1, "tabs");
  } },
  { name: "rail chats: 8 at most per project, then a +N more row that opens the project page", async run({ page }) {
    await on(page);
    await addChats(page, 10);
    const s = await seq(page);
    same(chatsUnder(s, "mid-site").length, 8, "chat rows");
    ok(s.includes("+more:mid-site"), "the +N more row is missing");
    same(await page.$eval('#rail [data-railmore="mid-site"]', (b) => b.textContent.trim()), "+5 more", "its label");
    same(chatsUnder(s, "zeta-works").length, 2, "a short list has no cap row");
    await page.click('#rail [data-railmore="mid-site"]');
    same(await page.evaluate(() => CZ.getView()), "mid-site", "view");
  } },
  { name: "rail chats: folding a project hides its chats and sub-projects; a project with only chats folds too", async run({ page }) {
    await on(page);
    await page.click('#rail [data-toggle="mid-site"]');
    same(await page.locator('#rail [data-railchat="c06"]').count(), 0, "Mid Site chats while folded");
    ok(await page.evaluate(() => (window.CAEZEN_SNAPSHOT.ui_state.collapsed || []).includes("mid-site")), "the fold is saved");
    await page.click('#rail [data-toggle="alpha-group"]');
    same(await page.locator('#rail [data-railchat="c04"], #rail [data-view="alpha-api"]').count(), 0, "Alpha Group's subtree while folded");
    await page.click('#rail [data-toggle="mid-site"]');
    await page.waitForSelector('#rail [data-railchat="c06"]');
  } },
  { name: "rail chats: a chat that arrives in a poll appears under its project", async run({ page }) {
    await on(page);
    await fakeApp(page);
    await pollWith(page, () => {
      d.chats.unshift({ id: "c99", title: "Brand new chat", mtime: d.now, msgs: 1, cwd: "C:/Fixture", project: "mid-site", pinned: false, archived: false, job: null });
      d.projects.find((p) => p.key === "mid-site").total_chats += 1;
    });
    await page.waitForSelector('#rail [data-railchat="c99"]');
    const s = await seq(page);
    ok(s.indexOf("c99") > s.indexOf("mid-site") && s.indexOf("c99") < s.indexOf("misc"), "c99 sits under Mid Site");
  } },
  { name: "rail chats: the focus on a chat row survives a live redraw", async run({ page }) {
    await on(page);
    await fakeApp(page);
    await page.focus('#rail [data-railchat="c06"]');
    await pollWith(page, () => {
      d.chats.unshift({ id: "c98", title: "Another", mtime: d.now, msgs: 1, cwd: "C:/Fixture", project: "zeta-works", pinned: false, archived: false, job: null });
    });
    await page.waitForSelector('#rail [data-railchat="c98"]');
    same(await page.evaluate(() => document.activeElement.dataset.railchat), "c06", "the focused element after the redraw");
  } },
  { name: "rail chats: the red need-dot follows Needs you without a redraw; Tab moves down the chat rows", async run({ page }) {
    await on(page);
    same((await rowState(page, "c06")).dot, false, "dot before");
    await page.evaluate(() => { CZ.getData().needs = [{ sid: "c06", kind: "needs_input", title: "Write the release notes", at: 1 }]; CZAlerts.sync(); });
    same((await rowState(page, "c06")).dot, true, "dot while it needs you");
    await page.evaluate(() => { CZ.getData().needs = []; CZAlerts.sync(); });
    same((await rowState(page, "c06")).dot, false, "dot after");
    await page.focus('#rail [data-railchat="c02"]');
    await page.keyboard.press("Tab");
    same(await page.evaluate(() => document.activeElement.dataset.railchat), "c06", "Tab moves to the next chat row");
  } },
  { name: "rail chats: long titles are cut with an ellipsis and nothing overflows at 800 wide, light and dark", async run({ page }) {
    await on(page);
    await page.evaluate(() => {
      CZ.getData().chats.find((c) => c.id === "c06").title = "A very long chat title that would never fit in a narrow sidebar without being cut short";
      CZ.render();
    });
    await page.setViewportSize({ width: 800, height: 700 });
    for (const scheme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: scheme });
      const r = await page.evaluate(() => {
        const sc = document.querySelector("#rail .rail-scroll"), nm = document.querySelector('#rail [data-railchat="c06"] .nm');
        return { over: sc.scrollWidth - sc.clientWidth, cut: nm.scrollWidth > nm.clientWidth, ell: getComputedStyle(nm).textOverflow };
      });
      same([r.over <= 0, r.cut, r.ell], [true, true, "ellipsis"], `overflow in ${scheme}`);
    }
  } },
  { name: "rail chats: Collapse all and Expand all also fold projects that only have chats", async run({ page }) {
    await on(page);
    await page.click("[data-railmenu]"); await clickItem(page, "Collapse all");
    same(await page.locator("#rail [data-railchat]").count(), 0, "chat rows after Collapse all");
    same(await page.locator('#rail [data-toggle="mid-site"][aria-expanded="false"]').count(), 1, "Mid Site is folded");
    await page.click("[data-railmenu]"); await clickItem(page, "Expand all");
    ok(await page.locator("#rail [data-railchat]").count() > 0, "chats after Expand all");
  } },
];

module.exports = cases;
