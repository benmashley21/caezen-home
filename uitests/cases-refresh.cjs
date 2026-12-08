/* UI behaviour cases for the background poll (ui/livedata.js): a chat that appears in the app's data shows up on the
   page by itself, and the redraw never lands under an open menu, dialog, settings page or terminal. Same shape as
   cases.cjs. The app is faked after the page has loaded: window.pywebview.api answers poll_data with window.__poll
   (and everything else with null), and CZ.live.pollNow() stands in for the 30 s timer. */
const { ok, same, openChatMenu, dialogDone, C06 } = require("./case-helpers.cjs");

const NEW_ID = "c99";
const NEW_ROW = `[data-openrow="${NEW_ID}"]`;

// Pretends to be the app. Call after anything that needs the preview's own stubs (opening a tab, say).
const fakeApp = (page) => page.evaluate(() => {
  window.__poll = null; window.__calls = 0; window.__hold = null;
  window.pywebview = { api: new Proxy({}, { get: (_, name) => async () => {
    if (name !== "poll_data") return null;
    window.__calls += 1;
    if (window.__hold) await window.__hold;  // a poll that is still scanning
    return window.__poll;
  } }) };
});
// The data the app would send once a chat has started in Mid Site.
const queueNewChat = (page) => page.evaluate((id) => {
  const d = JSON.parse(JSON.stringify(CZ.getData()));
  d.chats.unshift({ id, title: "Brand new chat", mtime: d.now, msgs: 1, cwd: "C:/Fixture", project: "mid-site", pinned: false, archived: false, job: null });
  d.projects.find((p) => p.key === "mid-site").total_chats += 1;
  window.__poll = d;
}, NEW_ID);
const poll = (page) => page.evaluate(() => CZ.live.pollNow());
const railCount = (page) => page.$eval('#rail [data-view="mid-site"] .ct', (e) => e.textContent.trim());
const countIs = (page, n) => page.waitForFunction((x) => document.querySelector('#rail [data-view="mid-site"] .ct').textContent.trim() === x, String(n));
const hasRow = (page) => page.locator(`#main ${NEW_ROW}`).count();
// Marks the page's content so a later check can tell whether it was drawn again.
const mark = (page, sel) => page.evaluate((s) => { document.querySelector(s).dataset.drawn = "first"; }, sel);
const marked = (page, sel) => page.evaluate((s) => { const e = document.querySelector(s); return !!e && e.dataset.drawn === "first"; }, sel);

