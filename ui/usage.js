/* Usage in the top banner: Claude's session and weekly limits, and a popover that breaks tokens down by model.
   Python reads the limits every five minutes, backs off when the endpoint rate-limits, and keeps the last good reading;
   this page looks at that reading every 30 seconds and works out the countdowns itself. In the preview, sample numbers
   stand in. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const MIN = 60000;
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const SHORT = { five_hour: "Session", seven_day: "Week", seven_day_opus: "Week · Opus", seven_day_sonnet: "Week · Sonnet" };
  const WINDOWS = [["today", "Today"], ["session", "Session window"], ["week", "This week"], ["30d", "30 days"]];
  const METRICS = [["share", "Share of allowance (est.)"], ["raw", "Raw tokens"]];
  const FOOTNOTE = "Estimated: each model's tokens weighted by its API price. Anthropic doesn't publish the exact subscription weighting.";
  const SAVE_HELP = "A rough estimate, kept low on purpose: the tokens your local model handled, priced as if Claude had read them at its cheapest model. Your subscription isn't billed per token, so treat it as a guide, not a bill.";
  const state = { snap: null, win: "session", metric: CZPrefs.get("usage_metric"), mix: null, today: null, mixSeq: 0, saveSeq: 0, lastRequest: 0 };
  const FOCUS_REFRESH_MS = 2 * MIN;  // coming back to the window asks the endpoint only if the last request is this old

  // The app calls Python; the preview answers with sample numbers.
  const call = (name, args, sample) => (CZ.isApp() ? window.pywebview.api[name](...args) : Promise.resolve(sample()));

  // The choice is remembered by the app across restarts (prefs.js); start() loads it before the popover is built.
  const loadMetric = () => CZPrefs.get("usage_metric");
  const saveMetric = (metric) => { CZPrefs.set("usage_metric", metric); };

  function sampleUsage() {
    const now = Date.now();
    return {
      ok: true, status: "ok", message: "", updated_at: now,
      windows: [
        { key: "five_hour", label: "Session (5h)", utilization: 18, resets_at: new Date(now + 185 * MIN).toISOString() },
        { key: "seven_day", label: "Week (all models)", utilization: 9, resets_at: new Date(now + 4380 * MIN).toISOString() },
        { key: "seven_day_sonnet", label: "Week · Sonnet", utilization: 4.5, resets_at: new Date(now + 4380 * MIN).toISOString() },
        { key: "model:fable", label: "Week · Fable", utilization: 93, resets_at: new Date(now + 4380 * MIN).toISOString() },
      ],
    };
  }
  function sampleMix() {
    const models = [
      { name: "Opus 5.5", tokens: 2310000, tokens_percent: 58.2, weighted: 1.12, weighted_percent: 81.4, messages: 96, cache_read: 40100000, estimated_price: false },
      { name: "Sonnet 5.5", tokens: 1246000, tokens_percent: 31.4, weighted: 0.19, weighted_percent: 13.8, messages: 210, cache_read: 9000000, estimated_price: false },
      { name: "Haiku 5.5", tokens: 412000, tokens_percent: 10.4, weighted: 0.07, weighted_percent: 4.8, messages: 300, cache_read: 1000000, estimated_price: false },
    ];
    return { ok: true, message: "", window: null, models, total_tokens: models.reduce((n, m) => n + m.tokens, 0), total_weighted: 1.38 };
  }

  // Preview only: CAEZEN_SNAPSHOT.local_savings = "empty" (Local AI off, no history: the meter is hidden) or "none" (on, no calls yet).
  function sampleSavings() {
    const how = (window.CAEZEN_SNAPSHOT || {}).local_savings || "data";
    if (how === "empty") return { ok: true, show: false, mode: "off", calls: 0, input_tokens: 0, output_tokens: 0, saved_usd: 0 };
    if (how === "none") return { ok: true, show: true, mode: "this", calls: 0, input_tokens: 0, output_tokens: 0, saved_usd: 0 };
    return { ok: true, show: true, mode: "this", calls: 42, input_tokens: 1840000, output_tokens: 96000, saved_usd: 0.23 };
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
    if (pct >= 70) return "warn";
    return key === "five_hour" ? "session" : "week";
  }

  // The narrow title bar shows one ring in place of the meters, so it takes its colour and fill from the fullest
  // limit (warn at 70, hot at 90, like the meters), and the button's accessible name lists the figures, fullest first.
  const clamp = (n) => Math.max(0, Math.min(100, n));
  function worst(s) {
    const ws = (s.windows || []).filter((w) => w && typeof w.utilization === "number");
    if (!ws.length) return null;
    const sorted = ws.slice().sort((a, b) => b.utilization - a.utilization);
    const top = clamp(sorted[0].utilization);
    const level = top >= 90 ? "hot" : top >= 70 ? "warn" : "ok";
    const name = (w) => SHORT[w.key] || w.label || w.key;
    return { pct: Math.round(top), level, label: "Usage: " + sorted.slice(0, 3).map((w) => `${name(w)} ${Math.round(clamp(w.utilization))}%`).join(", ") };
  }

  // The words for a snapshot with no usable figures (or a sign-in prompt).
  function stateTextOf(s) {
    const hasReading = !!s.updated_at;
    return s.status === "off" ? "Usage fetching is off"
      : s.status === "signin" ? "Sign in to Claude Code to see usage"
      : s.status === "unavailable" && !hasReading ? "Usage unavailable" : s.status === "checking" ? "Checking usage…" : "";
  }

  // What the ring below 760px shows: a sign-in prompt wins over older figures; a reading that is old or whose last
  // request failed is marked out of date. Returns the level (ok/warn/hot/signin/checking/unavailable), fill, name, stale.
  function ringState(s) {
    const hasReading = !!s.updated_at;
    const text = stateTextOf(s);
    const w = hasReading ? worst(s) : null;
    const stale = !!(w && (s.stale || s.status !== "ok"));
    const figures = w ? w.label + (stale ? " (out of date)" : "") : s.status === "ok" && hasReading ? "Usage: no limits reported" : "";
    const level = s.status === "signin" ? "signin" : s.status === "off" ? "off" : w ? w.level : s.status === "checking" ? "checking" : "unavailable";
    return { level, pct: s.status === "signin" || !w ? 0 : w.pct, stale, label: [text, figures].filter(Boolean).join(". ") || "Usage" };
  }

  // Meters at 70% or more sort first, fullest first, so a narrow bar that clips clips the lesser ones.
  function hiOrder(ws) {
    const hi = ws.map((w, i) => ({ w, i })).filter((x) => clamp(x.w.utilization) >= 70)
      .sort((a, b) => b.w.utilization - a.w.utilization || a.i - b.i);
    return Object.fromEntries(hi.map((x, r) => [x.w.key, r - hi.length]));
  }

  // A model's share under the chosen measure: its share of tokens, or of the price-weighted tokens.
  const share = (r, metric) => (metric === "raw" ? r.tokens_percent : r.weighted_percent);
  const byShare = (mix, metric) => mix.models.slice().sort((a, b) => share(b, metric) - share(a, metric));

  function pill(key, w, now, order) {
    const label = SHORT[key] || (w && w.label) || key;
    if (!w) return `<span class="upill"><span class="ulabel">${esc(label)}</span><span class="ubar"><span class="ufill week" style="width:0"></span></span><span class="upct">–</span></span>`;
    const pct = Math.max(0, Math.min(100, w.utilization));
    const at = w.resets_at ? new Date(w.resets_at) : null;
    const clock = at ? (key === "five_hour" && at.toDateString() === new Date(now).toDateString() ? hm(at) : `${DAYS[at.getDay()]} ${hm(at)}`) : "";
    const left = at ? countdown(at.getTime() - now) : "";
    const title = at ? `Resets ${at.toLocaleString()}` : "No reset time given";
    // The title bar shows the figure only; the reset time is in the tooltip and the popover.
    return `<span class="upill${pct >= 70 ? " hi" : ""}"${order !== undefined ? ` style="order:${order}"` : ""} title="${esc(`${title}${left ? ` (${left})` : ""}${clock ? ` · ${clock}` : ""}`)}"><span class="ulabel">${esc(label)}</span>` +
      `<span class="ubar"><span class="ufill ${fillClass(key, pct)}" style="width:${pct}%"></span></span>` +
      `<span class="upct">${Math.round(pct)}%</span></span>`;
  }

  // Session and Week always show. A model bucket (Opus, Sonnet, per-model) joins them once it is at 50% or more;
  // the popover lists every limit.
  function bannerPills(s, now) {
    const byKey = Object.fromEntries(s.windows.map((w) => [w.key, w]));
    const extras = s.windows.filter((w) => w.key === "seven_day_opus" || w.key === "seven_day_sonnet" || w.key.startsWith("model:"));
    const shown = ["five_hour", "seven_day"].map((k) => byKey[k] || { key: k }).concat(extras.filter((w) => w.utilization >= 50));
    const order = hiOrder(shown.filter((w) => typeof w.utilization === "number"));
    return shown.map((w) => pill(w.key, byKey[w.key], now, order[w.key]));
  }

  function todayHint() {
    const t = state.today;
    if (!t || !t.ok || !t.models.length) return "";
    const top = byShare(t, state.metric)[0];
    return `<span class="uhint">Today: ${esc(top.name)} ${share(top, state.metric).toFixed(1)}%</span>`;
  }

  // Where the meters are clipped by the narrow title bar, fade their last few pixels; where they all fit, leave them be.
  function fade() {
    const btn = $("ubtn");
    const wrap = btn && btn.querySelector(".uwrap");
    if (wrap) wrap.classList.toggle("clip", wrap.scrollWidth > wrap.clientWidth + 1);
  }
  window.addEventListener("resize", fade);

  function renderBanner() {
    const btn = $("ubtn");
    if (!btn) return; // the page was loaded without the usage button (a bare embed)
    const s = state.snap;
    const now = Date.now();
    if (!s) {
      btn.innerHTML = `<span class="ustate">Checking usage…</span>`;
      btn.dataset.level = "checking";
      btn.setAttribute("aria-label", "Checking usage…");
      return;
    }
    // The last good reading stays on screen through a failed poll; "Usage unavailable" shows only when there is none.
    // Pills dim once that reading is older than 30 minutes.
    const hasReading = !!s.updated_at;
    const stateText = stateTextOf(s);
    const tag = stateText ? `<span class="ustate" title="${esc(s.message || stateText)}">${esc(stateText)}</span>` : "";
    // Says where the figures came from: Claude Code's status line, or the usage service (see caezen_usage's source_label).
    const from = s.source_label ? `Usage ${s.source_label}` : "Usage updated";
    const updated = hasReading ? `${from}, ${ago(s.updated_at, now)}` : "";
    const retrying = hasReading && s.status !== "ok" ? " · the last request failed, retrying later" : "";
    CZ.usageSource = updated;
    const src = $("usrc"); if (src) src.textContent = updated;
    btn.title = [s.message, updated + retrying, "Click for model usage"].filter(Boolean).join(" · ");
    // data-level picks the ring's look below 760px (see ringState); data-stale dims it.
    const ring = ringState(s);
    btn.dataset.level = ring.level;
    if (ring.stale) btn.dataset.stale = ""; else delete btn.dataset.stale;
    btn.style.setProperty("--pct", ring.pct);
    btn.setAttribute("aria-label", ring.label);
    btn.innerHTML = `<span class="uwrap${s.stale ? " dim" : ""}">${bannerPills(s, now).join("")}</span>${tag}${todayHint()}`;
    fade();
  }

  function renderMix() {
    const box = $("umodels");
    const m = state.mix;
    if (!m) return;
    const metric = state.metric;
    if (!m.ok) { box.innerHTML = `<p class="note">${esc(m.message || "Couldn't read the transcripts.")}</p>`; return; }
    if (!m.models.length) { box.innerHTML = `<p class="note">No model usage in this window.</p>`; $("ucache").textContent = ""; return; }
    box.innerHTML = byShare(m, metric).map((r) => {
      const pct = share(r, metric).toFixed(1);
      const value = metric === "raw" ? `${pct}% · ${tokens(r.tokens)} tokens` : `${pct}% · weight ${tokens(r.weighted * 1e6)}`;
      const est = metric === "share" && r.estimated_price ? ` <span class="umest" title="No list price for this model id; priced by its family">est. price</span>` : "";
      return `<div class="umrow">
        <span class="mname" title="${esc(r.name)}">${esc(r.name)}${est}</span>
        <span class="umval">${value}</span>
        <div class="umtrack" role="img" aria-label="${esc(r.name)} ${pct} percent"><div class="umfill" style="width:${pct}%"></div></div>
        <span class="umsub">${tokens(r.tokens)} tokens · ${r.messages} msgs · cache reads ${tokens(r.cache_read)}</span>
      </div>`;
    }).join("");
    $("ucache").textContent = metric === "share" ? FOOTNOTE
      : `${tokens(m.total_tokens)} tokens counted · cache reads: ${tokens(m.models.reduce((n, r) => n + r.cache_read, 0))} (not counted)`;
  }

  // "about $0.23", or "under $0.01" for a small saving. Always an estimate, never an exact figure.
  const money = (usd) => {
    const cents = Math.round(usd * 100) / 100;
    return cents < 0.01 ? "under $0.01" : `about $${cents < 10 ? cents.toFixed(2) : Math.round(cents)}`;
  };

  function renderSavings(r) {
    const box = $("usave");
    if (!box) return;
    if (!r || !r.ok || !r.show) { box.hidden = true; box.textContent = ""; return; }
    box.hidden = false;
    const body = r.calls
      ? `<span class="umval">saved ${money(r.saved_usd)} (estimate)</span>
        <span class="umsub">${r.calls} ${r.calls === 1 ? "call" : "calls"} · ${tokens(r.input_tokens)} tokens in · ${tokens(r.output_tokens)} out, handled locally</span>`
      : `<span class="umsub">No local calls in this window.</span>`;
    box.innerHTML = `<div class="umrow" title="${esc(SAVE_HELP)}"><span class="mname">Local AI (free)</span>${body}</div>`;
  }

  async function loadSavings() {
    const seq = ++state.saveSeq;
    try {
      const r = await call("local_savings", [state.win], sampleSavings);
      if (seq === state.saveSeq) renderSavings(r);
    } catch (e) { if (seq === state.saveSeq) renderSavings(null); }
  }

  async function loadMix() {
    loadSavings();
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

  // The banner's one-line hint: today's top model. Read once a minute, and not at all when the page is narrow.
  async function loadToday() {
    try {
      const r = await call("model_mix", ["today"], sampleMix);
      state.today = r;
      renderBanner();
    } catch (e) { /* the hint stays as it was */ }
  }

  // Asks for the reading: refresh=true also makes Python ask the endpoint now, unless it asked us to wait (then the
  // reply carries a notice, shown as a toast).
  async function poll(refresh) {
    if (refresh) state.lastRequest = Date.now();
    try {
      const snap = await call(refresh ? "usage_refresh" : "usage", [], sampleUsage);
      if (snap) { state.snap = snap; renderBanner(); }
      if (snap && snap.notice) CZ.toast(snap.notice);
    } catch (e) { /* keep the last reading on screen */ }
  }

  function showMetric() {
    $("upop").querySelectorAll("[data-umetric]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.umetric === state.metric)));
    renderMix();
    renderBanner();
  }

  function setOpen(open) {
    $("upop").hidden = !open;
    if ($("ubtn")) $("ubtn").setAttribute("aria-expanded", String(open));
    if (open) loadMix();
  }

  function buildPopover() {
    $("upop").innerHTML = `<div class="useg" role="radiogroup" aria-label="Usage window">` +
      WINDOWS.map(([key, text]) => `<button type="button" role="radio" data-uwin="${key}" aria-checked="${state.win === key}">${text}</button>`).join("") +
      `</div><div class="useg" role="radiogroup" aria-label="Measure">` +
      METRICS.map(([key, text]) => `<button type="button" role="radio" data-umetric="${key}" aria-checked="${state.metric === key}">${text}</button>`).join("") +
      `</div><div class="umodels" id="umodels" aria-live="polite"></div><div class="usave" id="usave" hidden></div>` +
      `<div class="ufoot"><span id="ucache"></span><button class="ubtn-ref" id="urefresh" type="button"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-refresh"/></svg>Refresh</button></div>`;
  }

  if ($("ubtn")) $("ubtn").addEventListener("click", () => setOpen($("upop").hidden));
  $("upop").addEventListener("click", (e) => {
    const seg = e.target.closest("[data-uwin]");
    if (seg) {
      state.win = seg.dataset.uwin;
      $("upop").querySelectorAll("[data-uwin]").forEach((b) => b.setAttribute("aria-checked", String(b === seg)));
      loadMix();
      return;
    }
    const measure = e.target.closest("[data-umetric]");
    if (measure) {
      state.metric = measure.dataset.umetric;
      saveMetric(state.metric);
      showMetric();
      return;
    }
    if (e.target.closest("#urefresh")) poll(true).then(loadMix);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#usage")) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
  // Coming back to the window asks the endpoint only when the last request is at least two minutes old.
  window.addEventListener("focus", () => { if (Date.now() - state.lastRequest > FOCUS_REFRESH_MS) poll(true); });

  const start = () => {
    buildPopover();
    renderBanner();
    poll(false);
    loadToday();
    setInterval(() => poll(false), 30000);
    setInterval(renderBanner, MIN);  // countdowns and the "updated" age move on every minute
    setInterval(loadToday, MIN);
  };
  CZPrefs.ready().then(() => { state.metric = loadMetric(); start(); });
  CZPrefs.onLate(() => { state.metric = loadMetric(); if ($("upop").firstChild) showMetric(); });

  CZ.usage = { worst, refresh: () => poll(true).then(() => { if (!$("upop").hidden) loadMix(); }) };
})();
