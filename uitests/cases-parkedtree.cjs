/* UI behaviour cases for the Parked page as a collapsible tree. Same shape as cases.cjs. The fixture's projects are
   Zeta Works, Alpha Group (a group holding Alpha API and Alpha Web), Mid Site, Misc and the archived Old Stuff; every
   note here is invented. */
const { ok, same } = require("./case-helpers.cjs");

// Replaces the app's parked notes with one per entry: [project_key, thread]. "" for a note that matches no project.
const feed = (page, notes) => page.evaluate((list) => {
  const mk = ([key, thread], i) => ({ path: `C:\\Demo\\park-${i}.md`, folder: key || "elsewhere", project: key, project_key: key, project_path: [key], slug: `park-${i}`, thread, parked: "", sort: `2026-12-${String(10 + i).padStart(2, "0")}`, summary: "", waiting: [], next: "", state: "", open_items: "", error: "" });
  window.pywebview = { api: { get_parked: async () => ({ ok: true, message: "", waiting_on: [], items: list.map(mk) }) } };
  CZ.parked.reset();
}, notes);
const unfeed = (page) => page.evaluate(() => { delete window.pywebview; CZ.parked.reset(); try { localStorage.removeItem("caezen.parkedOpen"); } catch (e) { /* none */ } });
const show = async (page) => {
  await page.click('#rail [data-view="parked"]');
  await page.waitForSelector("#park-list .ptrow");
};
const rows = (page) => page.$$eval("#park-list .ptrow", (rs) => rs.map((r) => ({ name: r.querySelector(".nm").textContent.trim(), depth: r.style.getPropertyValue("--d"),
  count: r.querySelector(".ct").textContent.trim(), open: r.querySelector("button").getAttribute("aria-expanded") })));
const names = async (page) => (await rows(page)).map((r) => r.name);
const toggle = (page, name) => page.locator("#park-list .ptrow button", { hasText: name }).first();
const threads = (page) => page.$$eval("#park-list .parked-card .mname", (els) => els.map((e) => e.textContent.trim()));

