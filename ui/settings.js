/* Settings: the full Settings page (the gear, or Ctrl+,). The app sends the list of settings already grouped into
   sections (Api.settings_page, built from the registry in caezen_settings.py), so a new setting shows up here with no
   change to this file. Switches and choices save at once through Api.set_setting; a folder (Projects folder) shows the
   folder in effect with Change... (the native picker) and Use default; Start with Windows and the About
   buttons have their own calls. The preview reads CAEZEN_SNAPSHOT.settings_page and keeps changes in memory.
   The page keeps its own state and edits the page in place: re-rendering would lose the search box and the focus. */
(() => {
  const CZ = window.CZ;
  const { $, esc } = CZ;
  const state = { data: null, q: "", prev: "home", timers: {}, chain: {}, statusT: 0, opener: null, lock: 0 };

  // ----- data: the app's answer, or a stub in the preview -----

  // The preview has no app, so the browser tests (and anyone opening index.html) get the page the app would send from
  // CAEZEN_SNAPSHOT.settings_page, which `python caezen_settings.py --page` generates from the registry.
  function preview() {
    const snap = window.CAEZEN_SNAPSHOT || {};
    if (!snap.settings_page) return { ok: false, message: "No preview data: the snapshot has no settings_page." };
    const d = JSON.parse(JSON.stringify(snap.settings_page));
    d.sections.forEach((sec) => sec.entries.forEach((e) => { if (e.type === "folder") e.auto = e.resolved; }));  // what "Use default" goes back to
    if (snap.theme) d.sections.forEach((sec) => sec.entries.forEach((e) => { if (e.key === "theme") e.value = snap.theme; }));
    if (typeof snap.rail_chats === "boolean") d.sections.forEach((sec) => sec.entries.forEach((e) => { if (e.key === "rail_chats") e.value = snap.rail_chats; }));
    if (snap.reopen_mode) d.sections.forEach((sec) => sec.entries.forEach((e) => { if (e.key === "reopen_mode") e.value = snap.reopen_mode; }));
    return d;
  }

  const api = {
    page: () => (CZ.isApp() ? window.pywebview.api.settings_page() : Promise.resolve(preview())),
    set: (key, value) => {
      if (CZ.isApp()) return window.pywebview.api.set_setting(key, value);
      if (window.CAEZEN_SNAPSHOT) window.CAEZEN_SNAPSHOT[key] = value; // the preview remembers it, as the app's saved settings would
      const e = find(key);
      const resolved = e && e.type === "folder" ? value || e.auto : undefined;
      if (resolved && window.CAEZEN_SNAPSHOT) window.CAEZEN_SNAPSHOT.projects_folder = resolved;
      return Promise.resolve({ ok: true, message: "Saved", key, value, resolved });
    },
    pick: (start) => (CZ.isApp() ? window.pywebview.api.choose_folder(start) : Promise.resolve({ ok: true, path: (window.CAEZEN_SNAPSHOT || {}).preview_pick || "C:\\Preview\\Projects" })),
    startup: (on) => (CZ.isApp() ? window.pywebview.api.set_start_with_windows(on) : Promise.resolve({ ok: true, message: "Saved", enabled: on })),
    folder: () => (CZ.isApp() ? window.pywebview.api.open_data_folder() : Promise.resolve({ ok: true, message: "Opening the data folder (preview: the app will do this)" })),
    update: () => (CZ.isApp() ? window.pywebview.api.update_check_now() : Promise.resolve((window.CAEZEN_SNAPSHOT || {}).update_check || { ok: true, state: "uptodate", message: "Up to date" })),
    log: () => (CZ.isApp() ? window.pywebview.api.open_log() : Promise.resolve({ ok: true, message: "Opening the log (preview: the app will do this)" })),
  };

  const find = (key) => {
    if (!state.data || !state.data.sections) return null;
    for (const s of state.data.sections) for (const e of s.entries) if (e.key === key) return e;
    return null;
  };
  const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

  // ----- markup -----

  const textOf = (...parts) => parts.join(" ").toLowerCase();
  const matches = (text) => !state.q || text.includes(state.q);

  const describedBy = (e) => `set-${esc(e.key)}-h${e.disabled_reason ? ` set-${esc(e.key)}-w` : ""}`;
  function describe(e, extra) {
    const reason = e.disabled_reason ? `<p class="shelp swhy" id="set-${esc(e.key)}-w">${esc(e.disabled_reason)}</p>` : "";
    return `<p class="shelp" id="set-${esc(e.key)}-h">${esc(e.help)}</p>${reason}${extra || ""}`;
  }
  const rowAttrs = (e, text) => `class="srow" data-setting-row="${esc(e.key)}" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}`;

  // Under the Update automatically row: one check right now, with its outcome on the line beside it.
  const updateNow = () => `<p class="shelp supdnow"><button class="btn sm" type="button" data-sset-update>Check for updates now</button> <span class="supd" role="status" aria-live="polite"></span></p>`;

  async function checkUpdate(btn) {
    const out = btn.parentElement.querySelector(".supd");
    btn.disabled = true;
    out.classList.remove("serr");
    out.textContent = "Checking…";
    let r;
    try { r = await api.update(); } catch (err) { r = { ok: false, message: "Couldn't check: " + String((err && err.message) || err) }; }
    out.textContent = (r && r.message) || "Couldn't check.";
    out.classList.toggle("serr", !(r && r.ok));
    btn.disabled = false;
    if (window.CZUpdate) CZUpdate.refresh();  // a pull or a can't-apply reason shows in the banner now
  }

  function switchRow(e) {
    const attr = e.type === "startup" ? "data-setting-startup" : `data-setting="${esc(e.key)}"`;
    return `<div ${rowAttrs(e, textOf(e.label, e.help))}>
      <div class="stext"><label for="set-${esc(e.key)}">${esc(e.label)}</label>${describe(e, e.key === "auto_update" ? updateNow() : "")}</div>
      <input class="sw" type="checkbox" role="switch" id="set-${esc(e.key)}" ${attr} aria-describedby="${describedBy(e)}"${e.value ? " checked" : ""}${e.disabled_reason ? " disabled" : ""}>
    </div>`;
  }

  function choiceRow(e) {
    const radios = e.choices.map((c) => `<label class="sopt"><input type="radio" name="set-${esc(e.key)}" value="${esc(c.value)}" data-setting="${esc(e.key)}"${e.value === c.value ? " checked" : ""}${e.disabled_reason ? " disabled" : ""}> <span>${esc(c.label)}</span></label>`).join("");
    const text = textOf(e.label, e.help, e.choices.map((c) => c.label).join(" "));
    return `<fieldset ${rowAttrs(e, text).replace('class="srow"', 'class="srow schoice"')} aria-describedby="${describedBy(e)}">
      <legend>${esc(e.label)}</legend>${describe(e)}<div class="sradios">${radios}</div>
    </fieldset>`;
  }

  // A folder: the folder in effect (the app works it out; "(automatic)" when none is chosen), Change... and Use default.
  function folderRow(e) {
    const shown = e.resolved || "";
    const off = e.disabled_reason ? " disabled" : "";
    const btn = (act, text) => `<button class="btn sm" type="button" data-sset-folder="${act}:${esc(e.key)}"${off}>${text}</button>`;
    const path = `<p class="shelp sval sfolder" id="set-${esc(e.key)}-p" title="${esc(shown)}">${esc(shown)}${e.value ? "" : " (automatic)"}</p>` +
      (e.note ? `<p class="shelp snote" id="set-${esc(e.key)}-n">${esc(e.note)}</p>` : "");
    return `<div ${rowAttrs(e, textOf(e.label, e.help, shown))}>
      <div class="stext"><span class="slabel" id="set-${esc(e.key)}-l">${esc(e.label)}</span>${describe(e, path)}</div>
      <div class="sbtns">${btn("change", "Change…")}${e.value ? btn("reset", "Use default") : ""}</div>
    </div>`;
  }

  function aboutRows(a) {
    const row = (key, label, value, button, lead) => {
      const text = textOf(label, value);
      return `<div class="srow sabout" data-setting-row="about-${key}" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}>
        ${lead || ""}<div class="stext"><span class="slabel">${esc(label)}</span><p class="shelp sval" data-about="${key}">${esc(value)}</p></div>${button || ""}</div>`;
    };
    const open = (act, text) => `<button class="btn sm" type="button" data-sset-open="${act}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-external"/></svg>${text}</button>`;
    const mark = `<img class="sabout-mark" src="caezen-mark.png" alt="" width="40" height="40">`;  // the app icon, from make_icon.py
    return row("version", "Caezen Home", a.version ? `Version ${a.version}` : "Version unknown", "", mark) +
      (a.variant ? row("variant", "Window", `Variant: ${a.variant}`) : "") +
      row("data", "Data folder", a.data_dir || "", open("folder", "Open folder")) +
      row("log", "Log file", a.log_file || "", open("log", "Open log"));
  }

  // Shortcuts: read-only, from the app's own list (SHORTCUTS in caezen_settings.py). Search matches the words and the keys.
  function shortcutRows(list) {
    const chips = (k) => k.split("+").map((x) => `<kbd>${esc(x)}</kbd>`).join("+");
    return (list || []).map((x, i) => {
      const text = textOf(x.what, x.where, x.keys.join(" "), x.keys.join(" ").replace(/\+/g, " "));
      return `<div class="srow sshort" data-setting-row="shortcut-${i}" data-text="${esc(text)}"${matches(text) ? "" : " hidden"}>
        <div class="stext"><span class="slabel">${esc(x.what)}</span><p class="shelp">${esc(x.where)}</p></div>
        <span class="skeys">${x.keys.map(chips).join('<span class="sor">or</span>')}</span></div>`;
    }).join("");
  }

  const sectionRows = (s, d) => (s.name === "About" ? aboutRows(d.about) : s.name === "Shortcuts" ? shortcutRows(d.shortcuts) : s.name === "Local AI" ? CZ.localai.rows(matches) : s.entries.map((e) => (e.type === "choice" ? choiceRow(e) : e.type === "folder" ? folderRow(e) : switchRow(e))).join(""));
  function visibleCount(s) {
    const html = sectionRows(s, state.data);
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
    const first = sections.find((x) => x.shown);
    const nav = sections.map(({ s, shown }) => `<button class="snavb" type="button" data-sset-nav="${slug(s.name)}"${first && first.s === s ? ' aria-current="true"' : ""}${shown ? "" : " hidden"}>${esc(s.name)}</button>`).join("");
    const body = sections.map(({ s, shown }) => `<section class="ssec" id="set-sec-${slug(s.name)}" data-sset-sec="${slug(s.name)}" aria-labelledby="set-sec-${slug(s.name)}-h"${shown ? "" : " hidden"}>
        <h3 id="set-sec-${slug(s.name)}-h">${esc(s.name)}</h3><div class="srows">${sectionRows(s, d)}</div></section>`).join("");
    return `<div class="settings-page">${head}<div class="sbody"><nav class="snav" aria-label="Settings sections">${nav}</nav>
      <div class="ssections">${body}<p class="note snone" id="set-none"${sections.some((x) => x.shown) ? " hidden" : ""}>No settings match “${esc(state.q)}”.</p></div></div></div>`;
  }

  // ----- loading, opening and leaving -----

  function ensure() {
    if (state.data || state.loading) return;
    state.loading = true;
    api.page().then((d) => { state.data = d || { ok: false, message: "No answer from the app." }; })
      .catch((e) => { state.data = { ok: false, message: String((e && e.message) || e) }; })
      .finally(() => {
        state.loading = false;
        if (CZ.getView() !== "settings") return;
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
      const a = document.activeElement;
      state.opener = a && a !== document.body ? a : null;
      state.prev = CZ.getView();
      state.data = null;  // read the values afresh each time the page opens
      CZ.localai.reset();
      state.q = "";
      CZ.setView("settings");
      CZ.render();
      $("main").scrollTop = 0;
    }
    focusHeading(false);
  }

  function back() {
    if (CZ.getView() !== "settings") return;
    Object.keys(state.timers).forEach((k) => clearTimeout(state.timers[k]));
    state.timers = {};
    CZ.setView(state.prev && state.prev !== "settings" ? state.prev : "home");
    if (CZ.agents) CZ.agents.reset();  // Local AI may have changed here; the Agents page reads it afresh
    CZ.render();
    const o = state.opener && state.opener.isConnected && !state.opener.hidden ? state.opener : $("gear");
    state.opener = null;
    if (o && o.focus) o.focus({ preventScroll: true });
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
    markCurrent();
    const none = $("set-none");
    if (none) { none.hidden = any; none.textContent = `No settings match “${raw.trim()}”.`; }
  }

  // ----- the section link for where you are -----

  function markCurrent(slugName) {
    const secs = [...document.querySelectorAll("[data-sset-sec]")].filter((x) => !x.hidden);
    let cur = slugName;
    if (!cur) {
      const main = $("main");
      const top = main.getBoundingClientRect().top + 24;
      const atEnd = main.scrollTop > 0 && main.scrollTop + main.clientHeight >= main.scrollHeight - 2;
      const hit = atEnd ? secs[secs.length - 1] : secs.filter((x) => x.getBoundingClientRect().top <= top).pop() || secs[0];
      cur = hit && hit.dataset.ssetSec;
    }
    document.querySelectorAll("[data-sset-nav]").forEach((b) => {
      if (b.dataset.ssetNav === cur) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    });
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

  // One save at a time per setting, in order, so a slow answer can't repaint over a newer choice.
  function save(key, value) {
    const run = () => saveNow(key, value);
    state.chain[key] = (state.chain[key] || Promise.resolve()).then(run, run);
    return state.chain[key];
  }

  async function saveNow(key, value) {
    const entry = find(key);
    if (!entry) return;
    rowError(key, "");
    let r;
    try { r = key === "start_with_windows" ? await api.startup(value) : await api.set(key, value); }
    catch (e) { r = { ok: false, message: String((e && e.message) || e) }; }
    if (r && r.ok) {
      entry.value = key === "start_with_windows" ? !!r.enabled : r.value;
      if (entry.type === "folder") folderSaved(entry, r);
      paint(key, entry.value);
      if (key === "theme") CZTheme.apply(entry.value);  // live, no restart
      if (key === "rail_chats") CZRailChats.changed(entry.value);
      status("Saved");
      return;
    }
    if (key === "start_with_windows" && r && typeof r.enabled === "boolean") entry.value = r.enabled;
    paint(key, entry.value);  // the box shows what is true
    status("");
    rowError(key, (r && r.message) || "Couldn't save that change.");
  }

  // The folder row is drawn again (its path and its Use default button changed), and the rest of the app hears of the new folder.
  function folderSaved(entry, r) {
    entry.resolved = r.resolved || entry.resolved;
    entry.note = r.note || "";
    const row = document.querySelector(`[data-setting-row="${entry.key}"]`);
    const had = row && row.contains(document.activeElement);
    if (row) row.outerHTML = folderRow(entry);
    if (had) {  // the row was drawn again: keep the keyboard on its first button
      const b = document.querySelector(`[data-setting-row="${entry.key}"] button`);
      if (b) b.focus({ preventScroll: true });
    }
    if (entry.key === "projects_folder" && CZ.getData()) CZ.getData().projects_folder = entry.resolved;  // the New project form's default
  }

  async function folderAct(act, key) {
    const entry = find(key);
    if (!entry || entry.disabled_reason) return;
    if (act === "reset") return save(key, "");
    rowError(key, "");
    const r = await api.pick(entry.resolved || "").catch((e) => ({ ok: false, message: String((e && e.message) || e) }));
    if (r && r.ok && r.path) return save(key, r.path);
    if (r && r.message && r.message !== "No folder chosen.") rowError(key, r.message);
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
  $("main").addEventListener("scroll", () => { if (CZ.getView() === "settings" && Date.now() - state.lock > 400) markCurrent(); }, { passive: true });
  $("main").addEventListener("input", (e) => { if (e.target.id === "set-q") filter(e.target.value); });
  $("main").addEventListener("click", (e) => {
    const nav = e.target.closest("[data-sset-nav]");
    if (nav) {
      const sec = $(`set-sec-${nav.dataset.ssetNav}`);
      if (sec) { sec.scrollIntoView({ block: "start" }); state.lock = Date.now(); markCurrent(nav.dataset.ssetNav); const h = sec.querySelector("h3"); if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); } }
      return;
    }
    const fb = e.target.closest("[data-sset-folder]");
    if (fb) { const [what, key] = fb.dataset.ssetFolder.split(":"); folderAct(what, key); return; }
    const upd = e.target.closest("[data-sset-update]");
    if (upd) { checkUpdate(upd); return; }
    const act = e.target.closest("[data-sset-open]");
    if (act) openPath(act.dataset.ssetOpen);
  });

  // Another part of the page changed a setting: the switch follows (the rail Show chats menu item).
  function sync(key, value) { const e = find(key); if (e) e.value = value; paint(key, value); }

  CZ.settings = { page, open, back, toggle, escape, sync };
})();
