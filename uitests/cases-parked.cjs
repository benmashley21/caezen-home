/* UI behaviour cases for the To-do page (its parked items) and the Parked section of a project's To-do tab. Same shape as cases.cjs. The preview
   supplies four invented notes: Acme Portal (2) on the first project with a folder (Zeta Works), Sample Shop's stock note
   on the second (Alpha API, inside Alpha Group), and one unreadable note that matches no project (Other). The first
   waits on Alex and the Acme billing system. The tree's own cases are in cases-parkedtree.cjs. */
const { ok, same } = require("./case-helpers.cjs");

const openParked = async (page) => {
  await page.click('#rail [data-view="parked"]');
  await page.waitForSelector("#park-list .parked-card");
};
const threads = (page) => page.$$eval("#park-list .parked-card .mname", (els) => els.map((e) => e.textContent.trim()));
const tabText = (page) => page.evaluate(() => document.querySelector('[data-ptab="todo"]').textContent.trim());

const cases = [
  { name: "to-do page: the preview page is a tree of projects with a summary of who is waited on; Other holds unmatched notes", async run({ page }) {
    await openParked(page);
    same((await page.textContent("#park-count")).trim(), "4 parked · waiting on: Alex, Acme billing system", "summary line");
    same(await page.$$eval("#park-list .ptrow", (rs) => rs.map((r) => r.querySelector(".nm").textContent.trim() + ":" + r.querySelector(".ct").textContent.trim())),
      ["Zeta Works:2", "Alpha Group:1", "Alpha API:1", "Other:1"], "rows, with counts");
    same(await threads(page), ["Invoice export", "Login page", "Old note"], "top-level rows start open; the deeper Alpha API starts closed");
    const first = page.locator(".parked-card").first();
    ok((await first.textContent()).includes("parked 28 Nov 2026"), "date");
    ok((await first.textContent()).includes("Alex · sign-off on the layout · since 24 Nov 2026"), "who, what, since");
    ok((await first.textContent()).includes("Send Alex the draft layout and ask for sign-off."), "next step");
    ok((await page.textContent("#park-list")).includes("isn't valid UTF-8"), "unreadable note says so");
  } },
  { name: "to-do page: opening a card shows the state and open items, and keeps focus", async run({ page }) {
    await openParked(page);
    ok(!(await page.textContent("#park-list")).includes("Rounding on part-paid invoices"), "closed at first");
    await page.locator("[data-parked]").first().click();
    ok((await page.textContent("#park-list")).includes("Rounding on part-paid invoices"), "open items shown");
    ok((await page.textContent("#park-list")).includes("The export runs and the totals match."), "state shown");
    same(await page.locator("[data-parked]").first().getAttribute("aria-expanded"), "true", "expanded");
    same(await page.evaluate(() => !!document.activeElement.dataset.parked), true, "focus stays on the card");
  } },
  { name: "to-do page: Open note works in the preview and the page never offers to change a note", async run({ page }) {
    await openParked(page);
    same(await page.locator('[data-parkedopen]').count(), 3, "one Open note per card shown");
    await page.locator("[data-parkedopen]").first().click();
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Opening the note"));
    same(await page.locator("#park-list input, #park-list textarea").count(), 0, "read-only");
  } },
  { name: "to-do page: coming back to the page reads the notes again, so a newly parked one shows up", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [{ path: "C:\\Demo\\park-a.md", folder: "P", project: "Acme Portal", slug: "park-a", thread: "First", parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" }];
      window.pywebview = { api: { get_parked: async () => ({ ok: true, message: "", items: window.__notes.slice(), waiting_on: [] }) } };
      CZ.parked.reset();
    });
    try {
      await openParked(page);
      same(await threads(page), ["First"], "first read");
      await page.click('#rail [data-view="home"]');
      await page.evaluate(() => window.__notes.push({ ...window.__notes[0], path: "C:\\Demo\\park-b.md", slug: "park-b", thread: "Second", sort: "2026-12-02" }));
      await page.click('#rail [data-view="parked"]');
      await page.waitForFunction(() => document.querySelectorAll("#park-list .parked-card").length === 2);
      same((await page.textContent("#park-count")).trim(), "2 parked", "summary");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; }); }
  } },
  { name: "to-do tab, Parked section: To-do (N) as the one tab; own notes, then sub-projects' under breadcrumbs, escaped; Open note and See all", async run({ page }) {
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
      await page.waitForFunction(() => { const t = document.querySelector('[data-ptab="todo"]'); return t && t.textContent.trim() === "To-do (2)"; });
      same(await page.locator(".pparked").count(), 0, "no Parked section above the tabs, nor before the tab is picked");
      same(await page.locator("[data-tpshow]").count(), 0, "not drawn until the tab is picked");
      await page.click('[data-ptab="todo"]');
      await page.waitForSelector(".pparked .parked-card");
      same(await page.getAttribute('[data-ptab="todo"]', "aria-selected"), "true", "tab selected");
      same(await page.$$eval(".pparked .mname", (els) => els.map((e) => e.textContent.trim())), ["<i>Own</i> thread", "Kid thread"], "own first, then sub-project");
      same(await page.locator(".pparked i, .pparked b").count(), 0, "note text and names are escaped");
      same(await page.$$eval(".pparked h5 .crumbs", (els) => els.map((e) => e.textContent)), ["Alpha Group › <b>Alpha API</b>"], "sub-project breadcrumb");
      ok((await page.textContent(".pparked")).includes("Alex · sign-off") && (await page.textContent(".pparked")).includes("Ring Acme."), "waiting on and next step");
      same((await page.textContent(".pparked .grp-h .ct")).trim(), "2", "count");
      await page.locator(".pparked [data-parkedopen]").first().click();
      await page.waitForFunction(() => window.__opened.length === 1);
      same(await page.evaluate(() => window.__opened[0]), "C:\\Demo\\park-own.md", "opens that note");
      await page.click(".pparked .dimlink");
      await page.waitForFunction(() => document.querySelector("main h2") && document.querySelector("main h2").textContent.trim() === "To-do");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__opened; CZ.parked.reset(); }); }
  } },
  { name: "to-do tab, Parked section: a project with nothing parked still shows To-do (0), and the Parked section says to use /park", async run({ page }) {
    await page.evaluate(() => { window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: [] }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } }; });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (0)");
      same(await page.locator(".pparked").count(), 0, "no section above the tabs");
      await page.click('[data-ptab="todo"]');
      ok((await page.textContent(".pparked .note")).includes("/park"), "friendly empty message mentions /park");
    } finally { await page.evaluate(() => { delete window.pywebview; }); }
  } },
  { name: "to-do tab, Parked section: coming back to the project reads the notes again, so a fresh /park shows in the count and the tab", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [{ path: "C:\\Demo\\park-a.md", folder: "M", project: "Mid Site", project_path: ["Mid Site"], own: true, slug: "park-a", thread: "First", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" }];
      window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: window.__notes.slice() }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } };
    });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (1)");
      await page.click('[data-ptab="todo"]');
      await page.waitForFunction(() => document.querySelectorAll(".pparked .parked-card").length === 1);
      await page.click('#rail [data-view="home"]');
      await page.evaluate(() => window.__notes.push({ ...window.__notes[0], path: "C:\\Demo\\park-b.md", slug: "park-b", thread: "Second" }));
      await page.waitForTimeout(2200);
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (2)");
      await page.click('[data-ptab="todo"]');
      await page.waitForFunction(() => document.querySelectorAll(".pparked .parked-card").length === 2);
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; }); }
  } },
  { name: "to-do tab, Parked section: until the first read it says Loading, not Nothing parked; a failed first read says so; a failed later read keeps the notes", async run({ page }) {
    await page.evaluate(() => {
      window.__mode = "wait";
      const note = { path: "C:\\Demo\\park-a.md", folder: "M", project: "Mid Site", project_path: ["Mid Site"], own: true, slug: "park-a", thread: "First", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" };
      window.__release = null;
      window.pywebview = { api: { get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }),
        get_parked_for: () => (window.__mode === "wait" ? new Promise((r) => { window.__release = () => r({ ok: true, message: "", items: [note] }); })
          : Promise.resolve(window.__mode === "fail" ? { ok: false, message: "no", items: [] } : { ok: true, message: "", items: [note] })) } };
    });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      ok((await page.textContent(".pparked")).includes("Loading"), "loading first");
      ok(!(await page.textContent(".pparked")).includes("Nothing parked"), "never claims nothing is parked yet");
      await page.evaluate(() => window.__release());
      await page.waitForSelector(".pparked .parked-card");
      await page.evaluate(() => { window.__mode = "fail"; });
      await page.click('#rail [data-view="home"]');
      await page.waitForTimeout(2200);
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForTimeout(300);
      same(await tabText(page), "To-do (1)", "a failed read keeps the last notes");
      await page.evaluate(() => { CZ.parkedProject.reset(); });
      await page.click('#rail [data-view="home"]');
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForFunction(() => document.querySelector(".pparked .note").textContent.includes("Couldn't read"));
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__mode; delete window.__release; CZ.parkedProject.reset(); }); }
  } },
  { name: "to-do tab, Parked section: a group stays on its To-do tab through Refresh, and falls back to Chats when its last note goes", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [{ path: "C:\\Demo\\park-a.md", folder: "A", project: "Alpha API", project_path: ["Alpha Group", "Alpha API"], own: false, slug: "park-a", thread: "Kid", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" }];
      window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: window.__notes.slice() }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } };
    });
    try {
      await page.click('#rail [data-view="alpha-group"]');
      await page.waitForSelector('[data-ptab="todo"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForSelector(".pparked .parked-card");
      await page.evaluate(() => CZ.load(true));
      await page.waitForFunction(() => document.querySelectorAll(".pparked .parked-card").length === 1);
      same(await page.getAttribute('[data-ptab="todo"]', "aria-selected"), "true", "still on Parked after Refresh");
      await page.evaluate(() => { window.__notes.length = 0; });
      await page.click('#rail [data-view="home"]');
      await page.waitForTimeout(2200);
      await page.click('#rail [data-view="alpha-group"]');
      await page.waitForFunction(() => !document.querySelector('[data-ptab="todo"]'));
      same(await page.locator(".pparked").count(), 0, "no Parked body for a group with nothing parked");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; CZ.parkedProject.reset(); }); }
  } },
  { name: "to-do tab, Parked section: keyboard focus on a button survives the redraw when the count changes", async run({ page }) {
    await page.evaluate(() => {
      window.__notes = [];
      window.pywebview = { api: { get_parked_for: async () => ({ ok: true, message: "", items: window.__notes.slice() }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }) } };
    });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (0)");
      await page.evaluate(() => {
        window.__notes.push({ path: "C:\\Demo\\park-a.md", folder: "M", project: "Mid Site", project_path: ["Mid Site"], own: true, slug: "park-a", thread: "First", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "" });
        CZ.parkedProject.reset();
        CZ.render();  // starts a re-read; the count changes when it lands
        document.querySelector('[data-ptab="memory"]').focus();
      });
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (1)");
      same(await page.evaluate(() => document.activeElement.dataset.ptab || ""), "memory", "focus is back on the same tab");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__notes; CZ.parkedProject.reset(); }); }
  } },
];

module.exports = cases;
