/* Memory tab on a project page: Claude Code's notes for the project, read-only, plus its CLAUDE.md.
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
  const chevron = (open) => `<span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span>`;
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
      </button>${body}</section>`;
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
    const head = `<div class="mem-head"><span class="note">Read-only. Claude writes these notes as you work in this folder.</span><span class="grow"></span>${folderBtn}</div>`;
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
    if (e.target.closest("[data-memfolder]")) {
      const p = CZ.getData().projects.find((x) => x.key === state.key);
      if (p) CZ.run(api.folder(p));
    }
  });

  CZ.memory = { html, reset, md };
})();
