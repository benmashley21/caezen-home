/* UI behaviour cases for the Local AI wizard's test step: it tests every chosen job by itself, one row per job with its
   speeds, a verdict in words, advice, Keep and Remove, and an inline confirm before deleting a model. The preview's
   sample runs are switched with CAEZEN_SNAPSHOT.local_ai.profiles = { "<model>": "good" | "ok" | "slow" | "too_slow" }. */
const { ok, same } = require("./case-helpers.cjs");

const INSTALLED = ["qwen3:8b", "llama3.2:3b", "nomic-embed-text:latest"];

// Opens the wizard and walks to the test step, choosing `picks` ({ job: model }) on the way. The test starts by itself.
const toTestStep = async (page, snapshot, picks = { summarise: "qwen3:8b" }) => {
  await page.evaluate((s) => { window.CAEZEN_SNAPSHOT.local_ai = s; }, { installed: INSTALLED, ...snapshot });
  await page.click("#gear");
  await page.click('[data-lai-act="setup"]');
  await page.click('[data-lai-act="next"]');
  await page.waitForSelector(".slai-ok");
  await page.click('[data-lai-act="next"]');
  await page.waitForSelector('[data-lai-in="msel-summarise"]');
  for (const [job, model] of Object.entries(picks)) await page.selectOption(`[data-lai-in="msel-${job}"]`, model);
  await page.click('[data-lai-act="next"]');
  await page.waitForSelector(".slai-job");
};
const MIXED = { summarise: "qwen3:8b", extract: "qwen3:8b", classify: "llama3.2:3b", search: "nomic-embed-text:latest" };
const PROFILES = { profiles: { "qwen3:8b": "slow", "nomic-embed-text:latest": "slow" } };
const row = (page, n) => page.locator(".slai-job").nth(n);
const text = async (loc) => (await loc.textContent()).replace(/\s+/g, " ");

