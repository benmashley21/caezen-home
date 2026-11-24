/* UI behaviour cases for the three level settings (usage alert levels, auto-reopen limit, GitHub check frequency).
   Same shape as cases.cjs. */
const { ok, same } = require("./case-helpers.cjs");

const chats = (n) => Array.from({ length: n }, (_, i) => ({ id: "c" + String(i + 1).padStart(2, "0"), title: "Chat " + (i + 1), project: "mid-site" }));

const cases = [
  { name: "levels: the Settings page offers the three choices in their sections, on their defaults", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    const rows = await page.$$eval("fieldset.schoice", (e) => e.map((f) => ({
      key: f.dataset.settingRow, section: f.closest("[data-sset-sec]").dataset.ssetSec, legend: f.querySelector("legend").textContent.trim(),
      options: [...f.querySelectorAll("label.sopt")].map((l) => l.textContent.trim()), on: [...f.querySelectorAll("input:checked")].map((i) => i.value) })));
    const by = (k) => rows.find((r) => r.key === k);
    same(by("usage_alerts"), { key: "usage_alerts", section: "notifications", legend: "Usage alerts",
      options: ["No alerts", "At 90%", "At 80% and 95%", "At 70% and 90%"], on: ["80-95"] }, "usage_alerts");
    same(by("reopen_limit"), { key: "reopen_limit", section: "chats", legend: "Reopen automatically up to",
      options: ["4 chats", "8 chats", "16 chats"], on: ["8"] }, "reopen_limit");
    same(by("git_fetch_every"), { key: "git_fetch_every", section: "projects-git", legend: "Check GitHub for new commits",
      options: ["Never", "Every 5 minutes", "Every 15 minutes", "Every hour"], on: ["15"] }, "git_fetch_every");
    ok(await page.locator('[data-setting="usage"], [data-setting="git_fetch"]').count() === 0, "the old switches are gone");
  } },
  { name: "levels: choosing a usage level or a check frequency shows Saved", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.locator('input[name="set-usage_alerts"][value="off"]').check();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    same(await page.locator('input[name="set-usage_alerts"]:checked').getAttribute("value"), "off", "usage level");
    await page.locator('input[name="set-git_fetch_every"][value="60"]').check();
    same(await page.locator('input[name="set-git_fetch_every"]:checked').getAttribute("value"), "60", "fetch frequency");
  } },
];

// "Reopen automatically up to": exactly the limit opens by itself, one more asks instead.
for (const [limit, n] of [["4", 4], ["8", 8], ["16", 16]]) {
  cases.push({ name: `levels: reopen limit ${limit}: ${n} chats open by themselves, ${n + 1} ask first`, async run({ page }) {
    const start = (count) => page.addInitScript(([lim, list]) => {
      window.CAEZEN_SNAPSHOT.reopen_mode = "auto"; window.CAEZEN_SNAPSHOT.reopen_limit = lim; window.CAEZEN_SNAPSHOT.open_tabs = { chats: list };
    }, [limit, chats(count)]);
    await start(n + 1);
    await page.reload();
    await page.waitForFunction(() => !document.getElementById("reopenbanner").hidden);
    ok((await page.textContent("#reopenbanner")).includes(`Reopen ${n + 1} chats from last time?`), "banner asks");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "nothing opened unasked");
    await start(n);
    await page.reload();
    await page.waitForFunction((count) => document.querySelectorAll("#tabs .tab[data-sid]").length === count, n, { timeout: 15000 });
    ok(await page.$eval("#reopenbanner", (e) => e.hidden), "no banner at the limit");
  } });
}

module.exports = cases;
