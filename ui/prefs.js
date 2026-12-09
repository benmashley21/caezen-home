/* Caezen Home preferences that must survive a restart. WebView2 forgets localStorage between runs, so the app keeps
   them: the theme in its settings (Api.alert_settings), the folded rail projects and the usage meter style in
   ui-state.json (Api.ui_state / set_ui_state, see caezen_ui_state.py). This file loads them once at start (ready()),
   applies the theme, and writes changes through (per key: coalesced, in order, flushed on pagehide). In a browser preview the snapshot stands in for the app
   (CAEZEN_SNAPSHOT.theme, CAEZEN_SNAPSHOT.ui_state) and localStorage is the fallback.
   Not kept here: the per-terminal rail-open state (term.js RAIL_KEY) is per session on purpose. */
(() => {
  const LS = { collapsed: "caezen.railCollapsed", usage_metric: "caezen.usageMetric", people_layout: "caezen.peopleLayout", people_open: "caezen.peopleOpen" };
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const snap = () => window.CAEZEN_SNAPSHOT || null;
  const state = {};
  const READY_MS = 1500;  // the page starts with the fallbacks if the app hasn't answered by then
  const WRITE_MS = 150;   // quick changes to one key are sent once, with the latest value
  const dirty = new Set(); // keys changed on this page: a late answer from the app never overwrites them
  const pending = {}, timers = {}, chain = {};
  const lateFns = [];

  const shaped = {
    collapsed: (v) => (Array.isArray(v) && v.every((k) => typeof k === "string") ? v : undefined),
    usage_metric: (v) => (v === "raw" || v === "share" ? v : undefined),
    people_layout: (v) => (v === "companies" || v === "orgchart" || v === "cards" ? v : undefined),
    people_open: (v) => (Array.isArray(v) && v.every((k) => typeof k === "string") ? v : undefined),  // "+id" opened, "-id" closed
    rail_chats: (v) => (typeof v === "boolean" ? v : undefined),  // a setting (caezen_settings), read with the theme
  };
  const DEFAULT = { collapsed: [], usage_metric: "share", people_layout: "companies", people_open: [], rail_chats: false };

  function fromStorage(key) {
    if (!LS[key]) return undefined;
    try {
      const raw = localStorage.getItem(LS[key]);
      return raw == null ? undefined : shaped[key](key === "collapsed" || key === "people_open" ? JSON.parse(raw) : raw);
    } catch (e) { return undefined; }
  }
  function toStorage(key, value) {
    try { localStorage.setItem(LS[key], key === "collapsed" || key === "people_open" ? JSON.stringify(value) : value); } catch (e) { /* in memory only */ }
  }
  const get = (key) => {
    const v = key in state ? shaped[key](state[key]) : fromStorage(key);
    return v === undefined ? DEFAULT[key] : v;
  };

  // One write at a time per key, so a slow answer can't land after a newer value; the latest value is what gets sent.
  const send = (key, value) => window.pywebview.api.set_ui_state(key, value).catch(() => ({ ok: false }));
  function flush(key) {
    clearTimeout(timers[key]);
    if (!(key in pending)) return chain[key] || Promise.resolve();
    const value = pending[key];
    delete pending[key];
    const run = () => send(key, value);
    chain[key] = (chain[key] || Promise.resolve()).then(run, run);
    return chain[key];
  }
  function set(key, value) {
    state[key] = value;
    dirty.add(key);
    toStorage(key, value);
    if (isApp()) {
      pending[key] = value;
      clearTimeout(timers[key]);
      timers[key] = setTimeout(() => flush(key), WRITE_MS);
    } else if (snap()) snap().ui_state = { ...(snap().ui_state || {}), [key]: value }; // the preview keeps it, as the app's file would
    return Promise.resolve({ ok: true });
  }
  window.addEventListener("pagehide", () => Object.keys(pending).forEach(flush));

  function previewTheme() {
    const s = snap();
    if (!s) return null;
    if (s.theme) return s.theme;
    const entry = ((s.settings_page || {}).sections || []).flatMap((x) => x.entries).find((e) => e.key === "theme");
    return entry ? entry.value : null;
  }

  const take = (saved) => { for (const k of Object.keys(saved || {})) if (!dirty.has(k)) state[k] = saved[k]; };

  async function load() {
    let theme = null;
    if (isApp()) {
      const api = window.pywebview.api;
      const [ui, st] = await Promise.all([
        Promise.resolve().then(() => api.ui_state()).catch(() => null),
        Promise.resolve().then(() => api.alert_settings()).catch(() => null),
      ]);
      if (ui && ui.ok) take(ui.state);
      if (st && st.ok) { theme = st.settings.theme; take({ rail_chats: st.settings.rail_chats }); }
    } else if (snap()) {
      // Preview hook for the browser tests: prefs_delay_ms makes the answer slow (-1: it never comes).
      if (snap().prefs_delay_ms) await new Promise((r) => { if (snap().prefs_delay_ms > 0) setTimeout(r, snap().prefs_delay_ms); });
      take(snap().ui_state);
      take({ rail_chats: snap().rail_chats });
      theme = previewTheme();
    }
    if (theme) CZTheme.apply(theme);
  }

  // Settles when the app (or the preview snapshot) has answered, or after READY_MS with the fallbacks, whichever comes
  // first; never rejects. An answer that arrives after the wait is applied then and announced once through onLate().
  let waited = false;
  const loaded = new Promise((resolve) => {
    const finish = () => { if (waited) lateFns.forEach((f) => { try { f(); } catch (e) { /* one listener failing is not the others' problem */ } }); resolve(); };
    const go = () => load().then(finish, finish);
    if (isApp() || snap()) go(); else window.addEventListener("pywebviewready", go);
    setTimeout(() => { waited = true; resolve(); }, READY_MS);
  });

  window.CZPrefs = { ready: () => loaded, get, set, onLate: (f) => { lateFns.push(f); } };
})();
