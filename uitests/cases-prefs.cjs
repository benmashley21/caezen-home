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
  { name: "prefs: quick writes to one key go out once, latest value, one at a time and in order", async run({ page }) {
    await page.evaluate(() => {
      window.__calls = [];
      window.pywebview = { api: { set_ui_state: (key, value) => {
        const call = { key, value: JSON.stringify(value) };
        window.__calls.push(call);
        return new Promise((resolve) => setTimeout(() => { call.done = true; resolve({ ok: true }); }, 400));  // slow, so a newer write could overtake
      } } };
      CZPrefs.set("collapsed", ["a"]); CZPrefs.set("collapsed", ["a", "b"]); CZPrefs.set("collapsed", ["a", "b", "c"]);
      CZPrefs.set("usage_metric", "raw");
    });
    await page.waitForFunction(() => window.__calls.length >= 2);
    await page.evaluate(() => { CZPrefs.set("collapsed", ["z"]); });  // while the first collapsed write is still in flight
    await page.waitForFunction(() => window.__calls.length === 3 && window.__calls.every((c) => c.done), null, { timeout: 3500 });
    const calls = await page.evaluate(() => window.__calls.map((c) => c.key + "=" + c.value));
    same(calls.filter((c) => c.startsWith("collapsed")), ['collapsed=["a","b","c"]', 'collapsed=["z"]'], "coalesced, then the later value last");
    await page.evaluate(() => { delete window.pywebview; });
  } },
  { name: "prefs: a pending write is flushed when the page is hidden", async run({ page }) {
    const sent = await page.evaluate(async () => {
      const got = [];
      window.pywebview = { api: { set_ui_state: (key, value) => { got.push([key, value]); return Promise.resolve({ ok: true }); } } };
      CZPrefs.set("usage_metric", "raw");
      window.dispatchEvent(new Event("pagehide"));
      await Promise.resolve();
      const out = JSON.stringify(got);
      delete window.pywebview;
      return out;
    });
    same(sent, '[["usage_metric","raw"]]', "sent before the page went");
  } },
  { name: "prefs: an app that answers late still gets a page; the saved state arrives later without a redraw storm", load: false, async run({ page, url }) {
    await page.addInitScript(() => { Object.assign(window.CAEZEN_SNAPSHOT, { prefs_delay_ms: 2600, theme: "dark", ui_state: { collapsed: ["alpha-group"], usage_metric: "raw" } }); });
    await page.goto(url);
    await page.waitForSelector("#rail .ritem", { timeout: 2400 });  // within ~1.5 s, not after the 2.6 s answer
    same(await theme(page), null, "defaults while waiting");
    await page.evaluate(() => { window.__renders = 0; new MutationObserver(() => { window.__renders++; }).observe(document.getElementById("rail"), { childList: true }); });
    await page.waitForFunction(() => document.documentElement.getAttribute("data-theme") === "dark", null, { timeout: 4000 });
    same(await page.$eval('[data-toggle="alpha-group"]', (b) => b.getAttribute("aria-expanded")), "false", "late fold applied");
    ok(await page.evaluate(() => window.__renders) <= 2, "the rail was redrawn at most once or twice, not repeatedly");
  } },
  { name: "prefs: a bridge call that never resolves leaves the defaults and a working page", load: false, async run({ page, url }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.prefs_delay_ms = -1; });
    await page.goto(url);
    await page.waitForSelector("#rail .ritem", { timeout: 3000 });
    same(await page.evaluate(() => CZPrefs.get("usage_metric")), "share", "default");
  } },
  { name: "prefs: folds of projects that are gone are pruned when saving, so the list stays short", async run({ page }) {
    const junk = Array.from({ length: 600 }, (_, i) => "gone-" + i);
    await restart(page, { ui_state: { collapsed: junk } });
    const keep = await page.evaluate(() => { const b = document.querySelector("#rail [data-toggle]"); const k = b.dataset.toggle; b.click(); return k; });
    await page.waitForFunction((k) => (window.CAEZEN_SNAPSHOT.ui_state.collapsed || []).includes(k), keep);
    same(await page.evaluate(() => window.CAEZEN_SNAPSHOT.ui_state.collapsed), [keep], "only the known project is saved");
  } },
];

module.exports = cases;
