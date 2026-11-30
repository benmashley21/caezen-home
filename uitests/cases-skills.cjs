/* UI behaviour cases for the Skills page and a project's Skills tab. Same shape as cases.cjs. The preview supplies
   invented skills: 4 of yours (one a slash command), 2 in one project, 2 from claude.ai and 7 across 4 plugins (15 in all). */
const { ok, same } = require("./case-helpers.cjs");

const openSkills = async (page) => {
  await page.click('#rail [data-view="skills"]');
  await page.waitForSelector("#skl-list .sect");
};
const headings = (page) => page.$$eval("#skl-list h4", (hs) => hs.map((h) => h.textContent.trim()));
const names = (page) => page.$$eval("#skl-list .skill-card .mname", (els) => els.map((e) => e.textContent.trim()));
const count = (page) => page.textContent("#skl-count");

const cases = [
  { name: "skills: the page lists each group, with plugins collapsed when there are many and a note about built-in skills", async run({ page }) {
    await openSkills(page);
    same(await headings(page), ["Your skills", "Project skills", "From claude.ai", "Plugins"], "section headings");
    same((await count(page)).trim(), "12 on · 3 off", "counts");
    ok((await page.textContent("#main")).includes("Claude Code's built-in skills (such as /code-review and /simplify) aren't listed here."), "built-in note");
    same((await names(page)).slice(0, 4), ["/demo-broken", "/demo-command", "/demo-notes", "/demo-report"], "your skills in order");
    same(await page.locator(".skill-card", { has: page.locator('.mname:text-is("/demo-command")') }).locator(".mtype").allTextContents(), ["You or Claude", "command"], "a command carries a command tag");
    same(await page.locator(".skill-card .mtype", { hasText: "command" }).count(), 1, "only the command is tagged");
    same(await page.locator('[data-skillopen*="demo-command"]').getAttribute("aria-label"), "Open /demo-command demo-command.md", "command Open label");
    same(await page.locator('[data-skillopen*="demo-notes"]').getAttribute("aria-label"), "Open /demo-notes SKILL.md", "skill Open label");
    same(await page.locator("[data-skillplugin]").count(), 4, "plugin groups");
    same(await page.locator('[data-skillplugin][aria-expanded="true"]').count(), 0, "plugins start collapsed");
    await page.click('[data-skillplugin="sample-plugin"]');
    same(await page.getAttribute('[data-skillplugin="sample-plugin"]', "aria-expanded"), "true", "expanded");
    ok((await names(page)).includes("sample-plugin:step-3"), "plugin skills shown");
    same(await page.evaluate(() => document.activeElement.dataset.skillplugin), "sample-plugin", "focus stays on the toggle");
  } },
  { name: "skills: badges say who can run a skill, and an unreadable one says so", async run({ page }) {
    await openSkills(page);
    const badge = (invoke) => page.locator(".skill-card", { has: page.locator(`.mname:text-is("${invoke}")`) }).locator(".mtype").textContent();
    same(await badge("/demo-notes"), "You or Claude", "both");
    same(await badge("/demo-report"), "You only (/demo-report)", "you only");
    same(await badge("anthropic-skills:sample-sheet"), "Claude only", "claude only");
    ok((await page.textContent("#skl-list")).includes("Couldn't read this skill's details."), "bad file message");
  } },
  { name: "skills: a long description is clamped to three lines, and clicking the card shows all of it", async run({ page }) {
    await openSkills(page);
    const desc = page.locator(".skill-card", { has: page.locator('.mname:text-is("/demo-notes")') }).locator(".skill-desc");
    ok((await desc.getAttribute("class")).includes("clamp"), "clamped at first");
    await page.click('[data-skill][title^="Writes up the notes"]');
    ok(!(await page.locator('.skill-card:has(.mname:text-is("/demo-notes")) .skill-desc').getAttribute("class")).includes("clamp"), "full text after the click");
  } },
  { name: "skills: search filters by name, description and plugin as you type, ignoring case, and says when nothing matches", async run({ page }) {
    await openSkills(page);
    await page.fill("#skl-q", "DEMO-REPORT");
    same(await names(page), ["/demo-report"], "by name");
    same((await count(page)).trim(), "0 on · 1 off", "count while filtering");
    await page.fill("#skl-q", "weekly report");
    same(await names(page), ["/demo-report"], "by description");
    await page.fill("#skl-q", "demo-tools");
    same(await names(page), ["demo-tools:step-1", "demo-tools:step-2"], "by plugin, shown without opening the group");
    await page.fill("#skl-q", "zzzz-no-match");
    ok((await page.textContent("#skl-list")).includes("No skills match"), "empty state");
    same(await names(page), [], "no cards");
    await page.fill("#skl-q", "");
    same((await count(page)).trim(), "12 on · 3 off", "count restored");
    same(await page.evaluate(() => document.activeElement.id), "skl-q", "typing keeps the search box focused");
  } },
  { name: "skills: the Skills tab shows on a project that has skills, and only there", async run({ page }) {
    const keys = await page.evaluate(() => CZ.getData().projects.filter((p) => p.path && !p.misc && !p.is_group).map((p) => [p.key, p.skill_count]));
    const withSkills = keys.find(([, n]) => n > 0)[0];
    const without = keys.find(([, n]) => !n)[0];
    await page.click(`#rail [data-view="${withSkills}"]`);
    same((await page.textContent('[data-ptab="skills"]')).trim(), "Skills (2)", "tab label");
    await page.click('[data-ptab="skills"]');
    await page.waitForFunction(() => document.querySelectorAll("#main .skill-card").length === 2);
    same(await page.$$eval("#main .skill-card .mname", (els) => els.map((e) => e.textContent.trim())), ["/audit-demo", "/deploy-demo"], "project skills");
    await page.click(`#rail [data-view="${without}"]`);
    same(await page.locator('[data-ptab="skills"]').count(), 0, "no tab without skills");
    same(await page.locator("#main .skill-card").count(), 0, "no skill cards on a project without skills");
  } },
  { name: "skills: Open sends the skill file's path to the app", async run({ page }) {
    await page.evaluate(() => {
      window.__opened = [];
      const skill = { name: "park", invoke: "/park", description: "Parks work.", invocation: "both", plugin: "", path: "C:\\Demo\\skills\\park\\SKILL.md" };
      window.pywebview = { api: {
        get_skills: async () => ({ ok: true, message: "", yours: [skill], projects: [], claude_ai: [], plugins: [] }),
        open_skill_file: async (path) => { window.__opened.push(path); return { ok: true, message: "Opened park/SKILL.md" }; },
      } };
      CZ.skills.reset();
    });
    try {
      await openSkills(page);
      await page.click("[data-skillopen]");
      await page.waitForFunction(() => window.__opened.length === 1);
      same(await page.evaluate(() => window.__opened), ["C:\\Demo\\skills\\park\\SKILL.md"], "path sent");
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Opened park/SKILL.md"));
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__opened; }); }
  } },
  { name: "skills: the cards work from the keyboard", async run({ page }) {
    await openSkills(page);
    await page.focus('[data-skill][title^="Writes up the notes"]');
    await page.keyboard.press("Enter");
    same(await page.getAttribute('[data-skill][title^="Writes up the notes"]', "aria-expanded"), "true", "Enter expands");
    same(await page.evaluate(() => document.activeElement.hasAttribute("data-skill")), true, "focus stays on the card");
    await page.keyboard.press("Tab");
    same(await page.evaluate(() => document.activeElement.hasAttribute("data-skillsw")), true, "Tab reaches the switch");
    await page.keyboard.press("Tab");
    same(await page.evaluate(() => document.activeElement.hasAttribute("data-skillopen")), true, "then Open");
  } },
  { name: "skills: every card shows On or Off, the switch says so to a screen reader, and off cards are dimmed but still searchable", async run({ page }) {
    await openSkills(page);
    const card = (invoke) => page.locator(".skill-card", { has: page.locator(`.mname:text-is("${invoke}")`) });
    const sw = (invoke) => card(invoke).locator("[data-skillsw]");
    same(await sw("/demo-notes").getAttribute("role"), "switch", "role");
    same(await sw("/demo-notes").getAttribute("aria-checked"), "true", "on");
    same(await sw("/demo-notes").getAttribute("aria-label"), "demo-notes", "the label is the name only and does not change");
    same(await sw("/demo-report").getAttribute("aria-checked"), "false", "off");
    same(await sw("/demo-report").getAttribute("aria-label"), "demo-report", "same label when off");
    same((await card("/demo-report").locator(".skill-state").textContent()).trim(), "Off", "off pill");
    ok((await card("/demo-report").getAttribute("class")).includes("is-off"), "off card is dimmed");
    ok(!(await card("/demo-notes").getAttribute("class")).includes("is-off"), "on card is not");
    await page.fill("#skl-q", "weekly report");
    same(await names(page), ["/demo-report"], "an off skill is still found by search");
  } },
  { name: "skills: the switch calls the app, updates the card and the counts, and a refusal leaves it as it was", async run({ page }) {
    await page.evaluate(() => {
      window.__calls = [];
      const skill = (name, extra = {}) => ({ name, invoke: `/${name}`, description: `${name}.`, invocation: "both", plugin: "", kind: "skill", path: `C:\\Demo\\${name}\\SKILL.md`, state: "on", state_label: "On", switch: "own", note: "", ...extra });
      window.__refuse = false;
      window.__off = new Set();
      const own = (name, extra = {}) => skill(name, window.__off.has(name) ? { state: "off", state_label: "Off", ...extra } : extra);
      window.pywebview = { api: {
        get_skills: async () => ({ ok: true, message: "", yours: [own("park"), own("scan", { state: "partial", state_label: "Partly on (name only)" })], projects: [], claude_ai: [], plugins: [] }),
        set_skill_on: async (scope, name, on) => {
          window.__calls.push([scope, name, on]);
          if (window.__refuse) return { ok: false, message: "Couldn't change it: ~/.claude/settings.json isn't valid JSON" };
          if (on) window.__off.delete(name); else window.__off.add(name);
          return { ok: true, message: `Turned ${name} ${on ? "on" : "off"}.`, state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "own", note: "" };
        },
      } };
      CZ.skills.reset();
    });
    try {
      await openSkills(page);
      same((await count(page)).trim(), "2 on · 0 off", "counts to start");
      same((await page.locator(".skill-card .skill-state").allTextContents()).map((t) => t.trim()), ["On", "Partly on (name only)"], "partly on is labelled");
      same(await page.getAttribute('[data-name="scan"]', "aria-checked"), "true", "partly on shows the switch on");
      await page.click('[data-name="park"]');
      await page.waitForFunction(() => document.querySelector('[data-name="park"]').getAttribute("aria-checked") === "false");
      same(await page.evaluate(() => window.__calls), [["user", "park", false]], "scope, name and the new value are sent");
      same((await count(page)).trim(), "1 on · 1 off", "counts follow");
      same(await page.evaluate(() => document.activeElement.dataset.name), "park", "focus stays on the switch");
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("Turned park off"));
      await page.evaluate(() => { window.__refuse = true; });
      await page.click('[data-name="park"]');
      await page.waitForFunction(() => document.getElementById("toast").textContent.includes("isn't valid JSON"));
      same(await page.getAttribute('[data-name="park"]', "aria-checked"), "false", "a refused change leaves the card as it was");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__calls; delete window.__refuse; delete window.__off; }); }
  } },
  { name: "skills: the All, On and Off chips filter the list", async run({ page }) {
    await openSkills(page);
    same(await page.locator("[data-skillfilter]").allTextContents(), ["All", "On", "Off"], "chips");
    same(await page.getAttribute('[data-skillfilter="all"]', "aria-pressed"), "true", "All to start");
    await page.click('[data-skillfilter="off"]');
    same(await page.getAttribute('[data-skillfilter="off"]', "aria-pressed"), "true", "Off pressed");
    same(await names(page), ["/demo-report", "demo-tools:step-1", "demo-tools:step-2"], "only the off ones, plugin shown open");
    same((await count(page)).trim(), "12 on · 3 off", "counts are for everything");
    await page.click('[data-skillfilter="on"]');
    ok(!(await names(page)).includes("/demo-report") && (await names(page)).includes("/demo-notes"), "only the on ones");
    same(await page.evaluate(() => document.activeElement.dataset.skillfilter), "on", "focus stays on the chip");
    await page.click('[data-skillfilter="all"]');
    same((await names(page)).length, 8, "all again, with the four plugins collapsed once more");
  } },
  { name: "skills: claude.ai skills link to claude.ai instead of a switch, and commands have no switch", async run({ page }) {
    await openSkills(page);
    const card = (invoke) => page.locator(".skill-card", { has: page.locator(`.mname:text-is("${invoke}")`) });
    same(await card("anthropic-skills:sample-doc").locator("[data-skillsw]").count(), 0, "no switch");
    same((await card("anthropic-skills:sample-doc").locator(".skill-state").textContent()).trim(), "On", "shown as On");
    ok((await card("anthropic-skills:sample-doc").textContent()).includes("Managed on claude.ai"), "says where it is managed");
    same(await card("anthropic-skills:sample-doc").locator('[data-skillurl="https://claude.ai/settings/capabilities"]').count(), 1, "link button");
    await card("anthropic-skills:sample-doc").locator("[data-skillurl]").click();
    await page.waitForFunction(() => document.getElementById("toast").textContent.includes("https://claude.ai/settings/capabilities"));
    same(await card("/demo-command").locator("[data-skillsw]").count(), 0, "a command has no switch");
    same(await card("/demo-command").locator(".skill-state").getAttribute("title"), "Command files can't be switched off here", "title says why");
  } },
  { name: "skills: a plugin has one switch on its header that flips all of its skills, and a locked or required switch is disabled", async run({ page }) {
    await openSkills(page);
    const header = (id) => page.locator(`[data-pluginsw="${id}"]`);
    same(await header("sample-plugin@demo").getAttribute("aria-label"), "sample-plugin", "label");
    same(await header("demo-tools@demo").getAttribute("aria-checked"), "false", "an off plugin");
    ok((await page.textContent("#skl-list")).includes("Claude Code can only switch a plugin on or off as a whole. Open sessions pick this up after /reload-plugins or a new session."), "plugin note");
    await page.click('[data-skillplugin="sample-plugin"]');
    same(await page.locator('.skill-card:has(.mname:text-is("sample-plugin:step-1")) .skill-sw').count(), 0, "no switch on a plugin's skill");
    ok((await page.locator('.skill-card:has(.mname:text-is("sample-plugin:step-1"))').textContent()).includes("Follows the plugin"), "follows the plugin");
    await header("sample-plugin@demo").click();
    await page.waitForFunction(() => document.querySelector('[data-pluginsw="sample-plugin@demo"]').getAttribute("aria-checked") === "false");
    same(await page.locator(".skill-card.is-off .mname", { hasText: "sample-plugin:step" }).count(), 3, "all three cards go off");
    same((await count(page)).trim(), "9 on · 6 off", "counts follow");
    await page.evaluate(() => {
      window.pywebview = { api: { get_skills: async () => ({ ok: true, message: "", yours: [], projects: [{ key: "p", name: "P", color: "#888", skills: [{ name: "lock", invoke: "/lock", description: "", invocation: "both", plugin: "", kind: "skill", path: "C:\\P\\lock\\SKILL.md", state: "off", state_label: "Off", switch: "locked", note: "Set in this project's .claude/settings.json" }] }], claude_ai: [], plugins: [{ plugin: "corp", id: "corp@synced", on: true, required: true, skills: [] }, { plugin: "corp2", id: "corp2@synced", on: true, required: true, skills: [{ name: "x", invoke: "corp2:x", description: "", invocation: "both", plugin: "corp2", kind: "skill", path: "C:\\c\\x\\SKILL.md", state: "on", state_label: "On", switch: "plugin", note: "Follows the plugin" }] }] }) } };
      CZ.skills.reset();
    });
    try {
      await openSkills(page);
      same(await page.locator('[data-skillsw]').isDisabled(), true, "a switch locked by the committed settings file is disabled");
      ok((await page.textContent("#skl-list")).includes("Set in this project's .claude/settings.json"), "says where it is set");
      same(await page.locator('[data-pluginsw="corp2@synced"]').isDisabled(), true, "a required plugin's switch is disabled");
      ok((await page.textContent("#skl-list")).includes("Required by your organisation"), "says why");
    } finally { await page.evaluate(() => { delete window.pywebview; }); }
  } },
  { name: "skills: a skill setting is keyed by name, so a project skill with the same name follows; a double click sends one request", async run({ page }) {
    await page.evaluate(() => {
      window.__calls = []; window.__off = new Set(); window.__gate = null;
      const skill = (name, path, extra = {}) => ({ name, invoke: `/${name}`, description: `${name}.`, invocation: "both", plugin: "", kind: "skill", path, state: window.__off.has(name) ? "off" : "on", state_label: window.__off.has(name) ? "Off" : "On", switch: "own", note: "", ...extra });
      const project = () => ({ key: "p", name: "P", color: "#888", skills: [skill("deploy", "C:\\P\\deploy\\SKILL.md")] });
      window.pywebview = { api: {
        get_skills: async () => ({ ok: true, message: "", yours: [skill("deploy", "C:\\U\\deploy\\SKILL.md")], projects: [project()], claude_ai: [], plugins: [] }),
        project_skills: async () => ({ ok: true, message: "", skills: project().skills }),
        set_skill_on: async (scope, name, on) => {
          window.__calls.push([scope, name, on]);
          await new Promise((resolve) => { window.__gate = resolve; setTimeout(resolve, 150); });
          if (on) window.__off.delete(name); else window.__off.add(name);
          return { ok: true, message: "Turned.", state: on ? "on" : "off", state_label: on ? "On" : "Off", switch: "own", note: "" };
        },
      } };
      CZ.skills.reset();
    });
    try {
      await openSkills(page);
      await page.fill("#skl-q", "deploy");
      await page.click('[data-skillfilter="all"]');
      same(await page.locator("[data-skillsw]").count(), 2, "two deploy cards");
      const mine = page.locator("[data-skillsw]").first(); // yours come before the project's
      await mine.evaluate((b) => { b.click(); b.click(); });
      await page.waitForFunction(() => document.querySelectorAll('[data-skillsw][aria-checked="false"]').length === 2);
      same(await page.evaluate(() => window.__calls), [["user", "deploy", false]], "the double click sent one request, for the personal skill");
      same(await page.locator('.skill-card.is-off').count(), 2, "both cards are dimmed");
      same(await page.inputValue("#skl-q"), "deploy", "the search text is kept");
      same((await count(page)).trim(), "0 on · 2 off", "counts follow both");
      same(await page.getAttribute('[data-skillfilter="all"]', "aria-pressed"), "true", "the filter is kept");
    } finally { await page.evaluate(() => { delete window.pywebview; delete window.__calls; delete window.__off; delete window.__gate; }); }
  } },
  { name: "skills: a plugin header says where a project's own settings differ", async run({ page }) {
    await page.evaluate(() => {
      const skill = { name: "x", invoke: "tools:x", description: "", invocation: "both", plugin: "tools", kind: "skill", path: "C:\\c\\x\\SKILL.md", state: "on", state_label: "On", switch: "plugin", note: "Follows the plugin" };
      window.pywebview = { api: { get_skills: async () => ({ ok: true, message: "", yours: [], projects: [], claude_ai: [], plugins: [{ plugin: "tools", id: "tools@synced", on: true, required: false, note: "Off in Alpha, Beta and 2 more", skills: [skill] }] }) } };
      CZ.skills.reset();
    });
    try {
      await openSkills(page);
      ok((await page.locator(".agent-group h5").first().textContent()).includes("Off in Alpha, Beta and 2 more"), "the note is on the header");
      same(await page.locator('[data-pluginsw="tools@synced"]').getAttribute("aria-checked"), "true", "the switch still shows the user setting");
    } finally { await page.evaluate(() => { delete window.pywebview; }); }
  } },
];

module.exports = cases;
