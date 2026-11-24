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
];
