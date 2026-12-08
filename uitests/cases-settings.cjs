/* UI behaviour cases for the Settings page. Same shape as cases.cjs. */
const { ok, same, menu, toast } = require("./case-helpers.cjs");

const cases = [
  // Unit cases for the runner's own helpers; they need no page.
  { name: "settings: the section link for where you are is marked, on click and on scroll", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    const current = () => page.$$eval('.snavb[aria-current="true"]', (e) => e.map((x) => x.textContent.trim()));
    same(await current(), ["General"], "first section at the start");
    await page.click('[data-sset-nav="notifications"]');
    same(await current(), ["Notifications"], "after a click");
    await page.evaluate(() => { document.getElementById("main").scrollTop = 0; document.getElementById("main").dispatchEvent(new Event("scroll")); });
    await page.waitForTimeout(500);
    await page.evaluate(() => { document.getElementById("main").dispatchEvent(new Event("scroll")); });
    same(await current(), ["General"], "after scrolling back to the top");
    const style = await page.$eval('.snavb[aria-current="true"]', (e) => getComputedStyle(e).fontWeight);
    ok(Number(style) >= 600, "the current link is bold: " + style);
  } },
  { name: "settings: closing the page returns focus to the gear, not the body", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => document.activeElement.id), "gear", "after Escape");
    await page.keyboard.press("Control+,");
    await page.waitForSelector(".settings-page .ssec");
    await page.click("#gear");
    same(await page.evaluate(() => document.activeElement.id), "gear", "after the gear");
  } },
  { name: "settings: Escape on an open menu closes only the menu and stays on the page", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    await page.evaluate(() => { const m = document.getElementById("menu"); m.hidden = false; });
    await page.keyboard.press("Escape");
    ok(await page.$eval("#menu", (e) => e.hidden), "menu closed");
    same(await page.evaluate(() => CZ.getView()), "settings", "still on Settings");
    await page.keyboard.press("Escape");
    ok(await page.evaluate(() => CZ.getView()) !== "settings", "a second Escape leaves");
  } },
  { name: "settings: the page lists the new-chat naming switch from the registry, and says so when the preview has no data", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="ask_chat_name"]');
    ok(await page.isChecked('input[data-setting="ask_chat_name"]'), "on by default");
    await page.evaluate(() => { CZ.settings.back(); });
    await page.addInitScript(() => { delete window.CAEZEN_SNAPSHOT.settings_page; });
    await page.reload();
    await page.click("#gear");
    await page.waitForSelector(".settings-page .err");
    ok((await page.$eval(".settings-page .err", (e) => e.textContent)).includes("No preview data"), "message");
  } },
  { name: "settings: When Caezen Home starts is a labelled three-way choice, Reopen my chats by default, keyboard selectable", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector(".settings-page fieldset.schoice");
    const group = page.locator("fieldset.schoice", { hasText: "When Caezen Home starts" });
    ok((await group.locator("legend").textContent()).trim() === "When Caezen Home starts", "legend");
    same(await group.locator("label").allTextContents().then((a) => a.map((t) => t.trim())), ["Reopen my chats", "Ask me first", "Don't reopen"], "options");
    same(await group.locator("input:checked").evaluateAll((e) => e.map((x) => x.value)), ["auto"], "default");
    await page.locator('input[name="set-reopen_mode"][value="auto"]').focus();
    await page.keyboard.press("ArrowDown");
    same(await group.locator("input:checked").evaluateAll((e) => e.map((x) => x.value)), ["ask"], "arrow key moves the choice");
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    ok(await page.locator('[data-alert-set="reopen_offer"]').count() === 0, "the old checkbox should be gone");
  } },
  { name: "settings: the preview shows the snapshot's reopen_mode as the selected option", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.reopen_mode = "ask"; });
    await page.reload();
    await page.click("#gear");
    await page.waitForSelector(".settings-page fieldset.schoice");
    same(await page.locator("fieldset.schoice", { hasText: "When Caezen Home starts" }).locator("input:checked").evaluateAll((e) => e.map((x) => x.value)), ["ask"], "selected mode");
  } },
  { name: "settings: the gear opens the Settings page with its sections listed, focus on the heading, and the gear toggles back", async run({ page }) {
    await page.click("#rail .ritem >> nth=1");
    const before = await page.evaluate(() => CZ.getView());
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    same(await page.evaluate(() => CZ.getView()), "settings", "view");
    ok(await page.evaluate(() => document.getElementById("gpop") === null), "the old popover is gone");
    same(await page.$$eval(".snavb", (e) => e.map((x) => x.textContent.trim())), ["General", "Chats", "Notifications", "Projects & Git", "Local AI", "Shortcuts", "About"], "sections");
    same(await page.evaluate(() => document.activeElement.id), "set-h", "focus is on the heading");
    same(await page.$eval("#gear", (e) => e.getAttribute("aria-pressed")), "true", "gear pressed");
    await page.click("#gear");
    same(await page.evaluate(() => CZ.getView()), before, "back to where you were");
    ok(await page.locator(".settings-page").count() === 0, "page gone");
  } },
  { name: "settings: a switch flips and shows Saved; every entry has a visible label and help; the startup row works", async run({ page }) {
    await page.click("#gear");
    const box = page.locator('input[data-setting="needs_input"]');
    await box.waitFor();
    ok(await box.isChecked(), "on by default");
    same(await box.getAttribute("role"), "switch", "role");
    await page.click('label[for="set-needs_input"]');
    ok(!(await box.isChecked()), "off after click");
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    const rows = await page.$$eval(".srow[data-setting-row]", (e) => e.map((r) => !!(r.querySelector("label, legend, .slabel") || {}).textContent && !!r.querySelector(".shelp")));
    ok(rows.length >= 8 && rows.every(Boolean), "rows without label or help: " + JSON.stringify(rows));
    ok(await page.locator("input[data-setting-startup]").count() === 1, "start with Windows row");
    await page.locator("input[data-setting-startup]").check();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
  } },
  { name: "settings: the About section shows the version, data folder and log with Open buttons", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-sset-nav="about"]');
    const text = await page.$eval("#set-sec-about", (e) => e.textContent);
    ok(/Version/.test(text) && /Data folder/.test(text) && /Log file/.test(text), text);
    same(await page.$$eval("[data-sset-open]", (e) => e.map((x) => x.textContent.trim())), ["Open folder", "Open log"], "buttons");
    await page.click('[data-sset-open="log"]');
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("log"));
  } },
  { name: "settings: the app's name shows once (in the window title, not again in the top bar) and the CZ mark sits beside the version in About", async run({ page }) {
    same(await page.locator("header.bar .chip").count(), 0, "no second name in the top bar");
    same(await page.title(), "Caezen Home", "the window title carries the name");
    await page.click("#gear");
    await page.click('[data-sset-nav="about"]');
    const mark = page.locator("#set-sec-about img.sabout-mark");
    await page.waitForFunction(() => document.querySelector("#set-sec-about img.sabout-mark").complete);
    same(await mark.evaluate((e) => e.naturalWidth), 64, "the mark loaded");
  } },
  { name: "settings: the Shortcuts section lists the keys as kbd chips and search matches their keys and words", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-sset-nav="shortcuts"]');
    ok(await page.locator("#set-sec-shortcuts kbd").count() >= 10, "kbd chips");
    ok(await page.locator("#set-sec-shortcuts input, #set-sec-shortcuts button").count() === 0, "read-only");
    await page.fill("#set-q", "ctrl+k");
    same(await page.$$eval(".snavb:not([hidden])", (e) => e.map((x) => x.textContent.trim())), ["Shortcuts"], "nav");
    ok(await page.locator("#set-sec-shortcuts .srow:not([hidden])").count() === 1, "one row for Ctrl+K");
    await page.fill("#set-q", "middle");
    ok((await page.$eval("#set-sec-shortcuts .srow:not([hidden])", (e) => e.textContent)).includes("Close the tab"), "middle-click row");
  } },
  { name: "settings: search filters by label and help, hides empty sections, and says when nothing matches", async run({ page }) {
    await page.click("#gear");
    await page.fill("#set-q", "github");
    same(await page.$$eval(".srow:not([hidden])", (e) => e.map((x) => x.dataset.settingRow)), ["auto_update", "git_fetch_every"], "rows");
    same(await page.$$eval(".snavb:not([hidden])", (e) => e.map((x) => x.textContent.trim())), ["General", "Projects & Git"], "nav");
    await page.fill("#set-q", "zzzz");
    ok(await page.$eval("#set-none", (e) => !e.hidden && e.textContent.includes("zzzz")), "no-match note");
    await page.keyboard.press("Escape");  // clears the search first
    same(await page.evaluate(() => CZ.getView()), "settings", "still on the page");
    same(await page.$eval("#set-q", (e) => e.value), "", "search cleared");
    ok(await page.$$eval(".srow:not([hidden])", (e) => e.length >= 8), "all rows back");
  } },
  { name: "settings: Escape returns to the previous view and Ctrl+, opens Settings from anywhere", async run({ page }) {
    await page.keyboard.press("Control+,");
    await page.waitForSelector(".settings-page .ssec");
    same(await page.evaluate(() => CZ.getView()), "settings", "ctrl+, opens");
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => CZ.getView()), "home", "escape goes back");
    await page.click("#rail .ritem >> nth=2");
    const view = await page.evaluate(() => CZ.getView());
    await page.keyboard.press("Control+,");
    await page.keyboard.press("Control+,");  // opening twice is harmless
    await page.keyboard.press("Escape");
    same(await page.evaluate(() => CZ.getView()), view, "back to the project");
  } },
  { name: "settings: usable at 760 and 1600 wide in dark mode, no sideways scroll", async run({ page }) {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.click("#gear");
    await page.waitForSelector(".settings-page .ssec");
    for (const width of [760, 1600]) {
      await page.setViewportSize({ width, height: 800 });
      const o = await page.evaluate(() => {
        const m = document.getElementById("main");
        const sw = document.querySelector(".sw").getBoundingClientRect();
        return { over: m.scrollWidth - m.clientWidth, doc: document.documentElement.scrollWidth - innerWidth, sw: sw.width };
      });
      ok(o.over <= 1 && o.doc <= 1 && o.sw > 0, `overflow at ${width}: ${JSON.stringify(o)}`);
    }
  } },
];

