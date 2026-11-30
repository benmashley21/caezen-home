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
    same((await count(page)).trim(), "15 skills", "total");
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
    same((await count(page)).trim(), "1 of 15 skills", "count while filtering");
    await page.fill("#skl-q", "weekly report");
    same(await names(page), ["/demo-report"], "by description");
    await page.fill("#skl-q", "demo-tools");
    same(await names(page), ["demo-tools:step-1", "demo-tools:step-2"], "by plugin, shown without opening the group");
    await page.fill("#skl-q", "zzzz-no-match");
    ok((await page.textContent("#skl-list")).includes("No skills match"), "empty state");
    same(await names(page), [], "no cards");
    await page.fill("#skl-q", "");
    same((await count(page)).trim(), "15 skills", "count restored");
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
    same(await page.evaluate(() => document.activeElement.hasAttribute("data-skillopen")), true, "Tab reaches Open");
  } },
];

module.exports = cases;
