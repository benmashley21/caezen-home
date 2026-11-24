/* Shared fixture constants and page helpers for the UI behaviour cases (cases*.cjs). */
const CUSTOM = ["Zeta Works", "Alpha Group", "Mid Site", "Misc"];
const AZ = ["Alpha Group", "Mid Site", "Zeta Works", "Misc"];
// Recent ranks a project by its newest chat, pinned or not: Mid Site 20 min (c06), Zeta Works 4 h (pinned c01), Misc 1 d.
const RECENT = ["Mid Site", "Zeta Works", "Alpha Group", "Misc"];
const C06 = '[data-chatmenu="c06"]';
const C06_TITLE = "Write the release notes";

const ok = (cond, msg) => { if (!cond) throw new Error(msg); };
const same = (got, want, what) => ok(JSON.stringify(got) === JSON.stringify(want), `${what}: expected ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);

const topProjects = (page) => page.$$eval("#rail .trow", (rows) =>
  rows.filter((r) => r.style.getPropertyValue("--d") === "0").map((r) => r.querySelector(".nm").textContent.trim()));
const menu = (page) => page.evaluate(() => {
  const m = document.getElementById("menu");
  const lbl = m.querySelector(".lbl");
  return { open: !m.hidden, owner: m.dataset.owner || "", label: lbl ? lbl.textContent.trim() : "",
    items: [...m.querySelectorAll(".ritem")].map((b) => b.textContent.trim()) };
});
const focused = (page) => page.evaluate(() => { const a = document.activeElement; return { id: a.id || "", chatmenu: a.dataset ? a.dataset.chatmenu || "" : "" }; });
const toast = (page) => page.evaluate(() => { const t = document.getElementById("toast"); return t.hidden ? "" : t.textContent; });
const sortMode = (page) => page.evaluate(() => CZ.getSortMode());
const chatProject = (page, id) => page.evaluate((i) => CZ.getData().chats.find((c) => c.id === i).project, id);
// The name dialog is shut AND its New chat call has finished. `dialog.open` goes false inside close(), but the close
// event (which hands the name on, starts the tab and returns focus) is a later task, so "not open" alone is too early.
const dialogDone = async (page) => {
  await page.waitForSelector("#ncdlg:not([open])", { state: "attached" });
  await page.waitForFunction(() => !CZNewChat.busy());
};
const clickItem = (page, label) => page.locator("#menu .ritem", { hasText: label }).first().click();
const openChatMenu = async (page, sel = C06) => { await page.click(sel); await page.waitForFunction(() => !document.getElementById("menu").hidden); };
const expectOpen = async (page, owner, label, what) => {
  const m = await menu(page);
  ok(m.open && m.owner === owner, `${what}: expected the ${owner} menu open, got ${JSON.stringify(m)}`);
  if (label) ok(m.label === label, `${what}: expected menu titled "${label}", got "${m.label}"`);
};
// A row near the bottom of the list: its ⋯ stays clear of a menu dropped from the header at the top right.
const LAST_CHAT = '[data-chatmenu="c10"]';
const LAST_TITLE = "Brainstorm the newsletter";

module.exports = { CUSTOM, AZ, RECENT, C06, C06_TITLE, ok, same, topProjects, menu, focused, toast, sortMode, chatProject, dialogDone, clickItem, openChatMenu, expectOpen, LAST_CHAT, LAST_TITLE };
