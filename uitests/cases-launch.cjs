/* UI behaviour cases for the launch options: the Settings choices for new chats (mode, model, effort) and the
   Model / Effort / Mode selects in the New chat dialog. Same shape as cases.cjs. */
const { ok, same, dialogDone } = require("./case-helpers.cjs");

const checked = (group) => group.locator("input:checked").evaluateAll((e) => e.map((x) => x.value));
const labels = (loc) => loc.allTextContents().then((a) => a.map((t) => t.trim()));
// Records what New chat is asked to start with, in the preview (which has no app to ask).
const spy = () => {
  window.__opened = [];
  const open = CZ.term.open;
  CZ.term.open = (kind, ident, meta) => { window.__opened.push({ kind, ident, name: meta.name, options: meta.options }); return open(kind, ident, meta); };
};
const openDialog = async (page) => {
  await page.click('#rail [data-view="mid-site"]');
  await page.click('#main [data-new="mid-site"]');
  await page.waitForSelector("#ncdlg[open]");
  await page.waitForFunction(() => !document.getElementById("nc-opts").hidden && document.getElementById("nc-mode").options.length > 1);
};
const values = (page) => page.evaluate(() => ["nc-model", "nc-effort", "nc-mode"].map((id) => document.getElementById(id).value));

const cases = [
  { name: "launch dialog: it opens only once the settings are read, so it never shows the previous open's picks", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.evaluate(() => {
      const base = JSON.parse(JSON.stringify(window.CAEZEN_SNAPSHOT.settings_page));
      window.__cur = {};
      const data = () => { const d = JSON.parse(JSON.stringify(base)); d.sections.forEach((s) => s.entries.forEach((e) => { if (window.__cur[e.key] !== undefined) e.value = window.__cur[e.key]; })); return d; };
      // A slow app: the answer takes 300 ms, so the dialog must wait for it rather than open on stale selects.
      window.pywebview = { api: { alert_settings: async () => ({ ok: true, settings: { ask_chat_name: true } }), settings_page: () => { const d = data(); return new Promise((r) => setTimeout(() => r(d), 300)); } } };
    });
    try {
      await page.click('#main [data-new="mid-site"]');
      await page.waitForTimeout(100);
      ok(await page.$eval("#ncdlg", (e) => !e.open), "still closed while the settings are being read");
      await page.waitForSelector("#ncdlg[open]");
      same(await values(page), ["claude", "claude", "claude"], "first open");
      await page.selectOption("#nc-mode", "bypassPermissions");
      await page.selectOption("#nc-effort", "ultracode");
      await page.click("#nc-cancel");
      await dialogDone(page);
      await page.evaluate(() => { window.__cur.chat_mode = "plan"; });
      await page.click('#main [data-new="mid-site"]');
      await page.waitForSelector("#ncdlg[open]");
      // read at once, with no wait: the first thing the dialog ever shows must already be the current settings
      same(await values(page), ["claude", "claude", "plan"], "second open shows the new setting, not the old picks");
      same(await page.textContent("#nc-note"), "", "and no note left over from the old picks");
    } finally { await page.evaluate(() => { delete window.pywebview; }); }
  } },
  { name: "launch dialog: every select is described by the note region", async run({ page }) {
    await openDialog(page);
    same(await page.$$eval("#nc-model, #nc-effort, #nc-mode", (e) => e.map((x) => x.getAttribute("aria-describedby"))), ["nc-note", "nc-note", "nc-note"], "aria-describedby");
  } },
  { name: "launch note: the quick-task box says when new chats and tasks run with Bypass permissions or Ultracode", async run({ page }) {
    await page.click('#rail [data-view="mid-site"]');
    await page.waitForSelector("[data-task-form]");
    same(await page.$eval("[data-task-warn]", (e) => e.textContent), "", "nothing by default");
    await page.addInitScript(() => { Object.assign(window.CAEZEN_SNAPSHOT, { chat_mode: "bypassPermissions" }); });
    await page.reload();
    await page.click('#rail [data-view="mid-site"]');
    await page.waitForFunction(() => /Bypass permissions \(no checks\)/.test(document.querySelector("[data-task-warn]").textContent));
    same(await page.$eval("[data-task-warn]", (e) => e.textContent), "Runs with Bypass permissions (no checks)", "bypass");
    await page.addInitScript(() => { Object.assign(window.CAEZEN_SNAPSHOT, { chat_mode: "plan", chat_effort: "ultracode" }); });
    await page.reload();
    await page.click('#rail [data-view="mid-site"]');
    await page.waitForFunction(() => /Ultracode/.test(document.querySelector("[data-task-warn]").textContent));
    same(await page.$eval("[data-task-warn]", (e) => e.textContent), "Uses Ultracode", "ultracode");
  } },
  { name: "launch settings: Mode, Model and Effort for new chats are labelled radio groups; Plan first saves", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page fieldset.schoice");
    const mode = page.locator("fieldset.schoice", { hasText: "Mode for new chats" });
    same(await labels(mode.locator("label")), ["Use my Claude Code setting", "Ask before acting", "Accept edits", "Plan first", "Auto", "Bypass permissions (no checks)"], "mode options");
    same(await checked(mode), ["claude"], "mode default");
    ok(/without asking/.test(await mode.textContent()), "the bypass risk is stated in the help text");
    same(await labels(page.locator("fieldset.schoice", { hasText: "Model for new chats" }).locator("label")),
      ["Use my Claude Code setting", "Fable", "Opus", "Sonnet", "Haiku"], "model options");
    const effort = page.locator("fieldset.schoice", { hasText: "Effort for new chats" });
    same(await labels(effort.locator("label")), ["Use my Claude Code setting", "Low", "Medium", "High", "Extra high", "Max", "Ultracode (multi-agent workflows)"], "effort options");
    ok(/tokens/.test(await effort.textContent()), "the Ultracode cost is stated in the help text");
    await mode.locator("label", { hasText: "Plan first" }).click();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    same(await checked(mode), ["plan"], "plan is selected");
  } },
  { name: "launch dialog: the three selects follow the settings, with the registry's labels, and sit between Name and Start", async run({ page }) {
    await page.addInitScript(() => { Object.assign(window.CAEZEN_SNAPSHOT, { chat_model: "opus", chat_effort: "high", chat_mode: "plan" }); });
    await page.reload();
    await openDialog(page);
    same(await values(page), ["opus", "high", "plan"], "defaults are the current settings");
    same(await labels(page.locator("#nc-model option")), ["Use my Claude Code setting", "Fable", "Opus", "Sonnet", "Haiku"], "model labels");
    same(await labels(page.locator("#nc-mode option")), ["Use my Claude Code setting", "Ask before acting", "Accept edits", "Plan first", "Auto", "Bypass permissions (no checks)"], "mode labels");
    ok((await labels(page.locator("#nc-effort option"))).at(-1) === "Ultracode (multi-agent workflows)", "Ultracode is the last effort");
    same(await page.textContent("#nc-note"), "", "no note for ordinary choices");
    const order = [];
    for (const key of ["Tab", "Tab", "Tab", "Tab"]) { await page.keyboard.press(key); order.push(await page.evaluate(() => document.activeElement.id)); }
    same(order, ["nc-model", "nc-effort", "nc-mode", "nc-skip"], "Tab goes Name, Model, Effort, Mode, then the buttons (Start last)");
  } },
  { name: "launch dialog: Start passes {model, effort, mode}; Enter in the Name field still starts; only that chat is overridden", async run({ page }) {
    await page.evaluate(spy);
    await openDialog(page);
    await page.keyboard.type("Plan it");
    await page.selectOption("#nc-model", "sonnet");
    await page.selectOption("#nc-effort", "ultracode");
    await page.selectOption("#nc-mode", "auto");
    await page.click("#nc-start");
    await dialogDone(page);
    await page.evaluate(() => { CZ.setView("mid-site"); CZ.render(); });
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.waitForFunction(() => document.getElementById("nc-mode").options.length > 1);
    same(await values(page), ["claude", "claude", "claude"], "the next dialog is back on the settings");
    await page.focus("#nc-name");
    await page.keyboard.type("Second");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    const got = await page.evaluate(() => window.__opened);
    same(got[0], { kind: "new", ident: "mid-site", name: "Plan it", options: { model: "sonnet", effort: "ultracode", mode: "auto" } }, "first chat");
    same(got[1].options, { model: "claude", effort: "claude", mode: "claude" }, "second chat uses the settings' own values");
  } },
  { name: "launch dialog: Bypass permissions and Ultracode each show a short inline note, and it goes away again", async run({ page }) {
    await openDialog(page);
    await page.selectOption("#nc-mode", "bypassPermissions");
    ok(/Bypass/.test(await page.textContent("#nc-note")), "note shown for Bypass");
    ok(/without asking/.test(await page.textContent("#nc-note")), "the Bypass note says Claude will not ask");
    await page.selectOption("#nc-effort", "ultracode");
    ok(/tokens/.test(await page.textContent("#nc-note")) && /without asking/.test(await page.textContent("#nc-note")), "both notes together");
    await page.selectOption("#nc-mode", "plan");
    ok(!/without asking/.test(await page.textContent("#nc-note")) && /tokens/.test(await page.textContent("#nc-note")), "only the Ultracode note left");
    await page.selectOption("#nc-effort", "high");
    same(await page.textContent("#nc-note"), "", "note empty again");
    ok(await page.$eval("#nc-note", (e) => !e.hidden && getComputedStyle(e).display === "none"), "empty, so not shown, but still in the page for the live region");
    same(await page.getAttribute("#nc-note", "role"), "status", "announced to screen readers");
  } },
  { name: "launch dialog: a setting that is Bypass opens the dialog with the note already showing", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.chat_mode = "bypassPermissions"; });
    await page.reload();
    await openDialog(page);
    same(await values(page), ["claude", "claude", "bypassPermissions"], "mode default");
    ok(/Bypass/.test(await page.textContent("#nc-note")), "note shown on open");
    ok(await page.$eval("#nc-note", (e) => !e.hidden), "the live region was never hidden, so the text set after the dialog opened is announced");
  } },
  { name: "launch dialog: with the name question off there is no dialog and no options are sent", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.ask_chat_name = false; });
    await page.reload();
    await page.evaluate(spy);
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForFunction(() => window.__opened.length === 1);
    same(await page.evaluate(() => window.__opened[0].options), undefined, "options");
    ok(await page.$eval("#ncdlg", (e) => !e.open), "no dialog");
  } },
  { name: "launch dialog: a tab keeps its options for a pop-out and a restart", async run({ page }) {
    await page.evaluate(spy);
    await page.evaluate(() => { window.__popped = []; CZ.api.newChat = async (p, name, options) => { window.__popped.push({ key: p.key, name, options }); return { ok: true, message: "" }; }; });
    await openDialog(page);
    await page.keyboard.type("Keep");
    await page.selectOption("#nc-model", "haiku");
    await page.selectOption("#nc-mode", "acceptEdits");
    await page.keyboard.press("Enter");
    await dialogDone(page);
    const sid = await page.$eval("#tabs .tab[data-sid]", (e) => e.dataset.sid);
    // Pop out asks first: Cancel leaves the tab alone, Pop out goes ahead.
    // Each pop-out is awaited, so one dialog's close event can't answer the next one.
    let done = page.evaluate((s) => CZ.term.popOut(s), sid);
    await page.waitForSelector("#cdlg[open]"); await page.click("#cdlg-cancel"); await done;
    same(await page.evaluate(() => window.__popped.length), 0, "cancelled pop-out");
    done = page.evaluate((s) => CZ.term.popOut(s), sid);
    await page.waitForSelector("#cdlg[open]"); await page.click("#cdlg-ok"); await done;
    same(await page.evaluate(() => window.__popped), [{ key: "mid-site", name: "Keep", options: { model: "haiku", effort: "claude", mode: "acceptEdits" } }], "pop-out");
    await page.evaluate((s) => CZ.term.reopen(s), sid);
    await page.waitForFunction((old) => { const t = document.querySelector("#tabs .tab[data-sid]"); return t && t.dataset.sid !== old; }, sid);
    const again = await page.$eval("#tabs .tab[data-sid]", (e) => e.dataset.sid);
    done = page.evaluate((s) => CZ.term.popOut(s), again);
    await page.waitForSelector("#cdlg[open]"); await page.click("#cdlg-ok"); await done;
    same(await page.evaluate(() => window.__popped[1].options), { model: "haiku", effort: "claude", mode: "acceptEdits" }, "pop-out after the restart");
  } },
  { name: "launch dialog: if the registry data is missing the Name still works and no options are sent", async run({ page }) {
    await page.addInitScript(() => { delete window.CAEZEN_SNAPSHOT.settings_page; });
    await page.reload();
    await page.evaluate(spy);
    await page.click('#rail [data-view="mid-site"]');
    await page.click('#main [data-new="mid-site"]');
    await page.waitForSelector("#ncdlg[open]");
    await page.waitForFunction(() => document.getElementById("nc-opts").hidden);
    await page.keyboard.type("Plain"); await page.keyboard.press("Enter");
    await dialogDone(page);
    same(await page.evaluate(() => window.__opened[0].options), undefined, "options");
  } },
];

module.exports = cases;
