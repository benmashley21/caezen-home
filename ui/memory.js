/* Memory tab on a project page: Claude Code's notes for the project, plus its CLAUDE.md. Notes can be added, edited
   and deleted here; the app writes each note in Claude Code's format and keeps MEMORY.md in step.
   In the app these call window.pywebview.api; in the preview they use two sample notes. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const TYPES = ["user", "feedback", "project", "reference"];
  const state = { key: null, data: null, open: new Set(), instr: false };
  let seq = 0; // drops replies for a project or refresh the user has moved past

  const preview = (p) => {
    const now = Date.now();
    return {
      ok: true,
      dir: `(preview) ${p.name}`,
      index_md: "- [Sample note](sample-note.md) — preview only",
      files: [
        { file: "sample-note.md", slug: "sample-note", name: "sample-note", description: "A preview note that links to [[sample-two]].",
          type: "feedback", mtime: now - 3 * 86400000,
          body: "## Preview\n\nThis note shows **bold**, *italics*, `inline code` and a link to [[sample-two]].\n\n- one\n- two\n\n```\nsome code\n```" },
        { file: "sample-two.md", slug: "sample-two", name: "sample-two", description: "The other preview note.",
          type: "project", mtime: now - 9 * 86400000, body: "Plain text. A [[missing-note]] link shows dim." },
      ],
      claude_md: [{ path: "CLAUDE.md", text: "# Preview instructions\n\nSample project rules." }],
    };
  };

  const api = {
    memory: async (p) => (CZ.isApp() ? window.pywebview.api.project_memory(p.key) : preview(p)),
    folder: async (p) => (CZ.isApp() ? window.pywebview.api.open_memory_folder(p.key)
      : { ok: true, message: `Opening ${p.name} memory folder (preview: the app will do this)` }),
  };

  // ----- add, edit and delete notes: the editor dialog and the in-page confirm -----

  const noteApi = {
    save: (p, note, original) => (CZ.isApp() ? window.pywebview.api.save_memory_note(p.key, note, original)
      : Promise.resolve({ ok: false, message: "Saving notes needs the app window." })),
    remove: (p, slug) => (CZ.isApp() ? window.pywebview.api.delete_memory_note(p.key, slug)
      : Promise.resolve({ ok: false, message: "Deleting notes needs the app window." })),
  };
  const currentProject = () => CZ.getData().projects.find((x) => x.key === state.key);
  let editing = null; // {original} while the editor is open; original is "" for a new note

  function showNoteError(message) {
    $("note-err").textContent = message;
    $("note-err").hidden = false;
  }

  function openEditor(f) {
    editing = { original: f ? f.slug : "" };
    $("note-title").textContent = f ? `Edit ${f.name}` : "Add a note";
    $("note-name").value = f ? f.slug : "";
    $("note-desc").value = f ? f.description || "" : "";
    $("note-type").value = f && TYPES.includes(f.type) ? f.type : "user";
    $("note-body").value = f ? f.body || "" : "";
    $("note-err").hidden = true;
    if (!$("notedlg").open) $("notedlg").showModal();
    $("note-name").focus();
  }

  function applyMemory(memory) {
    state.data = memory;
    state.open = new Set(); // note positions change when a note is added, renamed or removed
    CZ.render();
  }

  async function saveNote() {
    const p = currentProject();
    if (!p || !editing) return;
    const note = {
      name: $("note-name").value.trim(),
      description: $("note-desc").value,
      type: $("note-type").value,
      body: $("note-body").value,
    };
    const r = await noteApi.save(p, note, editing.original);
    if (!r || !r.ok) {
      showNoteError((r && r.message) || "Couldn't save the note.");
      return;
    }
    $("notedlg").close();
    editing = null;
    applyMemory(r.memory);
    CZ.toast(r.message);
  }

  async function deleteNote(i) {
    const p = currentProject();
    const f = state.data && state.data.files[i];
    if (!p || !f) return;
    const ok = await CZ.chats.confirmAction("Delete this note?",
      `“${f.name}” is deleted from ${p.name}'s memory folder, and its line leaves MEMORY.md. This can't be undone.`, "Delete");
    if (!ok) return;
    const r = await noteApi.remove(p, f.slug);
    if (r && r.ok) applyMemory(r.memory);
    else CZ.toast((r && r.message) || "Couldn't delete the note.");
  }

  function ensure(p) {
    if (state.key === p.key) return; // loaded, or loading, for this project already
    const id = ++seq;
    Object.assign(state, { key: p.key, data: null, open: new Set(), instr: false });
    const reply = (d) => {
      if (id !== seq) return;
      state.data = d || { ok: false, message: "No reply from the app." };
      CZ.render();
    };
    api.memory(p).then(reply, (e) => reply({ ok: false, message: `Couldn't read memory: ${e && e.message ? e.message : e}` }));
  }

  // ----- markdown: escapes everything, then allows only headings, bold, italics, code, lists and [[links]] -----

  const INLINE = /`([^`\n]+)`|\[\[([^\]\n]+)\]\]|\[([^\]\n]+)\]\(([^)\n]+)\)|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*/g;

  function wiki(slug, resolve) {
    const i = resolve ? resolve(slug) : -1;
    return i >= 0 ? `<button class="mlink" type="button" data-memlink="${i}">${esc(slug)}</button>` : `<span class="mdim">${esc(slug)}</span>`;
  }

  function inline(raw, resolve) {
    const re = new RegExp(INLINE.source, "g");
    let out = "", last = 0, m;
    while ((m = re.exec(raw))) {
      out += esc(raw.slice(last, m.index));
      if (m[1] !== undefined) out += `<code>${esc(m[1])}</code>`;
      else if (m[2] !== undefined) out += wiki(m[2].trim(), resolve);
      else if (m[3] !== undefined) out += esc(m[3]); // a link shows its text only
      else if (m[5] !== undefined) out += `<strong>${esc(m[5])}</strong>`;
      else if (m[6] !== undefined) out += `<em>${esc(m[6])}</em>`;
      last = re.lastIndex;
    }
    return out + esc(raw.slice(last));
  }

  function md(text, resolve) {
    const out = [];
    let para = [], list = null, code = null;
    const flushPara = () => { if (para.length) { out.push(`<p>${para.map((l) => inline(l, resolve)).join("<br>")}</p>`); para = []; } };
    const flushList = () => { if (list) { out.push(`<ul>${list.map((l) => `<li>${inline(l, resolve)}</li>`).join("")}</ul>`); list = null; } };
    const flushCode = () => { out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`); code = null; };
    for (const line of String(text || "").replace(/\r\n?/g, "\n").split("\n")) {
      if (code !== null) { if (/^\s*```/.test(line)) flushCode(); else code.push(line); continue; }
      if (/^\s*```/.test(line)) { flushPara(); flushList(); code = []; continue; }
      const heading = /^(#{1,6})\s+(.*)$/.exec(line);
      const item = /^\s*[-*]\s+(.*)$/.exec(line);
      if (heading) {
        flushPara(); flushList();
        const level = heading[1].length <= 2 ? 4 : 5;
        out.push(`<h${level}>${inline(heading[2], resolve)}</h${level}>`);
      } else if (item) {
        flushPara(); (list = list || []).push(item[1]);
      } else if (!line.trim()) {
        flushPara(); flushList();
      } else {
        flushList(); para.push(line.trim());
      }
    }
    if (code !== null) flushCode(); // an unclosed fence still shows its text
    flushPara(); flushList();
    return out.join("");
  }

  // ----- view -----

  const findNote = (files, slug) => files.findIndex((f) => f.slug === slug || f.name === slug);
  const chevron = (open) => `<span class="chev" aria-hidden="true" style="transform:rotate(${open ? 90 : 0}deg)"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg></span>`;
  const instrLabel = (path) => (/\.claude[\\/]CLAUDE\.md$/i.test(path) ? ".claude/CLAUDE.md" : "CLAUDE.md");

  function noteCard(f, i, files) {
    const open = state.open.has(i);
    const known = TYPES.includes(f.type) ? f.type : "other";
    const chip = f.type ? `<span class="mtype t-${known}">${esc(f.type)}</span>` : "";
    const body = open
      ? `<div class="mdetail">${f.body && f.body.trim() ? md(f.body, (s) => findNote(files, s)) : `<p class="note">This note is empty.</p>`}</div>`
      : "";
    return `<section class="mcard" id="mem-${i}">
      <button class="mhead" type="button" data-mem="${i}" aria-expanded="${open}">
        <span class="mname">${esc(f.name)}</span>${chip}${chevron(open)}
        ${f.description ? `<span class="mdesc">${esc(f.description)}</span>` : ""}
        <span class="mwhen">updated ${CZ.ago(f.mtime)}</span>
      </button>${body}<div class="mactions"><button class="btn sm ghost" type="button" data-memedit="${i}">Edit</button><button class="btn sm ghost" type="button" data-memdelete="${i}">Delete</button></div></section>`;
  }

  function instrCard(list) {
    const open = state.instr;
    const files = list.map((c) => `<div class="mfile"><div class="mpath">${esc(instrLabel(c.path))}</div><div class="mdetail">${md(c.text)}</div></div>`).join("");
    return `<section class="mcard">
      <button class="mhead" type="button" data-meminstr aria-expanded="${open}">
        <span class="mname">Project instructions (CLAUDE.md)</span>${chevron(open)}
      </button>${open ? files : ""}</section>`;
  }

  function html(p) {
    ensure(p);
    const d = state.data;
    const folderBtn = d && d.ok && d.dir ? `<button class="btn sm" type="button" data-memfolder>Open memory folder</button>` : "";
    const addBtn = d && d.ok ? `<button class="btn sm primary" type="button" data-memadd><svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-plus"/></svg>Add note</button>` : "";
    const head = `<div class="mem-head"><span class="note">Claude writes these notes as you work. You can add, edit or delete them here.</span><span class="grow"></span>${addBtn}${folderBtn}</div>`;
    if (!d) return `<div class="mem">${head}<p class="note">Loading memory…</p></div>`;
    if (!d.ok) return `<div class="mem">${head}<p class="note">${esc(d.message || "Couldn't read memory.")}</p></div>`;
    const files = d.files || [];
    const instr = (d.claude_md || []).length ? instrCard(d.claude_md) : "";
    const cards = files.map((f, i) => noteCard(f, i, files)).join("");
    const empty = files.length ? "" : `<p class="note">No memory for this project yet. Claude writes notes here as you work in this folder.</p>`;
    return `<div class="mem">${head}${instr}${cards}${empty}</div>`;
  }

  function reset() {
    seq++;
    state.key = null;
    state.data = null;
  }

  $("main").addEventListener("click", (e) => {
    const link = e.target.closest("[data-memlink]");
    if (link) {
      const i = +link.dataset.memlink;
      state.open.add(i);
      CZ.render();
      const card = document.getElementById(`mem-${i}`);
      if (card) card.scrollIntoView({ block: "center" });
      return;
    }
    const card = e.target.closest("[data-mem]");
    if (card) {
      const i = +card.dataset.mem;
      if (state.open.has(i)) state.open.delete(i); else state.open.add(i);
      CZ.render();
      return;
    }
    if (e.target.closest("[data-meminstr]")) { state.instr = !state.instr; CZ.render(); return; }
    if (e.target.closest("[data-memadd]")) { openEditor(null); return; }
    const edit = e.target.closest("[data-memedit]");
    if (edit) { openEditor(state.data.files[+edit.dataset.memedit]); return; }
    const del = e.target.closest("[data-memdelete]");
    if (del) { deleteNote(+del.dataset.memdelete); return; }
    if (e.target.closest("[data-memfolder]")) {
      const p = CZ.getData().projects.find((x) => x.key === state.key);
      if (p) CZ.run(api.folder(p));
    }
  });

  $("note-save").addEventListener("click", saveNote);
  $("note-cancel").addEventListener("click", () => $("notedlg").close());
  $("notedlg").addEventListener("close", () => { editing = null; });

  CZ.memory = { html, reset, md };
})();
