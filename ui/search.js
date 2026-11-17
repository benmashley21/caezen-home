/* Search inside chats: the search box's "Inside chats" mode. The app scans the words in every chat (what people and
   Claude wrote, not tool output), and this page polls while that runs, then lists each hit with its snippet,
   highlighted. Typing restarts the search after a short pause; the app cancels the older search when a newer one starts. */
const CZSearch = (() => {
  const $ = CZ.$;
  const esc = CZ.esc;
  const DEBOUNCE_MS = 300;
  const POLL_MS = 150;
  let mode = "titles";  // "titles" or "chats"
  let archived = false; // include archived chats
  let text = "";        // the search box, trimmed
  let searchId = null;  // the app's id for the search on screen
  let latest = null;    // the last answer from the app
  let timer = 0;
  let pollTimer = 0;

  const api = () => window.pywebview.api;
  const takes = () => mode === "chats" && text.length > 0; // when true, the results replace the home view
  const projName = (key) => ((CZ.getData().projects || []).find((p) => p.key === key) || {}).name || "";

  function stopPolling() {
    clearInterval(pollTimer);
    pollTimer = 0;
  }

  function startSearch() {
    timer = 0;
    stopPolling();
    latest = null;
    if (!CZ.isApp()) {
      latest = { ok: false, message: "Searching chats needs the app window." };
      CZ.render();
      return;
    }
    api().chat_search_start(text, archived).then((r) => {
      if (!r || !r.ok) {
        latest = { ok: false, message: (r && r.message) || "Couldn't start the search." };
      } else {
        searchId = r.id;
        latest = { ok: true, done: false, scanned: 0, total: r.total, hits: [] };
        pollTimer = setInterval(tick, POLL_MS);
      }
      CZ.render();
    }, () => {
      latest = { ok: false, message: "Couldn't start the search." };
      CZ.render();
    });
  }

  function tick() {
    const id = searchId;
    api().chat_search_poll(id).then((r) => {
      if (id !== searchId) return; // the query changed while this answer was on its way
      latest = r;
      if (!r.ok || r.done) stopPolling();
      if (takes()) CZ.render();
    }, () => stopPolling());
  }

  // Called on every change to the search box, and when the mode or the archived switch changes.
  function query(q) {
    text = (q || "").trim();
    clearTimeout(timer);
    stopPolling();
    searchId = null;
    latest = null;
    if (takes()) timer = setTimeout(startSearch, DEBOUNCE_MS);
  }

  function statusLine(r) {
    if (!r) return "Searching…";
    if (!r.ok) return r.message || "Search failed.";
    if (!r.done) return `Searching ${r.scanned} of ${r.total} chat${r.total === 1 ? "" : "s"}…`;
    const n = r.hits.length;
    const cap = r.truncated ? ` · showing the first ${n}; refine the search to see more` : "";
    return `${n} chat${n === 1 ? "" : "s"} match “${text}”${cap}`;
  }

  const hitHtml = (h) => `<li class="hit">
      <div class="hit-head"><button class="btn sm primary" type="button" data-open="${esc(h.id)}">Open</button>
        <span class="t">${esc(h.title)}</span>
        <span class="note">${esc(projName(h.project))} · ${esc(new Date(h.mtime).toLocaleDateString())}</span></div>
      <p class="snip">${h.snippet.map((seg) => (seg.hit ? `<mark>${esc(seg.text)}</mark>` : esc(seg.text))).join("")}</p>
    </li>`;

  function render() {
    const hits = (latest && latest.hits) || [];
    $("main").innerHTML = `<div class="sect"><h4>Inside chats</h4><span class="note">${esc(statusLine(latest))}</span></div>
      <label class="qarch"><input type="checkbox" id="qarch"${archived ? " checked" : ""}> Include archived chats</label>
      <ul class="hits">${hits.map(hitHtml).join("")}</ul>`;
  }

  function setMode(next) {
    mode = next;
    document.querySelectorAll("[data-qmode]").forEach((b) => {
      const on = b.dataset.qmode === next;
      b.setAttribute("aria-pressed", String(on));
      b.classList.toggle("on", on);
    });
    query($("q").value);
    CZ.render();
  }

  function init() {
    const seg = document.createElement("span");
    seg.className = "qmode";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Search in");
    seg.innerHTML = `<button type="button" data-qmode="titles" aria-pressed="true" class="on">Titles</button>` +
      `<button type="button" data-qmode="chats" aria-pressed="false">Inside chats</button>`;
    $("q").after(seg);
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-qmode]");
      if (b) setMode(b.dataset.qmode);
    });
    $("main").addEventListener("change", (e) => {
      if (e.target.id !== "qarch") return;
      archived = e.target.checked;
      query($("q").value);
      CZ.render();
    });
  }
  init();

  return { takes, query, render };
})();
window.CZSearch = CZSearch;
