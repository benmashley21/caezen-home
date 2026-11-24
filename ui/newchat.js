/* Caezen Home: asks for a name (and model, effort, mode: newchat-options.js) before a new chat starts. The name goes
   to Claude as `claude --name=<name>`, so it is the chat's own name (Claude's prompt box, /resume and the terminal title), not just a label here. Skip or an empty name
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

  // Resolves {name, options}: the name typed ("" for Skip or nothing typed) and the picked options, or null when cancelled.
  function askName(project) {
    const d = $("ncdlg");
    const input = $("nc-name");
    const before = document.activeElement;
    $("nc-title").textContent = `New chat in ${project.name}`;
    input.value = "";
    d.returnValue = "";
    // The dialog opens only after the settings are read, so it never shows a previous open's picks or a half-filled form.
    return CZNewChatOptions.fill().then(() => new Promise((resolve) => {
      d.addEventListener("close", () => {
        const got = d.returnValue === "ok" ? { name: input.value, options: CZNewChatOptions.read() }
          : d.returnValue === "skip" ? { name: "", options: CZNewChatOptions.read() } : null;
        if (d.returnValue !== "ok") restoreFocus(before);
        resolve(got);
      }, { once: true });
      input.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); d.close("ok"); } };
      d.showModal();
      input.focus();
      CZNewChatOptions.note();  // after it is visible, so a note that applies at once (a Bypass setting) is announced
    }));
  }

  // Back to what had focus before the dialog, or the main area when that is gone (Cancel and Skip; Start moves on).
  function restoreFocus(el) {
    const target = el && el !== document.body && document.contains(el) ? el : $("main");
    if (target && target.focus) target.focus({ preventScroll: true });
  }

  // One New chat at a time: while the setting is read or the dialog is open, another call (Ctrl+N, a double click)
  // gets the same answer, not a second dialog.
  let pending = null;

  // Asks (unless switched off), then calls go(name, options). Escape or Cancel starts nothing; with the question off, go("")
  // gets no options, so the settings apply.
  function start(project, go) {
    if (pending) return pending;
    pending = (async () => {
      try {
        if (!(await shouldAsk())) return go("");
        const got = await askName(project);
        if (got === null) return;
        return go(got.name.replace(/\s+/g, " ").trim(), got.options);
      } finally { pending = null; }
    })();
    return pending;
  }

  // True from the moment New chat is called until its chat has started (or it was cancelled). The dialog's own `open`
  // goes false inside close(), before the close event hands the name on, so the browser cases wait on this instead.
  const busy = () => pending !== null;

  return { start, askName, busy };
})();