const cases = [
  { name: "poll: a chat that appears in the data shows in the rail count and on its project page without a reload", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    const before = +(await railCount(page));
    same(await hasRow(page), 0, "the new row before the poll");
    await fakeApp(page);
    await queueNewChat(page);
    await poll(page);
    await page.waitForSelector(`#main ${NEW_ROW}`);
    same(await railCount(page), String(before + 1), "rail count");
    ok((await page.textContent("#foot")).includes("11 chats"), "footer count");
  } },
  { name: "poll: the All chats page gets the new chat too", async run({ page }) {
    await fakeApp(page);
    await queueNewChat(page);
    await poll(page);
    await page.waitForSelector(`#main ${NEW_ROW}`);
  } },
  { name: "poll: data that did not change redraws nothing", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => { window.__poll = JSON.parse(JSON.stringify(CZ.getData())); window.__poll.now += 60000; });
    await mark(page, "#main .rows");
    await mark(page, "#rail .rail-scroll");
    await poll(page);
    ok(await marked(page, "#main .rows") && await marked(page, "#rail .rail-scroll"), "the page was redrawn for the same data");
  } },
  { name: "poll: an open menu is not redrawn under the user; the page catches up once it closes", async run({ page }) {
    await fakeApp(page);
    await openChatMenu(page, C06);
    await queueNewChat(page);
    await poll(page);
    ok(await page.evaluate(() => !document.getElementById("menu").hidden), "the menu was closed by the poll");
    same(await hasRow(page), 0, "row while the menu is open");
    await page.keyboard.press("Escape");
    await page.waitForSelector(`#main ${NEW_ROW}`, { timeout: 4000 });  // the retry, 2 s after
  } },
  { name: "poll: an open dialog keeps its focus and typing; the chat appears after it closes", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("half a na");
    await fakeApp(page);
    await queueNewChat(page);
    await poll(page);
    same(await page.evaluate(() => ({ id: document.activeElement.id, v: document.getElementById("nc-name").value, open: document.getElementById("ncdlg").open })),
      { id: "nc-name", v: "half a na", open: true }, "dialog state after the poll");
    same(await hasRow(page), 0, "row while the dialog is open");
    await page.keyboard.press("Escape");
    await dialogDone(page);
    await page.waitForSelector(`#main ${NEW_ROW}`, { timeout: 4000 });
  } },
  { name: "poll: the Settings page is left as it is, while the rail follows", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.fill("#set-q", "git");
    await mark(page, ".settings-page");
    await fakeApp(page);
    await queueNewChat(page);
    const before = +(await railCount(page));
    await poll(page);
    await countIs(page, before + 1);
    ok(await marked(page, ".settings-page"), "the Settings page was drawn again");
    same(await page.inputValue("#set-q"), "git", "the search box");
    same(await page.evaluate(() => CZ.getView()), "settings", "view");
  } },
  { name: "poll: a terminal tab stays in front while the rail follows", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.click("#nc-start");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    ok(await page.evaluate(() => CZ.term.awaitingChat()), "a New chat tab with no transcript yet is awaited");
    const view = await page.evaluate(() => CZ.getView());
    ok(view.startsWith("term:"), "in the tab");
    await fakeApp(page);
    await queueNewChat(page);
    const before = +(await railCount(page));
    await poll(page);
    await countIs(page, before + 1);
    same(await page.evaluate(() => CZ.getView()), view, "view");
    ok(await page.evaluate(() => document.getElementById("main").hidden), "the page behind the terminal was shown");
  } },
  { name: "poll: a focused button in the page gets its focus back after the redraw", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await fakeApp(page);
    await page.focus('#main [data-new="mid-site"]');
    await queueNewChat(page);
    await poll(page);
    await page.waitForSelector(`#main ${NEW_ROW}`);
    same(await page.evaluate(() => document.activeElement.dataset.new || ""), "mid-site", "focused button");
  } },
  { name: "poll: a field being typed in is not redrawn under the user", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await fakeApp(page);
    // No text field is left on the project page, so put one in #main: a redraw replaces #main and would drop it.
    await page.evaluate(() => { document.getElementById("main").insertAdjacentHTML("beforeend", '<input id="probe" type="text">'); });
    await page.fill("#probe", "start by");
    await queueNewChat(page);
    await poll(page);
    same(await page.inputValue("#probe"), "start by", "typed text");
    same(await hasRow(page), 0, "row while typing");
    await page.evaluate(() => document.activeElement.blur());
    await page.waitForSelector(`#main ${NEW_ROW}`, { timeout: 4000 });
  } },
  { name: "chat rows: clicking a chat that already has a tab shows that tab, not a second one", async run({ page }) {
    const tabs = () => page.$$eval("#tabs .tab[data-sid]", (e) => e.length);
    const view = () => page.evaluate(() => CZ.getView());
    await page.click('#main [data-openrow="c06"]');
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    const first = await view();
    ok(first.startsWith("term:"), "the chat opened in a tab");
    await page.click("#tabs-pinned .tab.home");
    same(await view(), "home", "back on Home");
    await page.click('#main [data-openrow="c06"]');
    same(await tabs(), 1, "tabs after clicking the same chat again");
    same(await view(), first, "the same tab is in front");
    await page.click("#tabs-pinned .tab.home");
    await page.click('#main [data-openrow="c06"] .tt');  // the title, not the row's padding
    same(await tabs(), 1, "tabs after a click on the title");
    await page.click("#tabs-pinned .tab.home");
    await page.focus('#main [data-openrow="c06"]');
    await page.keyboard.press("Enter");  // the keyboard opens a chat the same way
    same(await tabs(), 1, "tabs after Enter on the row");
    same(await view(), first, "the same tab, from the keyboard");
    await page.click("#tabs-pinned .tab.home");
    await page.click('#main [data-openrow]:not([data-openrow="c06"])');
    same(await tabs(), 2, "another chat still gets its own tab");
  } },
  { name: "Home tab: from a chat it goes back to the project page you came from; from a page it opens Home", async run({ page }) {
    const view = () => page.evaluate(() => CZ.getView());
    await page.click('#rail [data-view="alpha-group"]');
    ok(await page.locator('#main [data-subopen="alpha-api"]').count() === 1, "sub-project row in the page's tree");
    await page.click('#main [data-openrow]');
    await page.waitForFunction(() => CZ.getView().startsWith("term:"));
    await page.click("#tabs-pinned .tab.home");
    same(await view(), "alpha-group", "Home tab returns to the project page");
    await page.click("#tabs-pinned .tab.home");
    same(await view(), "home", "Home tab from a page opens Home");
  } },
  { name: "poll: a request made while a scan runs (Needs-row Dismiss) runs once more after it; a timer's does not", async run({ page }) {
    await fakeApp(page);
    const calls = () => page.evaluate(() => window.__calls);
    await page.evaluate(() => { window.__hold = new Promise((r) => { window.__release = r; }); CZ.live.pollNow(); });
    await page.evaluate(() => CZ.live.pollNow());  // a timer tick: skipped
    same(await calls(), 1, "calls while the first scan runs");
    await page.evaluate(() => { CZ.live.pollNow({ queue: true }); window.__hold = null; window.__release(); });
    await page.waitForFunction(() => window.__calls === 2);
    await page.waitForTimeout(200);
    same(await calls(), 2, "exactly one follow-up");
  } },
  { name: "poll: Dismiss on a Needs you row asks for fresh data even when a scan is already running", async run({ page }) {
    await page.evaluate(() => {
      const d = CZ.getData(); d.needs = [{ sid: "c06", kind: "finished", title: "Write the release notes", at: 1 }]; CZ.setData(d); CZ.render();
    });
    await fakeApp(page);
    await page.evaluate(() => { window.__hold = new Promise((r) => { window.__release = r; }); CZ.live.pollNow(); });
    await page.click('[data-need-dismiss="c06"]');
    await page.evaluate(() => { window.__hold = null; window.__release(); });
    await page.waitForFunction(() => window.__calls === 2);
  } },
  { name: "rail: a project's need-dot survives a redraw of the rail (a fold toggle, a deferred poll redraw)", async run({ page }) {
    const key = await page.evaluate(() => {
      const d = CZ.getData(); const chat = d.chats.find((c) => c.project);
      d.needs = [{ sid: chat.id, kind: "needs_input", title: chat.title, at: 1 }]; CZ.setData(d); CZAlerts.sync();
      return chat.project;
    });
    const shown = () => page.evaluate((k) => { const e = document.querySelector(`#rail [data-dot="${k}"]`); return !!e && !e.hidden; }, key);
    ok(await shown(), "the dot shows after a sync");
    await page.evaluate(() => CZ.renderRail());
    ok(await shown(), "the dot is still there after the rail is drawn again");
  } },
  { name: "poll: focus on a rail item goes back to the rail item, not the tab bar's Home", async run({ page }) {
    await fakeApp(page);
    await page.focus('#rail [data-view="home"]');
    await queueNewChat(page);
    await poll(page);
    await page.waitForFunction(() => document.getElementById("foot").textContent.includes("11 chats"));
    same(await page.evaluate(() => { const a = document.activeElement; return { inRail: !!a.closest("#rail"), view: a.dataset.view || "" }; }),
      { inRail: true, view: "home" }, "focused element");
  } },
  { name: "poll: the footer (a live region) is written only when it changed", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => { window.__writes = 0; new MutationObserver((m) => { window.__writes += m.length; }).observe(document.getElementById("foot"), { childList: true, characterData: true, subtree: true }); });
    await page.evaluate(() => { CZ.render(); CZ.render(); });
    await page.waitForTimeout(50);
    same(await page.evaluate(() => window.__writes), 0, "writes after rendering the same data");
    await queueNewChat(page);
    await poll(page);
    await page.waitForFunction(() => document.getElementById("foot").textContent.includes("11 chats"));
    ok(await page.evaluate(() => window.__writes) > 0, "a changed count is written");
  } },
  { name: "poll: a drag that never ends does not hold the redraw back for ever (pointerup, or a time limit)", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => document.dispatchEvent(new Event("dragstart", { bubbles: true })));
    await queueNewChat(page);
    await poll(page);
    same(await hasRow(page), 0, "row during the drag");
    await page.evaluate(() => document.dispatchEvent(new Event("pointerup", { bubbles: true })));
    await page.waitForSelector(`#main ${NEW_ROW}`, { timeout: 4000 });
    // and the time limit, for a drag whose end nobody reports
    await page.evaluate((id) => {
      CZ.live.limits.drag = 300;
      CZ.setData({ ...CZ.getData(), chats: CZ.getData().chats.filter((c) => c.id !== id) }); CZ.render();
      document.dispatchEvent(new Event("dragstart", { bubbles: true }));
    }, NEW_ID);
    await queueNewChat(page);
    await poll(page);
    await page.waitForSelector(`#main ${NEW_ROW}`, { timeout: 4000 });
  } },
  { name: "poll: nothing polls while the window is hidden; showing it again polls once", async run({ page }) {
    await fakeApp(page);
    const calls = () => page.evaluate(() => window.__calls);
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { value: true, configurable: true });
      window.dispatchEvent(new Event("focus")); document.dispatchEvent(new Event("visibilitychange"));
    });
    same(await calls(), 0, "calls while hidden");
    await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: false, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
    await page.waitForFunction(() => window.__calls === 1);
  } },
];

module.exports = cases;
