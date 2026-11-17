/* Usage in the top banner: Claude's session and weekly limits, and a popover that breaks tokens down by model.
   Python reads the limits every minute and keeps the last good reading; this page asks for it every 30 seconds
   and works out the countdowns itself. In the preview, sample numbers stand in. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const MIN = 60000;
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const SHORT = { five_hour: "Session", seven_day: "Week", seven_day_opus: "Week · Opus", seven_day_sonnet: "Week · Sonnet" };
  const WINDOWS = [["session", "Session window"], ["week", "This week"], ["30d", "30 days"]];
  const state = { snap: null, win: "session", mix: null, mixSeq: 0, lastPoll: 0 };

  // The app calls Python; the preview answers with sample numbers.
  const call = (name, args, sample) => (CZ.isApp() ? window.pywebview.api[name](...args) : Promise.resolve(sample()));

  function sampleUsage() {
    const now = Date.now();
    return {
      ok: true, status: "ok", message: "", updated_at: now,
      windows: [
        { key: "five_hour", label: "Session (5h)", utilization: 18, resets_at: new Date(now + 185 * MIN).toISOString() },
        { key: "seven_day", label: "Week (all models)", utilization: 9, resets_at: new Date(now + 4380 * MIN).toISOString() },
        { key: "seven_day_sonnet", label: "Week · Sonnet", utilization: 4.5, resets_at: new Date(now + 4380 * MIN).toISOString() },
      ],
    };
  }
  function sampleMix() {
    const models = [
      { name: "Opus 5.5", percent: 58.2, tokens: 2310000, messages: 96, cache_read: 40100000 },
      { name: "Sonnet 5.5", percent: 31.4, tokens: 1246000, messages: 210, cache_read: 9000000 },
      { name: "Haiku 5.5", percent: 10.4, tokens: 412000, messages: 300, cache_read: 1000000 },
    ];
    return { ok: true, message: "", window: null, models, total_tokens: models.reduce((n, m) => n + m.tokens, 0) };
  }

  const tokens = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
  const hm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  // Same wording as the Python side: 42min, 3h 05min, 5d 1h.
  function countdown(ms) {
    if (ms <= 0) return "now";
    const m = Math.floor(ms / MIN);
    if (m < 1) return "<1min";
    if (m < 60) return `${m}min`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ${String(m % 60).padStart(2, "0")}min`;
    return `${Math.floor(h / 24)}d ${h % 24}h`;
  }
  function ago(ms, now) {
    const s = Math.max(0, Math.round((now - ms) / 1000));
    return s < 90 ? `${s}s ago` : `${Math.round(s / 60)} min ago`;
  }

  // The limit's own colour, unless it is close to full: session goes red at 90, weekly also amber at 70.
  function fillClass(key, pct) {
    if (pct >= 90) return "hot";
    if (key === "five_hour") return "session";
    return pct >= 70 ? "warn" : "week";
  }

  function pill(key, w, now) {
    const label = SHORT[key] || (w && w.label) || key;
    if (!w) return `<span class="upill"><span class="ulabel">${esc(label)}</span><span class="ubar"><span class="ufill week" style="width:0"></span></span><span class="upct">–</span></span>`;
    const pct = Math.max(0, Math.min(100, w.utilization));
    const at = w.resets_at ? new Date(w.resets_at) : null;
    const clock = at ? (key === "five_hour" && at.toDateString() === new Date(now).toDateString() ? hm(at) : `${DAYS[at.getDay()]} ${hm(at)}`) : "";
    const left = at ? countdown(at.getTime() - now) : "";
    const title = at ? `Resets ${at.toLocaleString()}` : "No reset time given";
    return `<span class="upill" title="${esc(title)}"><span class="ulabel">${esc(label)}</span>` +
      `<span class="ubar"><span class="ufill ${fillClass(key, pct)}" style="width:${pct}%"></span></span>` +
      `<span class="upct">${Math.round(pct)}%</span>` +
      (at ? `<span class="ureset">${clock} (${left})</span>` : "") + `</span>`;
  }

  function renderBanner() {
    const btn = $("ubtn");
    const s = state.snap;
    const now = Date.now();
    if (!s) { btn.innerHTML = `<span class="ustate">Checking usage…</span>`; return; }
    const byKey = Object.fromEntries(s.windows.map((w) => [w.key, w]));
    const extra = s.windows.filter((w) => w.key === "seven_day_opus" || w.key === "seven_day_sonnet");
    const stale = s.status !== "ok";
    const shown = ["five_hour", "seven_day"].map((k) => pill(k, byKey[k], now))
      .concat(extra.map((w) => pill(w.key, w, now)));
    const stateText = s.status === "signin" ? "Sign in to Claude Code to see usage"
      : s.status === "unavailable" ? "Usage unavailable" : s.status === "checking" ? "Checking usage…" : "";
    const tag = stateText ? `<span class="ustate" title="${esc(s.message || stateText)}">${esc(stateText)}</span>` : "";
    const updated = s.updated_at ? `Usage updated ${ago(s.updated_at, now)}` : "";
    btn.title = [s.message, updated, "Click for model usage"].filter(Boolean).join(" · ");
    btn.innerHTML = `<span class="uwrap${stale ? " dim" : ""}">${shown.join("")}</span>${tag}`;
  }

  function renderMix() {
    const box = $("umodels");
    const m = state.mix;
    if (!m) return;
    if (!m.ok) { box.innerHTML = `<p class="note">${esc(m.message || "Couldn't read the transcripts.")}</p>`; return; }
    if (!m.models.length) { box.innerHTML = `<p class="note">No model usage in this window.</p>`; $("ucache").textContent = ""; return; }
    box.innerHTML = m.models.map((r) => `<div class="umrow">
        <span class="mname" title="${esc(r.name)}">${esc(r.name)}</span>
        <span class="umval">${r.percent.toFixed(1)}% · ${tokens(r.tokens)} tokens · ${r.messages} msgs</span>
        <div class="umtrack" role="img" aria-label="${esc(r.name)} ${r.percent.toFixed(1)} percent"><div class="umfill" style="width:${r.percent}%"></div></div>
      </div>`).join("");
    const cache = m.models.reduce((n, r) => n + r.cache_read, 0);
    $("ucache").textContent = `${tokens(m.total_tokens)} tokens counted · cache reads: ${tokens(cache)} (not counted)`;
  }

  async function loadMix() {
    const seq = ++state.mixSeq;
    $("umodels").innerHTML = `<p class="note">Reading transcripts…</p>`;
    try {
      const r = await call("model_mix", [state.win], sampleMix);
      if (seq !== state.mixSeq) return;  // the user has moved on to another window
      state.mix = r;
      renderMix();
    } catch (e) {
      if (seq === state.mixSeq) $("umodels").innerHTML = `<p class="note">Couldn't read the transcripts.</p>`;
    }
  }

  // Asks for the reading: refresh=true also makes Python poll the endpoint now.
  async function poll(refresh) {
    state.lastPoll = Date.now();
    try {
      const snap = await call(refresh ? "usage_refresh" : "usage", [], sampleUsage);
      if (snap) { state.snap = snap; renderBanner(); }
    } catch (e) { /* keep the last reading on screen */ }
  }

  function setOpen(open) {
    $("upop").hidden = !open;
    $("ubtn").setAttribute("aria-expanded", String(open));
    if (open) loadMix();
  }

  function buildPopover() {
    $("upop").innerHTML = `<div class="useg" role="radiogroup" aria-label="Usage window">` +
      WINDOWS.map(([key, text]) => `<button type="button" role="radio" data-uwin="${key}" aria-checked="${state.win === key}">${text}</button>`).join("") +
      `</div><div class="umodels" id="umodels" aria-live="polite"></div>` +
      `<div class="ufoot"><span id="ucache"></span><button class="ubtn-ref" id="urefresh" type="button">↻ Refresh</button></div>`;
  }

  $("ubtn").addEventListener("click", () => setOpen($("upop").hidden));
  $("upop").addEventListener("click", (e) => {
    const seg = e.target.closest("[data-uwin]");
    if (seg) {
      state.win = seg.dataset.uwin;
      $("upop").querySelectorAll("[data-uwin]").forEach((b) => b.setAttribute("aria-checked", String(b === seg)));
      loadMix();
      return;
    }
    if (e.target.closest("#urefresh")) poll(true).then(loadMix);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#usage")) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
  // Coming back to the window: refresh if the last look is more than 30 seconds old.
  window.addEventListener("focus", () => { if (Date.now() - state.lastPoll > 30000) poll(true); });

  const start = () => {
    buildPopover();
    renderBanner();
    poll(false);
    setInterval(() => poll(false), 30000);
    setInterval(renderBanner, MIN);  // countdowns and the "updated" age move on every minute
  };
  if (CZ.isApp() || window.CAEZEN_SNAPSHOT) start();
  else window.addEventListener("pywebviewready", start);

  CZ.usage = { refresh: () => poll(true).then(() => { if (!$("upop").hidden) loadMix(); }) };
})();
