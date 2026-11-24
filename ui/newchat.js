/* Caezen Home: asks for a name before a new chat starts. The name goes to Claude as `claude -n <name>`, so it is the
   chat's own name (Claude's prompt box, /resume and the terminal title), not just a label here. Skip or an empty name
   starts the chat unnamed. The quick-task box does not ask: its text already names the job it starts. */
const CZNewChat = (() => {
  const $ = (id) => document.getElementById(id);

  // The "ask_chat_name" setting; on unless it is switched off. In the preview the snapshot stands in for the app.
  async function shouldAsk() {
    try {
      if (window.pywebview && window.pywebview.api) {
        const r = await window.pywebview.api.alert_settings();
        return !(r && r.settings && r.settings.ask_chat_name === false);
      }
    } catch (e) { return true; }
    return !(window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.ask_chat_name === false);
  }

  // Resolves the name typed ("" for Skip or nothing typed), or null when cancelled.
  function askName(project) {
    const d = $("ncdlg");
    const input = $("nc-name");
    $("nc-title").textContent = `New chat in ${project.name}`;
    input.value = "";
    d.returnValue = "";
    return new Promise((resolve) => {
      d.addEventListener("close", () => resolve(d.returnValue === "ok" ? input.value : d.returnValue === "skip" ? "" : null), { once: true });
      input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); d.close("ok"); } };
      d.showModal();
      input.focus();
    });
  }

  // Asks (unless switched off), then calls go(name). Escape or Cancel starts nothing.
  async function start(project, go) {
    if (!(await shouldAsk())) return go("");
    const name = await askName(project);
    if (name === null) return;
    return go(name.replace(/\s+/g, " ").trim());
  }

  return { start, askName };
})();
