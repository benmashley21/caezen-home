/* UI behaviour cases for the Local AI wizard's test step: the writing and reading speeds, the verdict, and the advice
   with its buttons. The preview's sample run is switched with CAEZEN_SNAPSHOT.local_ai.speed ("slow" for a slow one). */
const { ok, same } = require("./case-helpers.cjs");

const toTestStep = async (page, snapshot) => {
  await page.evaluate((s) => { window.CAEZEN_SNAPSHOT.local_ai = s; }, snapshot);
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
};

const cases = [
  { name: "local ai test: a good run shows writing and reading speed and a verdict, with no advice", async run({ page }) {
    await toTestStep(page, { hw: "big_gpu" });
    const text = (await page.textContent(".slai-wiz")).replace(/\s+/g, " ");
    ok(text.includes("Writing: 24.5 tokens/s · Reading: 310 tokens/s"), "speeds: " + text);
    ok(!text.includes("Loading the model took"), "a short load is not mentioned");
    same((await page.textContent(".slai-verdict")).trim(), "Good.", "verdict");
    same(await page.$$eval(".slai-advice", (e) => e.length), 0, "no advice");
    same((await page.textContent('[data-lai-act="trial"]')).trim(), "Run the test again", "button");
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    ok((await page.textContent(".slai-sum")).includes("Writing: 24.5 tokens/s"), "summary line");
  } },
  { name: "local ai test: a slow run gets a verdict in words, the load time, and advice with a download button that becomes Use", async run({ page }) {
    await toTestStep(page, { hw: "small_gpu", speed: "slow" });
    const text = (await page.textContent(".slai-wiz")).replace(/\s+/g, " ");
    ok(text.includes("Writing: 1.4 tokens/s") && text.includes("Too slow to be useful"), "verdict: " + text);
    ok(text.includes("Loading the model took 45 s (only the first time after it has been idle)"), "load line");
    ok(text.includes("bigger than your graphics card's memory"), "advice text");
    same((await page.textContent('[data-lai-act="advice-download"]')).trim(), "Download qwen3:4b", "download button");
    await page.click('[data-lai-act="advice-download"]');
    await page.waitForSelector('[data-lai-act="advice-use"]');
    same((await page.textContent('[data-lai-act="advice-use"]')).trim(), "Use qwen3:4b for Summarise", "use button");
    await page.click('[data-lai-act="advice-use"]');
    await page.waitForSelector(".slai-ok");
    ok((await page.textContent(".slai-ok")).includes("Now using qwen3:4b for Summarise"), "switched");
    ok((await page.textContent('[data-lai-act="trial"]')).includes("Run the test again"), "run again offered");
  } },
  { name: "local ai test: the advice buttons are reachable by keyboard and the summary carries a one-line version", async run({ page }) {
    await toTestStep(page, { hw: "small_gpu", speed: "slow", installed: ["qwen3:8b", "qwen3:4b"] });
    await page.focus('[data-lai-act="advice-use"]');
    same(await page.evaluate(() => document.activeElement.dataset.laiAct), "advice-use", "focusable");
    await page.click('[data-lai-act="next"]');
    await page.click('[data-lai-act="skip"]');
    await page.waitForSelector(".slai-sum");
    const line = (await page.textContent(".slai-sum")).replace(/\s+/g, " ");
    ok(line.includes("Too slow to be useful") && line.includes("Advice: This model is bigger than your graphics card's memory, so part of it runs on the processor"), line);
  } },
];

module.exports = cases;
