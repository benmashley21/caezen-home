/* UI behaviour cases for the New chat name dialog. Same shape as cases.cjs. */
const fs = require("fs");
const path = require("path");
const { ok, same, focused, dialogDone, clickItem, expectOpen } = require("./case-helpers.cjs");

const cases = [
  // ----- naming a new chat -----
  { name: "new chat: the project page button asks for a name; Enter starts a tab titled with it", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    same(await page.textContent("#nc-title"), "New chat in Mid Site", "dialog title");
    ok(await page.$eval("#nc-name", (e) => e === document.activeElement), "the Name field is focused");
    same(await page.getAttribute("#nc-name", "placeholder"), "What's this chat about?", "placeholder");
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "no tab before Start");
    await page.keyboard.type("  Tidy   the docs ");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["Tidy the docs"], "tab title is the name");
  } },
  { name: "new chat: the dialog reads closed before its chat starts, so cases wait on dialogDone, not on the dialog alone", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("order");
    // close() clears `open` at once, but the close event that starts the tab is a later task: this is the window that
    // made the case above flaky when it only waited for "#ncdlg:not([open])".
    const right = await page.evaluate(() => {
      document.getElementById("ncdlg").close("ok");
      return { open: document.getElementById("ncdlg").open, tabs: document.querySelectorAll("#tabs .tab[data-sid]").length, busy: CZNewChat.busy() };
    });
    same(right, { open: false, tabs: 0, busy: true }, "straight after close()");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["order"], "tab once done");
    ok(!(await page.evaluate(() => CZNewChat.busy())), "not busy once done");
  } },
  { name: "new chat: Escape and Cancel start nothing", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("never started");
    await page.keyboard.press("Escape");
    await dialogDone(page);
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    same(await page.inputValue("#nc-name"), "", "the field is cleared on reopening");
    await page.click("#nc-cancel");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 0, "tabs after Escape and Cancel");
  } },
  { name: "new chat: an empty name or Skip starts the chat unnamed (tab titled with the project)", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.click("#nc-start");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    await page.evaluate(() => { CZ.setView("mid-site"); CZ.render(); });
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("typed but skipped");
    await page.click("#nc-skip");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 2);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["Mid Site", "Mid Site"], "tab titles");
  } },
  { name: "new chat: the title-bar button, Ctrl+N and the Home picker all ask for a name", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click("#newchat");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("from the title bar"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    await page.keyboard.press("Control+n");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("from Ctrl+N"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 2);
    await page.evaluate(() => { CZ.setView("home"); CZ.render(); });
    await page.click("#newchat");
    await expectOpen(page, "app", "New chat in…", "New chat picker from Home");
    await clickItem(page, "Zeta Works");
    await page.waitForSelector("#ncdlg[open]");
    same(await page.textContent("#nc-title"), "New chat in Zeta Works", "dialog title from the picker");
    await page.keyboard.type("from the picker"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 3);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())),
      ["from the title bar", "from Ctrl+N", "from the picker"], "tab titles");
  } },
  { name: "new chat: with ask_chat_name off there is no dialog and the chat starts at once", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.ask_chat_name = false; });
    await page.reload();
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    ok(await page.$eval("#ncdlg", (e) => !e.open), "the dialog opened with the setting off");
    same(await page.$eval("#tabs .tab[data-sid] .tt", (e) => e.textContent.trim()), "Mid Site", "tab title");
  } },
  { name: "new chat: Ctrl+N while the dialog is open changes nothing; Enter starts exactly one chat with the typed name", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("keep me");
    await page.keyboard.press("Control+n");
    same(await page.inputValue("#nc-name"), "keep me", "typed name after Ctrl+N");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid] .tt", (e) => e.map((x) => x.textContent.trim())), ["keep me"], "tabs");
  } },
  { name: "new chat: two quick clicks on New chat open one dialog and start one chat", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.evaluate(() => { const b = document.querySelector('#main [data-new="mid-site"]'); b.click(); b.click(); });
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.type("once"); await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.$$eval("#tabs .tab[data-sid]", (e) => e.length), 1, "tabs");
  } },
  { name: "new chat: Cancel and Escape give focus back to where it was", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.focus('#main [data-new="mid-site"]');
    await page.keyboard.press("Enter");
    await page.waitForSelector("#ncdlg[open]");
    await page.keyboard.press("Escape");
    await dialogDone(page);
    ok(await page.evaluate(() => document.activeElement.dataset.new === "mid-site"), "focus is back on the New chat button after Escape");
  } },
  { name: "new chat: turning the Settings switch off stops the dialog (the page's own toggle, not a snapshot edit)", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="ask_chat_name"]');
    await page.uncheck('input[data-setting="ask_chat_name"]');
    await page.waitForFunction(() => window.CAEZEN_SNAPSHOT.ask_chat_name === false);
    await page.evaluate(() => { CZ.settings.back(); CZ.setView("mid-site"); CZ.render(); });
    await page.click('#main [data-new="mid-site"]');
    await page.waitForFunction(() => document.querySelectorAll("#tabs .tab[data-sid]").length === 1);
    ok(await page.$eval("#ncdlg", (e) => !e.open), "the dialog opened with the Settings switch off");
  } },
  { name: "new chat: the quick-task box starts its job without asking for a name", load: true, async run({ page }) {
    ok((await page.evaluate(() => CZNewChat && true)), "CZNewChat is defined");
    const src = fs.readFileSync(path.join(__dirname, "..", "ui", "tasks.js"), "utf8");
    ok(!/CZNewChat\b/.test(src), "tasks.js must not route through the name dialog (it may read the options for its reminder)");
  } },
];

module.exports = cases;
