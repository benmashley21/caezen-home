/* UI behaviour cases for the To-do section of a project's To-do tab, and the parked to-do cards on the To-do page and the
   tab's Parked section. The switches and the page's open items are in cases-todoparked.cjs. Same shape as cases.cjs. A fake app (window.pywebview.api) keeps the list in memory and records its calls; the
   project is Mid Site. Every name is invented. */
const { ok, same } = require("./case-helpers.cjs");

const install = (page, items, extra = {}) => page.evaluate(([init, more]) => {
  const mk = (o) => ({ id: "", title: "", done: false, parked: false, waiting: "", next: "", note: "", from: "", added: "2026-12-01", done_on: "", readonly: false, problem: "", ...o });
  const st = window.__todo = { items: init.map(mk), calls: [], reads: 0, seq: 100, gone: false };
  const answer = (good = true, message = "") => ({ ok: good, message, items: st.items.map((i) => ({ ...i })), exists: true });
  const find = (id) => st.items.find((i) => i.id === id);
  const place = (it, done) => { st.items.splice(st.items.indexOf(it), 1); st.items.splice(done ? st.items.length : st.items.filter((i) => !i.done).length, 0, it); };
  window.pywebview = { api: {
    get_todo: async () => { st.reads++; return answer(); },
    todo_add: async (k, t) => { st.calls.push(["add", k, t]); if (!t.trim()) return answer(false, "Type what needs doing first.");
      st.items.splice(st.items.filter((i) => !i.done).length, 0, mk({ id: `t${++st.seq}`, title: t.trim(), from: "Caezen Home" })); return answer(); },
    todo_set_done: async (k, id, on) => { st.calls.push(["done", k, id, on]); const it = find(id); if (!it || st.gone) return answer(false, "That to-do changed elsewhere, so the list was reloaded."); it.done = on; it.done_on = on ? "2026-12-02" : ""; place(it, on); return answer(); },
    todo_set_parked: async (k, id, on) => { st.calls.push(["park", k, id, on]); const it = find(id); if (!it) return answer(false, "gone"); it.parked = on; return answer(); },
    todo_edit: async (k, id, t) => { st.calls.push(["edit", k, id, t]); const it = find(id); if (!it) return answer(false, "gone"); it.title = t.trim(); return answer(); },
    todo_delete: async (k, id) => { st.calls.push(["delete", k, id]); st.items.splice(st.items.indexOf(find(id)), 1); return answer(); },
    get_parked_for: async () => ({ ok: true, message: "", items: [] }), get_parked: async () => ({ ok: true, message: "", items: [], waiting_on: [] }), ...Object.fromEntries(Object.entries(more).map(([k, src]) => [k, (0, eval)(`(${src})`)])),
  } };
  CZ.todo.reset(); CZ.parkedProject.reset(); CZ.parked.reset();
}, [items, extra]);
const uninstall = (page) => page.evaluate(() => { delete window.pywebview; delete window.__todo; CZ.todo.reset(); CZ.parkedProject.reset(); CZ.parked.reset(); });
const openTab = async (page) => {
  await page.click('#rail [data-view="mid-site"]');
  await page.click('[data-ptab="todo"]');
  await page.waitForSelector(".ptodo");
};
const titles = (page, list = "Open to-dos") => page.$$eval(`.ptodo [aria-label="${list}"] .todo-title`, (els) => els.map((e) => e.textContent.trim()));
const calls = (page) => page.evaluate(() => window.__todo.calls);
const tabText = (page) => page.evaluate(() => document.querySelector('[data-ptab="todo"]').textContent.trim());
const SOME = [
  { id: "t001", title: "Send the invoice export", waiting: "Alex - sign-off", next: "send it once signed off", from: "Acme Portal" },
  { id: "t002", title: "Check the VAT column" },
  { id: "t003", title: "Rework the login page", done: true, done_on: "2026-12-01" },
];
const HOSTING = { id: "t010", title: "Chase the hosting quote", added: "2026-11-29", parked: true };  // one parked item, for the Parked section

