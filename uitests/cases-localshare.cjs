/* UI behaviour cases for Settings > Local AI > "Let other computers use this one". The preview's pretend app answers from
   CAEZEN_SNAPSHOT.local_ai.share = { firewall, error, addresses, decline }. */
const { ok, same } = require("./case-helpers.cjs");

// Local AI on "This computer" (a save the pretend app accepts), then Settings open on the section.
const openThis = async (page, share, extra = {}) => {
  await page.evaluate(([s, e]) => {
    window.CAEZEN_SNAPSHOT.local_ai = { share: s, ...e };
    window.CZ.localaiPreview.local_ai_save({ local_ai_mode: "this" });
  }, [share, extra]);
  await page.click("#gear");
  await page.waitForSelector("#lai-root .slai-dl");
};
const text = async (page, sel) => (await page.textContent(sel)).replace(/\s+/g, " ");

const cases = [
  { name: "local ai share: only offered for This computer, and off until switched on", async run({ page }) {
    await page.click("#gear");
    await page.waitForSelector("#lai-root .slai-dl");
    same(await page.locator("#lai-share").count(), 0, "not offered while Local AI is off");
    await page.evaluate(() => { CZ.localaiPreview.local_ai_save({ local_ai_mode: "other", local_ai_url: "https://10.0.0.5" }); });
    await page.keyboard.press("Escape");
    await page.click("#gear");
    await page.waitForSelector("#lai-root .slai-dl");
    same(await page.locator("#lai-share").count(), 0, "not offered for Another computer");
    await page.evaluate(() => { CZ.localaiPreview.local_ai_save({ local_ai_mode: "this" }); });
    await page.keyboard.press("Escape");
    await page.click("#gear");
    await page.waitForSelector("#lai-share");
    ok(!(await page.isChecked("#lai-share")), "off by default");
    ok((await text(page, "#lai-share-h")).includes("No password yet: any device on your home network or Tailscale can use your models. They can't download or delete them."), "plain help text");
    same(await page.locator("#lai-share-status").count(), 0, "no status while off");
  } },
  { name: "local ai share: switching on shows the status, the addresses with labels and Copy, and the firewall step", async run({ page }) {
    await openThis(page, { firewall: "missing" });
    await page.check("#lai-share");
    await page.waitForSelector("#lai-share-status");
    ok((await text(page, "#lai-share-status")).includes("Sharing (port 11435)"), "status");
    const rows = await page.$$eval(".slai-addrs li", (l) => l.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    same(rows, ["http://192.168.1.20:11435 Home network Copy", "http://100.101.5.6:11435 Tailscale Copy"], "addresses and labels");
    ok((await text(page, "#lai-root")).includes("On the other computer, choose Another computer and type one of these addresses."), "instruction");
    same(await page.getAttribute('[data-lai-act="share-copy"]', "aria-label"), "Copy http://192.168.1.20:11435", "copy button label");
    ok((await text(page, "#lai-root")).includes("Windows will ask for permission"), "firewall note");
    await page.click('[data-lai-act="share-allow"]');
    await page.waitForSelector('[data-lai-act="share-remove"]');
    ok((await text(page, "#lai-root")).includes("Windows Firewall: allowed"), "allowed");
    same(await page.locator('[data-lai-act="share-allow"]').count(), 0, "no Allow button once allowed");
    await page.click('[data-lai-act="share-remove"]');
    await page.waitForSelector('[data-lai-act="share-allow"]');
    await page.uncheck("#lai-share");
    await page.waitForFunction(() => !document.getElementById("lai-share-status"));
    same(await page.locator(".slai-addrs").count(), 0, "details go when sharing is off");
  } },
  { name: "local ai share: addresses and labels are text, not markup", async run({ page }) {
    await openThis(page, { firewall: "allowed", addresses: [{ url: "http://10.0.0.9:11435", label: "<b>Home</b> network" }] });
    await page.check("#lai-share");
    await page.waitForSelector(".slai-addrs");
    same(await page.$$eval("#lai-root .slai-addrs b", (e) => e.length), 0, "label is text, not markup");
    ok((await text(page, ".slai-addrs")).includes("<b>Home</b> network"), "label shown as typed");
  } },
  { name: "local ai share: a failure to start is shown with the firewall step, and a declined Windows prompt is a plain message", async run({ page }) {
    await openThis(page, { firewall: "missing", decline: true, error: "Port 11435 is already in use — is another copy of Caezen Home running?" });
    await page.check("#lai-share");
    await page.waitForSelector("#lai-share-status");
    ok((await text(page, "#lai-share-status")).includes("Not running. Port 11435 is already in use"), "error shown");
    same(await page.locator(".slai-addrs").count(), 0, "no addresses while it isn't running");
    ok(!(await text(page, "#lai-root")).includes("On the other computer"), "no instruction either");
    await page.click('[data-lai-act="share-allow"]');
    await page.waitForFunction(() => document.querySelector(".slai-status").textContent.includes("permission wasn't given"));
    same(await page.locator('[data-lai-act="share-allow"]').count(), 1, "still offered");
  } },
  { name: "local ai share: a variant window shows the switch but cannot use it", async run({ page }) {
    await openThis(page, { firewall: "allowed" }, { variant: true });
    await page.waitForSelector("#lai-share");
    ok(await page.isDisabled("#lai-share"), "switch disabled");
    same(await page.locator("#lai-share-status").count(), 0, "no details, which only the main window can give");
    same(await page.locator('[data-lai-act^="share-"]').count(), 1, "no firewall buttons");
  } },
];

module.exports = cases;
