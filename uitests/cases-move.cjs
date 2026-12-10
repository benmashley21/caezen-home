/* UI behaviour cases for the "Move to project" picker (CZ.moveChat in ui/app.js). Same shape as cases.cjs.
   Bug reproduced here: for a chat that sits in a project that has sub-projects (Epsilon, with API Layer and
   Ai Setup), the picker dropped the project's own row but kept its children, so they showed indented under whichever
   project came before it and the way "into a sub-project" was not visible. Fixture: Alpha Group has Alpha API and
   Alpha Web; c04 starts in Alpha API and is put straight into Alpha Group for these cases. */
const { ok, same, menu, toast, chatProject, clickItem, openChatMenu, expectOpen } = require("./case-helpers.cjs");

const C04 = '[data-chatmenu="c04"]';

// The chat list on a project page as an array: a list of chat ids per run of rows, "# Name" per sub-project heading.
const groups = (page) => page.$$eval("#main .pgroups > *", (els) => els.map((el) =>
  el.matches(".grp-h") ? "# " + el.querySelector(".grp-link").textContent.trim() : [...el.querySelectorAll("[data-openrow]")].map((r) => r.dataset.openrow)));

// Puts c04 directly in Alpha Group (as a chat started in the parent's own folder is) and opens its Move list from there.
async function openMoveList(page) {
  await page.evaluate(() => { CZ.getData().chats.find((c) => c.id === "c04").project = "alpha-group"; CZ.render(); });
  await page.click('#rail [data-view="alpha-group"]');
  await openChatMenu(page, C04);
  await clickItem(page, "Move…");
  await expectOpen(page, "chat", "Move to project", "Move list");
}
const rows = (page) => page.$$eval("#menu .ritem", (els) => els.map((e) => ({
  name: e.querySelector(".nm").textContent.trim(), indent: parseInt(e.style.paddingLeft, 10), current: e.getAttribute("aria-disabled") === "true" })));

// The Move list for chat `id` (from its project's page) as rows, then closed again.
const listFor = async (page, id, key) => {
  await page.click(`#rail [data-view="${key}"]`);
  await openChatMenu(page, `[data-chatmenu="${id}"]`);
  await clickItem(page, "Move…");
  await expectOpen(page, "chat", "Move to project", "Move list");
  const r = await rows(page);
  await page.keyboard.press("Escape");
  return r;
};
const CHAT_OF = { "Zeta Works": ["c01", "zeta-works"], "Mid Site": ["c02", "mid-site"], Misc: ["c07", "misc"], "Old Stuff": ["c09", "old-stuff"], "Alpha API": ["c11", "alpha-api"], "Alpha Web": ["c05", "alpha-web"] };

