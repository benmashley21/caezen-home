/* UI behaviour cases for the Parked page. Same shape as cases.cjs. The preview supplies four invented notes in two
   projects (Acme Portal: 2, Sample Shop: 2); the first waits on Alex and the Acme billing system. */
const { ok, same } = require("./case-helpers.cjs");

const openParked = async (page) => {
  await page.click('#rail [data-view="parked"]');
  await page.waitForSelector("#park-list .parked-card");
};
const threads = (page) => page.$$eval("#park-list .parked-card .mname", (els) => els.map((e) => e.textContent.trim()));

const cases = [
  { name: "parked: the page lists notes by project, newest first, with a summary of who is waited on", async run({ page }) {
    await openParked(page);
    same((await page.textContent("#park-count")).trim(), "4 parked · waiting on: Alex, Acme billing system", "summary line");
    same(await page.$$eval("#park-list h5", (hs) => hs.map((h) => h.firstChild.textContent.trim())), ["Acme Portal", "Sample Shop"], "projects");
    same(await threads(page), ["Invoice export", "Login page", "Stock sync", "Old note"], "threads in order");
    const first = page.locator(".parked-card").first();
    ok((await first.textContent()).includes("parked 28 Nov 2026"), "date");
    ok((await first.textContent()).includes("Alex · sign-off on the layout · since 24 Nov 2026"), "who, what, since");
    ok((await first.textContent()).includes("Send Alex the draft layout and ask for sign-off."), "next step");
    ok((await page.textContent("#park-list")).includes("isn't valid UTF-8"), "unreadable note says so");
  } },
  { name: "parked: opening a card shows the state and open items, and keeps focus", async run({ page }) {
    await openParked(page);
    ok(!(await page.textContent("#park-list")).includes("Rounding on part-paid invoices"), "closed at first");
    await page.locator("[data-parked]").first().click();
    ok((await page.textContent("#park-list")).includes("Rounding on part-paid invoices"), "open items shown");
    ok((await page.textContent("#park-list")).includes("The export runs and the totals match."), "state shown");
    same(await page.locator("[data-parked]").first().getAttribute("aria-expanded"), "true", "expanded");
    same(await page.evaluate(() => !!document.activeElement.dataset.parked), true, "focus stays on the card");
  } },
  { name: "parked: Open note works in the preview and the page never offers to change a note", async run({ page }) {
    await openParked(page);
    same(await page.locator('[data-parkedopen]').count(), 4, "one Open note per card");
    await page.locator("[data-parkedopen]").first().click();
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Opening the note"));
    same(await page.locator("#park-list input, #park-list textarea").count(), 0, "read-only");
  } },
];

module.exports = cases;
