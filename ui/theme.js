/* Caezen Home theme: Match Windows (no attribute, styles.css follows prefers-color-scheme), Light or Dark
   (data-theme on <html>). Loaded in <head>, so the first paint is already right. At load the choice comes from the
   ?theme= the app puts on the page address (WebView2 keeps no storage between runs), then from a localStorage hint;
   prefs.js applies the saved setting once the app answers, and the Settings page applies it live. */
(() => {
  const THEMES = ["system", "light", "dark"];
  const HINT_KEY = "caezen.theme";
  const valid = (t) => (THEMES.includes(t) ? t : "system");
  function apply(theme) {
    const t = valid(theme);
    if (t === "system") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
    try { localStorage.setItem(HINT_KEY, t); } catch (e) { /* the hint is optional */ }
    return t;
  }
  function initial() {
    try { const q = new URLSearchParams(location.search).get("theme"); if (THEMES.includes(q)) return q; } catch (e) { /* none */ }
    try { return valid(localStorage.getItem(HINT_KEY)); } catch (e) { return "system"; }
  }
  window.CZTheme = { THEMES, apply, current: () => document.documentElement.getAttribute("data-theme") || "system" };
  apply(initial());
})();