// ----- the Projects folder row -----

cases.push(
  { name: "settings: the Projects folder row shows the folder in effect (automatic), a Change button, and no Use default", async run({ page }) {
    await page.click("#gear");
    const row = page.locator('[data-setting-row="projects_folder"]');
    await row.waitFor();
    ok((await row.locator(".slabel").textContent()).trim() === "Projects folder", "label");
    ok(await row.locator(".shelp").first().isVisible(), "help is shown");
    const path = row.locator(".sfolder");
    ok((await path.textContent()).includes("(preview) C:/Users/you/Projects (automatic)"), "path: " + (await path.textContent()));
    same(await path.getAttribute("title"), "(preview) C:/Users/you/Projects", "full path in the tooltip");
    same(await row.locator("button").allTextContents().then((a) => a.map((t) => t.trim())), ["Change…"], "buttons");
  } },
  { name: "settings: the Projects folder row shows the paused-sync note only when the page carries one, and drops it once a folder is chosen", async run({ page }) {
    await page.click("#gear");
    const row = page.locator('[data-setting-row="projects_folder"]');
    await row.waitFor();
    same(await row.locator(".snote").count(), 0, "no note without claude-memory");
    await page.addInitScript(() => {
      const e = window.CAEZEN_SNAPSHOT.settings_page.sections.flatMap((s) => s.entries).find((x) => x.key === "projects_folder");
      e.note = "Project sync between computers is paused until you choose a Projects folder.";
      window.CAEZEN_SNAPSHOT.preview_pick = "E:\\Laptop\\Projects";
    });
    await page.reload();
    await page.click("#gear");
    await row.waitFor();
    same((await row.locator(".snote").textContent()).trim(), "Project sync between computers is paused until you choose a Projects folder.", "the note");
    await row.locator('button:has-text("Change")').click();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    same(await row.locator(".snote").count(), 0, "the note goes once a folder is chosen");
  } },
  { name: "settings: Change picks a folder, saves it, shows it, offers Use default; Use default goes back; the New project form follows", async run({ page }) {
    await page.addInitScript(() => { window.CAEZEN_SNAPSHOT.preview_pick = "E:\\Laptop\\Projects"; });
    await page.reload();
    await page.click("#gear");
    const row = page.locator('[data-setting-row="projects_folder"]');
    await row.locator('button:has-text("Change")').click();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    ok((await row.locator(".sfolder").textContent()).trim() === "E:\\Laptop\\Projects", "the chosen folder, no (automatic)");
    same(await row.locator("button").allTextContents().then((a) => a.map((t) => t.trim())), ["Change…", "Use default"], "buttons after a choice");
    ok(await page.evaluate(() => document.activeElement && document.activeElement.closest('[data-setting-row="projects_folder"]') !== null), "focus stays in the row after it is redrawn");
    await page.evaluate(() => CZ.projects.openAdd({}));
    await page.waitForSelector("#pdlg[open]");
    same(await page.inputValue("#pf-loc"), "E:\\Laptop\\Projects", "default location follows the setting");
    await page.click("#pf-cancel");
    await page.locator('[data-setting-row="projects_folder"] button:has-text("Use default")').click();
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    ok((await page.locator(".sfolder").textContent()).includes("(automatic)"), "back to automatic");
    same(await page.locator('[data-setting-row="projects_folder"] button').count(), 1, "Use default gone");
  } },
  { name: "settings: the New project form's default location comes from the backend, not a built-in path", async run({ page }) {
    await page.evaluate(() => CZ.projects.openAdd({}));
    await page.waitForSelector("#pdlg[open]");
    same(await page.inputValue("#pf-loc"), "D:\\Work\\Projects", "location from the fixture's projects_folder");
    await page.click("#pf-cancel");
    ok(!(await page.evaluate(() => /[A-Za-z]:[\\/]+Users[\\/]+(?!you\b)[^\\/\s"'<]+/i.test(document.documentElement.outerHTML + [...document.scripts].map((s) => s.textContent).join("")))), "no user-specific path in the page, only the preview sample (C:/Users/you)");
  } },
  { name: "settings: searching finds the Projects folder row", async run({ page }) {
    await page.click("#gear");
    await page.fill("#set-q", "suggest");
    same(await page.$$eval("[data-setting-row]:not([hidden])", (e) => e.map((x) => x.dataset.settingRow)), ["projects_folder"], "rows");
  } },
  { name: "settings: the Fetch usage switch sits with the usage alerts, is on by default and saves", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector('input[data-setting="usage_fetch"]');
    ok(await page.isChecked('input[data-setting="usage_fetch"]'), "on by default");
    same((await page.textContent('[data-setting-row="usage_fetch"] label')).trim(), "Fetch usage from Anthropic", "label");
    same((await page.textContent('[data-setting-row="usage_fetch"] .shelp')).trim(), "Reads your Claude sign-in to show plan usage. Uses an unofficial endpoint.", "help");
    const rows = await page.$$eval("[data-setting-row]", (e) => e.map((x) => x.dataset.settingRow));
    same(rows.indexOf("usage_fetch"), rows.indexOf("usage_alerts") + 1, "next to the usage alerts");
    await page.uncheck('input[data-setting="usage_fetch"]');
    await page.waitForFunction(() => document.getElementById("set-status").textContent === "Saved");
    same(await page.evaluate(() => window.CAEZEN_SNAPSHOT.usage_fetch), false, "saved");
  } },

  { name: "local ai: the section shows the state at a glance, is searchable, and opening it runs nothing", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector("#lai-root .slai-dl");
    const text = await page.textContent("#lai-root");
    ok(text.includes("Off") && text.includes("Not checked yet") && text.includes("No token"), "state shown: " + text);
    same(await page.$$eval("#lai-root button", (b) => b.map((x) => x.textContent.trim())), ["Check", "Set up…"], "buttons");
    await page.fill("#set-q", "ollama");
    same(await page.$$eval("[data-setting-row]:not([hidden])", (e) => e.map((x) => x.dataset.settingRow)), ["local-ai"], "search finds it");
  } },
  { name: "local ai: the wizard walks through every step and ends on a summary; the sample is text, not HTML", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    same((await page.textContent("#lai-step-h")).trim(), "Where should the model run?", "first step");
    same(await page.evaluate(() => document.activeElement.id), "lai-step-h", "focus on the step heading");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-ok");
    ok((await page.textContent(".slai-ok")).includes("Found Ollama"), "found");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-in="msel-summarise"]');
    await page.selectOption('[data-lai-in="msel-summarise"]', "qwen3:8b");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-act="trial"]');
    await page.click('[data-lai-act="trial"]');
    await page.waitForSelector("#lai-sample");
    same(await page.textContent("#lai-sample"), "I am working. <b>(shown as plain text)</b>", "sample");
    same(await page.$$eval("#lai-sample b", (e) => e.length), 0, "no markup made from the model's words");
    ok((await page.textContent(".slai-ok")).includes("Writing: 24.5 tokens/s"), "speed");
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="register"]');
    await page.waitForSelector(".slai-ok");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-sum");
    const sum = await page.textContent(".slai-sum");
    ok(sum.includes("This computer") && sum.includes("Summarise qwen3:8b") && sum.includes("Registered with Claude Code"), "summary: " + sum);
    await page.click('[data-lai-act="done"]');
    await page.waitForSelector('[data-lai-act="turn-off"]');
    ok((await page.textContent("#lai-root .slai-dl")).includes("Yes, Claude Code can use it"), "section now says registered");
  } },
  { name: "local ai: every step can be skipped and the summary says what was skipped", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    for (let i = 0; i < 5; i++) await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    ok((await page.textContent(".slai-sum")).split("Skipped").length - 1 >= 4, "skipped listed");
    await page.click('[data-lai-act="done"]');
  } },
  { name: "local ai: Another computer warns about no login and an unsafe address is refused with the reason", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.check('input[name="lai-mode"][value="other"]');
    ok((await page.textContent("#lai-warn")).includes("no login"), "warning");
    ok((await page.textContent("#lai-warn")).includes("http://"), "http rule");
    await page.fill("#lai-url", "http://8.8.8.8:11434");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector("#lai-err-url");
    ok((await page.textContent("#lai-err-url")).includes("https://"), "reason shown next to the field");
    same((await page.textContent("#lai-step-h")).trim(), "Where should the model run?", "still on the first step");
  } },
  { name: "local ai: Install Ollama is offered only when nothing is found, and runs only when pressed", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { found: false }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-act="install"]');
    same(await page.evaluate(() => window.CZ.localaiPreview.local_ai_job().job.kind), "detect", "only the look for the server has run");
    await page.click('[data-lai-act="install"]');
    await page.waitForSelector(".slai-ok");
    same(await page.$$eval('[data-lai-act="install"]', (e) => e.length), 0, "button gone once it is found");
  } },
  { name: "local ai: a download shows its result and offers editable examples", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-act="suggest"]');
    await page.click('[data-lai-act="suggest"]');
    same(await page.inputValue("#lai-pull"), "qwen3:4b", "example fills the box");
    await page.fill("#lai-pull", "qwen3:1.7b");
    await page.click('[data-lai-act="pull"]');
    await page.waitForFunction(() => document.body.textContent.includes("Downloaded qwen3:1.7b"));
    await page.waitForFunction(() => [...document.querySelectorAll('[data-lai-in="msel-summarise"] option')].some((o) => o.value === "qwen3:1.7b"));
  } },
  { name: "local ai: the token is sent once, cleared from the box and never shown again", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.check('input[name="lai-mode"][value="other"]');
    await page.fill('[data-lai-token="wizard"]', "invented-test-token");
    await page.click('[data-lai-act="token-save"]');
    await page.waitForFunction(() => document.body.textContent.includes("A token is saved"));
    same(await page.inputValue('[data-lai-token="wizard"]'), "", "box cleared");
    ok(!(await page.evaluate(() => document.documentElement.outerHTML.includes("invented-test-token"))), "token not in the page");
    same(await page.getAttribute('[data-lai-token="wizard"]', "type"), "password", "password box");
    await page.click('[data-lai-act="token-clear"]');
    await page.waitForFunction(() => document.body.textContent.includes("No token"));
  } },
  { name: "local ai: Turn off sets it off and unregisters; register says so honestly when claude is missing", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { claudeMissing: true }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    for (let i = 0; i < 4; i++) await page.click('[data-lai-act="skip"]');
    await page.click('[data-lai-act="register"]');
    await page.waitForSelector(".slai-bad");
    ok((await page.textContent(".slai-bad")).includes("claude not found"), "reason shown");
    await page.click('[data-lai-act="close"]');
    await page.evaluate(() => window.CZ.localaiPreview.local_ai_save({ local_ai_mode: "this" }));
    await page.click("#gear"); await page.click("#gear");
    await page.waitForSelector('[data-lai-act="turn-off"]');
    await page.click('[data-lai-act="turn-off"]');
    await page.waitForFunction(() => document.querySelector(".slai-status").textContent.includes("Local AI is off"));
    ok((await page.textContent("#lai-root .slai-dl")).includes("Off"), "mode off");
  } },

  { name: "local ai: Another computer with no address is blocked next to the field, as an alert", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.check('input[name="lai-mode"][value="other"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector("#lai-err-url");
    same(await page.getAttribute("#lai-err-url", "role"), "alert", "role");
    same(await page.evaluate(() => document.activeElement.id), "lai-url", "focus on the field");
    same((await page.textContent("#lai-step-h")).trim(), "Where should the model run?", "stayed");
  } },
  { name: "local ai: a typed but unsaved token stops Next, and the token block is not shown twice", async run({ page }) {
    await page.evaluate(() => window.CZ.localaiPreview.local_ai_save({ local_ai_mode: "other", local_ai_url: "http://10.0.0.2:11434" }));
    await page.click("#gear");
    await page.waitForSelector('[data-lai-token="section"]');
    await page.click('[data-lai-act="setup"]');
    same(await page.$$eval("[data-lai-token]", (e) => e.length), 1, "one token box while the wizard is open");
    await page.fill('[data-lai-token="wizard"]', "invented-test-token");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector("#lai-err-token");
    same((await page.textContent("#lai-step-h")).trim(), "Where should the model run?", "stayed");
  } },
  { name: "local ai: in a variant window the section is read-only and says why", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { variant: true }; });
    await page.click("#gear");
    await page.waitForSelector("#lai-variant");
    ok(await page.$eval('[data-lai-act="setup"]', (b) => b.disabled), "Set up disabled");
  } },
  { name: "local ai: Off in the wizard shows a failed unregister instead of hiding it", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { claudeMissing: true }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.check('input[name="lai-mode"][value="off"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-msg.serr");
    ok((await page.textContent(".slai-msg")).includes("claude not found"), "reason shown");
    same((await page.textContent("#lai-step-h")).trim(), "Where should the model run?", "stayed on the step");
  } },
  { name: "local ai: a failed registration is Failed in the summary even after Skip; Next is off with no model to test", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { claudeMissing: true }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-act="skip"]');
    ok(await page.$eval('[data-lai-act="next"]', (b) => b.disabled), "Next disabled on the test step with no model");
    await page.click('[data-lai-act="skip"]');
    await page.click('[data-lai-act="register"]');
    await page.waitForSelector(".slai-bad");
    await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    ok((await page.textContent(".slai-sum")).includes("Failed: Claude Code could not be run"), "failed shown");
  } },
  { name: "local ai: the Models step rates installed models and downloads, with words, and escapes the card", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { hw: "small_gpu", installed: ["qwen3:4b", "llama3.3:70b", "mystery:1b"] }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-ok");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-hw .slai-hwl");
    const card = (await page.textContent(".slai-hw")).replace(/\s+/g, " ");
    ok(card.includes("This computer") && card.includes("16 GB") && card.includes("4 GB of its own memory") && card.includes("estimates"), "card: " + card);
    ok(card.includes("<b>4 GB</b>") && (await page.$$eval(".slai-hw b", (e) => e.length)) === 0, "the card name is text, not markup");
    const inst = await page.$$eval(".slai-inst li", (e) => e.map((x) => x.textContent.replace(/\s+/g, " ").trim().split(" ").slice(0, 3).join(" ")));
    same(inst, ["qwen3:4b Fast Fits", "llama3.3:70b Too big", "mystery:1b Unknown Not"], "installed badges");
    same(await page.$$eval('[data-lai-in="msel-summarise"] option', (o) => o.map((x) => x.textContent)), ["(none)", "qwen3:4b (Fast)", "llama3.3:70b (Too big)", "mystery:1b (Unknown)", "Other name…"], "picker text");
    await page.selectOption('[data-lai-in="msel-summarise"]', "llama3.3:70b");
    ok((await page.textContent(".slai-pickfit")).includes("Too big"), "badge beside the picker");
    const sug = await page.$$eval(".slai-ex:not(.slai-inst) li", (e) => e.map((x) => x.textContent.replace(/\s+/g, " ")));
    ok(sug[0].includes("qwen3:4b") && sug[0].includes("Fast") && sug[0].includes("approximate"), "small: " + sug[0]);
    ok(sug[1].includes("Works, slower") && sug[1].includes("Only 6.0 GB is free"), "medium is slower and warns about disk: " + sug[1]);
    ok(!sug[0].includes("Only"), "no disk warning where it fits");
  } },
  { name: "local ai: built-in graphics rate as the processor, and a big card rates everything Fast", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { hw: "cpu_only" }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-ok");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-hw .slai-hwl");
    ok((await page.textContent(".slai-hw")).includes("built-in graphics (shares memory)"), "integrated said plainly");
    ok((await page.textContent(".slai-hw")).includes("Couldn't read"), "notes shown");
    const badges = await page.$$eval(".slai-ex:not(.slai-inst) .slai-badge", (e) => e.map((x) => x.textContent));
    same(badges, ["Works, slower", "Too big", "Too big", "Works, slower"], "no Fast on shared memory");
    await page.click('[data-lai-act="back"]');
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { hw: "big_gpu" }; window.CZ.localaiFit.reset(); });
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-hw .slai-hwl");
    same(await page.$$eval(".slai-ex:not(.slai-inst) .slai-badge", (e) => [...new Set(e.map((x) => x.textContent))]), ["Fast"], "all fast on a big card");
  } },
  { name: "local ai: another computer is not checked; two choices drive the ratings and each badge has words", async run({ page }) {
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.check('input[name="lai-mode"][value="other"]');
    await page.fill("#lai-url", "http://10.0.0.2:11434");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-ok");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector("#lai-hw-gpu");
    ok((await page.textContent(".slai-hw")).includes("Can't check another computer's hardware from here"), "says so");
    same(await page.$$eval("#lai-hw-gpu option", (o) => o.map((x) => x.textContent)), ["Don't know", "None (processor only)", "4 GB", "6 GB", "8 GB", "12 GB", "16 GB", "24 GB or more"], "gpu choices");
    same(await page.$$eval("#lai-hw-ram option", (o) => o.map((x) => x.textContent)), ["Don't know", "8 GB", "16 GB", "32 GB", "64 GB or more"], "ram choices");
    const first = () => page.$$eval(".slai-ex:not(.slai-inst) li", (e) => e.map((x) => x.querySelector(".slai-badge").textContent));
    same(await first(), ["Unknown", "Unknown", "Unknown", "Unknown"], "nothing assumed");
    await page.selectOption("#lai-hw-ram", "16");
    await page.selectOption("#lai-hw-gpu", "none");
    same(await first(), ["Works, slower", "Works, slower", "Works, slower", "Works, slower"], "processor only, 16 GB");
    await page.selectOption("#lai-hw-gpu", "24");
    same(await first(), ["Fast", "Fast", "Fast", "Fast"], "a 24 GB card");
    same(await page.evaluate(() => document.activeElement.id), "lai-hw-gpu", "focus stays on the choice");
  } },
  { name: "local ai: the test step and the summary say where the model ran", async run({ page }) {
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.local_ai = { hw: "big_gpu" }; });
    await page.click("#gear");
    await page.click('[data-lai-act="setup"]');
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-ok");
    await page.click('[data-lai-act="next"]');
    await page.waitForSelector('[data-lai-in="msel-summarise"]');
    await page.selectOption('[data-lai-in="msel-summarise"]', "qwen3:8b");
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="trial"]');
    await page.waitForSelector("#lai-sample");
    ok((await page.textContent(".slai-ok")).includes("Ran fully on the graphics card"), "on the test step");
    for (let i = 0; i < 2; i++) await page.click('[data-lai-act="next"]');
    await page.waitForSelector(".slai-sum");
    ok((await page.textContent(".slai-sum")).includes("Ran fully on the graphics card"), "in the summary");
  } },
);

module.exports = cases;