const cases = [
  { name: "todo: one To-do (N) tab, last, with no separate Parked tab; N is open items plus park notes shown; a group has none until something is parked", async run({ page }) {
    await install(page, SOME);
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (2)");
      same(await page.$$eval(".ptabs .ptab", (els) => els.map((e) => e.dataset.ptab)), ["chats", "memory", "agents", "todo"], "tab order: To-do last, no Parked tab");
      await page.click('#rail [data-view="alpha-group"]');
      same(await page.locator('[data-ptab="todo"]').count(), 0, "no To-do tab on a group with nothing parked");
    } finally { await uninstall(page); }
  } },
  { name: "todo: loading then the empty state, which says chats can add with /todo", async run({ page }) {
    await install(page, [], { get_todo: `() => new Promise((r) => { window.__release = () => r({ ok: true, message: "", items: [], exists: false }); })` });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      ok((await page.textContent(".ptodo")).includes("Loading"), "loading first");
      ok(!(await page.textContent(".ptodo")).includes("Nothing on the to-do list"), "never claims empty before the read");
      await page.evaluate(() => window.__release());
      await page.waitForFunction(() => document.querySelector(".ptodo").textContent.includes("Nothing on the to-do list"));
      ok((await page.textContent(".ptodo")).includes("/todo"), "mentions /todo");
      same(await tabText(page), "To-do (0)", "count");
    } finally { await page.evaluate(() => { delete window.__release; }); await uninstall(page); }
  } },
  { name: "todo: a failed first read says so", async run({ page }) {
    await install(page, [], { get_todo: `async () => ({ ok: false, message: "todo.md isn't valid UTF-8 text, so it was left alone.", items: [] })` });
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForFunction(() => document.querySelector(".ptodo").textContent.includes("valid UTF-8"));
    } finally { await uninstall(page); }
  } },
  { name: "todo: open items show title and the waiting line, each with an off Parked switch; the open list is labelled for screen readers", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      same(await titles(page), ["Send the invoice export", "Check the VAT column"], "open items in order");
      const first = page.locator(".todo-item").first();
      ok((await first.textContent()).includes("Waiting on: Alex - sign-off"), "waiting");
      ok((await first.textContent()).includes("Next: send it once signed off") && (await first.textContent()).includes("from Acme Portal") && (await first.textContent()).includes("added 2026-12-01"), "meta");
      same(await page.getAttribute('[data-todopark="t001"]', "aria-checked"), "false", "switch off");
      same(await page.getAttribute('[data-todopark="t002"]', "aria-checked"), "false", "switch off for the other");
      same(await page.getAttribute('[data-tododone="t002"]', "aria-label"), "Done: Check the VAT column", "checkbox label");
    } finally { await uninstall(page); }
  } },
  { name: "todo: Enter in the Add box adds the item, clears the box and keeps focus; an empty Enter adds nothing and says why", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      await page.fill("#todo-new", "Call Acme about the layout");
      await page.press("#todo-new", "Enter");
      await page.waitForFunction(() => document.querySelectorAll('.ptodo [aria-label="Open to-dos"] .todo-item').length === 3);
      same(await titles(page), ["Send the invoice export", "Check the VAT column", "Call Acme about the layout"], "added after the open ones");
      same(await page.inputValue("#todo-new"), "", "box cleared");
      same(await page.evaluate(() => document.activeElement.id), "todo-new", "focus stays in the box");
      same((await calls(page))[0], ["add", "mid-site", "Call Acme about the layout"], "the call");
      await page.press("#todo-new", "Enter");
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Type what needs doing"));
      same(await tabText(page), "To-do (3)", "count unchanged");
    } finally { await uninstall(page); }
  } },
  { name: "todo: ticking the box moves an item to a collapsed Done (N) group; unticking brings it back", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      same(await page.locator('[aria-label="Done to-dos"]').count(), 0, "Done group starts collapsed");
      same((await page.textContent("[data-tododonetoggle]")).trim(), "Done (1)", "done count");
      await page.click('[data-tododone="t002"]');
      await page.waitForFunction(() => document.querySelector("[data-tododonetoggle]").textContent.trim() === "Done (2)");
      same(await titles(page), ["Send the invoice export"], "left the open list");
      same(await tabText(page), "To-do (1)", "tab count follows");
      same((await calls(page))[0], ["done", "mid-site", "t002", true], "the call");
      await page.click("[data-tododonetoggle]");
      same(await page.getAttribute("[data-tododonetoggle]", "aria-expanded"), "true", "expanded");
      same(await titles(page, "Done to-dos"), ["Rework the login page", "Check the VAT column"], "done items");
      ok(await page.isChecked('[data-tododone="t002"]'), "ticked in the done list");
      await page.click('[data-tododone="t002"]');
      await page.waitForFunction(() => document.querySelector("[data-tododonetoggle]").textContent.trim() === "Done (1)");
      same(await titles(page), ["Send the invoice export", "Check the VAT column"], "back in the open list");
    } finally { await uninstall(page); }
  } },
  { name: "todo: an item's Parked switch is a real switch that moves it into the Parked section below, and Unpark there moves it back", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      same(await page.getAttribute('[data-todopark="t002"]', "role"), "switch", "role");
      await page.click('[data-todopark="t002"]');
      await page.waitForFunction(() => document.querySelector(".pparked .todo-pcard"));
      same(await titles(page), ["Send the invoice export"], "left the To-do section");
      same(await page.$$eval(".pparked .todo-pcard .mname", (els) => els.map((e) => e.textContent.trim())), ["Check the VAT column"], "now in the Parked section");
      same(await page.$$eval(".ptodo .grp-h .ct, .pparked .grp-h .ct", (els) => els.map((e) => e.textContent.trim())), ["1", "1"], "section counts");
      same(await tabText(page), "To-do (2)", "parked items still count as open");
      await page.click('.pparked [data-todopact="unpark"]');
      await page.waitForFunction(() => !document.querySelector(".pparked .todo-pcard"));
      same(await titles(page), ["Send the invoice export", "Check the VAT column"], "back in the To-do section");
      same((await calls(page)).map((c) => c.slice(0, 4)), [["park", "mid-site", "t002", true], ["park", "mid-site", "t002", false]], "calls");
    } finally { await uninstall(page); }
  } },
  { name: "todo: clicking a title edits it; Enter saves, Esc cancels, and a background refresh never redraws over the edit", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      await page.click('[data-todoedit="t002"]');
      same(await page.evaluate(() => document.activeElement.className), "todo-edit", "the edit box has focus");
      await page.fill(".todo-edit", "Check the VAT column and rounding");
      await page.evaluate(() => { window.__todo.items[0].title = "Changed by a chat"; });
      await page.waitForTimeout(2300);
      await page.evaluate(() => CZ.live.pollNow && CZ.live.pollNow({ queue: true }));
      same(await page.inputValue(".todo-edit"), "Check the VAT column and rounding", "still being edited, text kept");
      same(await titles(page), ["Send the invoice export"], "the other change is not drawn while a title is being edited (the open list holds only the title buttons)");
      await page.press(".todo-edit", "Escape");
      same(await titles(page), ["Changed by a chat", "Check the VAT column"], "after Esc the page shows the fresher list, with the title unchanged");
      same((await calls(page)).filter((c) => c[0] === "edit").length, 0, "nothing saved");
      await page.click('[data-todoedit="t002"]');
      await page.fill(".todo-edit", "Check the VAT column and rounding");
      await page.press(".todo-edit", "Enter");
      await page.waitForFunction(() => document.querySelector('[data-todoedit="t002"]') && document.querySelector('[data-todoedit="t002"]').textContent.includes("rounding"));
      same((await calls(page)).filter((c) => c[0] === "edit"), [["edit", "mid-site", "t002", "Check the VAT column and rounding"]], "saved once");
      same(await page.evaluate(() => document.activeElement.dataset.todoedit), "t002", "focus back on the title");
    } finally { await uninstall(page); }
  } },
  { name: "todo: delete asks first; Cancel keeps the item, Delete removes it", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      await page.click('[data-tododel="t002"]');
      await page.waitForSelector("#cdlg[open]");
      ok((await page.textContent("#cdlg-text")).includes("Check the VAT column"), "names the item");
      await page.click("#cdlg-cancel");
      await page.waitForSelector("#cdlg:not([open])", { state: "attached" });
      same((await calls(page)).length, 0, "nothing deleted");
      await page.click('[data-tododel="t002"]');
      await page.waitForSelector("#cdlg[open]");
      await page.click("#cdlg-ok");
      await page.waitForFunction(() => !document.querySelector('[data-todoedit="t002"]'));
      same((await calls(page))[0], ["delete", "mid-site", "t002"], "deleted");
    } finally { await uninstall(page); }
  } },
  { name: "todo: an item changed elsewhere shows the app's message and the reloaded list", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      await page.evaluate(() => { window.__todo.gone = true; });
      await page.click('[data-tododone="t002"]');
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("changed elsewhere"));
      same(await titles(page), ["Send the invoice export", "Check the VAT column"], "list as the app answered");
      ok(!(await page.isChecked('[data-tododone="t002"]')), "the box is back to unticked");
    } finally { await uninstall(page); }
  } },
  { name: "todo: everything from the file is escaped; an item with no id is read-only with its reason", async run({ page }) {
    await install(page, [{ id: "t009", title: "<img src=x onerror=alert(1)> & <b>bold</b>", waiting: "<i>Alex</i> - \"x\"", from: "<u>chat</u>" },
      { id: "", title: "No id here", readonly: true, problem: "This item has no id, so it can only be changed in the file." }]);
    try {
      await openTab(page);
      same(await page.locator(".ptodo img, .ptodo b, .ptodo i, .ptodo u").count(), 0, "no markup from the file");
      ok((await page.textContent(".ptodo")).includes("<b>bold</b>"), "shown as text");
      same(await page.isDisabled('.todo-item:nth-child(2) .todo-chk'), true, "read-only item cannot be ticked");
      same(await page.locator('.todo-item:nth-child(2) [data-todoedit], .todo-item:nth-child(2) [data-todopark], .todo-item:nth-child(2) [data-tododel]').count(), 0, "no controls");
      ok((await page.textContent(".ptodo")).includes("can only be changed in the file"), "reason shown");
    } finally { await uninstall(page); }
  } },
  { name: "todo: refresh rules - read again when stale and redraw only if changed, not while typing; Refresh clears the cache", async run({ page }) {
    await install(page, SOME);
    try {
      await openTab(page);
      const reads = () => page.evaluate(() => window.__todo.reads);
      const before = await reads();
      await page.evaluate(() => { window.__todo.items.push({ id: "t004", title: "Added by a chat", done: false, parked: false, waiting: "", next: "", note: "", from: "", added: "", done_on: "", readonly: false, problem: "" }); });
      await page.click('#rail [data-view="home"]');
      await page.waitForTimeout(2200);
      await page.click('#rail [data-view="mid-site"]');
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (3)");
      ok((await reads()) > before, "read again after 2 s");
      await page.click('[data-ptab="todo"]');
      await page.fill("#todo-new", "half typed");
      await page.evaluate(() => { window.__todo.items.push({ id: "t005", title: "Second chat item", done: false, parked: false, waiting: "", next: "", note: "", from: "", added: "", done_on: "", readonly: false, problem: "" }); });
      await page.waitForTimeout(2300);
      await page.evaluate(() => CZ.render());  // a draw while typing: the draft survives it
      same(await page.inputValue("#todo-new"), "half typed", "draft kept");
      await page.fill("#todo-new", "");
      await page.evaluate(() => { CZ.todo.reset(); });
      await page.evaluate(() => CZ.load(true));
      await page.waitForFunction(() => document.querySelectorAll('.ptodo [aria-label="Open to-dos"] .todo-item').length === 4);
    } finally { await uninstall(page); }
  } },
  { name: "todo: parked to-dos show on the To-do page with a to-do tag, project and waiting line, with Unpark and Done that call the app", async run({ page }) {
    const card = (extra) => ({ kind: "todo", path: "C:\\Demo\\todo.md#t001", folder: "M", project: "Mid Site", project_key: "mid-site", project_path: ["Mid Site"], slug: "todo", todo_id: "t001",
      thread: "Send the <b>invoice</b> export", parked: "1 Dec 2026", sort: "2026-12-01", summary: "", waiting: [{ who: "Alex", what: "sign-off", since: "" }], next: "send it once signed off", state: "", open_items: "", error: "", readonly: false, ...extra });
    await install(page, SOME, { get_parked: `async () => ({ ok: true, message: "", waiting_on: ["Alex"], items: window.__parked.slice() })` });
    await page.evaluate((c) => { window.__parked = [c]; }, card());
    try {
      await page.click('#rail [data-view="parked"]');
      await page.waitForSelector("#park-list .todo-pcard");
      const text = await page.textContent("#park-list .todo-pcard");
      ok(text.includes("to-do") && text.includes("Alex · sign-off") && text.includes("send it once signed off"), "tag, waiting, next");
      same(await page.$$eval("#park-list .ptrow .nm", (els) => els.map((e) => e.textContent.trim())), ["Mid Site"], "under its project");
      same(await page.locator("#park-list .todo-pcard b").count(), 0, "title escaped");
      same(await page.locator("#park-list [data-parkedopen]").count(), 0, "no Open note for a to-do");
      await page.evaluate(() => { window.__parked.length = 0; });
      await page.click('[data-todopact="unpark"]');
      await page.waitForFunction(() => window.__todo.calls.length === 1);
      same((await calls(page))[0], ["park", "mid-site", "t001", false], "Unpark calls the app");
      await page.waitForFunction(() => !document.querySelector("#park-list .todo-pcard"));
    } finally { await page.evaluate(() => { delete window.__parked; }); await uninstall(page); }
  } },
  { name: "todo: the Done button on a parked to-do ticks it off; one with no project shows no buttons", async run({ page }) {
    const card = (extra) => ({ kind: "todo", path: "C:\\Demo\\todo.md#t001", folder: "M", project: "Mid Site", project_key: "mid-site", project_path: ["Mid Site"], slug: "todo", todo_id: "t001",
      thread: "Send the export", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "", readonly: false, ...extra });
    await install(page, SOME, { get_parked: `async () => ({ ok: true, message: "", waiting_on: [], items: window.__parked.slice() })` });
    await page.evaluate((cs) => { window.__parked = cs; }, [card(), card({ path: "C:\\Demo\\todo.md#t7", todo_id: "t7", project_key: "", thread: "Orphan" })]);
    try {
      await page.click('#rail [data-view="parked"]');
      await page.waitForSelector("#park-list .todo-pcard");
      same(await page.locator('[data-todopact="done"]').count(), 1, "only the one with a project has buttons");
      ok((await page.textContent("#park-list")).includes("Open its project to change it."), "says where to go");
      await page.click('[data-todopact="done"]');
      await page.waitForFunction(() => window.__todo.calls.length === 1);
      same((await calls(page))[0], ["done", "mid-site", "t001", true], "Done calls the app");
    } finally { await page.evaluate(() => { delete window.__parked; }); await uninstall(page); }
  } },
  { name: "todo: a parked to-do in a project's Parked section has Unpark and Done, shows its waiting line and date, and is counted once in the tab", async run({ page }) {
    await install(page, [...SOME, { ...HOSTING, waiting: "Sam - revised price", next: "ring on Monday" }]);
    try {
      await openTab(page);
      same(await tabText(page), "To-do (3)", "two open and one parked, each counted once");
      same(await titles(page), ["Send the invoice export", "Check the VAT column"], "the parked one is not in the To-do section");
      const text = await page.textContent(".pparked .todo-pcard");
      ok(text.includes("Chase the hosting quote") && text.includes("Sam · revised price") && text.includes("ring on Monday") && text.includes("added 29 Nov 2026"), "card text");
      await page.click('.pparked [data-todopact="done"]');
      await page.waitForFunction(() => !document.querySelector(".pparked .todo-pcard"));
      same((await calls(page))[0], ["done", "mid-site", "t010", true], "call");
      same(await tabText(page), "To-do (2)", "ticked off, so no longer counted");
    } finally { await uninstall(page); }
  } },
  { name: "todo: with the To-do list not readable, the app's own parked to-do cards still fill the Parked section", async run({ page }) {
    const item = { kind: "todo", section: "parked", path: "C:\\Demo\\todo.md#t001", folder: "M", project: "Mid Site", project_key: "mid-site", project_path: ["Mid Site"], own: true, slug: "todo", todo_id: "t001",
      thread: "Send the export", parked: "", sort: "2026-12-01", summary: "", waiting: [], next: "", state: "", open_items: "", error: "", readonly: false };
    await install(page, [], { get_todo: `async () => ({ ok: false, message: "no", items: [] })`, get_parked_for: `async () => ({ ok: true, message: "", items: [window.__card] })` });
    await page.evaluate((c) => { window.__card = c; }, item);
    try {
      await page.click('#rail [data-view="mid-site"]');
      await page.click('[data-ptab="todo"]');
      await page.waitForSelector(".pparked .todo-pcard");
      await page.waitForFunction(() => document.querySelector('[data-ptab="todo"]').textContent.trim() === "To-do (1)");
    } finally { await page.evaluate(() => { delete window.__card; }); await uninstall(page); }
  } },
  { name: "todo: in the preview (no app) the tab still works from an in-memory list", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-ptab="todo"]');
    await page.waitForFunction(() => document.querySelector(".ptodo").textContent.includes("Nothing on the to-do list"));
    await page.fill("#todo-new", "A preview item");
    await page.press("#todo-new", "Enter");
    await page.waitForSelector('[data-tododone]');
    same(await titles(page), ["A preview item"], "added");
    await page.click("[data-tododone]");
    await page.waitForFunction(() => document.querySelector("[data-tododonetoggle]"));
  } },
  { name: "todo: a refused change with no list in the answer keeps the list on screen and says why; a long title survives the edit box", async run({ page }) {
    const long = "Long title ".repeat(30).trim();
    await install(page, [...SOME, { id: "t004", title: long }], { todo_add: `async () => ({ ok: false, message: "todo.md isn't valid UTF-8 text, so it was left alone.", exists: true })` });
    try {
      await openTab(page);
      await page.fill("#todo-new", "More");
      await page.press("#todo-new", "Enter");
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("valid UTF-8"));
      same((await titles(page)).length, 3, "the list is still shown, not replaced by an empty one");
      same(await page.inputValue("#todo-new"), "More", "the draft is kept");
      await page.click('[data-todoedit="t004"]');
      same(await page.inputValue(".todo-edit"), long, "the whole title is in the edit box");
      await page.press(".todo-edit", "Escape");
      await page.click('[data-todoedit="t004"]');
      await page.evaluate(() => document.querySelector(".todo-edit").blur());
      await page.waitForTimeout(200);
      same((await calls(page)).filter((c) => c[0] === "edit").length, 0, "leaving the box unchanged saves nothing");
    } finally { await uninstall(page); }
  } },
];

module.exports = cases;
