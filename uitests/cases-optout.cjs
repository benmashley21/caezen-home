/* UI behaviour cases for the sync opt-outs: the "Share with my other computers" tick box in a project's Edit dialog, the
   "This computer only" marker in the rail and on the project page, and the Settings switch for syncing projects at all. */
const { ok, same, clickItem } = require("./case-helpers.cjs");

const editFromPage = async (page, key) => {
  await page.click(`#rail [data-view="${key}"]`);
  await page.click("[data-projactions]");
  await clickItem(page, "Edit");
  await page.waitForSelector("#pdlg[open]");
};
const railMark = (page, key) => page.locator(`#rail .trow:has([data-view="${key}"]) .localonly`).count();

const cases = [
  { name: "opt-out: Edit offers a ticked Share with my other computers box on a top-level project", async run({ page }) {
    await editFromPage(page, "mid-site");
    ok(await page.isVisible("#pf-share-row"), "box shown");
    same((await page.textContent("#pf-share-row label")).trim(), "Share with my other computers", "label");
    ok(await page.isChecked("#pf-share"), "ticked by default");
    ok(await page.isEnabled("#pf-share"), "enabled on a top-level project");
  } },
  { name: "opt-out: Add project and Misc have no box", async run({ page }) {
    await page.evaluate(() => CZ.projects.openAdd({}));
    await page.waitForSelector("#pdlg[open]");
    ok(!(await page.isVisible("#pf-share-row")), "no box when adding");
    await page.click("#pf-cancel");
    await editFromPage(page, "misc");
    ok(!(await page.isVisible("#pf-share-row")), "no box on Misc");
  } },
  { name: "opt-out: unticking and saving marks the project, its rail row and its sub-projects; ticking again removes it", async run({ page }) {
    same(await railMark(page, "alpha-group"), 0, "no marker to start with");
    await editFromPage(page, "alpha-group");
    await page.uncheck("#pf-share");
    await page.click("#pf-save");
    await page.waitForSelector("#pdlg:not([open])", { state: "attached" });
    same(await railMark(page, "alpha-group"), 1, "rail marker on the project");
    same(await railMark(page, "alpha-api"), 1, "a sub-project follows it");
    same(await page.getAttribute('#rail .trow:has([data-view="alpha-group"]) .localonly', "title"), "This computer only", "marker title");
    same(await page.getAttribute('#rail .trow:has([data-view="alpha-group"]) .localonly', "aria-label"), "This computer only", "marker label");
    same(await railMark(page, "mid-site"), 0, "other projects are shared");
    same((await page.textContent(".phead .localonly")).trim(), "This computer only", "marker with words on the project page");

    await page.click("[data-projactions]");
    await clickItem(page, "Edit");
    await page.waitForSelector("#pdlg[open]");
    ok(!(await page.isChecked("#pf-share")), "the dialog shows it unticked");
    await page.check("#pf-share");
    await page.click("#pf-save");
    await page.waitForSelector("#pdlg:not([open])", { state: "attached" });
    same(await railMark(page, "alpha-group"), 0, "marker gone");
    same(await railMark(page, "alpha-api"), 0, "sub-project marker gone");
  } },
  { name: "opt-out: unticking Share on a project warns that the other computers will drop it; a local-only project does not", async run({ page }) {
    await editFromPage(page, "mid-site");
    ok(!(await page.isVisible("#pf-share-warn")), "no warning while ticked");
    await page.uncheck("#pf-share");
    ok((await page.textContent("#pf-share-warn")).includes("it will be removed from their lists (their folders and chats are left alone)"), "warning text");
    ok(await page.isVisible("#pf-share-warn"), "warning shown after unticking");
    await page.check("#pf-share");
    ok(!(await page.isVisible("#pf-share-warn")), "gone when ticked again");
    await page.uncheck("#pf-share");
    await page.click("#pf-save");
    await page.waitForSelector("#pdlg:not([open])", { state: "attached" });
    await page.click("[data-projactions]");
    await clickItem(page, "Edit");
    await page.waitForSelector("#pdlg[open]");
    ok(!(await page.isVisible("#pf-share-warn")), "already local-only: nothing to warn about");
  } },
  { name: "opt-out: a sub-project's box is greyed and follows the project above it", async run({ page }) {
    await editFromPage(page, "alpha-api");
    ok(await page.isDisabled("#pf-share"), "disabled on a sub-project");
    ok(await page.isChecked("#pf-share"), "ticked while the parent is shared");
    ok((await page.textContent("#pf-share-note")).includes("follows the project above it"), "note");
    await page.click("#pf-cancel");
    await page.evaluate(() => { const d = CZ.getData(); d.projects.find((p) => p.key === "alpha-group").local_only_own = true; CZ.tree.relink(d); CZ.render(); });
    await editFromPage(page, "alpha-api");
    ok(!(await page.isChecked("#pf-share")), "unticked while the parent is kept here");
    ok(await page.isDisabled("#pf-share"), "still disabled");
  } },
  { name: "opt-out: moving the dialog's parent to a project greys the box, back to top level enables it", async run({ page }) {
    await editFromPage(page, "mid-site");
    await page.selectOption("#pf-parent", "zeta-works");
    ok(await page.isDisabled("#pf-share"), "disabled under a parent");
    await page.selectOption("#pf-parent", "");
    ok(await page.isEnabled("#pf-share"), "enabled at top level again");
  } },
  { name: "settings: the Sync projects switch is on by default, saves, and can be searched", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="sync_projects"]');
    ok(await page.isChecked('input[data-setting="sync_projects"]'), "on by default");
    same((await page.textContent('[data-setting-row="sync_projects"] label')).trim(), "Sync projects with my other computers", "label");
    ok((await page.textContent('[data-setting-row="sync_projects"] .shelp')).includes("keeps its own list"), "help says this computer keeps its own list");
    await page.uncheck('input[data-setting="sync_projects"]');
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    ok(!(await page.isChecked('input[data-setting="sync_projects"]')), "stays off");
    same(await page.evaluate(() => window.CAEZEN_SNAPSHOT.sync_projects), false, "saved");
    await page.fill("#set-q", "other computers");
    same(await page.locator('[data-setting-row="sync_projects"]:not([hidden])').count(), 1, "found by search");
  } },
];

module.exports = cases;
