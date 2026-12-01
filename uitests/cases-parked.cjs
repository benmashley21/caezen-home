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
    same(await page.$$eval("#park-list h5", (hs) => hs.map((h) => h.firstChild.textContent.trim())), ["Clients › Acme Portal", "Sample Shop"], "projects");
    same(await threads(page), ["Invoice export", "Login page", "Stock sync", "Old note"], "threads in order");
    const first = page.locator(".parked-card").first();
    ok((await first.textContent()).includes("parked 28 Nov 2026"), "date");
    ok((await first.textContent()).includes("Alex · sign-off on the layout · since 24 Nov 2026"), "who, what, since");
    ok((await first.textContent()).includes("Send Alex the draft layout and ask for sign-off."), "next step");
    ok((await page.textContent("#park-list")).includes("isn't valid UTF-8"), "unreadable note says so");
  } },
  { name: "parked: group headings show the breadcrumb with muted ancestors, escaped, and sub-projects sit together", async run({ page }) {
    await page.evaluate(() => {
      const mk = (folder, project_path, slug) => ({ path: `C:\\Demo\\${slug}.md`, folder, project: project_path[project_path.length - 1], project_path, slug, thread: slug, parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" });
      window.pywebview = { api: { get_parked: async () => ({ ok: true, message: "", waiting_on: [], items: [
        mk("A", ["Clients"], "park-a"), mk("B", ["Clients", "Acme", "<b>Portal</b>"], "park-b"), mk("C", ["Solo"], "park-c")] }) } };
      CZ.parked.reset();
    });
    try {
      await openParked(page);
      same(await page.$$eval("#park-list h5 .crumbs", (els) => els.map((e) => e.textContent)), ["Clients", "Clients › Acme › <b>Portal</b>", "Solo"], "headings in order");
      same(await page.locator("#park-list h5 b").count(), 0, "names are escaped");
      same(await page.$$eval("#park-list h5 .crumb-up", (els) => els.map((e) => e.textContent)), ["Clients", "Acme"], "ancestors muted");
      same(await page.$$eval("#park-list h5 .crumb-here", (els) => els.map((e) => e.textContent)), ["Clients", "<b>Portal</b>", "Solo"], "project itself");
    } finally { await page.evaluate(() => { delete window.pywebview; CZ.parked.reset(); }); }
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
  { name: "parked: coming back to the page reads the notes again, so a newly parked one shows up", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [{ path: "C:\Demo\park-a.md", folder: "P", project: "Acme Portal", slug: "park-a", thread: "First", parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" }];
      window.pywebview = { api: { get_parked: async () => ({ ok: true, message: "", items: window.__notes.slice(), waiting_on: [] }) } };
      CZ.parked.reset();
    });
    try {
      await openParked(page);
      same(await threads(page), ["First"], "first read");
      await page.click('#rail [data-view="home"]');
      await page.evaluate(() => window.__notes.push({ ...window.__notes[0], path: "C:\Demo\park-b.md", slug: "park-b", thread: "Second", sort: "2026-12-02" }));
      await page.click('#rail [data-view="parked"]');
      await page.waitForFunction(() => document.querySelectorAll("#park-list .parked-card").length === 2);
      same((await page.textContent("#park-count")).trim(), "2 parked", "summary");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; }); }
  } },
  { name: "parked on a project: its own notes, then its sub-projects' under breadcrumbs, escaped; Open note and See all parked work", async run({ page }) {
    await page.evaluate(() => {
      const mk = (own, project_path, slug, thread) => ({ path: `C:\\Demo\\${slug}.md`, folder: project_path.join("-"), project: project_path[project_path.length - 1], project_path, own, slug, thread, parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [{ who: "Alex", what: "sign-off", since: "" }], next: "Ring Acme.", state: "", open_items: "", error: "" });
      window.__opened = [];
      window.pywebview = { api: {
        get_parked_for: async (key) => ({ ok: true, message: "", items: key === "alpha-group" ? [
          mk(true, ["Alpha Group"], "park-own", "<i>Own</i> thread"), mk(false, ["Alpha Group", "<b>Alpha API</b>"], "park-kid", "Kid thread")] : [] }),
        get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }),
        open_parked_note: async (p) => { window.__opened.push(p); return { ok: true, message: "Opened" }; },
      } };
    });
    try {
      await page.click('#rail [data-view="alpha-group"]');
      await page.waitForSelector(".pparked .parked-card");
      same(await page.$$eval(".pparked .mname", (els) => els.map((e) => e.textContent.trim())), ["<i>Own</i> thread", "Kid thread"], "own first, then sub-project");
      same(await page.locator(".pparked i, .pparked b").count(), 0, "note text and names are escaped");
      same(await page.$$eval(".pparked h5 .crumbs", (els) => els.map((e) => e.textContent)), ["Alpha Group › <b>Alpha API</b>"], "sub-project breadcrumb");
      ok((await page.textContent(".pparked")).includes("Alex · sign-off") && (await page.textContent(".pparked")).includes("Ring Acme."), "waiting on and next step");
      same((await page.textContent(".pparked .grp-h .ct")).trim(), "2", "count");
      await page.locator(".pparked [data-parkedopen]").first().click();
      await page.waitForFunction(() => window.__opened.length === 1);
      same(await page.evaluate(() => window.__opened[0]), "C:\\Demo\\park-own.md", "opens that note");
      await page.click(".pparked .dimlink");
      await page.waitForSelector("#park-list");
      same((await page.textContent("main h2")).trim(), "Parked", "See all parked opens the Parked page");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__opened; CZ.parked.reset(); }); }
  } },
  { name: "parked on a project: a project with nothing parked shows no Parked section", async run({ page }) {
    await page.evaluate(() => { window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: [] }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } }; });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForSelector(".phead");
      await page.waitForTimeout(300);
      same(await page.locator(".pparked").count(), 0, "no section");
    } finally { await page.evaluate(() => { delete window.pywebview; }); }
  } },
  { name: "parked on a project: coming back to the project reads the notes again, so a fresh /park shows up", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [{ path: "C:\\Demo\\park-a.md", folder: "M", project: "Mid Site", project_path: ["Mid Site"], own: true, slug: "park-a", thread: "First", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" }];
      window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: window.__notes.slice() }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } };
    });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelectorAll(".pparked .parked-card").length === 1);
      await page.click('#rail [data-view="home"]');
      await page.evaluate(() => window.__notes.push({ ...window.__notes[0], path: "C:\\Demo\\park-b.md", slug: "park-b", thread: "Second" }));
      await page.waitForTimeout(2200);
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelectorAll(".pparked .parked-card").length === 2);
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; }); }
  } },
];

module.exports = cases;
