/* UI behaviour cases for the To-do and Parked switches (caezen.todoParkedShow), the project's To-do tab built on them
   (To-do section, then Parked section) and the To-do page's tree under them. Same shape as cases.cjs. A fake app
   (window.pywebview.api) keeps one project's to-do list and the page's cards in memory and records its calls. The project
   is Mid Site. Every name is invented. */
const { ok, same } = require("./case-helpers.cjs");

const KEY = "caezen.todoParkedShow";
const mk = (o) => ({ id: "", title: "", done: false, parked: false, waiting: "", next: "", note: "", from: "", added: "2026-12-01", done_on: "", readonly: false, problem: "", ...o });
const LIST = [mk({ id: "t001", title: "Draft the agenda" }), mk({ id: "t002", title: "Chase the hosting quote", parked: true, added: "2026-11-29" }), mk({ id: "t003", title: "Old job", done: true })];
const NOTE = { kind: "note", section: "parked", path: "C:\\Demo\\park-hosting.md", folder: "M", project: "Mid Site", project_path: ["Mid Site"], own: true, slug: "park-hosting", thread: "Hosting move",
  parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [], next: "Book the cut-over.", state: "", open_items: "", error: "" };

// The fake app for the project tab: Mid Site's list, one park note, and every call recorded.
const installTab = (page, withList = true) => page.evaluate(([list, note, wl]) => {
  const st = window.__tp = { items: wl ? list.map((i) => ({ ...i })) : [], calls: [] };
  const answer = () => ({ ok: true, message: "", items: st.items.map((i) => ({ ...i })), exists: true });
  window.pywebview = { api: {
    get_todo: async () => answer(),
    todo_set_parked: async (k, id, on) => { st.calls.push(["park", id, on]); st.items.find((i) => i.id === id).parked = on; return answer(); },
    todo_set_done: async (k, id, on) => { st.calls.push(["done", id, on]); st.items.find((i) => i.id === id).done = on; return answer(); },
    get_parked_for: async (key) => ({ ok: true, message: "", items: key === "mid-site" ? [note] : [{ ...note, own: false, folder: "A", project: "Alpha API", project_path: ["Alpha Group", "Alpha API"], thread: "Kid note", path: "C:\\Demo\\park-kid.md" }] }),
    get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }),
  } };
  CZ.todo.reset(); CZ.parkedProject.reset(); CZ.parked.reset();
}, [LIST, NOTE, withList]);
const uninstall = (page) => page.evaluate(() => { delete window.pywebview; delete window.__tp; delete window.__pg; CZ.todo.reset(); CZ.parkedProject.reset(); CZ.parked.reset(); });
const openTab = async (page, project = "mid-site") => {
  await page.click(`#rail [data-view="${project}"]`);
  await page.click('[data-ptab="todo"]');
  await page.waitForSelector(".tp");
  await page.waitForFunction(() => !/Loading/.test(document.querySelector(".tp").textContent));
};
const sw = (page, name) => page.getAttribute(`[data-tpshow="${name}"]`, "aria-checked");
const stored = (page) => page.evaluate((k) => JSON.parse(localStorage.getItem(k)), KEY);
const tabText = (page) => page.evaluate(() => document.querySelector('[data-ptab="todo"]').textContent.trim());
const sections = (page) => page.$$eval(".tp > section", (els) => els.map((e) => e.className));
const openTitles = (page) => page.$$eval('.ptodo [aria-label="Open to-dos"] .todo-title', (els) => els.map((e) => e.textContent.trim()));
const parkedTitles = (page) => page.$$eval(".pparked .mname", (els) => els.map((e) => e.textContent.trim()));

// The To-do page: cards for three projects; the fake moves a card between sections when it is parked or unparked.
const todoCard = (key, project, id, thread, section) => ({ kind: "todo", section, path: `C:\\Demo\\${key}\\todo.md#${id}`, folder: key, project, project_key: key, project_path: [project], slug: "todo", todo_id: id,
  thread, parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "", readonly: false });
const noteCard = (key, project, thread) => ({ ...NOTE, path: `C:\\Demo\\${key}\\park-x.md`, folder: key, project, project_key: key, project_path: [project], thread });
const CARDS = [noteCard("mid-site", "Mid Site", "Hosting move"), todoCard("mid-site", "Mid Site", "t002", "Chase the hosting quote", "parked"), todoCard("mid-site", "Mid Site", "t001", "Draft the agenda", "todo"),
  todoCard("alpha-api", "Alpha API", "a001", "Fix the nightly job", "todo"), noteCard("zeta-works", "Zeta Works", "Zeta note")];
