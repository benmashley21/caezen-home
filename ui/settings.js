/* Settings: the full Settings page (the gear, or Ctrl+,). The app sends the list of settings already grouped into
   sections (Api.settings_page, built from the registry in caezen_settings.py), so a new setting shows up here with no
   change to this file. Switches and choices save at once through Api.set_setting; Start with Windows and the About
   buttons have their own calls. The preview uses a stub list and keeps changes in memory.
   The page keeps its own state and edits the page in place: re-rendering would lose the search box and the focus. */
(() => {
  const CZ = window.CZ;
  const { $, esc } = CZ;
  const state = { data: null, q: "", prev: "home", timers: {}, statusT: 0, seq: 0 };

  // ----- data: the app's answer, or a stub in the preview -----

  const sampleEntry = (key, section, label, help, type, value, extra) => ({ key, section, label, help, type, value, choices: [], ...extra });
  function sample() {
    const mode = (window.CAEZEN_SNAPSHOT && window.CAEZEN_SNAPSHOT.reopen_mode) || "auto";
    const rows = [
      sampleEntry("start_with_windows", "General", "Start Caezen Home when I sign in", "Adds a shortcut to your Startup folder. Turn it off to remove it.", "startup", false),
      sampleEntry("reopen_mode", "Chats", "When Caezen Home starts", "What to do with the chats that were open when you last closed it.", "choice", mode,
        { choices: [{ value: "auto", label: "Reopen my chats" }, { value: "ask", label: "Ask me first" }, { value: "off", label: "Don't reopen" }] }),
      sampleEntry("needs_input", "Notifications", "When a chat needs you", "A desktop notification when a background chat is waiting for your answer.", "bool", true),
      sampleEntry("finished", "Notifications", "When a background chat finishes", "A desktop notification when a background chat is done.", "bool", true),
      sampleEntry("usage", "Notifications", "Usage alerts at 80% and 95%", "A notification when a usage bar crosses either line.", "bool", true),
      sampleEntry("git_fetch", "Projects & Git", "Check GitHub for new commits in the background", "Fetches your repos every 15 minutes so ahead and behind counts stay current.", "bool", true),
    ];
    const names = ["General", "Chats", "Notifications", "Projects & Git", "About"];
    return {
      ok: true, message: "",
      sections: names.map((name) => ({ name, entries: rows.filter((r) => r.section === name) })),
      about: { version: "preview", data_dir: "(preview) C:\\Users\\you\\.claude\\caezen", log_file: "(preview) caezen_app.log", variant: "" },
    };
  }

  const api = {
    page: () => (CZ.isApp() ? window.pywebview.api.settings_page() : Promise.resolve(sample())),
    set: (key, value) => {
      if (CZ.isApp()) return window.pywebview.api.set_setting(key, value);
      return Promise.resolve({ ok: true, message: "Saved", key, value });
    },
    startup: (on) => (CZ.isApp() ? window.pywebview.api.set_start_with_windows(on) : Promise.resolve({ ok: true, message: "Saved", enabled: on })),
    folder: () => (CZ.isApp() ? window.pywebview.api.open_data_folder() : Promise.resolve({ ok: true, message: "Opening the data folder (preview: the app will do this)" })),
    log: () => (CZ.isApp() ? window.pywebview.api.open_log() : Promise.resolve({ ok: true, message: "Opening the log (preview: the app will do this)" })),
  };

  const find = (key) => {
    for (const s of state.data.sections) for (const e of s.entries) if (e.key === key) return e;
    return null;
  };
  const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

  // ----- markup -----

  const textOf = (...parts) => parts.join(" ").toLowerCase();
  const matches = (text) => !state.q || text.includes(state.q);

  function describe(e, extra) {
    const reason = e.disabled_reason ? `<p class="shelp swhy" id="set-${esc(e.key)}-w">${esc(e.disabled_reason)}</p>` : "";
    return `<p class="shelp" id="set-${esc(e.key)}-h">${esc(e.help)}</p>${reason}${extra || ""}`;
  }
  const rowAttrs = (e, text) => `class="srow" data-setting-row="${esc(e.key)}" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}`;

  function switchRow(e) {
    const attr = e.type === "startup" ? "data-setting-startup" : `data-setting="${esc(e.key)}"`;
    return `<div ${rowAttrs(e, textOf(e.label, e.help))}>
      <div class="stext"><label for="set-${esc(e.key)}">${esc(e.label)}</label>${describe(e)}</div>
      <input class="sw" type="checkbox" role="switch" id="set-${esc(e.key)}" ${attr} aria-describedby="set-${esc(e.key)}-h"${e.value ? " checked" : ""}${e.disabled_reason ? " disabled" : ""}>
    </div>`;
  }

  function choiceRow(e) {
    const radios = e.choices.map((c) => `<label class="sopt"><input type="radio" name="set-${esc(e.key)}" value="${esc(c.value)}" data-setting="${esc(e.key)}"${e.value === c.value ? " checked" : ""}${e.disabled_reason ? " disabled" : ""}> <span>${esc(c.label)}</span></label>`).join("");
    const text = textOf(e.label, e.help, e.choices.map((c) => c.label).join(" "));
    return `<fieldset ${rowAttrs(e, text).replace('class="srow"', 'class="srow schoice"')}>
      <legend>${esc(e.label)}</legend>${describe(e)}<div class="sradios">${radios}</div>
    </fieldset>`;
  }

  function aboutRows(a) {
    const row = (key, label, value, button) => {
      const text = textOf(label, value);
      return `<div class="srow sabout" data-setting-row="about-${key}" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}>
        <div class="stext"><span class="slabel">${esc(label)}</span><p class="shelp sval" data-about="${key}">${esc(value)}</p></div>${button || ""}</div>`;
    };
    const open = (act, text) => `<button class="btn sm" type="button" data-sset-open="${act}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-external"/></svg>${text}</button>`;
    return row("version", "Version", a.version || "unknown") +
      (a.variant ? row("variant", "Window", `Variant: ${a.variant}`) : "") +
      row("data", "Data folder", a.data_dir || "", open("folder", "Open folder")) +
      row("log", "Log file", a.log_file || "", open("log", "Open log"));
  }

  const sectionRows = (s, a) => (s.name === "About" ? aboutRows(a) : s.entries.map((e) => (e.type === "choice" ? choiceRow(e) : switchRow(e))).join(""));
  function visibleCount(s) {
    const html = sectionRows(s, state.data.about);
    return (html.match(/data-setting-row=/g) || []).length - (html.match(/data-text="[^"]*" hidden/g) || []).length;
  }

  function page() {
    ensure();
    const head = `<header class="shead"><h2 id="set-h" tabindex="-1">Settings</h2><span class="note">Saved on this computer only.</span>
      <label class="sfind"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-search"/></svg><input id="set-q" type="search" placeholder="Search settings" aria-label="Search settings" value="${esc(state.q)}"></label>
      <span class="sstatus" id="set-status" role="status" aria-live="polite"></span></header>`;
    const d = state.data;
    if (!d) return `<div class="settings-page">${head}<p class="note">Loading settings…</p></div>`;
    if (!d.ok) return `<div class="settings-page">${head}<p class="err">${esc(d.message || "Couldn't read the settings.")}</p></div>`;
    const sections = d.sections.map((s) => ({ s, shown: visibleCount(s) > 0 }));
    const nav = sections.map(({ s, shown }) => `<button class="snavb" type="button" data-sset-nav="${slug(s.name)}"${shown ? "" : " hidden"}>${esc(s.name)}</button>`).join("");
    const body = sections.map(({ s, shown }) => `<section class="ssec" id="set-sec-${slug(s.name)}" data-sset-sec="${slug(s.name)}" aria-labelledby="set-sec-${slug(s.name)}-h"${shown ? "" : " hidden"}>
        <h3 id="set-sec-${slug(s.name)}-h">${esc(s.name)}</h3><div class="srows">${sectionRows(s, d.about)}</div></section>`).join("");
    return `<div class="settings-page">${head}<div class="sbody"><nav class="snav" aria-label="Settings sections">${nav}</nav>
      <div class="ssections">${body}<p class="note snone" id="set-none"${sections.some((x) => x.shown) ? " hidden" : ""}>No settings match “${esc(state.q)}”.</p></div></div></div>`;
  }

  // ----- loading, opening and leaving -----

  function ensure() {
    if (state.data || state.loading) return;
    state.loading = true;
    const seq = ++state.seq;
    api.page().then((d) => { if (seq === state.seq) state.data = d || { ok: false, message: "No answer from the app." }; })
      .catch((e) => { if (seq === state.seq) state.data = { ok: false, message: String((e && e.message) || e) }; })
      .finally(() => {
        state.loading = false;
        if (seq !== state.seq || CZ.getView() !== "settings") return;
        CZ.render();
        focusHeading(true);
      });
  }

  function focusHeading(onlyIfLost) {
    const h = $("set-h");
    const a = document.activeElement;
    if (h && (!onlyIfLost || !a || a === document.body)) h.focus({ preventScroll: true });
  }

  function open() {
    if (CZ.getView() !== "settings") {
      state.prev = CZ.getView();
      state.data = null;  // read the values afresh each time the page opens
      state.q = "";
      CZ.setView("settings");
      CZ.render();
      $("main").scrollTop = 0;
    }
    focusHeading(false);
  }

  function back() {
    if (CZ.getView() !== "settings") return;
    CZ.setView(state.prev && state.prev !== "settings" ? state.prev : "home");
    CZ.render();
  }
  const toggle = () => (CZ.getView() === "settings" ? back() : open());

  // Escape: clear the search first if it has text, then go back, unless a dialog or menu has the keyboard.
  function escape(e) {
    if (CZ.getView() !== "settings" || document.querySelector("dialog[open]") || !$("menu").hidden) return false;
    const q = $("set-q");
    if (q && e.target === q && q.value) { q.value = ""; filter(""); return true; }
    back();
    return true;
  }

  // ----- search, in place -----

  function filter(raw) {
    state.q = String(raw).trim().toLowerCase();
    let any = false;
    document.querySelectorAll("[data-sset-sec]").forEach((sec) => {
      let shown = 0;
      sec.querySelectorAll("[data-setting-row]").forEach((row) => {
        const on = matches(row.dataset.text || "");
        row.hidden = !on;
        if (on) shown += 1;
      });
      sec.hidden = !shown;
      const nav = document.querySelector(`[data-sset-nav="${sec.dataset.ssetSec}"]`);
      if (nav) nav.hidden = !shown;
      if (shown) any = true;
    });
    const none = $("set-none");
    if (none) { none.hidden = any; none.textContent = `No settings match “${raw.trim()}”.`; }
  }

  // ----- saving -----

  function status(text) {
    const el = $("set-status");
    if (!el) return;
    el.textContent = text;
    clearTimeout(state.statusT);
    if (text) state.statusT = setTimeout(() => { const s = $("set-status"); if (s) s.textContent = ""; }, 2500);
  }

  function rowError(key, message) {
    const row = document.querySelector(`[data-setting-row="${key}"]`);
    if (!row) return;
    const old = row.querySelector(".serr");
    if (old) old.remove();
    if (!message) return;
    const p = document.createElement("p");
    p.className = "shelp serr";
    p.setAttribute("role", "alert");
    p.textContent = message;
    (row.querySelector(".stext") || row).appendChild(p);
  }

  // Put the controls back to what is actually saved (the entry's value), after a refused or failed change.
  function paint(key, value) {
    document.querySelectorAll(`[data-setting="${key}"], [data-setting-startup]`).forEach((el) => {
      if (el.dataset.setting !== key && !(key === "start_with_windows" && el.hasAttribute("data-setting-startup"))) return;
      if (el.type === "radio") el.checked = el.value === value;
      else el.checked = !!value;
    });
  }

  async function save(key, value) {
    const entry = find(key);
    if (!entry) return;
    rowError(key, "");
    let r;
    try { r = key === "start_with_windows" ? await api.startup(value) : await api.set(key, value); }
    catch (e) { r = { ok: false, message: String((e && e.message) || e) }; }
    if (r && r.ok) {
      entry.value = key === "start_with_windows" ? !!r.enabled : r.value;
      paint(key, entry.value);
      status("Saved");
      return;
    }
    if (key === "start_with_windows" && r && typeof r.enabled === "boolean") entry.value = r.enabled;
    paint(key, entry.value);  // the box shows what is true
    status("");
    rowError(key, (r && r.message) || "Couldn't save that change.");
  }

  // Arrowing through radios changes the choice at every step: save once it settles.
  function saveSoon(key, value) {
    clearTimeout(state.timers[key]);
    state.timers[key] = setTimeout(() => save(key, value), 300);
  }

  async function openPath(act) {
    const r = await (act === "log" ? api.log() : api.folder()).catch((e) => ({ ok: false, message: String((e && e.message) || e) }));
    const key = act === "log" ? "about-log" : "about-data";
    rowError(key, r && r.ok ? "" : (r && r.message) || "Couldn't open that.");
    if (r && r.ok) CZ.toast(r.message);
  }

  $("main").addEventListener("change", (e) => {
    const t = e.target;
    if (!t.closest || !t.closest(".settings-page")) return;
    if (t.hasAttribute("data-setting-startup")) { save("start_with_windows", t.checked); return; }
    const key = t.dataset.setting;
    if (!key) return;
    if (t.type === "radio") { if (t.checked) saveSoon(key, t.value); } else save(key, t.checked);
  });
  $("main").addEventListener("input", (e) => { if (e.target.id === "set-q") filter(e.target.value); });
  $("main").addEventListener("click", (e) => {
    const nav = e.target.closest("[data-sset-nav]");
    if (nav) {
      const sec = $(`set-sec-${nav.dataset.ssetNav}`);
      if (sec) { sec.scrollIntoView({ block: "start" }); const h = sec.querySelector("h3"); if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); } }
      return;
    }
    const act = e.target.closest("[data-sset-open]");
    if (act) openPath(act.dataset.ssetOpen);
  });

  CZ.settings = { page, open, back, toggle, escape, sample };
})();
