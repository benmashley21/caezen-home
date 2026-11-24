/* Runs Caezen Home's UI behaviour cases in a headless browser. Driven by test_caezen_ui_behaviour.py.
   Serves ../ui on 127.0.0.1 (random port), sets window.CAEZEN_SNAPSHOT to fixture.json before the page's scripts
   (the page's "preview mode"), and runs every case in cases.cjs on a fresh browser context. A console error or an
   uncaught page error fails the case, as does a case over 20 s. One line per case; exit 0 only when none fail and at
   least one ran; exit 77 (SKIP: reason) only when playwright isn't installed for node or no browser exists on the
   machine -- any other launch error is a failure. The fixture's chat times are shifted so "now" is today at noon.
   Env CAEZEN_UI_TEST_BROWSER_PATH (testing the runner itself) launches only that executable.
   Cases run on a pool of CAEZEN_UI_WORKERS (default 3) contexts of one browser.
   Usage: node run.cjs [substring of a case name]. */
const fs = require("fs");
const { execFileSync } = require("child_process");
const http = require("http");
const path = require("path");
const { notInstalled, playwrightMissing } = require("./helpers.cjs");

const UI = path.join(__dirname, "..", "ui");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon" };
const SKIP = (why) => { console.log(`SKIP: ${why}`); process.exit(77); };

let playwright;
try { playwright = require("playwright"); } catch (e) {
  if (playwrightMissing(e)) SKIP("playwright is not installed for node (MODULE_NOT_FOUND)");
  console.log(`FAIL  playwright could not be loaded: ${e.stack || e}`); process.exit(1);
}
const CASE_TIMEOUT_MS = 20000;

function serve() {
  const server = http.createServer((req, res) => {
    let rel;
    try { rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "") || "index.html"; }
    catch (e) { res.writeHead(400); res.end(); return; }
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
  const forced = process.env.CAEZEN_UI_TEST_BROWSER_PATH;
  const attempts = forced ? [{ executablePath: forced }] : [{}, { channel: "chrome" }, { channel: "msedge" }];
  const errs = [];
  for (const opts of attempts) {
    try { return await playwright.chromium.launch({ headless: true, ...opts }); }
    catch (e) { errs.push(String(e.message).split("\n").slice(0, 2).join(" ")); }
  }
  // Skip only when every attempt says the browser isn't there; anything else is a real failure.
  if (errs.every(notInstalled)) SKIP(`no browser is installed (${errs.join(" | ")})`);
  console.log(`FAIL  the browser could not be launched: ${errs.join(" | ")}`);
  process.exit(1);
}

// The fixture's times are relative to its own "now"; restamp them so "now" is today at noon (local) and every chat
// keeps its age. Chats up to 12 h old are then "Today", up to 6 days "This week", whatever day the suite runs.
function stampedFixture() {
  const f = JSON.parse(fs.readFileSync(path.join(__dirname, "fixture.json"), "utf8"));
  const noon = new Date(); noon.setHours(12, 0, 0, 0);
  const now = noon.getTime();
  for (const c of f.chats) c.mtime = now - (f.now - c.mtime);
  f.now = now;
  // The Settings page's data comes from the registry itself (caezen_settings.py), so a new setting needs no test stub.
  const py = process.env.CAEZEN_PYTHON || "python";
  try { f.settings_page = JSON.parse(execFileSync(py, [path.join(__dirname, "..", "caezen_settings.py"), "--page"], { encoding: "utf8" })); }
  catch (e) { console.log(`FAIL  could not generate the settings page data with "${py}" (set CAEZEN_PYTHON): ${e.message}`); process.exit(1); }
  return JSON.stringify(f);
}
const fixture = stampedFixture();

const withTimeout = (p, ms, what) => {
  let timer;
  const limit = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`${what} took over ${ms / 1000} s`)), ms); });
  return Promise.race([p, limit]).finally(() => clearTimeout(timer));
};

async function runCase(c, browser, url) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "light" });
  try {
    await context.addInitScript(`window.CAEZEN_SNAPSHOT = ${fixture};`);
    const page = await context.newPage();
    const problems = [];
    page.on("console", (m) => { if (m.type() === "error") problems.push(`console error: ${m.text()}`); });
    page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
    page.setDefaultTimeout(4000);
    await withTimeout((async () => {
      if (c.load !== false) {
        await page.goto(url);
        await page.waitForSelector("#rail .ritem", { timeout: 8000 });
      }
      await c.run({ page, url, fixture: JSON.parse(fixture), context });
    })(), CASE_TIMEOUT_MS, "the case");
    if (problems.length) throw new Error(problems.join("; "));
  } finally {
    await Promise.race([context.close().catch(() => {}), new Promise((r) => setTimeout(r, 5000))]);
  }
}

async function main() {
  const only = process.argv[2] || "";
  const cases = require("./cases.cjs").filter((c) => c.name.includes(only));
  if (!cases.length) { console.log(`FAIL  no case name contains "${only}"`); process.exit(1); }
  const server = await serve();
  let browser;
  let failed = 0;
  try {
    const url = `http://127.0.0.1:${server.address().port}/index.html`;
    browser = await launch();
    const t0 = Date.now();
    // A small pool: each case still gets its own fresh context, so they cannot see each other. One line per case, as each finishes.
    const workers = Math.max(1, Math.min(cases.length, Number(process.env.CAEZEN_UI_WORKERS) || 3));
    let next = 0;
    const work = async () => {
      while (next < cases.length) {
        const c = cases[next++];
        const started = Date.now();
        let message = "";
        try { await runCase(c, browser, url); } catch (e) { message = String(e.message || e).split("\n")[0]; }
        const ms = Date.now() - started;
        if (!message) console.log(`${c.xfail ? "XPASS" : "PASS "} ${c.name} (${ms} ms)${c.xfail ? ` -- xfail no longer needed: ${c.xfail}` : ""}`);
        else if (c.xfail) console.log(`XFAIL ${c.name} (${ms} ms) -- ${c.xfail} [${message}]`);
        else { failed++; console.log(`FAIL  ${c.name} (${ms} ms) -- ${message}`); }
      }
    };
    await Promise.all(Array.from({ length: workers }, work));
    console.log(`${cases.length - failed}/${cases.length} cases ok in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  } finally {
    if (browser) await browser.close().catch(() => {});
    server.close();
  }
  process.exit(failed ? 1 : 0);
}
main().catch((e) => { console.log(`FAIL  runner crashed: ${e.stack || e}`); process.exit(1); });
