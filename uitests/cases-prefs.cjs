/* UI behaviour cases for what survives a restart: the theme and the UI state (folded rail projects, usage meter style).
   The preview keeps both in CAEZEN_SNAPSHOT (theme, ui_state) as the app's files would; a "restart" here is a reload
   with localStorage cleared and the snapshot carrying what the app had saved. Same shape as cases.cjs. */
const { ok, same } = require("./case-helpers.cjs");

const theme = (page) => page.evaluate(() => document.documentElement.getAttribute("data-theme"));
const bodyBg = (page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
// What the app had saved, put back after a reload that also forgets localStorage (as WebView2 does between runs).
const restart = async (page, saved) => {
  await page.addInitScript((s) => { try { localStorage.clear(); } catch (e) { /* none */ } Object.assign(window.CAEZEN_SNAPSHOT, s); }, saved);
  await page.reload();
  await page.waitForSelector("#rail .ritem");
};
const savedOf = (page) => page.evaluate(() => ({ theme: window.CAEZEN_SNAPSHOT.theme, ui_state: window.CAEZEN_SNAPSHOT.ui_state }));

const cases = [
  { name: "prefs: Match Windows is the default and follows the system", async run({ page }) {
    same(await theme(page), null, "no data-theme attribute");
    const light = await bodyBg(page);
    await page.emulateMedia({ colorScheme: "dark" });
    ok((await bodyBg(page)) !== light, "the page went dark with the system");
  } },
  { name: "prefs: the Settings page lists Theme first in General", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="theme"]');
    same(await page.$$eval('input[data-setting="theme"]', (e) => e.map((x) => x.value)), ["system", "light", "dark"], "choices");
    same(await page.$eval('[data-setting-row]', (r) => r.dataset.settingRow), "theme", "first row");
  } },
  { name: "prefs: picking Dark or Light on the Settings page applies at once and is saved", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="theme"]');
    const light = await bodyBg(page);
    await page.check('input[data-setting="theme"][value="dark"]');
    await page.waitForFunction(() => window.CAEZEN_SNAPSHOT.theme === "dark");
    same(await theme(page), "dark", "attribute");
    ok((await bodyBg(page)) !== light, "background changed");
    await page.emulateMedia({ colorScheme: "dark" });
    await page.check('input[data-setting="theme"][value="light"]');
    await page.waitForFunction(() => window.CAEZEN_SNAPSHOT.theme === "light");
    same(await theme(page), "light", "Light beats a dark system");
    await page.check('input[data-setting="theme"][value="system"]');
    await page.waitForFunction(() => window.CAEZEN_SNAPSHOT.theme === "system");
    same(await theme(page), null, "Match Windows removes the attribute");
  } },
  { name: "prefs: the saved theme is applied at start, even with storage cleared", async run({ page }) {
    await restart(page, { theme: "dark" });
    same(await theme(page), "dark", "after restart");
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="theme"]:checked');
    same(await page.$eval('input[data-setting="theme"]:checked', (e) => e.value), "dark", "Settings shows it");
  } },
  { name: "prefs: ?theme= on the page address is applied before the scripts run (no flash)", load: false, async run({ page, url }) {
    await page.addInitScript(() => { delete window.CAEZEN_SNAPSHOT; });
    await page.goto(url + "?theme=dark");
    same(await page.evaluate(() => document.documentElement.getAttribute("data-theme")), "dark", "dark");
    await page.evaluate(() => localStorage.clear());
    await page.goto(url + "?theme=bogus");
    same(await page.evaluate(() => document.documentElement.getAttribute("data-theme")), null, "unknown value ignored");
  } },
  { name: "prefs: folded rail projects come back after a restart", async run({ page }) {
    const folded = await page.evaluate(() => { const b = document.querySelector("#rail [data-toggle]"); const k = b.dataset.toggle; b.click(); return k; });
    await page.waitForSelector(`[data-toggle="${folded}"][aria-expanded="false"]`);
    await page.waitForFunction((k) => (window.CAEZEN_SNAPSHOT.ui_state || {}).collapsed?.includes(k), folded);
    await restart(page, await savedOf(page));
    same(await page.$eval(`[data-toggle="${folded}"]`, (b) => b.getAttribute("aria-expanded")), "false", "still folded");
    await page.click(`[data-toggle="${folded}"]`);
    await page.waitForFunction((k) => !window.CAEZEN_SNAPSHOT.ui_state.collapsed.includes(k), folded);
    await restart(page, await savedOf(page));
    same(await page.$eval(`[data-toggle="${folded}"]`, (b) => b.getAttribute("aria-expanded")), "true", "unfolded stays unfolded");
  } },
  { name: "prefs: the usage meter style comes back after a restart", async run({ page }) {
    await page.click("#ubtn");
    await page.click('[data-umetric="raw"]');
    await page.waitForFunction(() => (window.CAEZEN_SNAPSHOT.ui_state || {}).usage_metric === "raw");
    await restart(page, await savedOf(page));
    await page.click("#ubtn");
    same(await page.$eval('[data-umetric="raw"]', (b) => b.getAttribute("aria-checked")), "true", "Raw tokens selected");
  } },
];

module.exports = cases;
