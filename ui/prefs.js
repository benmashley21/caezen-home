/* Caezen Home preferences that must survive a restart. WebView2 forgets localStorage between runs, so the app keeps
   them: the theme in its settings (Api.alert_settings), the folded rail projects and the usage meter style in
   ui-state.json (Api.ui_state / set_ui_state, see caezen_ui_state.py). This file loads them once at start (ready()),
   applies the theme, and writes changes through. In a browser preview the snapshot stands in for the app
   (CAEZEN_SNAPSHOT.theme, CAEZEN_SNAPSHOT.ui_state) and localStorage is the fallback.
   Not kept here: the per-terminal rail-open state (term.js RAIL_KEY) is per session on purpose. */
(() => {
  const LS = { collapsed: "caezen.railCollapsed", usage_metric: "caezen.usageMetric" };
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const snap = () => window.CAEZEN_SNAPSHOT || null;
  const state = {};

  const shaped = {
    collapsed: (v) => (Array.isArray(v) && v.every((k) => typeof k === "string") ? v : undefined),
    usage_metric: (v) => (v === "raw" || v === "share" ? v : undefined),
  };
  const DEFAULT = { collapsed: [], usage_metric: "share" };

  function fromStorage(key) {
    try {
      const raw = localStorage.getItem(LS[key]);
      return raw == null ? undefined : shaped[key](key === "collapsed" ? JSON.parse(raw) : raw);
    } catch (e) { return undefined; }
  }
  function toStorage(key, value) {
    try { localStorage.setItem(LS[key], key === "collapsed" ? JSON.stringify(value) : value); } catch (e) { /* in memory only */ }
  }
  const get = (key) => {
    const v = key in state ? shaped[key](state[key]) : fromStorage(key);
    return v === undefined ? DEFAULT[key] : v;
  };

  function set(key, value) {
    state[key] = value;
    toStorage(key, value);
    if (isApp()) return window.pywebview.api.set_ui_state(key, value).catch(() => ({ ok: false }));
    if (snap()) snap().ui_state = { ...(snap().ui_state || {}), [key]: value }; // the preview keeps it, as the app's file would
    return Promise.resolve({ ok: true });
  }

  function previewTheme() {
    const s = snap();
    if (!s) return null;
    if (s.theme) return s.theme;
    const entry = ((s.settings_page || {}).sections || []).flatMap((x) => x.entries).find((e) => e.key === "theme");
    return entry ? entry.value : null;
  }

  async function load() {
    let theme = null;
    if (isApp()) {
      try { const r = await window.pywebview.api.ui_state(); if (r && r.ok) Object.assign(state, r.state); } catch (e) { /* fallback */ }
      try { const r = await window.pywebview.api.alert_settings(); if (r && r.ok) theme = r.settings.theme; } catch (e) { /* hint stays */ }
    } else if (snap()) {
      Object.assign(state, snap().ui_state || {});
      theme = previewTheme();
    }
    if (theme) CZTheme.apply(theme);
  }

  // Settles once the app (or the preview snapshot) has answered; never rejects, so a failure only means the fallbacks.
  const loaded = new Promise((resolve) => {
    const go = () => load().then(resolve, resolve);
    if (isApp() || snap()) go(); else window.addEventListener("pywebviewready", go);
  });

  window.CZPrefs = { ready: () => loaded, get, set };
})();
