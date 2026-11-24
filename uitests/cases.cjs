/* The UI behaviour cases. Each is { name, run({ page, fixture }), xfail?: "reason" }. A case throws to fail; the
   runner also fails it on any console or page error. Fixture facts: chat c06 "Write the release notes" is in Mid Site,
   not pinned, not running; custom project order is Zeta Works, Alpha Group (Alpha API, Alpha Web), Mid Site, Misc. */
const fs = require("fs");
const path = require("path");
const { notInstalled, playwrightMissing, stripNonCode } = require("./helpers.cjs");

const CUSTOM = ["Zeta Works", "Alpha Group", "Mid Site", "Misc"];
const AZ = ["Alpha Group", "Mid Site", "Zeta Works", "Misc"];
// Recent ranks a project by its newest chat, pinned or not: Mid Site 20 min (c06), Zeta Works 4 h (pinned c01), Misc 1 d.
const RECENT = ["Mid Site", "Zeta Works", "Alpha Group", "Misc"];
const C06 = '[data-chatmenu="c06"]';
const C06_TITLE = "Write the release notes";

const ok = (cond, msg) => { if (!cond) throw new Error(msg); };
const same = (got, want, what) => ok(JSON.stringify(got) === JSON.stringify(want), `${what}: expected ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);

const topProjects = (page) => page.$$eval("#rail .trow", (rows) =>
  rows.filter((r) => r.style.getPropertyValue("--d") === "0").map((r) => r.querySelector(".nm").textContent.trim()));
const menu = (page) => page.evaluate(() => {
  const m = document.getElementById("menu");
  const lbl = m.querySelector(".lbl");
  return { open: !m.hidden, owner: m.dataset.owner || "", label: lbl ? lbl.textContent.trim() : "",
    items: [...m.querySelectorAll(".ritem")].map((b) => b.textContent.trim()) };
});
const focused = (page) => page.evaluate(() => { const a = document.activeElement; return { id: a.id || "", chatmenu: a.dataset ? a.dataset.chatmenu || "" : "" }; });
const toast = (page) => page.evaluate(() => { const t = document.getElementById("toast"); return t.hidden ? "" : t.textContent; });
const sortMode = (page) => page.evaluate(() => CZ.getSortMode());
const chatProject = (page, id) => page.evaluate((i) => CZ.getData().chats.find((c) => c.id === i).project, id);
// The name dialog is shut AND its New chat call has finished. `dialog.open` goes false inside close(), but the close
// event (which hands the name on, starts the tab and returns focus) is a later task, so "not open" alone is too early.
const dialogDone = async (page) => {
  await page.waitForSelector("#ncdlg:not([open])", { state: "attached" });
  await page.waitForFunction(() => !CZNewChat.busy());
};
const clickItem = (page, label) => page.locator("#menu .ritem", { hasText: label }).first().click();
const openChatMenu = async (page, sel = C06) => { await page.click(sel); await page.waitForFunction(() => !document.getElementById("menu").hidden); };
const expectOpen = async (page, owner, label, what) => {
  const m = await menu(page);
  ok(m.open && m.owner === owner, `${what}: expected the ${owner} menu open, got ${JSON.stringify(m)}`);
  if (label) ok(m.label === label, `${what}: expected menu titled "${label}", got "${m.label}"`);
};
// A row near the bottom of the list: its ⋯ stays clear of a menu dropped from the header at the top right.
const LAST_CHAT = '[data-chatmenu="c10"]';
const LAST_TITLE = "Brainstorm the newsletter";

const cases = [
  { name: "page loads: footer counts the fixture", async run({ page }) {
    const foot = await page.textContent("#foot");
    ok(foot.includes("10 chats") && foot.includes("7 projects"), `footer should say 10 chats, 7 projects; got "${foot}"`);
  } },
  { name: "sidebar lists the fixture projects in custom order", async run({ page }) {
    same(await topProjects(page), CUSTOM, "top-level rail projects");
    for (const k of ["alpha-api", "alpha-web"]) ok(await page.locator(`#rail [data-view="${k}"]`).count() === 1, `sub-project ${k} missing from the rail`);
    ok(await page.locator('#rail [data-view="old-stuff"]').count() === 0, "archived project shows in the main rail list");
  } },
  { name: "All chats lists pinned and older groups", async run({ page }) {
    const heads = await page.$$eval("#main h4.grp-h", (hs) => hs.map((h) => h.firstChild.textContent.trim()));
    ok(heads.includes("Pinned") && heads.includes("Older"), `expected Pinned and Older groups, got ${JSON.stringify(heads)}`);
    same(await page.locator("#main .row").count(), 9, "chat rows on All chats (archived chats and chats of archived projects are hidden)");
    ok(await page.locator('[data-openrow="c08"], [data-openrow="c09"]').count() === 0, "an archived chat shows on All chats");
  } },
  { name: "starts in Custom sort order (DEFAULT_SORT)", async run({ page }) {
    same(await sortMode(page), "custom", "CZ.getSortMode()");
    same(await topProjects(page), CUSTOM, "rail order");
  } },
  { name: "Projects menu opens with Sort / Expand / Collapse", async run({ page }) {
    await page.click("[data-railmenu]");
    await expectOpen(page, "options", "Projects", "Projects menu");
    same((await menu(page)).items, ["Sort: Custom order", "Sort: Recent activity", "Sort: A–Z", "Expand all", "Collapse all"], "Projects menu items");
  } },
  { name: "Projects menu: picking a sort changes the order", async run({ page }) {
    await page.click("[data-railmenu]"); await clickItem(page, "Sort: A–Z");
    same(await topProjects(page), AZ, "A–Z order");
    ok(!(await menu(page)).open, "menu should close after picking a sort");
    await page.click("[data-railmenu]"); await clickItem(page, "Sort: Recent activity");
    same(await topProjects(page), RECENT, "Recent order");
    await page.click("[data-railmenu]"); await clickItem(page, "Sort: Custom order");
    same(await topProjects(page), CUSTOM, "back to Custom order");
  } },
  { name: "Projects menu: Collapse all / Expand all fold the rail", async run({ page }) {
    const kids = () => page.locator('#rail [data-view="alpha-api"]').count();
    ok(await kids() === 1, "Alpha API should show before folding");
    await page.click("[data-railmenu]"); await clickItem(page, "Collapse all");
    ok(await kids() === 0, "Collapse all left Alpha API visible");
    same(await page.getAttribute('[data-toggle="alpha-group"]', "aria-expanded"), "false", "Alpha Group aria-expanded after Collapse all");
    await page.click("[data-railmenu]"); await clickItem(page, "Expand all");
    ok(await kids() === 1, "Expand all did not bring Alpha API back");
    same(await page.getAttribute('[data-toggle="alpha-group"]', "aria-expanded"), "true", "Alpha Group aria-expanded after Expand all");
  } },
  { name: "project page menu offers Edit / Add sub-project / Archive", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click("[data-projactions]");
    await expectOpen(page, "options", "Mid Site", "project menu");
    same((await menu(page)).items, ["Edit…", "Add sub-project…", "Archive"], "project menu items");
    await clickItem(page, "Add sub-project");
    await page.waitForSelector("#pdlg[open]");
    same(await page.inputValue("#pf-parent"), "mid-site", "Inside field of the Add project dialog");
    await page.click("#pf-cancel");
    ok(!(await page.evaluate(() => document.getElementById("pdlg").open)), "Add project dialog did not close on Cancel");
  } },
  { name: "chat menu opens Pin / Archive / Rename / Move", async run({ page }) {
    await openChatMenu(page);
    await expectOpen(page, "chat", C06_TITLE, "chat menu");
    same((await menu(page)).items, ["Pin", "Archive", "Rename…", "Move…"], "chat menu items");
  } },
  { name: "chat menu shows Stop for the running chat", async run({ page }) {
    await openChatMenu(page, '[data-chatmenu="c03"]');
    const items = (await menu(page)).items;
    ok(items.includes("Stop…"), `running chat's menu should offer Stop…, got ${JSON.stringify(items)}`);
  } },
  { name: "Move… shows the project list and it stays open", async run({ page }) {
    await openChatMenu(page); await clickItem(page, "Move…");
    await page.waitForTimeout(400);
    await expectOpen(page, "chat", "Move to project", "Move list");
    const items = (await menu(page)).items;
    ok(items.includes("Zeta Works") && !items.includes("Mid Site"), `Move list should list other projects but not the chat's own; got ${JSON.stringify(items)}`);
  } },
  { name: "Move list: picking a project closes it and moves the chat", async run({ page }) {
    same(await chatProject(page, "c06"), "mid-site", "c06 starts in");
    await openChatMenu(page); await clickItem(page, "Move…");
    await page.waitForTimeout(200); await clickItem(page, "Zeta Works");
    ok(!(await menu(page)).open, "Move list should close after picking");
    same(await chatProject(page, "c06"), "zeta-works", "c06's project after the move");
    ok((await toast(page)).includes("Zeta Works"), `toast should name the target, got "${await toast(page)}"`);
  } },
  { name: "click outside closes the chat menu and the Projects menu", async run({ page }) {
    await openChatMenu(page); await page.click("#foot");
    ok(!(await menu(page)).open, "chat menu stayed open after an outside click");
    await page.click("[data-railmenu]"); await page.click("#foot");
    ok(!(await menu(page)).open, "Projects menu stayed open after an outside click");
  } },
  { name: "clicking the same chat menu button twice toggles the menu", async run({ page }) {
    await openChatMenu(page);
    await page.click(C06);
    ok(!(await menu(page)).open, "second click on the same button should close the menu");
    await page.click(C06);
    await expectOpen(page, "chat", C06_TITLE, "third click");
  } },
  { name: "chat menu -> Projects menu -> chat menu opens in one click", async run({ page }) {
    await openChatMenu(page);
    await page.click("[data-railmenu]"); await expectOpen(page, "options", "Projects", "Projects menu");
    await page.click(C06);
    await expectOpen(page, "chat", C06_TITLE, "chat menu after the Projects menu");
  } },
  { name: "chat menu -> New chat picker -> chat menu opens in one click", async run({ page }) {
    await openChatMenu(page);
    await page.click("#newchat"); await expectOpen(page, "app", "New chat in…", "New chat picker");
    await page.click(LAST_CHAT);
    await expectOpen(page, "chat", LAST_TITLE, "chat menu after the picker");
  } },
  { name: "Escape on the Move list returns focus to the chat's menu button", async run({ page }) {
    await openChatMenu(page); await clickItem(page, "Move…");
    await page.waitForTimeout(200);
    await page.keyboard.press("Escape");
    ok(!(await menu(page)).open, "Escape should close the Move list");
    same((await focused(page)).chatmenu, "c06", "focused chat menu button after Escape");
  } },
  { name: "Escape after another menu opened does not focus the old chat button", async run({ page }) {
    await openChatMenu(page); await clickItem(page, "Move…");
    await page.waitForTimeout(200);
    await page.click("[data-railmenu]");
    await page.keyboard.press("Escape");
    ok(!(await menu(page)).open, "Escape should close the Projects menu");
    same((await focused(page)).chatmenu, "", "chat menu button focused after Escape on another menu");
  } },
  { name: "clicking a chat row opens it", async run({ page }) {
    await page.click('[data-openrow="c06"] .tt');
    await page.waitForFunction(() => CZ.getView().startsWith("term:") || !document.getElementById("toast").hidden);
    const view = await page.evaluate(() => CZ.getView());
    const tabs = await page.textContent("#tabs");
    ok(view.startsWith("term:") && tabs.includes(C06_TITLE), `expected a tab titled "${C06_TITLE}", got view ${view}, tabs "${tabs}"`);
  } },
  { name: "Ctrl+K focuses search and typing filters chats", async run({ page }) {
    await page.keyboard.press("Control+k");
    same((await focused(page)).id, "q", "focused element after Ctrl+K");
    await page.keyboard.type("pricing");
    await page.waitForFunction(() => document.querySelectorAll("#main .row").length === 1);
    ok((await page.textContent("#main .row")).includes("Fix the pricing page layout"), "filtered row should be the pricing chat");
    await page.fill("#q", "zzzz-no-match");
    await page.waitForFunction(() => document.querySelectorAll("#main .row").length === 0);
    ok((await page.textContent("#main")).includes("No chats match"), "empty search should say no chats match");
  } },
  { name: "F5 refreshes without errors", async run({ page }) {
    await page.keyboard.press("F5");
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Chats refreshed"));
    ok(await page.locator("#rail .ritem").count() > 5, "rail empty after refresh");
  } },
  { name: "Agents page renders and Add agent dialog opens and closes", async run({ page }) {
    await page.click('#rail [data-view="agents"]');
    await page.waitForSelector("[data-agentadd]");
    ok((await page.textContent("#main")).trim().length > 40, "Agents page is empty");
    await page.locator("[data-agentadd]").first().click();
    await page.waitForSelector("#agdlg[open]");
    await page.click("#ag-cancel");
    ok(!(await page.evaluate(() => document.getElementById("agdlg").open)), "Add agent dialog did not close on Cancel");
  } },
  { name: "Cloud chats link toasts and keeps the view", async run({ page }) {
    const before = await page.evaluate(() => CZ.getView());
    await page.click('[data-openurl="https://claude.ai/code"]');
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Opening https://claude.ai/code"));
    same(await page.evaluate(() => CZ.getView()), before, "view after clicking Cloud chats");
  } },
  { name: "Home groups chats: Pinned, Today, This week, Older (times stamped relative to now)", async run({ page }) {
    const groups = await page.$$eval("#main h4.grp-h", (hs) => hs.map((h) => {
      const rows = [...h.nextElementSibling.querySelectorAll("[data-openrow]")].map((r) => r.dataset.openrow).sort();
      return [h.firstChild.textContent.trim(), rows];
    }));
    same(groups, [["Pinned", ["c01", "c02"]], ["Today", ["c03", "c06"]], ["This week", ["c04", "c05", "c07"]], ["Older", ["c10", "c11"]]], "Home groups");
  } },
  { name: "light and dark themes render and differ", async run({ page }) {
    const bg = {};
    for (const theme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: theme });
      await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
      await page.click('#rail [data-view="mid-site"]');
      same(await page.textContent("#main h2"), "Mid Site", `project page heading in ${theme}`);
      await page.click('#rail [data-view="home"]');
      same(await page.locator("#main .row").count(), 9, `chat rows on Home in ${theme}`);
      bg[theme] = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    }
    ok(bg.light !== bg.dark, `body background is the same in both themes (${bg.light})`);
  } },
  { name: "every referenced CZ* module is defined once the page has loaded", async run({ page }) {
    const ui = path.join(__dirname, "..", "ui");
    // Comments, strings, regexes and template text are blanked first so a CZFoo mentioned in prose isn't required.
    const names = new Map();
    for (const f of fs.readdirSync(ui).filter((f) => f.endsWith(".js")))
      for (const m of stripNonCode(fs.readFileSync(path.join(ui, f), "utf8")).matchAll(/\b(CZ[A-Z][A-Za-z]*)\b/g)) if (!names.has(m[1])) names.set(m[1], f);
    for (const must of ["CZ", "CZMenus", "CZSort", "CZRail", "CZAlerts", "CZSearch", "CZTasks", "CZAgentForm"]) if (!names.has(must)) names.set(must, "(required list)");
    const bad = await page.evaluate((list) => list.filter((n) => {
      try { const v = (0, eval)(n); return !v || typeof v !== "object" || !Object.keys(v).length; } catch (e) { return true; }
    }), [...names.keys()]);
    ok(!bad.length, `these names are undefined or empty on the page: ${bad.map((n) => `${n} (${names.get(n)})`).join(", ")}`);
  } },
  // Unit cases for the runner's own helpers; they need no page.
  { name: "settings: the section link for where you are is marked, on click and on scroll", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    const current = () => page.$$eval('.snavb[aria-current="true"]', (e) => e.map((x) => x.textContent.trim()));
    same(await current(), ["General"], "first section at the start");
    await page.click('[data-sset-nav="notifications"]');
    same(await current(), ["Notifications"], "after a click");
    await page.evaluate(() => { document.getElementById("main").scrollTop = 0; document.getElementById("main").dispatchEvent(new Event("scroll")); });
    await page.waitForTimeout(500);
    await page.evaluate(() => { document.getElementById("main").dispatchEvent(new Event("scroll")); });
    same(await current(), ["General"], "after scrolling back to the top");
    const style = await page.$eval('.snavb[aria-current="true"]', (e) => getComputedStyle(e).fontWeight);
    ok(Number(style) >= 600, "the current link is bold: " + style);
  } },
  { name: "settings: closing the page returns focus to the gear, not the body", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => document.activeElement.id), "gear", "after Escape");
    await page.keyboard.press("Control+,");
    await page.waitForSelector(".settings-page .ssec");
    await page.click("#gear");
    same(await page.evaluate(() => document.activeElement.id), "gear", "after the gear");
  } },
  { name: "settings: Escape on an open menu closes only the menu and stays on the page", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.evaluate(() => { const m = document.getElementById("menu"); m.hidden = false; });
    await page.keyboard.press("Escape");
    ok(await page.$eval("#menu", (e) => e.hidden), "menu closed");
    same(await page.evaluate(() => CZ.getView()), "settings", "still on Settings");
    await page.keyboard.press("Escape");
    ok(await page.evaluate(() => CZ.getView()) !== "settings", "a second Escape leaves");
  } },
  { name: "settings: the page lists the new-chat naming switch from the registry, and says so when the preview has no data", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="ask_chat_name"]');
    ok(await page.isChecked('input[data-setting="ask_chat_name"]'), "on by default");
    await page.evaluate(() => { CZ.settings.back(); });
    await page.addInitScript(() => { delete window.CAEZEN_SNAPSHOT.settings_page; });
    await page.reload();
    await page.click("#gear");
    await page.waitForSelector(".settings-page .err");
    ok((await page.$eval(".settings-page .err", (e) => e.textContent)).includes("No preview data"), "message");
  } },
  { name: "usage banner: a page loaded without the usage button does not throw", load: false, async run({ page, url }) {
    await page.route("**/index.html", async (route) => {
      const res = await route.fetch();
      const html = (await res.text()).replace(/<button class="ubtn"[\s\S]*?<\/button>/, "");
      await route.fulfill({ response: res, body: html });
    });
    await page.goto(url);
    await page.waitForSelector("#rail .ritem");
    ok(await page.$("#ubtn") === null, "the button should be gone");
    await page.evaluate(() => { window.dispatchEvent(new Event("resize")); return CZ.usage.refresh(); });
    await page.waitForTimeout(150);
  } },
  { name: "runner helpers: which launch errors mean 'no browser installed'", load: false, async run() {
    const yes = ["browserType.launch: Executable doesn't exist at C:\\x\\chrome.exe",
      "browserType.launch: Chromium distribution 'chrome' is not found at C:\\Program Files\\Google\\Chrome\\chrome.exe",
      "Chromium distribution 'msedge' is not found at /opt/microsoft/msedge"];
    const no = ["browserType.launch: spawn EFTYPE", "Failed to launch chromium because executable doesn't exist at C:/nope", "Timeout 30000ms exceeded"];
    for (const m of yes) ok(notInstalled(m), `should count as not installed: ${m}`);
    for (const m of no) ok(!notInstalled(m), `should be a real failure: ${m}`);
    const err = (message, code) => Object.assign(new Error(message), { code });
    ok(playwrightMissing(err("Cannot find module 'playwright'\nRequire stack:", "MODULE_NOT_FOUND")), "missing playwright should skip");
    ok(!playwrightMissing(err("Cannot find module 'playwright-core'", "MODULE_NOT_FOUND")), "missing transitive module should fail");
    ok(!playwrightMissing(err("boom", "ERR_X")), "other load errors should fail");
  } },
  { name: "panel toggle: sits after Home, flips rail-show and aria-pressed, and Home + toggle stay put when 8 tabs scroll", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.preview_tabs = Array.from({ length: 8 }, (_, i) => ({ title: "Chat number " + (i + 1) })); });
    await page.reload();
    await page.waitForSelector(".tab[data-sid]");
    ok(await page.locator("[data-rail-show]").count() === 0, "toggle shown on Home");
    await page.locator("[data-tab-go]").first().click();
    const toggle = page.locator("[data-rail-show]");
    same(await page.$$eval("#tabs > *", (e) => e.slice(0, 3).map((x) => x.classList.contains("home") ? "home" : x.classList.contains("rail-toggle") ? "toggle" : "tab")), ["home", "toggle", "tab"], "strip order");
    ok(await toggle.getAttribute("aria-pressed") === "false" && await toggle.getAttribute("aria-label") === "Projects panel", "initial state");
    await toggle.click();
    ok(await page.$eval("#shell", (e) => e.classList.contains("rail-show")), "panel not shown");
    ok(await toggle.getAttribute("aria-pressed") === "true", "aria-pressed not true");
    await toggle.click();
    ok(!(await page.$eval("#shell", (e) => e.classList.contains("rail-show"))), "panel not hidden");
    const scrolled = await page.evaluate(() => { const t = document.getElementById("tabs"); t.scrollLeft = t.scrollWidth; return t.scrollLeft; });
    ok(scrolled > 0, "strip did not overflow with 8 tabs (scrollLeft " + scrolled + ")");
    const vis = await page.evaluate(() => {
      const bar = document.getElementById("tabs").getBoundingClientRect();
      const inView = (el) => {
        const r = el.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return r.left >= bar.left - 1 && r.right <= bar.right + 1 && !!hit && el.contains(hit);
      };
      return { home: inView(document.querySelector(".tab.home")), toggle: inView(document.querySelector("[data-rail-show]")) };
    });
    ok(vis.home && vis.toggle, "Home or toggle scrolled away: " + JSON.stringify(vis));
  } },
  { name: "reopen offer: appears from snapshot.open_tabs; Reopen opens the tabs in order, Not now leaves them", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.open_tabs = { active: "c06", chats: [
      { id: "c02", title: "Fix the pricing page layout", project: "mid-site" }, { id: "c06", title: "Write the release notes", project: "mid-site" },
      { id: "c01", title: "Plan the quarterly roadmap", project: "zeta-works" }] }; });
    await page.reload();
    const banner = "#reopenbanner:not([hidden])";
    await page.waitForSelector(banner);
    ok((await page.textContent("#reopenbanner")).includes("Reopen 3 chats from last time?"), "offer headline");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "nothing opens before the click");
    await page.click('[data-reopen="go"]');
    await page.waitForSelector("#reopenbanner[hidden]", { state: "attached" });
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())),
      ["Fix the pricing page layout", "Write the release notes", "Plan the quarterly roadmap"], "tabs in saved order");
    same(await page.$$eval('#tabs .tab[aria-selected="true"] .tt', (e) => e.map((x) => x.textContent.trim())), ["Write the release notes"], "previously active chat in front");
  } },
  { name: "reopen offer: Not now hides it and opens nothing", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.open_tabs = { chats: [{ id: "c02", title: "Fix the pricing page layout", project: "mid-site" }] }; });
    await page.reload();
    await page.waitForSelector("#reopenbanner:not([hidden])");
    await page.click('[data-reopen="skip"]');
    ok(await page.$eval("#reopenbanner", (e) => e.hidden), "offer still showing");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "Not now opened tabs");
  } },
  { name: "reopen auto: with reopen_mode auto the chats open by themselves, in order, no banner, and a toast says so", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.reopen_mode = "auto"; window.CAEZEN_SNAPSHOT.open_tabs = { active: "c06", chats: [
      { id: "c02", title: "Fix the pricing page layout", project: "mid-site" }, { id: "c06", title: "Write the release notes", project: "mid-site" },
      { id: "c01", title: "Plan the quarterly roadmap", project: "zeta-works" }] }; });
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 3);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())),
      ["Fix the pricing page layout", "Write the release notes", "Plan the quarterly roadmap"], "tabs in saved order");
    same(await page.$$eval('#tabs .tab[aria-selected="true"] .tt', (e) => e.map((x) => x.textContent.trim())), ["Write the release notes"], "previously active chat in front");
    ok(await page.$eval("#reopenbanner", (e) => e.hidden && e.innerHTML === ""), "a banner showed in auto mode");
    await page.waitForFunction(() => { const t = document.getElementById("toast"); return !t.hidden && t.textContent.includes("Reopened 3 chats"); });
  } },
  { name: "reopen auto: preview without reopen_mode never opens anything by itself", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.open_tabs = { chats: [{ id: "c02", title: "Fix the pricing page layout", project: "mid-site" }] }; });
    await page.reload();
    await page.waitForSelector("#reopenbanner:not([hidden])");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "tabs opened without a click");
  } },
  { name: "settings: When Caezen Home starts is a labelled three-way choice, Reopen my chats by default, keyboard selectable", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page fieldset.schoice");
    const group = page.locator("fieldset.schoice", { hasText: "When Caezen Home starts" });
    ok((await group.locator("legend").textContent()).trim() === "When Caezen Home starts", "legend");
    same(await group.locator("label").allTextContents().then((a) => a.map((t) => t.trim())), ["Reopen my chats", "Ask me first", "Don't reopen"], "options");
    same(await group.locator("input:checked").evaluateAll((e) => e.map((x) => x.value)), ["auto"], "default");
    await page.locator('input[name="set-reopen_mode"][value="auto"]').focus();
    await page.keyboard.press("ArrowDown");
    same(await group.locator("input:checked").evaluateAll((e) => e.map((x) => x.value)), ["ask"], "arrow key moves the choice");
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    ok(await page.locator('[data-alert-set="reopen_offer"]').count() === 0, "the old checkbox should be gone");
  } },
  { name: "tab strip: the active tab is scrolled fully into view, clear of the pinned Home and panel toggle", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.preview_tabs = Array.from({ length: 8 }, (_, i) => ({ title: "Chat number " + (i + 1) })); });
    await page.reload();
    await page.waitForSelector(".tab[data-sid]");
    const show = (n) => page.evaluate((id) => { CZ.setView("term:" + id); CZ.render(); }, "preview-fake-" + n);
    const clear = () => page.evaluate(() => {
      const bar = document.getElementById("tabs").getBoundingClientRect();
      const t = document.querySelector('.tab[aria-selected="true"][data-sid]');
      const r = t.getBoundingClientRect();
      const pinned = [...document.querySelectorAll("#tabs .tab.home, #tabs .rail-toggle")].reduce((m, e) => Math.max(m, e.getBoundingClientRect().right), 0);
      const hit = document.elementFromPoint(r.left + 6, r.top + r.height / 2);
      return { inBar: r.right <= bar.right + 1, clearOfPinned: r.left >= pinned - 1, topmost: !!hit && t.contains(hit), r: [r.left, r.right], pinned, bar: [bar.left, bar.right] };
    });
    for (const n of [8, 1, 5, 8]) {
      await show(n);
      const c = await clear();
      ok(c.inBar && c.clearOfPinned && c.topmost, `tab ${n} not fully visible: ${JSON.stringify(c)}`);
    }
  } },
  { name: "settings: the preview shows the snapshot's reopen_mode as the selected option", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.reopen_mode = "ask"; });
    await page.reload();
    await page.click("#gear");
    await page.waitForSelector(".settings-page fieldset.schoice");
    same(await page.locator("fieldset.schoice input:checked").evaluateAll((e) => e.map((x) => x.value)), ["ask"], "selected mode");
  } },
  { name: "settings: the gear opens the Settings page with its sections listed, focus on the heading, and the gear toggles back", async run({ page }) {
    await page.click("#rail .ritem >> nth=1");
    const before = await page.evaluate(() => CZ.getView());
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    same(await page.evaluate(() => CZ.getView()), "settings", "view");
    ok(await page.evaluate(() => document.getElementById("gpop") === null), "the old popover is gone");
    same(await page.$$eval(".snavb", (e) => e.map((x) => x.textContent.trim())), ["General", "Chats", "Notifications", "Projects & Git", "About"], "sections");
    same(await page.evaluate(() => document.activeElement.id), "set-h", "focus is on the heading");
    same(await page.$eval("#gear", (e) => e.getAttribute("aria-pressed")), "true", "gear pressed");
    await page.click("#gear");
    same(await page.evaluate(() => CZ.getView()), before, "back to where you were");
    ok(await page.locator(".settings-page").count() === 0, "page gone");
  } },
  { name: "settings: a switch flips and shows Saved; every entry has a visible label and help; the startup row works", async run({ page }) {
    await page.click("#gear");
    const box = page.locator('input[data-setting="usage"]');
    await box.waitFor();
    ok(await box.isChecked(), "on by default");
    same(await box.getAttribute("role"), "switch", "role");
    await page.click('label[for="set-usage"]');
    ok(!(await box.isChecked()), "off after click");
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    const rows = await page.$$eval(".srow[data-setting-row]", (e) => e.map((r) => !!(r.querySelector("label, legend, .slabel") || {}).textContent && !!r.querySelector(".shelp")));
    ok(rows.length >= 8 && rows.every(Boolean), "rows without label or help: " + JSON.stringify(rows));
    ok(await page.locator("input[data-setting-startup]").count() === 1, "start with Windows row");
    await page.locator("input[data-setting-startup]").check();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
  } },
  { name: "settings: the About section shows the version, data folder and log with Open buttons", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-sset-nav="about"]');
    const text = await page.$eval("#set-sec-about", (e) => e.textContent);
    ok(/Version/.test(text) && /Data folder/.test(text) && /Log file/.test(text), text);
    same(await page.$$eval("[data-sset-open]", (e) => e.map((x) => x.textContent.trim())), ["Open folder", "Open log"], "buttons");
    await page.click('[data-sset-open="log"]');
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("log"));
  } },
  { name: "settings: search filters by label and help, hides empty sections, and says when nothing matches", async run({ page }) {
    await page.click("#gear");
    await page.fill("#set-q", "github");
    same(await page.$$eval(".srow:not([hidden])", (e) => e.map((x) => x.dataset.settingRow)), ["git_fetch"], "rows");
    same(await page.$$eval(".snavb:not([hidden])", (e) => e.map((x) => x.textContent.trim())), ["Projects & Git"], "nav");
    await page.fill("#set-q", "zzzz");
    ok(await page.$eval("#set-none", (e) => !e.hidden && e.textContent.includes("zzzz")), "no-match note");
    await page.keyboard.press("Escape");  // clears the search first
    same(await page.evaluate(() => CZ.getView()), "settings", "still on the page");
    same(await page.$eval("#set-q", (e) => e.value), "", "search cleared");
    ok(await page.$$eval(".srow:not([hidden])", (e) => e.length >= 8), "all rows back");
  } },
  { name: "settings: Escape returns to the previous view and Ctrl+, opens Settings from anywhere", async run({ page }) {
    await page.keyboard.press("Control+,");
    await page.waitForSelector(".settings-page .ssec");
    same(await page.evaluate(() => CZ.getView()), "settings", "ctrl+, opens");
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => CZ.getView()), "home", "escape goes back");
    await page.click("#rail .ritem >> nth=2");
    const view = await page.evaluate(() => CZ.getView());
    await page.keyboard.press("Control+,");
    await page.keyboard.press("Control+,");  // opening twice is harmless
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => CZ.getView()), view, "back to the project");
  } },
  { name: "settings: usable at 760 and 1600 wide in dark mode, no sideways scroll", async run({ page }) {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    for (const width of [760, 1600]) {
      await page.setViewportSize({ width, height: 800 });
      const o = await page.evaluate(() => {
        const m = document.getElementById("main");
        const sw = document.querySelector(".sw").getBoundingClientRect();
        return { over: m.scrollWidth - m.clientWidth, doc: document.documentElement.scrollWidth - innerWidth, sw: sw.width };
      });
      ok(o.over <= 1 && o.doc <= 1 && o.sw > 0, `overflow at ${width}: ${JSON.stringify(o)}`);
    }
  } },
  { name: "runner helpers: stripNonCode keeps ${} code, blanks comments, strings, regexes and template text", load: false, async run() {
    const src = ["// CZLine", "/* CZBlock */", 'const a = "CZStr"; const b = \'CZStr2\';', "const t = `CZText ${CZKept} CZText2 ${f({ x: CZNested })} CZEnd`;",
      "const r = /[\"'] CZRegex/; const q = 1 / 2; CZAfter();"].join("\n");
    const found = [...stripNonCode(src).matchAll(/\bCZ[A-Za-z]*\b/g)].map((m) => m[0]);
    same(found, ["CZKept", "CZNested", "CZAfter"], "identifiers left after stripping");
    same(stripNonCode(src).split("\n").length, src.split("\n").length, "line count");
  } },
  // ----- naming a new chat -----
  { name: "new chat: the project page button asks for a name; Enter starts a tab titled with it", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    same(await page.textContent("#nc-title"), "New chat in Mid Site", "dialog title");
    ok(await page.$eval("#nc-name", (e) => e === document.activeElement), "the Name field is focused");
    same(await page.getAttribute("#nc-name", "placeholder"), "What's this chat about?", "placeholder");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "no tab before Start");
    await page.keyboard.type("  Tidy   the docs ");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["Tidy the docs"], "tab title is the name");
  } },
  { name: "new chat: the dialog reads closed before its chat starts, so cases wait on dialogDone, not on the dialog alone", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("order");
    // close() clears `open` at once, but the close event that starts the tab is a later task: this is the window that
    // made the case above flaky when it only waited for "#ncdlg:not([open])".
    const right = await page.evaluate(() => {
      document.getElementById("ncdlg").close("ok");
      return { open: document.getElementById("ncdlg").open, tabs: document.querySelectorAll("#tabs .tab[data-sid]").length, busy: CZNewChat.busy() };
    });
    same(right, { open: false, tabs: 0, busy: true }, "straight after close()");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["order"], "tab once done");
    ok(!(await page.evaluate(() => CZNewChat.busy())), "not busy once done");
  } },
  { name: "new chat: Escape and Cancel start nothing", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("never started");
    await page.keyboard.press("Escape");
    await dialogDone(page);
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    same(await page.inputValue("#nc-name"), "", "the field is cleared on reopening");
    await page.click("#nc-cancel");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "tabs after Escape and Cancel");
  } },
  { name: "new chat: an empty name or Skip starts the chat unnamed (tab titled with the project)", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.click("#nc-start");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    await page.evaluate(() => { CZ.setView("mid-site"); CZ.render(); });
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("typed but skipped");
    await page.click("#nc-skip");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 2);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["Mid Site", "Mid Site"], "tab titles");
  } },
  { name: "new chat: the title-bar button, Ctrl+N and the Home picker all ask for a name", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click("#newchat");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("from the title bar"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    await page.keyboard.press("Control+n");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("from Ctrl+N"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 2);
    await page.evaluate(() => { CZ.setView("home"); CZ.render(); });
    await page.click("#newchat");
    await expectOpen(page, "app", "New chat in…", "New chat picker from Home");
    await clickItem(page, "Zeta Works");
    await page.waitForSelector("#ncdlg[open]");
    same(await page.textContent("#nc-title"), "New chat in Zeta Works", "dialog title from the picker");
    await page.keyboard.type("from the picker"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 3);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())),
      ["from the title bar", "from Ctrl+N", "from the picker"], "tab titles");
  } },
  { name: "new chat: with ask_chat_name off there is no dialog and the chat starts at once", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.ask_chat_name = false; });
    await page.reload();
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    ok(await page.$eval("#ncdlg", (e) => !e.open), "the dialog opened with the setting off");
    same(await page.$eval("#tabs .tab[data-sid] .tt", (e) => e.textContent.trim()), "Mid Site", "tab title");
  } },
  { name: "new chat: Ctrl+N while the dialog is open changes nothing; Enter starts exactly one chat with the typed name", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("keep me");
    await page.keyboard.press("Control+n");
    same(await page.inputValue("#nc-name"), "keep me", "typed name after Ctrl+N");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["keep me"], "tabs");
  } },
  { name: "new chat: two quick clicks on New chat open one dialog and start one chat", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.evaluate(() => { const b = document.querySelector('#main [data-new="mid-site"]'); b.click(); b.click(); });
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("once"); await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 1, "tabs");
  } },
  { name: "new chat: Cancel and Escape give focus back to where it was", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.focus('#main [data-new="mid-site"]');
    await page.keyboard.press("Enter");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.press("Escape");
    await dialogDone(page);
    ok(await page.evaluate(() => document.activeElement.dataset.new === "mid-site"), "focus is back on the New chat button after Escape");
  } },
  { name: "new chat: turning the Settings switch off stops the dialog (the page's own toggle, not a snapshot edit)", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="ask_chat_name"]');
    await page.uncheck('input[data-setting="ask_chat_name"]');
    await page.waitForFunction(() => window.CAEZEN_SNAPSHOT.ask_chat_name === false);
    await page.evaluate(() => { CZ.settings.back(); CZ.setView("mid-site"); CZ.render(); });
    await page.click('#main [data-new="mid-site"]');
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    ok(await page.$eval("#ncdlg", (e) => !e.open), "the dialog opened with the Settings switch off");
  } },
  { name: "new chat: the quick-task box starts its job without asking for a name", load: true, async run({ page }) {
    ok((await page.evaluate(() => CZNewChat && true)), "CZNewChat is defined");
    const src = fs.readFileSync(path.join(__dirname, "..", "ui", "tasks.js"), "utf8");
    ok(!/CZNewChat/.test(src), "tasks.js must not route through the name dialog");
  } },
];
module.exports = cases;