const feedPage = (page) => page.evaluate((cards) => {
  const st = window.__pg = { calls: [], cards };
  const answer = { ok: true, message: "", items: [], exists: true };
  window.pywebview = { api: {
    get_parked: async () => ({ ok: true, message: "", waiting_on: [], items: st.cards.map((c) => ({ ...c })) }),
    todo_set_parked: async (k, id, on) => { st.calls.push(["park", k, id, on]); st.cards.find((c) => c.todo_id === id).section = on ? "parked" : "todo"; return answer; },
    todo_set_done: async (k, id, on) => { st.calls.push(["done", k, id, on]); st.cards = st.cards.filter((c) => c.todo_id !== id); return answer; },
  } };
  CZ.parked.reset(); CZ.todo.reset();
}, CARDS);
const showPage = async (page) => { await page.click('#rail [data-view="parked"]'); await page.waitForSelector("#park-list .ptrow"); };
const rows = (page) => page.$$eval("#park-list .ptrow", (rs) => rs.map((r) => r.querySelector(".nm").textContent.trim() + ":" + r.querySelector(".ct").textContent.trim()));
const cardNames = (page) => page.$$eval("#park-list .mcard .mname", (els) => els.map((e) => e.textContent.trim()));
const summary = async (page) => (await page.textContent("#park-count")).trim();
const flip = async (page, name) => { await page.click(`[data-tpshow="${name}"]`); await page.waitForFunction(([n, v]) => document.querySelector(`[data-tpshow="${n}"]`).getAttribute("aria-checked") === v, [name, "false"]); };