const cases = [
  { name: "local ai test: entering the step tests the job by itself; a good run shows speeds, a verdict and Keep/Remove", async run({ page }) {
    await toTestStep(page, { hw: "big_gpu" });
    same(await page.$$eval(".slai-job", (e) => e.length), 1, "one job");
    const t = await text(row(page, 0));
    ok(t.includes("Summarise: qwen3:8b") && t.includes("Good") && t.includes("It works."), "row: " + t);
    ok(t.includes("Writing: 24.5 tokens/s · Reading: 310 tokens/s"), "speeds");
    ok(!t.includes("Loading the model took"), "a short load is not mentioned");
    same(await page.$$eval(".slai-advice", (e) => e.length), 0, "no advice for a good run");
    same((await page.textContent('[data-lai-act="test-all"]')).trim(), "Test again", "button");
    await page.click('[data-lai-act="test-all"]');
    await page.waitForSelector(".slai-job");
    same(await page.$$eval(".slai-job", (e) => e.length), 1, "tested again");
  } },
  { name: "local ai test: several jobs get their own rows and verdicts; a shared model is tested once; the embedding row has no sample", async run({ page }) {
    await toTestStep(page, PROFILES, MIXED);
    same(await page.$$eval(".slai-job", (e) => e.length), 4, "four rows");
    const [sum, ext, cls, search] = [await text(row(page, 0)), await text(row(page, 1)), await text(row(page, 2)), await text(row(page, 3))];
    ok(sum.includes("Summarise: qwen3:8b") && sum.includes("Slow") && !sum.includes("It ran, but slowly") && !sum.includes("It works.") && sum.includes("needs 50 or more"), "summarise: " + sum);
    ok(!sum.includes("Same model as") && ext.includes("Same model as Summarise, tested once") && ext.includes("Slow") && !ext.includes("Writing:"), "the second job of a shared model is compact: " + ext);
    same(await page.$$eval("#lai-sample-extract", (e) => e.length), 0, "no repeated sample");
    ok(cls.includes("Good") && cls.includes("It works."), "classify: " + cls);
    ok(search.includes("Search (embeddings): nomic-embed-text:latest") && search.includes("Slow") && search.includes("Reading: 40 tokens/s") && !search.includes("Writing"), "search: " + search);
    same(await page.$$eval("#lai-sample-search", (e) => e.length), 0, "no sample for the embedding model");
    ok(sum.includes("Download") || sum.includes("Use llama3.2:3b for Summarise"), "advice button for that job: " + sum);
    ok(!(await text(row(page, 2))).includes("bigger than your graphics card"), "no advice for a good row");
  } },
  { name: "local ai test: the verdict is words, not only colour, and a slow load beyond 30 s is said once", async run({ page }) {
    await toTestStep(page, { profiles: { "qwen3:8b": "too_slow" } });
    const t = await text(row(page, 0));
    ok(t.includes("Too slow") && t.includes("Writing is 1.4 tokens/s"), t);
    same((t.match(/Loading/g) || []).length, 1, "the load is mentioned once: " + t);
    ok(t.includes("keep_alive") && !t.includes("Loading the model took"), "as advice, not as the grey line");
  } },
  { name: "local ai test: advice downloads or switches the model for that job, and the summary has one line per job", async run({ page }) {
    await toTestStep(page, PROFILES, MIXED);
    await page.locator('[data-lai-act="advice-use"][data-lai-task="summarise"]').focus();
    same(await page.evaluate(() => document.activeElement.dataset.laiTask), "summarise", "reachable by keyboard");
    same((await page.locator('[data-lai-act="advice-use"][data-lai-task="summarise"]').textContent()).trim(), "Use llama3.2:3b for Summarise", "label names the job");
    await page.click('[data-lai-act="advice-use"][data-lai-task="summarise"]');
    await page.waitForSelector("text=Now using llama3.2:3b for Summarise");
    same(await page.evaluate(() => CZ.localai.state().models.summarise), "llama3.2:3b", "saved for that job");
    same(await page.evaluate(() => CZ.localai.state().models.extract), "qwen3:8b", "other jobs untouched");
    await page.click('[data-lai-act="job-keep"][data-lai-task="extract"]');
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    const sum = (await page.textContent(".slai-sum")).replace(/\s+/g, " ");
    ok(sum.includes("Classify llama3.2:3b: Worked: Good") && sum.includes("Not decided"), "classify line");
    ok(sum.includes("Extract qwen3:8b: Slow (") && sum.includes("Kept."), "extract line: " + sum);
    ok(sum.includes("Summarise qwen3:8b") && sum.includes("Switched to llama3.2:3b"), "summarise line");
    ok(sum.includes("Search (embeddings) nomic-embed-text:latest: Slow ("), "search line");
  } },
  { name: "local ai test: Keep changes nothing; Remove clears that job's model; a shared model is not offered for deleting", async run({ page }) {
    await toTestStep(page, {}, MIXED);
    await page.click('[data-lai-act="job-keep"][data-lai-task="classify"]');
    ok((await text(row(page, 2))).includes("Kept."), "kept");
    same(await page.evaluate(() => document.activeElement.id), "lai-job-h-classify", "focus stays in the row after Keep");
    same(await page.evaluate(() => CZ.localai.state().models.classify), "llama3.2:3b", "keep changes nothing");
    await page.click('[data-lai-act="job-remove"][data-lai-task="summarise"]');
    await page.waitForSelector("text=Removed from this job.");
    same(await page.evaluate(() => CZ.localai.state().models.summarise), "", "cleared");
    same(await page.evaluate(() => document.activeElement.id), "lai-job-h-summarise", "focus on the row heading when there is nothing to offer");
    same(await page.$$eval("#lai-sample-summarise, #lai-job-h-summarise ~ .slai-advice", (e) => e.length), 0, "a removed row shows no sample or advice");
    same(await page.$$eval('[data-lai-act="del-ask"]', (e) => e.length), 0, "extract still uses qwen3:8b, so no delete offer");
  } },
  { name: "local ai test: deleting a model asks inline first, can be cancelled, and then frees it", async run({ page }) {
    await toTestStep(page, {}, { summarise: "llama3.2:3b" });
    await page.click('[data-lai-act="job-remove"][data-lai-task="summarise"]');
    await page.waitForSelector("text=Removed from this job.");
    same(await page.evaluate(() => document.activeElement.dataset.laiAct), "del-ask", "focus on the next control after Remove");
    const ask = page.locator('[data-lai-act="del-ask"]');
    same((await ask.textContent()).trim(), "Also delete llama3.2:3b from this computer (frees 2.0 GB)", "offer");
    await ask.click();
    ok((await text(row(page, 0))).includes("Are you sure?"), "inline confirm");
    same(await page.evaluate(() => document.activeElement.dataset.laiAct), "del-no", "focus on Cancel");
    await page.click('[data-lai-act="del-no"]');
    same(await page.$$eval('[data-lai-act="del-ask"]', (e) => e.length), 1, "back to the offer");
    await page.click('[data-lai-act="del-ask"]');
    await page.click('[data-lai-act="del-yes"]');
    await page.waitForSelector('[data-lai-act="del-ask"]', { state: "detached" });
    ok((await page.textContent(".slai-job")).includes("Deleted llama3.2:3b."), "says so");
    same(await page.evaluate(() => document.activeElement.id), "lai-job-h-summarise", "focus back on the row heading after Delete");
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    ok((await page.textContent(".slai-sum")).includes("Removed; model deleted."), "summary says the model was deleted");
    same(await page.$$eval('[data-lai-act="del-ask"]', (e) => e.length), 0, "offer gone");
  } },
  { name: "local ai test: a variant window can test but not change jobs", async run({ page }) {
    await toTestStep(page, { hw: "big_gpu" }, { summarise: "llama3.2:3b" });
    await page.evaluate(() => { CZ.localai.setState({ ...CZ.localai.state(), variant_reason: "Set by the main Caezen Home window." }); CZ.localai.paint(); });  // the wizard itself only opens in the main window
    ok((await text(row(page, 0))).includes("Good"), "tested anyway");
    ok(await page.locator('[data-lai-act="job-remove"]').isDisabled(), "Remove is disabled");
    ok((await text(row(page, 0))).includes("isn't available in this window"), "says why");
    ok(await page.locator('[data-lai-act="job-keep"]').isEnabled(), "Keep needs no change, so it works");
  } },
];

module.exports = cases;
