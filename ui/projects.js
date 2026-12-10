/* Project management: the Add / Edit dialog, Archive and Unarchive, and suggested folders.
   In the app these call window.pywebview.api. In the preview they change the snapshot in memory. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const PRESETS = ["#0062cc", "#5b96ad", "#3fa58a", "#3d8bfd", "#c9a24a", "#d2645a", "#b07cc6", "#8b7fe0", "#58a6a0", "#8a94a6"];
  const HEX = /^#[0-9a-f]{6}$/i;
  const defaultLocation = () => CZ.getData().projects_folder || "";  // the Projects folder setting, as the app resolves it
  const FORBIDDEN = /[<>:"/\\|?*\x00-\x1f]/g;
  const RESERVED = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
  const norm = (p) => String(p || "").replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
  const baseName = (p) => String(p || "").split(/[\\/]/).filter(Boolean).pop() || "";
  const fail = (message) => ({ ok: false, message });

  // Same rules as caezen_projects.clean_folder_name: drop forbidden characters, then trailing dots and spaces.
  const cleanFolder = (value) => String(value || "").replace(FORBIDDEN, "").trim().replace(/[. ]+$/, "");
  function folderProblem(name) {
    if (!name) return "Give the folder a name.";
    if (RESERVED.test(name.split(".")[0])) return `${name} is a reserved Windows name, so pick another folder name.`;
    return "";
  }

  // ----- preview: the same rules as caezen_projects, applied to the in-memory snapshot -----

  function previewAdd(name, path, color, keywords, createFolder, initGit, parent) {
    const d = CZ.getData();
    const clash = path && d.projects.find((p) => norm(p.path) === norm(path));
    if (clash) return fail(`That folder already belongs to ${clash.name}.`);
    if (parent && !d.projects.some((p) => p.key === parent)) return fail("Couldn't find that parent project. Try Refresh.");
    const taken = new Set(d.projects.map((p) => p.key));
    const stem = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "project";
    let key = stem, n = 2;
    while (taken.has(key)) key = `${stem}-${n++}`;
    const row = { key, name, path, color, keywords, sub: "", misc: false, archived: false, parent: parent || "", local_only_own: false };
    const at = d.projects.findIndex((p) => p.misc);
    d.projects.splice(at < 0 ? d.projects.length : at, 0, row);
    d.suggestions = (d.suggestions || []).filter((s) => norm(s.path) !== norm(path));
    CZ.tree.relink(d);
    const made = !path ? `Added ${name} as a group with no folder`
      : createFolder ? `Created ${name} project with a new folder${initGit ? " and Git repository" : ""}`
      : `Added ${name}`;
    return { ok: true, message: `${made} (preview)`, data: d, key };
  }

  function previewEdit(key, fields) {
    const d = CZ.getData();
    const row = d.projects.find((p) => p.key === key);
    if (!row) return fail("Couldn't find that project. Try Refresh.");
    if (fields.path === "" && row.misc) return fail("Misc needs a folder, so it can't become a group.");
    if (fields.local_only && (row.misc || (fields.parent === undefined ? row.parent : fields.parent))) return fail("A sub-project follows the project above it. Change it there.");
    if (fields.parent && CZ.tree.subtreeKeys(key).includes(fields.parent)) {
      return fail("A project can't be moved inside itself or one of its own sub-projects.");
    }
    const { local_only: localOnly, ...rest } = fields;
    Object.assign(row, rest);
    if (localOnly !== undefined) row.local_only_own = localOnly;
    CZ.tree.relink(d);
    return { ok: true, message: `Saved ${row.name} (preview)`, data: d };
  }

  function previewArchive(key, archived) {
    const d = CZ.getData();
    const row = d.projects.find((p) => p.key === key);
    if (!row) return fail("Couldn't find that project. Try Refresh.");
    if (archived && row.misc) return fail("Misc can't be archived.");
    row.archived = archived;
    CZ.tree.relink(d);
    return { ok: true, message: `${archived ? "Archived" : "Unarchived"} ${row.name} (preview)`, data: d };
  }

  // ----- the page's view of the same operations -----

  const papi = {
    add: async (name, path, color, keywords, createFolder, initGit, parent) => CZ.isApp()
      ? window.pywebview.api.add_project(name, path, color, keywords, createFolder, initGit, parent)
      : previewAdd(name, path, color, keywords, createFolder, initGit, parent),
    edit: async (key, fields) => CZ.isApp()
      ? window.pywebview.api.edit_project(key, fields) : previewEdit(key, fields),
    archive: async (key, archived) => CZ.isApp()
      ? window.pywebview.api.set_archived(key, archived) : previewArchive(key, archived),
    chooseFolder: async (start) => CZ.isApp()
      ? window.pywebview.api.choose_folder(start) : fail("Choosing a folder needs the app window."),
    folderInfo: async (path) => CZ.isApp()
      ? window.pywebview.api.folder_info(path) : { ok: true, exists: true, is_git: false },
  };

  // ----- Add / Edit dialog -----

  const dlg = $("pdlg");
  let editKey = null;        // null while adding
  let shareMisc = false, shareOwn = false;  // the project being edited is Misc / is kept on this computer by its own tick box
  let colour = PRESETS[0];
  let mode = "create";       // "create", "existing" or "group"; Edit offers existing or group, never a new folder
  let folderTouched = false; // the user typed in Folder name, so it stops following the project name
  let gitInfo = null;        // {exists, is_git} for the chosen existing folder, or null
  let infoSeq = 0;           // drops folder_info replies that arrive after a newer one
  let infoTimer = null;
  let locTouched = false;                     // the user chose or typed a location, so it stops following the parent
  let colourTouched = false;                  // the user picked a colour, so a new project stops following its parent's

  // The project as it is saved right now. A move is decided against this, not against where the dialog opened,
  // so a save that failed after a move does not move the folder a second time.
  const savedRow = (key) => CZ.getData().projects.find((p) => p.key === key) || {};

  const adding = () => editKey === null;
  const creating = () => adding() && (mode === "create" || mode === "group-folder");
  const radioValue = (name) => (document.querySelector(`input[name="${name}"]:checked`) || {}).value;
  const setRadio = (name, value) => document.querySelectorAll(`input[name="${name}"]`)
    .forEach((r) => { r.checked = r.value === value; });

  function buildSwatches() {
    $("pf-swatches").innerHTML = PRESETS.map((c) =>
      `<button class="sw" type="button" role="radio" data-colour="${c}" style="--c:${c}" aria-label="${c}" aria-checked="false"></button>`).join("");
  }

  function markSwatch() {
    document.querySelectorAll("#pf-swatches .sw").forEach((b) =>
      b.setAttribute("aria-checked", String(b.dataset.colour === colour)));
  }

  function setColour(c) {
    colour = c.toLowerCase();
    $("pf-hex").value = colour;
    $("pf-hex").classList.remove("bad");
    markSwatch();
  }

  // Inside: every project but Misc, indented by depth. In Edit, the project and everything under it are left out.
  function fillParents(selfKey, selected) {
    const banned = new Set(selfKey ? CZ.tree.subtreeKeys(selfKey) : []);
    const roots = CZ.getData().projects.filter((p) => !p.misc && !p.parent);
    const rows = CZ.tree.flatten(roots, () => true).filter((p) => !banned.has(p.key));
    $("pf-parent").innerHTML = `<option value="">None (top level)</option>` +
      rows.map((p) => `<option value="${esc(p.key)}">${"\u00a0\u00a0".repeat(p.level)}${esc(p.name)}</option>`).join("");
    $("pf-parent").value = selected;
  }

  function clearErrors() {
    $("pf-err").hidden = true;
    $("pf-err").textContent = "";
    ["pf-name", "pf-path", "pf-loc", "pf-fname", "pf-hex", "pf-kw"].forEach((id) => $(id).classList.remove("bad"));
  }

  // Which field a message is about: the one it names, or the folder field for the current mode.
  function guessField(text) {
    const folderField = creating() ? "pf-fname" : "pf-path";
    if (/location/i.test(text)) return creating() ? "pf-loc" : folderField;
    if (/colour|hex/i.test(text)) return "pf-hex";
    if (/keyword/i.test(text)) return "pf-kw";
    if (/folder|reserved/i.test(text)) return folderField;
    if (/name/i.test(text)) return "pf-name";
    return null;
  }

  // Shows a server or local message beside its field; anything else goes in the footer.
  function showError(message, field) {
    const text = String(message || "Something went wrong.");
    const target = field || guessField(text);
    if (target) $(target).classList.add("bad");
    $("pf-err").textContent = text;
    $("pf-err").hidden = false;
    if (target) $(target).focus();
  }

  function newFolderPath() {
    return `${$("pf-loc").value.trim().replace(/[\\/]+$/, "")}\\${cleanFolder($("pf-fname").value)}`;
  }

  function updatePreview() {
    const folder = cleanFolder($("pf-fname").value);
    $("pf-preview").textContent = folder ? `Full path: ${newFolderPath()}` : "Type a folder name to see the full path.";
  }

  // The folder name follows the project name until the user edits it.
  function syncFolderName() {
    if (!folderTouched) $("pf-fname").value = cleanFolder($("pf-name").value);
    updatePreview();
  }

  // A new folder starts in the chosen parent's folder (the Projects folder at top level) until the user picks a
  // location. The app works out where a parent's sub-projects belong (child_home): its own folder, or the nearest
  // one above it that is not inside a Git repository.
  function parentLocation() {
    const parent = CZ.getData().projects.find((p) => p.key === $("pf-parent").value);
    return parent ? parent.child_home || parent.path || defaultLocation() : defaultLocation();
  }

  function syncLocation() {
    if (!locTouched) $("pf-loc").value = parentLocation();
    updatePreview();
  }

  // Asks the app whether the chosen existing folder is already a Git repository.
  function checkExisting() {
    const seq = ++infoSeq;
    const path = $("pf-path").value.trim();
    if (!path) { gitInfo = null; return refreshGitView(); }
    papi.folderInfo(path).then((r) => {
      if (seq !== infoSeq) return;
      gitInfo = r && r.ok ? { exists: !!r.exists, is_git: !!r.is_git } : null;
      refreshGitView();
    });
  }

  // The Git question shows for a new folder, or an existing folder that is not a repo yet.
  // An existing repo gets the note instead. Edit shows neither.
  function refreshGitView() {
    const existing = adding() && mode === "existing" && gitInfo && gitInfo.exists ? gitInfo : null;
    $("pf-git-q").hidden = !(creating() || (existing && !existing.is_git));
    $("pf-git-have").hidden = !(existing && existing.is_git);
  }

  function layout() {
    $("pf-mode-create").hidden = !adding();  // a new folder is only made when a project is added
    $("pf-existing").hidden = mode !== "existing";
    $("pf-create").hidden = !(mode === "create" || mode === "group-folder");
    $("pf-mode-group-folder").hidden = !adding();  // a folder group is only made when a project is added
    $("pf-group-note").hidden = mode !== "group";
    refreshGitView();
  }

  function setMode(m) {
    mode = m;
    if (mode === "existing" || mode === "group") {
      gitInfo = null;
      checkExisting();
    } else {
      syncFolderName();
      syncLocation();
    }
    layout();
  }

  // The colour of the project picked as parent in the form, or "" for top level.
  function parentColour() {
    const p = CZ.getData().projects.find((x) => x.key === $("pf-parent").value);
    return p && p.color ? p.color : "";
  }

  // Every sub-project under key, at any depth.
  const subKeys = (key) => CZ.tree.subtreeKeys(key).filter((k) => k !== key);

  // "Share with my other computers": offered when editing a top-level project. A sub-project shows it ticked or not as the
  // project above it says, greyed, because it follows that project. Misc is always shared, so it gets no box.
  function layoutShare(own, keep) {
    const above = CZ.getData().projects.find((x) => x.key === $("pf-parent").value);
    $("pf-share-row").hidden = !editKey || shareMisc;
    $("pf-share").disabled = !!above;
    if (!keep) $("pf-share").checked = above ? !above.local_only : !own;
    $("pf-share-warn").hidden = !!above || $("pf-share").checked || !!own || !editKey;  // unticking a project that was shared
    $("pf-share-note").textContent = above ? "A sub-project follows the project above it." : "Untick to keep this project, its sub-projects and their chats on this computer only.";
  }
  const shareField = () => (editKey && !shareMisc && !$("pf-share").disabled ? { local_only: !$("pf-share").checked } : {});

  function openDialog(opts) {
    editKey = opts.key || null;
    shareMisc = !!opts.misc;
    shareOwn = !!opts.localOnly;
    locTouched = false;
    colourTouched = false;
    $("pdlg-title").textContent = editKey ? "Edit project" : opts.parent ? "Add sub-project" : "Add project";
    $("pf-save").textContent = editKey ? "Save" : "Add project";
    $("pf-name").value = opts.name || "";
    $("pf-path").value = opts.path || "";
    $("pf-kw").value = (opts.keywords || []).join(", ");
    $("pf-loc").value = defaultLocation();
    $("pf-fname").value = "";
    folderTouched = false;
    gitInfo = null;
    setRadio("pf-git", "no");
    // Edit keeps the project's folder, or none for a group. Add uses a suggested folder, which already exists,
    // and otherwise creates a new one.
    mode = editKey ? (opts.group ? "group" : "existing") : opts.path ? "existing" : "create";
    setRadio("pf-mode", mode);
    fillParents(editKey, opts.parent || "");
    layoutShare(shareOwn);
    syncLocation();
    syncFolderName();
    clearErrors();
    setColour(opts.color || parentColour() || PRESETS[0]);  // a new sub-project starts in its parent's colour
    // Editing a project with sub-projects offers to give them all this colour too (off unless ticked).
    $("pf-cascade").checked = false;
    $("pf-cascade-row").hidden = !(editKey && subKeys(editKey).length);
    layout();
    if (adding() && mode === "existing") checkExisting();
    if (!dlg.open) dlg.showModal();
    $("pf-name").focus();
  }

  async function chooseFolder() {
    const r = await papi.chooseFolder($("pf-path").value.trim());
    if (r && r.ok && r.path) {
      $("pf-path").value = r.path;
      $("pf-path").classList.remove("bad");
      if (!$("pf-name").value.trim()) { $("pf-name").value = baseName(r.path); syncFolderName(); }
      checkExisting();
    } else if (r && r.message && !/No folder/.test(r.message)) {
      CZ.toast(r.message);
    }
  }

  async function chooseLocation() {
    const r = await papi.chooseFolder($("pf-loc").value.trim());
    if (r && r.ok && r.path) {
      $("pf-loc").value = r.path;
      $("pf-loc").classList.remove("bad");
      locTouched = true;
      updatePreview();
    } else if (r && r.message && !/No folder/.test(r.message)) {
      CZ.toast(r.message);
    }
  }

  async function save(e) {
    e.preventDefault();
    clearErrors();
    const name = $("pf-name").value.trim();
    const hex = $("pf-hex").value.trim();
    const keywords = $("pf-kw").value.split(",").map((s) => s.trim()).filter(Boolean);
    if (!name) return showError("Give the project a name.", "pf-name");

    let path = "";  // a group with no folder keeps none
    if (mode === "create" || mode === "group-folder") {
      const problem = folderProblem(cleanFolder($("pf-fname").value));
      if (problem) return showError(problem, "pf-fname");
      if (!$("pf-loc").value.trim()) return showError("Choose a location for the new folder.", "pf-loc");
      path = newFolderPath();
    } else if (mode === "existing") {
      path = $("pf-path").value.trim();
      if (!path) return showError("Choose a folder for this project.", "pf-path");
    }
    if (!HEX.test(hex)) return showError("Pick a colour, or type a hex code like #0062cc.", "pf-hex");

    const parent = $("pf-parent").value;
    const initGit = !$("pf-git-q").hidden && radioValue("pf-git") === "yes";
    let r, moved = null;
    const saved = editKey ? savedRow(editKey) : {};
    if (editKey && parent !== (saved.parent || "")) {
      // Moving moves the folder on disk, so it is confirmed first; the other fields are saved once it has happened.
      if (path !== (saved.path || "")) return showError("Change the folder in its own save, after the move.", "pf-parent");
      moved = await CZ.moveProject(editKey, parent);
      if (!moved.ok) return;
      // The folder is now at its new path: the dialog shows that, so a failed save can be retried without moving again.
      $("pf-path").value = savedRow(editKey).path || "";
      r = await papi.edit(editKey, { name, color: hex, keywords, ...shareField() });
    } else {
      r = editKey
        ? await papi.edit(editKey, { name, path, color: hex, keywords, parent, ...shareField() })
        : await papi.add(name, path, hex, keywords, creating(), initGit, parent);
    }
    if (!r || !r.ok) return showError(r && r.message);
    const said = r.message;  // the toast names the project saved, not the last sub-project
    let cascaded = 0, failed = 0;
    if (editKey && !$("pf-cascade-row").hidden && $("pf-cascade").checked) {
      for (const k of subKeys(editKey)) {  // one save each, through the same edit path as the dialog
        const s = await papi.edit(k, { color: hex });
        if (s && s.ok) { cascaded++; r = s; } else failed++;
      }
    }

    dlg.close();
    CZ.setData(r.data);
    if (adding() && r.key) CZ.setView(r.key);
    CZ.render();
    const extra = cascaded || failed ? ` · ${cascaded} sub-project${cascaded === 1 ? "" : "s"} recoloured${failed ? `, ${failed} not` : ""}` : "";
    CZ.toast((moved ? moved.message : said) + extra);
  }

  // ----- archive, suggestions -----

  async function setArchived(key, archived) {
    const r = await papi.archive(key, archived);
    if (!r || !r.ok) return CZ.toast((r && r.message) || "Couldn't change that project.");
    CZ.setData(r.data);
    // Archiving hides the project and everything under it, so a page showing any of them goes home.
    if (archived && CZ.tree.subtreeKeys(key).includes(CZ.getView())) CZ.setView("home");
    CZ.render();
    CZ.toast(r.message);
  }

  function openSuggestion(i) {
    const s = (CZ.getData().suggestions || [])[i];
    if (s) openDialog({ name: baseName(s.path), path: s.path });
  }

  buildSwatches();
  $("pf-swatches").addEventListener("click", (e) => {
    const b = e.target.closest(".sw");
    if (b) { colourTouched = true; setColour(b.dataset.colour); }
  });
  $("pf-hex").addEventListener("input", (e) => {
    const v = e.target.value.trim();
    if (HEX.test(v)) { colourTouched = true; colour = v.toLowerCase(); markSwatch(); e.target.classList.remove("bad"); }
  });
  $("pform").addEventListener("submit", save);
  $("pf-cancel").addEventListener("click", () => dlg.close());
  $("pf-choose").addEventListener("click", chooseFolder);
  $("pf-loc-change").addEventListener("click", chooseLocation);
  $("pf-mode-row").addEventListener("change", (e) => {
    if (e.target.name === "pf-mode") setMode(e.target.value);
  });
  $("pf-name").addEventListener("input", syncFolderName);
  $("pf-fname").addEventListener("input", () => { folderTouched = true; updatePreview(); });
  $("pf-loc").addEventListener("input", () => { locTouched = true; updatePreview(); });
  $("pf-share").addEventListener("change", () => layoutShare(shareOwn, true));
  $("pf-parent").addEventListener("change", () => {
    layoutShare(shareOwn);
    syncLocation();
    if (adding() && !colourTouched) setColour(parentColour() || PRESETS[0]);  // follows the chosen parent until a colour is picked
  });
  $("pf-path").addEventListener("input", () => {
    clearTimeout(infoTimer);
    infoTimer = setTimeout(checkExisting, 300);
  });

  CZ.projects = {
    openAdd: (opts) => openDialog(opts || {}),
    openEdit: (p) => openDialog({ key: p.key, name: p.name, path: p.path, color: p.color, keywords: p.keywords,
      parent: p.parent, group: p.is_group, misc: p.misc, localOnly: p.local_only }),  // effective: a sub-project moved to the top level keeps what it had
    openSuggestion,
    setArchived,
  };
})();
