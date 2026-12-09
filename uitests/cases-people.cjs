/* UI behaviour cases for the People page (ui/people*.js), run against the preview's invented people: Harbor Group
   (with the sub-company Harbor Freight), Lumen Labs and Copper Bakery, plus two people not placed yet. Same shape as
   cases.cjs. Every case starts on a fresh page, so the in-memory sample is whole. */
const { ok, same } = require("./case-helpers.cjs");

const open = async (page) => { await page.click('#rail [data-view="people"]'); await page.waitForSelector("#pp .pp-tree .pp-crow"); };
const rows = (page) => page.$$eval("#pp .pp-crow", (rs) => rs.map((r) => ({ name: r.querySelector(".nm").textContent.trim(), depth: r.style.getPropertyValue("--d"),
  open: r.querySelector("button").getAttribute("aria-expanded"), count: r.querySelector(".ct").textContent.trim() })));
const people = (page) => page.$$eval("#pp .pp-person .pp-name", (els) => els.map((e) => e.textContent.trim()));
const layout = (page, value) => page.click(`.pp-layout label:has(input[value="${value}"])`);
const person = (page, name) => page.locator("#pp .pp-person", { hasText: name }).first();

const cases = [
  { name: "people page: a People entry on the rail opens a cascading tree of companies, top level open and sub-companies closed", async run({ page }) {
    ok(await page.locator('#rail [data-view="people"]').count() === 1, "no People entry on the rail");
    await open(page);
    same(await rows(page), [
      { name: "Harbor Group", depth: "0", open: "true", count: "6" },
      { name: "Harbor Freight", depth: "1", open: "false", count: "3" },
      { name: "Lumen Labs", depth: "0", open: "true", count: "4" },
      { name: "Copper Bakery", depth: "0", open: "true", count: "3" },
      { name: "Not placed yet", depth: "0", open: "true", count: "2" }], "company rows");
    ok(!(await people(page)).includes("Pia Lund"), "a closed sub-company shows its people");
    ok((await people(page)).includes("Iris Vale"), "an open company hides its people");
    await page.click('#pp [data-pp-toggle="harbor-freight"]');
    ok((await people(page)).includes("Pia Lund"), "opening Harbor Freight shows Pia Lund");
    ok((await page.textContent("#pp"))?.includes("also in Harbor Group"), "a person with an extra role shows an also-in tag");
    ok((await page.textContent("#pp .pp-crow")).includes("Lead Iris Vale"), "a company row names its lead");
  } },
  { name: "people page: search marks matches and opens the branch that holds them; clearing it brings the tree back", async run({ page }) {
    await open(page);
    await page.fill("#pp-q", "dispatcher");
    same(await people(page), ["Kai Moss"], "only the match shows");
    const rs = await rows(page);
    same(rs.map((r) => [r.name, r.open]), [["Harbor Group", "true"], ["Harbor Freight", "true"]], "the branch down to the match opened by itself");
    same(await page.$$eval("#pp mark", (m) => m.map((x) => x.textContent.toLowerCase())), ["dispatcher"], "the matched word is marked");
    ok((await page.textContent("#pp-count")).startsWith("1 of 15"), `count text: ${await page.textContent("#pp-count")}`);
    await page.fill("#pp-q", "");
    ok(!(await people(page)).includes("Kai Moss"), "the closed branch closes again when the search is cleared");
    await page.fill("#pp-q", "zzznomatch");
    ok((await page.textContent("#pp-main")).includes("Nobody matches"), "an empty result says so");
  } },
  { name: "people page: the note text is searched too, and a group chip narrows to one top-level company", async run({ page }) {
    await open(page);
    await page.fill("#pp-q", "summer intern");
    same(await people(page), ["Vic Ross"], "found by words in the note body");
    await page.fill("#pp-q", "");
    await page.click('#pp-chips [data-pp-chip="lumen-labs"]');
    same(await page.$$eval("#pp .pp-crow .nm", (e) => e.map((x) => x.textContent.trim())), ["Lumen Labs"], "only Lumen Labs");
    await page.click('#pp-chips [data-pp-chip="__none__"]');
    same(await people(page), ["Uma Pike", "Zed Holt"], "Not placed yet lists the two unplaced people");
  } },
  { name: "people page: the layout switch is remembered and survives leaving the page", async run({ page }) {
    await open(page);
    await layout(page, "cards");
    await page.waitForSelector("#pp .pp-cards .pp-card");
    same(await page.locator("#pp .pp-card").count(), 15, "a card per person");
    same(await page.evaluate(() => CZPrefs.get("people_layout")), "cards", "saved choice");
    await page.click('#rail [data-view="home"]');
    await page.click('#rail [data-view="people"]');
    await page.waitForSelector("#pp .pp-cards");
    ok(await page.isChecked('input[name="pp-layout"][value="cards"]'), "Cards is still selected after coming back");
    await layout(page, "companies");
    await page.waitForSelector("#pp .pp-tree");
    same(await page.evaluate(() => CZPrefs.get("people_layout")), "companies", "saved choice again");
  } },
  { name: "people page: open and closed branches are remembered", async run({ page }) {
    await open(page);
    await page.click('#pp [data-pp-toggle="copper-bakery"]');
    same(await page.evaluate(() => CZPrefs.get("people_open")), ["-copper-bakery"], "the fold is saved");
    ok(!(await people(page)).includes("Finn Ash"), "a closed company hides its people");
  } },
  { name: "people page: the org chart draws boxes from who reports to whom, folds branches and opens sub-companies in place", async run({ page }) {
    await open(page);
    await layout(page, "orgchart");
    await page.waitForSelector("#pp .pp-org .pp-box");
    const boxes = () => page.$$eval("#pp .pp-org .pp-box .pp-bname", (e) => e.map((x) => x.textContent.trim()));
    same(await boxes(), ["Iris Vale", "Lena Ford", "Sam Ito", "Harbor Freight"], "the lead on top, the finance branch, then the sub-company box");
    ok(await page.locator('#pp .pp-org [data-pp-org="c:harbor-freight"]').getAttribute("aria-expanded") === "false", "sub-company starts closed");
    await page.click('#pp .pp-org [data-pp-org="c:harbor-freight"]');
    ok((await boxes()).includes("Omar Reed") && (await boxes()).includes("Kai Moss"), "opening the sub-company draws its own tree");
    await page.click('#pp .pp-org [data-pp-org="p:lena-ford"]');
    ok(!(await boxes()).includes("Sam Ito"), "folding Lena Ford's branch hides her report");
    await page.selectOption("[data-pp-orgco]", "lumen-labs");
    same((await boxes())[0], "Nora Quill", "another company's chart");
    same(await page.locator("#pp .pp-org li").count() > 3, true, "list items for the connectors");
    await page.click('#pp [data-pp-zoom="fit"]');
    ok(await page.evaluate(() => CZPeople.S.zoom <= 1), "Fit leaves a sensible zoom");
    await page.click("#pp .pp-org .pp-box >> text=Nora Quill");
    await page.waitForSelector("#pp-panel .pp-ptitle");
    same(await page.textContent("#pp-panel .pp-ptitle"), "Nora Quill", "a box opens the detail panel");
  } },
  { name: "people page: a person opens in the panel with their note rendered, links and who mentions them", async run({ page }) {
    await open(page);
    await person(page, "Iris Vale").click();
    await page.waitForSelector("#pp-panel .pp-note");
    same(await page.textContent("#pp-panel .pp-ptitle"), "Iris Vale", "title");
    ok((await page.textContent("#pp-panel .pp-place")).includes("Chief Executive"), "placement summary");
    ok(await page.locator('#pp-panel .pp-note [data-slug="lena-ford"]').count() === 1, "a [[link]] in the note is a button");
    await page.click('#pp-panel .pp-note [data-slug="lena-ford"]');
    await page.waitForFunction(() => document.querySelector("#pp-panel .pp-ptitle").textContent === "Lena Ford");
    ok((await page.textContent("#pp-panel .pp-by")).includes("Iris Vale"), "Lena is mentioned by Iris");
    ok((await page.textContent("#pp-panel .pp-place")).includes("Sam Ito"), "who she manages");
  } },
  { name: "people page: edit and save a person, where they sit and who they report to, then see it everywhere", async run({ page }) {
    await open(page);
    await person(page, "Zed Holt").click();
    await page.waitForSelector("#pp-panel .pp-note");
    await page.click('#pp-panel [data-pp-act="edit"]');
    await page.waitForSelector('#pp-panel [data-ppf="body"]');
    await page.fill('#pp-panel [data-ppf="description"]', "Adviser to the bakery");
    await page.fill('#pp-panel [data-ppf="body"]', "Now advising [[finn-ash]].");
    await page.selectOption('#pp-panel [data-ppf="company"]', "copper-bakery");
    await page.fill('#pp-panel [data-ppf="role"]', "Adviser");
    await page.fill("#pp-panel [data-pp-picksearch]", "finn");
    await page.selectOption('#pp-panel [data-ppf="reports_to"]', "finn-ash");
    await page.click('#pp-panel [data-pp-act="also-add"]');
    await page.selectOption('#pp-panel [data-ppf="also-company"]', "lumen-labs");
    await page.fill('#pp-panel [data-ppf="also-role"]', "Occasional adviser");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .pp-place");
    const place = await page.textContent("#pp-panel .pp-place");
    ok(place.includes("Copper Bakery") && place.includes("Adviser") && place.includes("Finn Ash") && place.includes("Lumen Labs"), `placement after saving: ${place}`);
    ok((await page.textContent("#pp-panel .pp-note")).includes("Now advising"), "the saved note text");
    ok((await people(page)).includes("Zed Holt") && !(await page.textContent("#pp")).includes("Not placed yet (1)"), "Zed moved into the bakery");
    same(await page.$$eval("#pp .pp-crow", (rs) => rs.filter((r) => r.textContent.includes("Not placed yet")).map((r) => r.querySelector(".ct").textContent)), ["1"], "one person left unplaced");
    await page.click('#pp-panel [data-slug="finn-ash"]');
    await page.waitForFunction(() => document.querySelector("#pp-panel .pp-ptitle").textContent === "Finn Ash");
    ok((await page.textContent("#pp-panel .pp-by")).includes("Zed Holt"), "the new [[link]] shows as a mention");
  } },
  { name: "people page: a reporting loop is refused with a plain message and nothing changes", async run({ page }) {
    await open(page);
    await person(page, "Iris Vale").click();
    await page.waitForSelector("#pp-panel .pp-note");
    await page.click('#pp-panel [data-pp-act="edit"]');
    await page.waitForSelector('#pp-panel [data-ppf="reports_to"]');
    await page.selectOption('#pp-panel [data-ppf="reports_to"]', "lena-ford");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .err");
    ok((await page.textContent("#pp-panel .err")).includes("loop"), "the loop message");
    await page.click('#pp-panel [data-pp-act="cancel"]');
    await page.waitForSelector("#pp-panel .pp-place");
    ok(!(await page.textContent("#pp-panel .pp-place")).includes("Reports to"), "Iris still reports to no one");
  } },
  { name: "people page: Delete asks Are you sure? first; keeping leaves the person, confirming removes them", async run({ page }) {
    await open(page);
    await person(page, "Uma Pike").click();
    await page.waitForSelector("#pp-panel .pp-note");
    await page.click('#pp-panel [data-pp-act="edit"]');
    await page.click('#pp-panel [data-pp-act="delete"]');
    ok((await page.textContent("#pp-panel .pp-confirm")).includes("Are you sure?"), "inline confirm");
    ok((await people(page)).includes("Uma Pike"), "nothing deleted before the confirm");
    await page.click('#pp-panel [data-pp-act="delete-no"]');
    ok(await page.locator("#pp-panel .pp-confirm").count() === 0, "Keep closes the confirm");
    await page.click('#pp-panel [data-pp-act="delete"]');
    await page.click('#pp-panel [data-pp-act="delete-yes"]');
    await page.waitForFunction(() => !document.querySelector("#pp-panel"));
    ok(!(await people(page)).includes("Uma Pike"), "the person is gone");
    ok((await page.textContent("#pp-msg")).includes("Deleted"), "a status line says so");
  } },
  { name: "people page: add a person and add, edit and delete a company (with its sub-company guard)", async run({ page }) {
    await open(page);
    await page.click('#pp [data-pp-act="add-person"]');
    await page.fill('#pp-panel [data-ppf="name"]', "Quinn Fake");
    await page.selectOption('#pp-panel [data-ppf="company"]', "lumen-labs");
    await page.fill('#pp-panel [data-ppf="role"]', "Tester");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .pp-ptitle >> text=Quinn Fake");
    ok((await people(page)).includes("Quinn Fake"), "the new person is in Lumen Labs");
    await page.click('#pp [data-pp-act="add-company"]');
    await page.fill('#pp-panel [data-ppf="cname"]', "Lumen Research");
    await page.selectOption('#pp-panel [data-ppf="cparent"]', "lumen-labs");
    await page.click('#pp-panel [data-pp-act="company-save"]');
    await page.waitForFunction(() => !document.querySelector("#pp-panel"));
    same(await page.locator('#pp [data-pp-toggle="lumen-research"]').count(), 1, "the sub-company row");
    await page.click('#pp [data-pp-act="edit-company"][data-id="lumen-labs"]');
    await page.click('#pp-panel [data-pp-act="company-delete"]');
    await page.click('#pp-panel [data-pp-act="company-delete-yes"]');
    await page.waitForSelector("#pp-panel .err");
    ok((await page.textContent("#pp-panel .err")).includes("sub-companies"), "a company with sub-companies can't be deleted");
    await page.click('#pp-panel [data-pp-act="cancel"]');
    await page.click('#pp [data-pp-act="edit-company"][data-id="lumen-research"]');
    await page.click('#pp-panel [data-pp-act="company-delete"]');
    await page.click('#pp-panel [data-pp-act="company-delete-yes"]');
    await page.waitForFunction(() => !document.querySelector('#pp [data-pp-toggle="lumen-research"]'));
  } },
  { name: "people page: contact details show as mailto and tel links with labels and Copy, and search finds a person by email", async run({ page }) {
    await open(page);
    await page.fill("#pp-q", "iris.vale@example.org");
    same(await people(page), ["Iris Vale"], "found by an email address");
    await page.fill("#pp-q", "");
    await person(page, "Iris Vale").click();
    await page.waitForSelector("#pp-panel .pp-contact");
    same(await page.$$eval('#pp-panel .pp-contact a[href^="mailto:"]', (a) => a.map((x) => x.getAttribute("href"))), ["mailto:iris@example.com", "mailto:iris.vale@example.org"], "two email links");
    same(await page.$$eval('#pp-panel .pp-contact a[href^="tel:"]', (a) => a.map((x) => x.getAttribute("href"))), ["tel:07700900101", "tel:01632960001"], "two phone links, numbers only");
    ok((await page.textContent("#pp-panel .pp-contact")).includes("(personal)") && (await page.textContent("#pp-panel .pp-contact")).includes("(office)"), "labels shown");
    same(await page.locator('#pp-panel .pp-contact [data-pp-act="copy"]').count(), 4, "a Copy button each");
    await layout(page, "cards");
    ok((await page.textContent('#pp .pp-card:has-text("Iris Vale")')).includes("iris@example.com") && (await page.textContent('#pp .pp-card:has-text("Iris Vale")')).includes("07700 900101"), "the card shows the first email and phone");
  } },
  { name: "people page: contact rows can be added and removed, are checked, and survive a save round trip", async run({ page }) {
    await open(page);
    await person(page, "Mae Wells").click();
    await page.waitForSelector("#pp-panel .pp-note");
    ok(await page.locator("#pp-panel .pp-contact").count() === 0, "no contact block when there are none");
    await page.click('#pp-panel [data-pp-act="edit"]');
    await page.click('#pp-panel [data-pp-act="contact-add"][data-kind="emails"]');
    await page.fill('#pp-panel [data-ppf="c-value"][data-kind="emails"]', "not an email");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .err");
    ok((await page.textContent("#pp-panel .err")).includes("email"), "a bad email is refused in plain words");
    await page.fill('#pp-panel [data-ppf="c-value"][data-kind="emails"]', "mae@example.com");
    await page.fill('#pp-panel [data-ppf="c-label"][data-kind="emails"]', "work");
    await page.click('#pp-panel [data-pp-act="contact-add"][data-kind="phones"]');
    await page.fill('#pp-panel [data-ppf="c-value"][data-kind="phones"]', "07700 900104");
    await page.click('#pp-panel [data-pp-act="contact-add"][data-kind="phones"]');
    await page.locator('#pp-panel [data-ppf="c-value"][data-kind="phones"]').nth(1).fill("01632 960002");
    await page.click('#pp-panel [data-pp-act="contact-del"][data-kind="phones"][data-i="0"]');
    same(await page.locator('#pp-panel [data-ppf="c-value"][data-kind="phones"]').count(), 1, "a row was removed");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .pp-contact");
    same(await page.$$eval("#pp-panel .pp-contact a", (a) => a.map((x) => x.textContent)), ["mae@example.com", "01632 960002"], "saved contacts");
    await page.click('#pp-panel [data-pp-act="edit"]');
    same(await page.inputValue('#pp-panel [data-ppf="c-label"][data-kind="emails"]'), "work", "the label comes back into the form");
    ok(!(await page.inputValue('#pp-panel [data-ppf="body"]')).includes("Contact"), "the note text box does not show the contact section");
    await page.click('#pp-panel [data-pp-act="contact-del"][data-kind="emails"][data-i="0"]');
    await page.click('#pp-panel [data-pp-act="contact-del"][data-kind="phones"][data-i="0"]');
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .pp-place");
    ok(await page.locator("#pp-panel .pp-contact").count() === 0, "removing every row removes the block");
  } },
  { name: "people page: a note that changed elsewhere refuses the save, keeps what was typed and offers Reload", async run({ page }) {
    await open(page);
    await person(page, "Iris Vale").click();
    await page.waitForSelector("#pp-panel .pp-note");
    await page.click('#pp-panel [data-pp-act="edit"]');
    await page.waitForSelector('#pp-panel [data-ppf="description"]');
    await page.evaluate(() => CZPeoplePreview.call("people_save_note", "iris-vale", "Iris Vale", "Changed in another window", "Elsewhere text"));
    await page.fill('#pp-panel [data-ppf="description"]', "My unsaved edit");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .err");
    ok((await page.textContent("#pp-panel .err")).includes("changed elsewhere"), "the conflict message");
    same(await page.inputValue('#pp-panel [data-ppf="description"]'), "My unsaved edit", "the typed text is still there");
    await page.click('#pp-panel [data-pp-act="reload-note"]');
    await page.waitForFunction(() => document.querySelector('#pp-panel [data-ppf="description"]').value === "Changed in another window");
    ok(await page.locator("#pp-panel .err").count() === 0, "the message clears after reloading");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .pp-place");
  } },
  { name: "people page: note text that looks like markup or script stays inert text", async run({ page }) {
    await open(page);
    await person(page, "Uma Pike").click();
    await page.waitForSelector("#pp-panel .pp-note");
    ok((await page.textContent("#pp-panel .pp-note")).includes("<img src=x"), "the tag is shown as text");
    same(await page.locator("#pp-panel .pp-note img, #pp-panel .pp-note a, #pp-panel [onmouseover], #pp-panel [onerror]").count(), 0, "no live element came out of the note");
    same(await page.evaluate(() => window.__xss), undefined, "nothing ran");
  } },
  { name: "people page: focus goes into the panel when it opens and stays on a sensible control after Add and Remove", async run({ page }) {
    await open(page);
    await person(page, "Mae Wells").click();
    await page.waitForSelector("#pp-panel .pp-note");
    ok(await page.evaluate(() => document.activeElement.classList.contains("pp-ptitle")), "focus on the panel's title");
    await page.click('#pp-panel [data-pp-act="edit"]');
    ok(await page.evaluate(() => document.activeElement.dataset.ppf === "name"), "focus on the first field when editing");
    await page.click('#pp-panel [data-pp-act="contact-add"][data-kind="emails"]');
    ok(await page.evaluate(() => document.activeElement.dataset.ppf === "c-value" && document.activeElement.dataset.kind === "emails"), "focus on the new row");
    await page.click('#pp-panel [data-pp-act="contact-del"][data-kind="emails"][data-i="0"]');
    ok(await page.evaluate(() => document.activeElement.dataset.ppAct === "contact-add"), "focus on Add email after Remove");
    await page.click('#pp-panel [data-pp-act="contact-add"][data-kind="emails"]');
    await page.fill('#pp-panel [data-ppf="c-value"]', "broken");
    await page.click('#pp-panel [data-pp-act="save"]');
    await page.waitForSelector("#pp-panel .err");
    ok(await page.evaluate(() => document.activeElement.classList.contains("err")), "focus on the error after a refused save");
  } },
  { name: "people page: arrow keys walk the tree and Right/Left open and close a company", async run({ page }) {
    await open(page);
    await page.focus('#pp [data-pp-toggle="harbor-group"]');
    await page.keyboard.press("ArrowLeft");
    same(await page.getAttribute('#pp [data-pp-toggle="harbor-group"]', "aria-expanded"), "false", "Left closes");
    ok(await page.evaluate(() => document.activeElement.dataset.ppToggle === "harbor-group"), "focus stays on the row after the redraw");
    await page.keyboard.press("ArrowRight");
    same(await page.getAttribute('#pp [data-pp-toggle="harbor-group"]', "aria-expanded"), "true", "Right opens");
    await page.keyboard.press("ArrowDown");
    ok(await page.evaluate(() => document.activeElement.classList.contains("pp-person")), "Down moves to the first person");
  } },
  { name: "people page: Expand all and Collapse all open and close every branch, in the tree, a search and the org chart", async run({ page }) {
    await open(page);
    const states = () => page.$$eval("#pp [data-pp-toggle]", (bs) => bs.map((b) => b.getAttribute("aria-expanded")));
    await page.click('#pp [data-pp-act="collapse-all"]');
    ok((await states()).every((s) => s === "false"), "every company closed");
    same((await people(page)).length, 0, "no people rows while all closed");
    await page.click('#pp [data-pp-act="expand-all"]');
    const all = await states();
    ok(all.length > 3 && all.every((s) => s === "true"), `every company open, sub-companies included: ${all}`);
    await page.click('#pp [data-pp-act="collapse-all"]');
    await page.fill("#pp-q", "Iris");
    ok((await people(page)).includes("Iris Vale"), "a search still opens the branches with matches after Collapse all");
    await page.click('#pp [data-pp-act="collapse-all"]');
    same((await people(page)).length, 0, "Collapse all works during a search");
    await page.fill("#pp-q", "");
    await layout(page, "orgchart");
    await page.waitForSelector("#pp .pp-org .pp-box");
    await page.click('#pp [data-pp-act="collapse-all"]');
    same(await page.$$eval("#pp .pp-tg", (bs) => bs.filter((b) => b.getAttribute("aria-expanded") === "true").length), 0, "every org chart branch folded");
    await page.click('#pp [data-pp-act="expand-all"]');
    same(await page.$$eval('#pp .pp-tg[aria-expanded="false"], #pp .pp-sub[aria-expanded="false"]', (bs) => bs.length), 0, "every org chart branch and sub-company open");
  } },
  { name: "people page: at 800px wide the panel overlays and nothing runs off the page", async run({ page }) {
    await page.setViewportSize({ width: 800, height: 700 });
    await open(page);
    await layout(page, "orgchart");
    await page.waitForSelector("#pp .pp-org .pp-box");
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "no sideways page scroll with the org chart");
    await layout(page, "companies");
    await person(page, "Iris Vale").click();
    await page.waitForSelector("#pp-panel .pp-note");
    const box = await page.locator("#pp-panel").boundingBox();
    ok(box.x + box.width <= 801, `panel inside the window: ${JSON.stringify(box)}`);
  } },
];

module.exports = cases;