const cases = [
  { name: "to-do page tree: only branches with notes show; a parent is just the path down, and rows nest like the rail with counts for each project and below", async run({ page }) {
    await feed(page, [["alpha-web", "W1"], ["alpha-api", "A1"], ["alpha-api", "A2"], ["mid-site", "M1"]]);
    try {
      await show(page);
      same(await rows(page), [
        { name: "Alpha Group", depth: "0", count: "3", open: "true" },
        { name: "Alpha API", depth: "1", count: "2", open: "false" },
        { name: "Alpha Web", depth: "1", count: "1", open: "false" },
        { name: "Mid Site", depth: "0", count: "1", open: "true" }], "rows");
      for (const gone of ["Zeta Works", "Misc", "Old Stuff", "Other"]) ok(!(await names(page)).includes(gone), `no row for ${gone}`);
      // The order is the rail's: the rail's rows, kept to the ones the tree shows, read the same.
      const rail = await page.$$eval("#rail .trow .nm", (els) => els.map((e) => e.textContent.trim()));
      same(rail.filter((n) => (["Alpha Group", "Alpha API", "Alpha Web", "Mid Site"]).includes(n)), ["Alpha Group", "Alpha API", "Alpha Web", "Mid Site"], "rail order");
      same(await threads(page), ["M1"], "an open top-level row shows its own notes; closed Alpha rows hide theirs");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: a project's notes come first, then its sub-projects as nested rows", async run({ page }) {
    await feed(page, [["alpha-api", "Deep"], ["alpha-group", "Own one"]]);
    try {
      await show(page);
      same(await threads(page), ["Own one"], "the group's own note shows, the closed sub-project's does not");
      await toggle(page, "Alpha API").click();
      same(await threads(page), ["Own one", "Deep"], "opening the sub-project adds its notes below");
      same(await names(page), ["Alpha Group", "Alpha API"], "the group's count covers both");
      same((await rows(page))[0].count, "2", "count of the group and below");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: a row opens and closes with the mouse and with the keyboard, and keeps focus", async run({ page }) {
    await feed(page, [["mid-site", "M1"], ["zeta-works", "Z1"]]);
    try {
      await show(page);
      same(await threads(page), ["Z1", "M1"], "both open at first");
      same((await rows(page)).map((r) => r.open), ["true", "true"], "top-level rows start open");
      const mid = toggle(page, "Mid Site");
      await mid.click();
      same((await rows(page)).find((r) => r.name === "Mid Site").open, "false", "mouse closes");
      ok(!(await threads(page)).includes("M1"), "its note is hidden");
      same(await page.evaluate(() => document.activeElement.dataset.parkedtoggle), "mid-site", "focus stays on the row");
      await page.keyboard.press("Enter");
      same((await rows(page)).find((r) => r.name === "Mid Site").open, "true", "Enter opens");
      await page.keyboard.press("Space");
      same((await rows(page)).find((r) => r.name === "Mid Site").open, "false", "Space closes");
      same(await page.evaluate(() => document.activeElement.tagName), "BUTTON", "rows are buttons");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: what you open and close is remembered, in the session and in localStorage", async run({ page }) {
    await feed(page, [["alpha-api", "A1"], ["mid-site", "M1"]]);
    try {
      await show(page);
      await toggle(page, "Alpha API").click();
      await toggle(page, "Mid Site").click();
      await page.click('#rail [data-view="home"]');
      await page.click('#rail [data-view="parked"]');
      await page.waitForSelector("#park-list .ptrow");
      same(await threads(page), ["A1"], "Alpha API stays open, Mid Site stays closed");
      const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("caezen.parkedOpen")));
      same(saved, { "alpha-api": true, "mid-site": false }, "saved choices");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: notes that match no project go in Other at the bottom; names and notes are escaped", async run({ page }) {
    await feed(page, [["mid-site", "M1"], ["", "<i>Stray</i> note"]]);
    await page.evaluate(() => { CZ.getData().projects.find((p) => p.key === "mid-site").name = "<b>Mid</b>"; });
    try {
      await show(page);
      same(await names(page), ["<b>Mid</b>", "Other"], "Other is last");
      same(await page.locator("#park-list b, #park-list i").count(), 0, "everything is escaped");
      same(await threads(page), ["M1", "<i>Stray</i> note"], "both open");
      same((await rows(page))[1].count, "1", "Other's count");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: with nothing parked there is no tree, only the friendly message", async run({ page }) {
    await feed(page, []);
    try {
      await page.click('#rail [data-view="parked"]');
      await page.waitForSelector("#park-list");
      same(await page.locator("#park-list .ptrow").count(), 0, "no rows");
      ok((await page.textContent("#park-list")).includes("/park"), "message");
      same((await page.textContent("#park-count")).trim(), "Nothing to do or parked", "summary");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: Other can be closed and opened again", async run({ page }) {
    await feed(page, [["", "Stray one"]]);
    try {
      await show(page);
      same(await threads(page), ["Stray one"], "open at first");
      await toggle(page, "Other").click();
      same(await threads(page), [], "closed");
      same((await rows(page))[0].open, "false", "aria-expanded false");
      await toggle(page, "Other").click();
      same(await threads(page), ["Stray one"], "open again");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: an archived sub-project of a live project is listed once, among the archived, as in the rail; counts are not doubled", async run({ page }) {
    await feed(page, [["alpha-web", "Old web"], ["alpha-api", "Live api"]]);
    await page.evaluate(() => { const p = CZ.getData().projects.find((x) => x.key === "alpha-web"); p.hidden = true; p.archived = true; });
    try {
      await show(page);
      same(await rows(page), [
        { name: "Alpha Group", depth: "0", count: "1", open: "true" },
        { name: "Alpha API", depth: "1", count: "1", open: "false" },
        { name: "Alpha Web", depth: "0", count: "1", open: "true" }], "rows");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: a note whose project can't be reached (its parent is missing) goes to Other, so the page matches the summary", async run({ page }) {
    await feed(page, [["mid-site", "Lost"]]);
    await page.evaluate(() => { CZ.getData().projects.find((x) => x.key === "mid-site").parent = "no-such-project"; });
    try {
      await show(page);
      same((await page.textContent("#park-count")).trim(), "1 parked", "summary");
      same(await names(page), ["Other"], "one Other row");
      same(await threads(page), ["Lost"], "the note shows");
    } finally { await unfeed(page); }
  } },
  { name: "to-do page tree: a colour that is not plain is not put into the page", async run({ page }) {
    await feed(page, [["mid-site", "M1"]]);
    await page.evaluate(() => { CZ.getData().projects.find((x) => x.key === "mid-site").color = 'red;" onmouseover="window.__x=1'; });
    try {
      await show(page);
      same(await page.locator("#park-list [onmouseover]").count(), 0, "no injected attribute");
    } finally { await unfeed(page); }
  } },
];

module.exports = cases;
