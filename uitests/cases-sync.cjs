/* UI behaviour cases for the live-sync note (ui/syncnote.js): a conflict shows a banner that stays until it is settled,
   with a button for each side; an import shows a toast. The app is faked after the page has loaded:
   window.pywebview.api answers sync_status from window.__sync and records sync_resolve calls in window.__resolved. */
const { ok, same, toast } = require("./case-helpers.cjs");

const fakeApp = (page, status) => page.evaluate((s) => {
  window.__sync = s; window.__resolved = []; window.__polls = 0;
  window.pywebview = { api: new Proxy({}, { get: (_, name) => async (arg) => {
    if (name === "sync_status") { const r = window.__sync; if (r.notice) window.__sync = { ...r, notice: null }; return r; }
    if (name === "sync_resolve" && window.__fail) { return { ok: false, message: "The synced copy couldn't be read, so nothing was changed." }; }
    if (name === "sync_resolve") { window.__resolved.push(arg); window.__sync = { conflict: null, notice: null }; return { ok: true, message: "" }; }
    if (name === "poll_data") { window.__polls += 1; return null; }
    return null;
  } }) };
}, status);
const banner = (page) => page.evaluate(() => {
  const b = document.getElementById("syncbanner");
  return { shown: !b.hidden, text: b.textContent.replace(/\s+/g, " ").trim(), buttons: [...b.querySelectorAll("button")].map((x) => x.textContent.trim()) };
});
const refresh = (page) => page.evaluate(() => CZSyncNote.refresh());

const cases = [
  { name: "sync note: nothing is shown when there is no conflict", async run({ page }) {
    await fakeApp(page, { conflict: null, notice: null });
    await refresh(page);
    same((await banner(page)).shown, false, "banner shown");
  } },
  { name: "sync note: a conflict shows a persistent banner naming the machine with both buttons", async run({ page }) {
    await fakeApp(page, { conflict: { machine: "DESKTOP-B" }, notice: null });
    await refresh(page);
    const b = await banner(page);
    ok(b.shown, "no banner");
    ok(b.text.includes("Projects changed on DESKTOP-B while this laptop also has unsaved changes"), `text: ${b.text}`);
    same(b.buttons, ["Use DESKTOP-B's version", "Keep this laptop's"], "buttons");
    await refresh(page);
    ok((await banner(page)).shown, "the banner went away on its own");
  } },
  { name: "sync note: Use their version asks the app to import and the banner clears", async run({ page }) {
    await fakeApp(page, { conflict: { machine: "DESKTOP-B" }, notice: null });
    await refresh(page);
    await page.click('#syncbanner [data-sync="theirs"]');
    await page.waitForFunction(() => document.getElementById("syncbanner").hidden);
    same(await page.evaluate(() => window.__resolved), ["theirs"], "resolve calls");
  } },
  { name: "sync note: Keep this laptop's asks the app to export and the banner clears", async run({ page }) {
    await fakeApp(page, { conflict: { machine: "DESKTOP-B" }, notice: null });
    await refresh(page);
    await page.click('#syncbanner [data-sync="mine"]');
    await page.waitForFunction(() => document.getElementById("syncbanner").hidden);
    same(await page.evaluate(() => window.__resolved), ["mine"], "resolve calls");
  } },
  { name: "sync note: an import shows a short notice and reloads the data", async run({ page }) {
    await fakeApp(page, { conflict: null, notice: "Updated with changes from LAPTOP-A" });
    await refresh(page);
    same(await toast(page), "Updated with changes from LAPTOP-A", "toast");
    await page.waitForFunction(() => window.__polls >= 1);
    same((await banner(page)).shown, false, "banner shown");
  } },
  { name: "sync note: a clash with a local-only project shows a persistent note naming the project and the machine, with no buttons", async run({ page }) {
    await fakeApp(page, { conflict: null, clash: { name: "Secret", machine: "LAPTOP-A" }, notice: null });
    await refresh(page);
    const b = await banner(page);
    ok(b.shown, "no banner");
    ok(b.text.includes("A project called “Secret” is on both computers (shared from LAPTOP-A) and couldn't be kept separate automatically. Tick Share on this computer's one to choose a single version."), `text: ${b.text}`);
    same(b.buttons, [], "buttons");
    await refresh(page);
    ok((await banner(page)).shown, "the note went away on its own");
    await page.evaluate(() => { window.__sync = { conflict: null, clash: null, notice: null }; });
    await refresh(page);
    same((await banner(page)).shown, false, "cleared once the clash is gone");
  } },
  { name: "sync note: a refused choice shows the reason and keeps the banner", async run({ page }) {
    await fakeApp(page, { conflict: { machine: "DESKTOP-B" }, notice: null });
    await page.evaluate(() => { window.__fail = true; });
    await refresh(page);
    await page.click('#syncbanner [data-sync="theirs"]');
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("nothing was changed"));
    ok((await banner(page)).shown, "the banner went away although nothing was settled");
  } },
];

module.exports = cases;
