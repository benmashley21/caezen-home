/* UI behaviour cases for the two Local AI displays: the Local (free) row on the Agents page and the savings meter in
   the usage popover. The preview's sample data is switched with CAEZEN_SNAPSHOT.agents_local and .local_savings. */
const { ok, same } = require("./case-helpers.cjs");

const agentsWith = async (page, how) => {
  await page.evaluate((h) => { window.CAEZEN_SNAPSHOT.agents_local = h; CZ.agents.reset(); }, how);
  await page.click('#rail [data-view="agents"]');
  await page.waitForSelector("[data-agentadd]");
};
const savingsWith = async (page, how) => {
  await page.evaluate((h) => { window.CAEZEN_SNAPSHOT.local_savings = h; }, how);
  await page.click("#ubtn");
  await page.waitForSelector("#upop:not([hidden])");
  await page.waitForTimeout(150);
};

const cases = [
  { name: "local row: the Agents page shows engine, address, a model per task and not-checked registration", async run({ page }) {
    await agentsWith(page, "unchecked");
    const text = await page.locator(".local-tier").textContent();
    for (const want of ["Ollama", "http://127.0.0.1:11434", "summarise: llama3.2:3b", "classify: not chosen", "Registered: not checked"]) ok(text.includes(want), `missing "${want}" in ${text}`);
    ok((await page.textContent("#main")).includes("Not a Claude subagent"), "should say it is not a subagent rung");
  } },
  { name: "local row: its settings link opens Settings at Local AI", async run({ page }) {
    await agentsWith(page, "on");
    await page.click("[data-localai-open]");
    await page.waitForSelector(".settings-page .ssec");
    await page.waitForFunction(() => document.querySelector('[data-sset-nav="local-ai"][aria-current="true"]'));
    same(await page.evaluate(() => CZ.getView()), "settings", "view");
  } },
  { name: "local row: when Local AI is off it is one quiet line with the Settings link", async run({ page }) {
    await agentsWith(page, "off");
    ok(await page.locator(".local-tier").count() === 0, "no table when off");
    ok((await page.textContent("#main")).includes("Local AI is off"), "off line");
    ok(await page.locator("[data-localai-open]").count() === 1, "one link");
  } },
  { name: "local row: going to Settings and back shows what changed there", async run({ page }) {
    await agentsWith(page, "off");
    await page.click("[data-localai-open]");
    await page.waitForSelector(".settings-page .ssec");
    await page.evaluate(() => { window.CAEZEN_SNAPSHOT.agents_local = "on"; }); // what the wizard would have saved
    await page.keyboard.press("Escape");
    await page.waitForSelector(".local-tier");
    ok(!(await page.textContent("#main")).includes("Local AI is off"), "still says off after returning");
  } },
  { name: "local savings: the popover shows calls, tokens and an estimate with its explanation", async run({ page }) {
    await savingsWith(page, "data");
    const box = page.locator("#usave");
    ok(await box.isVisible(), "meter visible");
    const text = await box.textContent();
    for (const want of ["42 calls", "about $0.23", "1.8M tokens in", "96k out", "estimate"]) ok(text.includes(want), `missing "${want}" in ${text}`);
    ok((await box.locator(".umrow").getAttribute("title")).includes("cheapest"), "help text on hover");
  } },
  { name: "local savings: hidden when Local AI is off and nothing was ever logged", async run({ page }) {
    await savingsWith(page, "empty");
    ok(!(await page.locator("#usave").isVisible()), "meter should be hidden");
  } },
  { name: "local savings: on with no calls yet says so", async run({ page }) {
    await savingsWith(page, "none");
    ok((await page.locator("#usave").textContent()).includes("No local calls"), "no-calls line");
  } },
];

module.exports = cases;
