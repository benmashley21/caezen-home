/* Caezen Home: the Model / Effort / Mode selects in the New chat dialog (newchat.js). Their choices, labels and current
   values come from the Settings page data (the registry in caezen_settings.py), so there is no second list here: a
   choice added to the registry shows up in the dialog too. Each select starts on the current setting. The only text
   kept here is the short inline note for the two choices that need one. */
const CZNewChatOptions = (() => {
  const $ = (id) => document.getElementById(id);
  // option name sent to term_open / new_chat, registry key, select id
  const FIELDS = [["model", "chat_model", "nc-model"], ["effort", "chat_effort", "nc-effort"], ["mode", "chat_mode", "nc-mode"]];
  const NOTES = {
    bypassPermissions: "Bypass permissions: Claude runs commands and edits files without asking you first.",
    ultracode: "Ultracode uses far more tokens, and only works when dynamic workflows are on in /config and the model supports it.",
  };

  // The registry entries for the three options, with their current values: the app's Settings page data, or in the
  // preview the snapshot's (a changed setting is kept on the snapshot, as settings.js does).
  async function entries() {
    try {
      let d;
      if (window.pywebview && window.pywebview.api) d = await window.pywebview.api.settings_page();
      else d = JSON.parse(JSON.stringify((window.CAEZEN_SNAPSHOT || {}).settings_page || null));
      if (!d || d.ok === false || !d.sections) return null;
      const all = d.sections.flatMap((s) => s.entries);
      const got = FIELDS.map(([, key]) => all.find((e) => e.key === key));
      if (got.some((e) => !e)) return null;
      const snap = window.CAEZEN_SNAPSHOT || {};
      return got.map((e) => (window.pywebview ? e : { ...e, value: snap[e.key] !== undefined ? snap[e.key] : e.value }));
    } catch (e) { return null; }
  }

  // Fills the selects with the current settings and shows them; hides the block if the registry data is unavailable
  // (the name still works). The dialog waits for this before it opens, so it never shows an earlier open's picks.
  async function fill() {
    const got = await entries();
    $("nc-opts").hidden = !got;
    if (!got) return;
    FIELDS.forEach(([, , id], i) => {
      const sel = $(id);
      sel.innerHTML = "";
      for (const c of got[i].choices) sel.add(new Option(c.label, c.value));
      sel.value = got[i].choices.some((c) => c.value === got[i].value) ? got[i].value : "claude";
    });
    $("nc-note").textContent = "";  // the dialog calls note() once it is open, so a note that applies at once is announced
  }

  // The chosen values, or undefined when the block is hidden (then the settings apply).
  function read() {
    if ($("nc-opts").hidden) return undefined;
    return Object.fromEntries(FIELDS.map(([name, , id]) => [name, $(id).value]));
  }

  // The inline warning for the picked choices: one line each, none when nothing needs one. #nc-note is always in the
  // page (empty it takes no room), so changing its text is announced.
  function note() {
    $("nc-note").textContent = FIELDS.map(([, , id]) => NOTES[$(id).value]).filter(Boolean).join(" ");
  }

  // The quick-task box's reminder of what tasks (and new chats) start with, from the settings alone: "" when ordinary.
  async function taskNote() {
    const got = await entries();
    if (!got) return "";
    const value = (key) => got.find((e) => e.key === key).value;
    return [value("chat_mode") === "bypassPermissions" ? "Runs with Bypass permissions (no checks)" : "",
      value("chat_effort") === "ultracode" ? "Uses Ultracode" : ""].filter(Boolean).join(" · ");
  }

  document.addEventListener("change", (e) => { if (e.target && FIELDS.some(([, , id]) => id === e.target.id)) note(); });

  return { fill, read, note, taskNote };
})();