module.exports = [
  { name: "move list: a parent project's own row stays, with its sub-projects under it", async run({ page }) {
    await openMoveList(page);
    const r = await rows(page);
    const i = r.findIndex((x) => x.name === "Alpha Group");
    ok(i >= 0, `the chat's own project is missing from the list: ${JSON.stringify(r.map((x) => x.name))}`);
    ok(r[i].current, "the chat's own project should be marked current (not pickable)");
    same(r.slice(i + 1, i + 3).map((x) => x.name), ["Alpha API", "Alpha Web"], "rows under Alpha Group");
    ok(r[i + 1].indent > r[i].indent && r[i + 2].indent > r[i].indent, `sub-projects should be indented under Alpha Group: ${JSON.stringify(r.slice(i, i + 3))}`);
    same(r.filter((x) => x.current).length, 1, "rows marked current");
  } },
  { name: "move list: the current project's row does nothing; a sub-project's row moves the chat into it", async run({ page }) {
    await openMoveList(page);
    await page.locator("#menu .ritem", { hasText: "Alpha Group" }).first().click({ force: true });  // a user can click it; playwright refuses aria-disabled unless forced
    ok((await menu(page)).open, "clicking the current project closed the list");
    same(await chatProject(page, "c04"), "alpha-group", "project after clicking the current row");
    await clickItem(page, "Alpha Web");
    await page.waitForFunction(() => CZ.getData().chats.find((c) => c.id === "c04").project === "alpha-web");
    same(await chatProject(page, "c04"), "alpha-web", "project after picking Alpha Web");
  } },
  { name: "move list: the current row is marked, and stays in its place, when its project is first or last in the list", async run({ page }) {
    const [id0, key0] = CHAT_OF["Zeta Works"];
    const base = await listFor(page, id0, key0);
    const first = base[0].name, last = base[base.length - 1].name;
    ok(CHAT_OF[first] && CHAT_OF[last] && first !== last, `first/last rows not in the fixture map: ${first}, ${last}`);
    for (const [name, at] of [[first, 0], [last, base.length - 1]]) {
      const [id, key] = CHAT_OF[name];
      const r = await listFor(page, id, key);
      same(r.length, base.length, `rows in the list for ${name}`);
      same(r.filter((x) => x.current).map((x) => x.name), [name], `current row for a chat in ${name}`);
      same(r.findIndex((x) => x.current), at, `position of the current row (${name})`);
    }
  } },
  { name: "keyboard: Enter on a row's ⋯ button opens its menu, not the chat; Enter on the row opens the chat; Move… then Enter picks a project", async run({ page }) {
    await page.click('#rail [data-view="alpha-group"]');
    await page.focus(C04);
    await page.keyboard.press("Enter");
    await expectOpen(page, "chat", null, "menu after Enter on ⋯");
    ok((await menu(page)).open, "Enter on the ⋯ button did not open the menu");
    same(await page.locator("[data-close-tab]").count(), 0, "tabs opened by Enter on the ⋯ button");
    await clickItem(page, "Move…");
    await page.waitForSelector("#menu .ritem");
    await page.locator("#menu .ritem", { hasText: "Alpha Web" }).focus();
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => CZ.getData().chats.find((c) => c.id === "c04").project === "alpha-web");
    await page.focus('#main [data-openrow="c05"]');
    await page.keyboard.press("Enter");
    await page.waitForSelector("[data-close-tab]");
  } },
  { name: "move list: arrow keys skip the current project's row", async run({ page }) {
    await openMoveList(page);
    const first = await page.evaluate(() => document.activeElement.querySelector(".nm").textContent.trim());
    ok(first !== "Alpha Group", `focus starts on the current project's row (${first})`);
    for (let n = 0; n < 12; n++) {
      await page.keyboard.press("ArrowDown");
      const name = await page.evaluate(() => document.activeElement.closest("#menu") ? document.activeElement.querySelector(".nm").textContent.trim() : "");
      ok(name && name !== "Alpha Group", `ArrowDown reached "${name}"`);
    }
  } },

  { name: "parent page: its own chats first, then each sub-project's chats under that sub-project's heading", async run({ page }) {
    await page.evaluate(() => { CZ.getData().chats.find((c) => c.id === "c04").project = "alpha-group"; CZ.render(); });
    await page.click('#rail [data-view="alpha-group"]');
    same(await groups(page), [["c04"], "# Alpha API", ["c11"], "# Alpha Web", ["c05"]], "the Alpha Group page");
    same(await page.locator("#main [data-openrow]").count(), 3, "chat rows: the subtree is still all listed");
  } },
  { name: "parent page: no chats of its own means no leading list, the first thing is a heading", async run({ page }) {
    await page.click('#rail [data-view="alpha-group"]');
    same(await groups(page), ["# Alpha API", ["c04", "c11"], "# Alpha Web", ["c05"]], "the Alpha Group page, nothing in the parent itself");
  } },
  { name: "parent page: a redraw from the poll keeps focus on the sub-project heading, not the card's Open button", async run({ page }) {
    await page.click('#rail [data-view="alpha-group"]');
    const head = '#main .grp-h [data-view="alpha-web"]';
    await page.evaluate(() => {
      window.pywebview = { api: new Proxy({}, { get: (_, n) => async () => {
        if (n !== "poll_data") return null;
        return window.__poll;
      } }) };
      const d = JSON.parse(JSON.stringify(CZ.getData()));
      d.chats.unshift({ id: "c98", title: "Poll-made chat", mtime: d.now, msgs: 1, cwd: "C:/Fixture", project: "alpha-web", pinned: false, archived: false, job: null });
      window.__poll = d;
    });
    await page.focus(head);
    await page.evaluate(() => CZ.live.pollNow());
    await page.waitForSelector('#main [data-openrow="c98"]');
    same(await page.evaluate(() => !!document.activeElement.closest(".grp-h") && document.activeElement.dataset.grp), "alpha-web", "focused element after the redraw");
  } },
  { name: "parent page: moving a chat into a sub-project takes it out of the parent's own list, and the toast names the target", async run({ page }) {
    await page.evaluate(() => { CZ.getData().chats.find((c) => c.id === "c04").project = "alpha-group"; CZ.render(); });
    await page.click('#rail [data-view="alpha-group"]');
    await openChatMenu(page, C04);
    await clickItem(page, "Move…");
    await clickItem(page, "Alpha Web");
    await page.waitForFunction(() => document.querySelector("#toast") && !document.querySelector("#toast").hidden);
    same(await toast(page), "Moved “Add pagination to the orders endpoint” to Alpha Web", "toast");
    same(await groups(page), ["# Alpha API", ["c11"], "# Alpha Web", ["c04", "c05"]], "the Alpha Group page after the move");
  } },
  { name: "parent page: a group's chats keep pinned first, then newest; its heading opens that project", async run({ page }) {
    await page.evaluate(() => { CZ.getData().chats.find((c) => c.id === "c11").pinned = true; CZ.render(); });
    await page.click('#rail [data-view="alpha-group"]');
    same(await groups(page), ["# Alpha API", ["c11", "c04"], "# Alpha Web", ["c05"]], "the Alpha Group page with c11 pinned");
    await page.click('#main .grp-h [data-view="alpha-web"]');
    await page.waitForFunction(() => document.querySelector("#main h2") && document.querySelector("#main h2").textContent === "Alpha Web");
  } },
  { name: "project page: no sub-project chats means the same flat list as before, no headings", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    same(await page.locator("#main .grp-h").count(), 0, "headings on a project without sub-projects");
    same(await page.locator("#main .rows [data-openrow]").count(), 3, "Mid Site rows");
  } },
  { name: "add project: the new folder's location follows the chosen parent's child_home until a location is picked", async run({ page }) {
    await page.evaluate(() => {
      const by = (k) => CZ.getData().projects.find((p) => p.key === k);
      by("zeta-works").child_home = "C:\\Fixture\\Home";  // as the app reports it for a parent that sits in a repository
      by("alpha-group").child_home = "C:\\Fixture\\alpha";
      CZ.projects.openAdd({});
    });
    await page.waitForSelector("#pdlg[open]");
    same(await page.inputValue("#pf-loc"), "D:\\Work\\Projects", "no parent: the Projects folder");
    await page.selectOption("#pf-parent", "zeta-works");
    same(await page.inputValue("#pf-loc"), "C:\\Fixture\\Home", "create mode follows the parent's child_home, not its own folder");
    await page.selectOption("#pf-parent", "alpha-group");
    same(await page.inputValue("#pf-loc"), "C:\\Fixture\\alpha", "and changes with the parent");
    await page.fill("#pf-loc", "C:\\Picked");
    await page.selectOption("#pf-parent", "zeta-works");
    same(await page.inputValue("#pf-loc"), "C:\\Picked", "a location the user typed stays");
    await page.click("#pf-cancel");
    await page.evaluate(() => CZ.projects.openAdd({ parent: "zeta-works" }));
    await page.waitForSelector("#pdlg[open]");
    same(await page.inputValue("#pf-loc"), "C:\\Fixture\\Home", "Add sub-project starts in the parent's home");
    await page.click("#pf-cancel");
  } },
  { name: "project menu: 'Move sub-project folders inside' shows only for a project with folders out of place", async run({ page }) {
    await page.evaluate(() => { CZ.getData().projects.find((p) => p.key === "zeta-works").gather_count = 2; CZ.render(); });
    await page.click('#rail [data-view="zeta-works"]');
    await page.click('[data-projactions="zeta-works"]');
    ok((await menu(page)).items.includes("Move sub-project folders inside"), "item missing when gather_count is 2");
    await page.keyboard.press("Escape");
    await page.click('#rail [data-view="mid-site"]');
    await page.click('[data-projactions="mid-site"]');
    ok(!(await menu(page)).items.includes("Move sub-project folders inside"), "item shown with nothing out of place");
  } },
];
