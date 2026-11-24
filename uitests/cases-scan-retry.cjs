/* UI behaviour cases for a scan that failed (ui/livedata.js): when the app's data says its last scan failed (scan_failed, or
   the whole load failed) the page asks again within seconds instead of waiting out the 30 s poll, and the chats come back
   without a reload. A failed scan has no rows to show (the chat list helper could not run), so the page is empty until a
   scan works. Same shape as cases-refresh.cjs: the app is faked after the page has loaded. */
const { ok, same } = require("./case-helpers.cjs");

const fakeApp = (page) => page.evaluate(() => {
  window.__poll = null; window.__at = []; window.__t0 = Date.now();
  window.pywebview = { api: new Proxy({}, { get: (_, name) => async () => {
    if (name !== "poll_data") return null;
    window.__at.push(Date.now() - window.__t0);
    return window.__poll;
  } }) };
});
const rows = (page) => page.locator("#main [data-openrow]").count();

const cases = [
  { name: "scan retry: data from a failed scan is asked for again within seconds, and the chats come back without a reload", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => {
      window.__poll = JSON.parse(JSON.stringify(CZ.getData()));  // what the next scan will find
      const failed = JSON.parse(JSON.stringify(CZ.getData()));
      failed.chats = []; failed.live = {}; failed.scan_failed = true;  // what a scan that could not run its helpers sent
      CZ.live.apply(failed);
      window.__t0 = Date.now();
    });
    same(await rows(page), 0, "chat rows while the scan has failed");
    await page.waitForFunction(() => window.__at.length === 1, null, { timeout: 6000 });  // no 30 s timer, no pollNow() from the test
    await page.waitForFunction(() => document.querySelectorAll("#main [data-openrow]").length > 0, null, { timeout: 4000 });
    await page.waitForTimeout(3500);
    same(await page.evaluate(() => window.__at.length), 1, "polls after a scan that worked");
  } },
  { name: "scan retry: while the scan keeps failing the page keeps asking, with longer waits", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => {
      const failed = JSON.parse(JSON.stringify(CZ.getData()));
      failed.scan_failed = true;
      window.__poll = failed;  // every scan fails
      CZ.live.apply(failed);
      window.__t0 = Date.now();
    });
    await page.waitForFunction(() => window.__at.length >= 2, null, { timeout: 12000 });
    const at = await page.evaluate(() => window.__at);
    ok(at[0] >= 2500 && at[0] < 5000, `the first look again came after ${at[0]} ms`);
    ok(at[1] - at[0] >= 5000, `the second look came ${at[1] - at[0]} ms after the first`);
  } },
  { name: "scan retry: a load that failed outright is asked for again too", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => {
      window.__poll = JSON.parse(JSON.stringify(CZ.getData()));
      CZ.live.apply({ ok: false, message: "boom", projects: [], chats: [], live: {}, suggestions: [], needs: [], now: Date.now() });
      window.__t0 = Date.now();
    });
    await page.waitForFunction(() => window.__at.length === 1, null, { timeout: 6000 });
  } },
  { name: "scan retry: data from a scan that worked asks for nothing extra", async run({ page }) {
    await fakeApp(page);
    await page.evaluate(() => { CZ.live.apply(JSON.parse(JSON.stringify(CZ.getData()))); });
    await page.waitForTimeout(4000);
    same(await page.evaluate(() => window.__at.length), 0, "polls after good data");
  } },
];

module.exports = cases;
