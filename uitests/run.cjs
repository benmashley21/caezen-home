/* Runs Caezen Home's UI behaviour cases in a headless browser. Driven by test_caezen_ui_behaviour.py.
   Serves ../ui on 127.0.0.1 (random port), sets window.CAEZEN_SNAPSHOT to fixture.json before the page's scripts
   (the page's "preview mode"), and runs every case in cases.cjs on a fresh browser context. A console error or an
   uncaught page error fails the case. One line per case; exit 0 only when none fail; exit 77 (SKIP: reason) when
   playwright or a browser isn't available. Usage: node run.cjs [substring of a case name]. */
const fs = require("fs");
const http = require("http");
const path = require("path");

const UI = path.join(__dirname, "..", "ui");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon" };
const SKIP = (why) => { console.log(`SKIP: ${why}`); process.exit(77); };

let playwright;
try { playwright = require("playwright"); } catch (e) { SKIP(`playwright is not installed for node (${e.code || e.message})`); }

function serve() {
  const server = http.createServer((req, res) => {
    const rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "") || "index.html";
    const file = path.resolve(UI, rel);
    if (!file.startsWith(UI + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(rel === "favicon.ico" ? 204 : 404); res.end(); return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

async function launch() {
  const attempts = [{}, { channel: "chrome" }, { channel: "msedge" }];
  const errs = [];
  for (const opts of attempts) {
    try { return await playwright.chromium.launch({ headless: true, ...opts }); }
    catch (e) { errs.push(String(e.message).split("\n")[0]); }
  }
  return SKIP(`no browser could be launched (${errs.join(" | ")})`);
}

const fixture = fs.readFileSync(path.join(__dirname, "fixture.json"), "utf8");

async function main() {
  const only = process.argv[2] || "";
  const cases = require("./cases.cjs").filter((c) => c.name.includes(only));
  const server = await serve();
  const url = `http://127.0.0.1:${server.address().port}/index.html`;
  const browser = await launch();
  let failed = 0;
  const t0 = Date.now();
  for (const c of cases) {
    const started = Date.now();
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "light" });
    await context.addInitScript(`window.CAEZEN_SNAPSHOT = ${fixture};`);
    const page = await context.newPage();
    const problems = [];
    page.on("console", (m) => { if (m.type() === "error") problems.push(`console error: ${m.text()}`); });
    page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
    page.setDefaultTimeout(4000);
    let message = "";
    try {
      if (c.load !== false) {
        await page.goto(url);
        await page.waitForSelector("#rail .ritem", { timeout: 8000 });
      }
      await c.run({ page, url, fixture: JSON.parse(fixture), context });
      if (problems.length) throw new Error(problems.join("; "));
    } catch (e) { message = String(e.message || e).split("\n")[0]; }
    await context.close();
    const ms = Date.now() - started;
    if (!message) console.log(`${c.xfail ? "XPASS" : "PASS "} ${c.name} (${ms} ms)${c.xfail ? ` -- xfail no longer needed: ${c.xfail}` : ""}`);
    else if (c.xfail) console.log(`XFAIL ${c.name} (${ms} ms) -- ${c.xfail} [${message}]`);
    else { failed++; console.log(`FAIL  ${c.name} (${ms} ms) -- ${message}`); }
  }
  await browser.close();
  server.close();
  console.log(`${cases.length - failed}/${cases.length} cases ok in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  process.exit(failed ? 1 : 0);
}
main().catch((e) => { console.log(`FAIL  runner crashed: ${e.stack || e}`); process.exit(1); });