const cases = [
  { name: "todo+parked: the tab has both switches on at first, the To-do section above the Parked section, each with a heading and count; the tab counts open to-dos plus notes", async run({ page }) {
    await installTab(page);
    try {
      await openTab(page);
      same([await sw(page, "todo"), await sw(page, "parked")], ["true", "true"], "both switches on");
      same(await page.$$eval('[data-tpshow]', (els) => els.map((e) => e.getAttribute("role"))), ["switch", "switch"], "real switches");
      same(await sections(page), ["ptodo", "pparked"], "To-do first, Parked below");
      same(await page.$$eval(".ptodo .grp-h .nm, .pparked .grp-h .nm", (els) => els.map((e) => e.textContent.trim())), ["To-do", "Parked"], "headings");
      same(await page.$$eval(".ptodo .grp-h .ct, .pparked .grp-h .ct", (els) => els.map((e) => e.textContent.trim())), ["1", "2"], "counts: one open to-do; one parked to-do and one note");
      same(await openTitles(page), ["Draft the agenda"], "the parked item is not in the To-do section");
      same(await parkedTitles(page), ["Hosting move", "Chase the hosting quote"], "newest first, parked to-do and note together");
      same(await tabText(page), "To-do (3)", "two open items plus the one note");
      ok((await page.textContent(".pparked .dimlink")).trim() === "See all", "See all link");
      await page.click(".pparked .dimlink");
      await page.waitForFunction(() => document.querySelector("main h2") && document.querySelector("main h2").textContent.trim() === "To-do");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: each switch hides its own section; both off shows a one-line hint; the choice is saved as {todo, parked}", async run({ page }) {
    await installTab(page);
    try {
      await openTab(page);
      await flip(page, "todo");
      same(await sections(page), ["pparked"], "To-do off: only Parked");
      same(await page.locator("#todo-new").count(), 0, "no add box");
      same(await stored(page), { todo: false, parked: true }, "saved");
      same(await page.evaluate(() => document.activeElement.dataset.tpshow), "todo", "focus stays on the switch");
      await page.click('[data-tpshow="todo"]');
      await page.waitForFunction(() => document.querySelector(".ptodo"));
      await flip(page, "parked");
      same(await sections(page), ["ptodo"], "Parked off: only To-do");
      same(await stored(page), { todo: true, parked: false }, "saved");
      await flip(page, "todo");
      same(await sections(page), [], "both off: no section");
      ok((await page.textContent(".tp-hint")).includes("switched off"), "one-line hint");
      same(await tabText(page), "To-do (3)", "the tab's number does not follow the switches");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: the switches are remembered after a reload and shared with the To-do page", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-ptab="todo"]');
    await page.waitForSelector(".tp");
    await flip(page, "parked");
    await page.reload();
    await page.waitForSelector("#rail .ritem");
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-ptab="todo"]');
    await page.waitForSelector(".tp");
    same([await sw(page, "todo"), await sw(page, "parked")], ["true", "false"], "kept across the reload");
    await page.click('#rail [data-view="parked"]');
    await page.waitForSelector("#park-list");
    same([await sw(page, "todo"), await sw(page, "parked")], ["true", "false"], "the page shows the same switches");
    await page.click('[data-tpshow="parked"]');
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-ptab="todo"]');
    same(await sw(page, "parked"), "true", "and a change on the page reaches the tab");
  } },
  { name: "todo+parked: a missing, broken or unusable saved choice means both on, and a storage that throws never breaks the switches", async run({ page, context, url }) {
    await context.addInitScript((k) => { try { localStorage.setItem(k, "{not json"); } catch (e) { /* none */ } }, KEY);
    await page.goto(url);
    await page.waitForSelector("#rail .ritem");
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-ptab="todo"]');
    await page.waitForSelector(".tp");
    same([await sw(page, "todo"), await sw(page, "parked")], ["true", "true"], "broken value: both on");
    await context.addInitScript(() => { const boom = () => { throw new Error("storage off"); }; Storage.prototype.getItem = boom; Storage.prototype.setItem = boom; });
    const second = await context.newPage();
    const errors = [];
    second.on("pageerror", (e) => errors.push(e.message));
    await second.goto(url);
    await second.waitForSelector("#rail .ritem");
    await second.click('#rail [data-view="mid-site"]');
    await second.click('[data-ptab="todo"]');
    await second.waitForSelector(".tp");
    await second.click('[data-tpshow="todo"]');
    same(await second.getAttribute('[data-tpshow="todo"]', "aria-checked"), "false", "still switches in memory");
    same(errors, [], "no page error");
  } },
  { name: "todo+parked: a group has no To-do switch or section, only Parked; Parked off gives the hint", async run({ page }) {
    await installTab(page);
    try {
      await page.click('#rail [data-view="alpha-group"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]') && document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (1)");
      await page.click('[data-ptab="todo"]');
      await page.waitForSelector(".pparked .parked-card");
      same(await page.$$eval("[data-tpshow]", (els) => els.map((e) => e.dataset.tpshow)), ["parked"], "only the Parked switch");
      same(await page.locator(".ptodo").count(), 0, "no To-do section");
      await flip(page, "parked");
      same(await sections(page), [], "nothing shown");
      ok((await page.textContent(".tp-hint")).includes("switched off"), "hint");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: a project without a folder (not a group) has Parked only: no To-do switch or section", async run({ page }) {
    await installTab(page);
    try {
      await page.evaluate(() => { CZ.getData().projects.find((p) => p.key === "mid-site").path = ""; });
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForSelector(".pparked .parked-card");
      same(await page.$$eval("[data-tpshow]", (els) => els.map((e) => e.dataset.tpshow)), ["parked"], "only the Parked switch");
      same(await page.locator(".ptodo").count(), 0, "no To-do section");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: a failed to-do read leaves the app's own parked cards in the Parked section and counts them in the tab", async run({ page }) {
    await installTab(page);
    try {
      await page.evaluate((note) => {
        const api = window.pywebview.api;
        api.get_todo = async () => ({ ok: false, message: "no", items: [] });
        api.get_parked_for = async () => ({ ok: true, message: "", items: [note, { ...note, kind: "todo", section: "parked", todo_id: "t9", thread: "Backend card", path: "C:\\Demo\\todo.md#t9", project_key: "mid-site" }] });
        CZ.todo.reset(); CZ.parkedProject.reset();
      }, NOTE);
      await openTab(page);
      same(await parkedTitles(page), ["Hosting move", "Backend card"], "both cards shown");
      same(await tabText(page), "To-do (2)", "the number matches what is shown");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: a waiting value with several dashes reads the same on the tab and on the To-do page", async run({ page }) {
    const waiting = "Alex - sign-off - layout";
    await installTab(page);
    try {
      await page.evaluate((w) => {
        window.__tp.items.find((i) => i.id === "t002").waiting = w;
        window.pywebview.api.get_parked = async () => ({ ok: true, message: "", waiting_on: [], items: [{ kind: "todo", section: "parked", path: "C:\\Demo\\todo.md#t002", folder: "M", project: "Mid Site", project_key: "mid-site", project_path: ["Mid Site"],
          slug: "todo", todo_id: "t002", thread: "Chase the hosting quote", parked: "29 Nov 2026", sort: "2026-11-29", summary: "", waiting: [{ who: "Alex", what: "sign-off - layout", since: "" }], next: "", state: "", open_items: "", error: "", readonly: false }] });
      }, waiting);
      await openTab(page);
      const onTab = (await page.textContent(".pparked .todo-pcard .parked-wait")).trim();
      await page.click('#rail [data-view="parked"]');
      await page.waitForSelector("#park-list .todo-pcard");
      same(onTab, (await page.textContent("#park-list .todo-pcard .parked-wait")).trim(), "tab and page agree");
      same(onTab, "Alex · sign-off - layout", "the rest of the text is kept");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked: parking an item moves it to the Parked section at once, with the switch it came from; the other switch keeps its place", async run({ page }) {
    await installTab(page);
    try {
      await openTab(page);
      await page.click('[data-todopark="t001"]');
      await page.waitForFunction(() => document.querySelectorAll(".pparked .todo-pcard").length === 2);
      same(await openTitles(page), [], "gone from To-do");
      ok((await page.textContent(".ptodo")).includes("Nothing left to do here."), "says nothing is left");
      same((await parkedTitles(page)).includes("Draft the agenda"), true, "in Parked");
      same(await page.$$eval(".ptodo .grp-h .ct, .pparked .grp-h .ct", (els) => els.map((e) => e.textContent.trim())), ["0", "3"], "counts");
      same(await tabText(page), "To-do (3)", "tab unchanged");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked page: the tree holds open to-dos and parked items; open to-dos come first within a project; counts and the summary follow the switches", async run({ page }) {
    await feedPage(page);
    try {
      await showPage(page);
      same(await page.textContent("main h2"), "To-do", "page title");
      same((await page.textContent('#rail [data-view="parked"]')).trim(), "To-do", "nav label");
      same(await rows(page), ["Zeta Works:1", "Alpha Group:1", "Alpha API:1", "Mid Site:3"], "all rows");
      same(await summary(page), "2 to-do · 3 parked", "summary");
      same(await cardNames(page), ["Zeta note", "Draft the agenda", "Hosting move", "Chase the hosting quote"], "Mid Site: the open to-do before its parked items; Alpha API is closed");
      same(await page.$$eval("#park-list .todo-pcard .todo-tag", (els) => els.length), 2, "to-do cards tagged");
      await flip(page, "todo");
      same(await rows(page), ["Zeta Works:1", "Mid Site:2"], "To-do off: Alpha Group had only a to-do, so its branch goes");
      same(await summary(page), "3 parked", "summary");
      await page.click('[data-tpshow="todo"]');
      await flip(page, "parked");
      same(await rows(page), ["Alpha Group:1", "Alpha API:1", "Mid Site:1"], "Parked off: Zeta Works had only a note");
      same(await cardNames(page), ["Draft the agenda"], "only the open to-do");
      same(await summary(page), "2 to-do", "summary");
      await flip(page, "todo");
      same(await rows(page), [], "both off: no rows");
      ok((await page.textContent("#park-list")).includes("switched off"), "hint");
      same(await summary(page), "Both switched off", "summary");
    } finally { await uninstall(page); }
  } },
  { name: "todo+parked page: an open to-do has Park and Done, a parked one Unpark and Done, all calling the app, and the item moves", async run({ page }) {
    await feedPage(page);
    try {
      await showPage(page);
      same(await page.$$eval('[data-todopact="park"]', (els) => els.map((e) => e.dataset.todopid)), ["t001"], "Park on the open item only");
      same(await page.$$eval('[data-todopact="unpark"]', (els) => els.map((e) => e.dataset.todopid)), ["t002"], "Unpark on the parked one");
      await page.click('[data-todopact="park"]');
      await page.waitForFunction(() => !document.querySelector('[data-todopact="park"]'));
      same(await page.$$eval('[data-todopact="unpark"]', (els) => els.map((e) => e.dataset.todopid)), ["t002", "t001"], "now parked, so Unpark");
      same(await summary(page), "1 to-do · 4 parked", "summary follows");
      same((await page.evaluate(() => window.__pg.calls))[0], ["park", "mid-site", "t001", true], "the call");
      await page.click('[data-todopact="done"][data-todopid="t001"]');
      await page.waitForFunction(() => !document.querySelector('[data-todopact="done"][data-todopid="t001"]'));
      same(await summary(page), "1 to-do · 3 parked", "ticked off, so gone");
    } finally { await uninstall(page); }
  } },
];

module.exports = cases;
