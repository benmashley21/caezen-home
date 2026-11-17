/* Per-chat actions: the ⋯ menu on every chat row (Pin, Stop, Archive, Rename, Remove from Claude's ← list, Move), the
   in-page confirm and rename dialogs, and the Archived chats page. In the app these call window.pywebview.api; in the preview
   they change the snapshot in memory. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const PIN_TIP = "Keeps this chat at the top here. To also keep it running while idle, pin it in Claude Code's ← list (ctrl+t).";

  let anchor = null;     // the ⋯ button the menu opened from; Escape gives focus back to it
  // The Archived page is the view "archived", or "archived:<project key>" for one project's archived chats.
  const onArchived = (v) => v === "archived" || v.startsWith("archived:");

  const chatById = (id) => CZ.getData().chats.find((c) => c.id === id);
  const fail = (message) => ({ ok: false, message });

  // Preview only: the snapshot changes in memory and the page re-renders from it.
  function previewChat(c, change, message) {
    Object.assign(c, change);
    return { ok: true, message: `${message} (preview)`, data: CZ.getData() };
  }

  const papi = {
    pin: async (c, pinned) => {
      if (CZ.isApp()) return window.pywebview.api.pin_chat(c.id, pinned);
      if (pinned && c.archived) return fail("This chat is archived. Unarchive it first to pin it.");
      return previewChat(c, { pinned }, `${pinned ? "Pinned" : "Unpinned"} “${c.title}”`);
    },
    archive: async (c, archived) => {
      if (CZ.isApp()) return window.pywebview.api.archive_chat(c.id, archived);
      return previewChat(c, { archived, pinned: archived ? false : c.pinned }, `${archived ? "Archived" : "Unarchived"} “${c.title}”`);
    },
    stop: async (c) => {
      if (CZ.isApp()) return window.pywebview.api.stop_chat(c.id);
      const d = CZ.getData();
      if (!d.live[c.id]) return fail("That chat isn't running in the background, so there's nothing to stop.");
      delete d.live[c.id];
      return previewChat(c, { job: { id: c.job ? c.job.id : "", status: "", state: "done" } },
        `Stopped “${c.title}”. Its conversation is kept — Open resumes it.`);
    },
    rename: async (c, name) => {
      if (CZ.isApp()) return window.pywebview.api.rename_chat(c.id, name);
      const clean = name.trim().replace(/\s+/g, " ");
      if (!clean) return fail("Type a name. Leave it empty in the app to show the chat's own title again.");
      return previewChat(c, { title: clean }, `Renamed to “${clean}”`);
    },
    remove: async (c) => {
      if (CZ.isApp()) return window.pywebview.api.remove_from_list(c.id);
      if (!c.job) return fail("This chat has no background record, so there is nothing to remove from Claude's ← list.");
      return previewChat(c, { job: null },
        `Removed “${c.title}” from Claude's ← list. Its conversation is kept — Open resumes it.`);
    },
  };

  // In-page confirm. Resolves true only when the action button is pressed.
  function confirmAction(title, text, label) {
    const d = $("cdlg");
    $("cdlg-title").textContent = title;
    $("cdlg-text").textContent = text;
    $("cdlg-ok").textContent = label;
    d.returnValue = "";  // a dialog closed with Escape keeps its last returnValue, so clear it first
    return new Promise((resolve) => {
      d.addEventListener("close", () => resolve(d.returnValue === "ok"), { once: true });
      d.showModal();
      $("cdlg-cancel").focus();
    });
  }

  // In-page confirm with one tick box. Resolves {ok, checked}; the box starts as check.checked says.
  function confirmWithCheck(title, text, label, check) {
    const d = $("cdlg");
    const row = $("cdlg-check-row");
    const box = $("cdlg-check");
    $("cdlg-check-text").textContent = check.label;
    box.checked = !!check.checked;
    row.hidden = false;
    $("cdlg-title").textContent = title;
    $("cdlg-text").textContent = text;
    $("cdlg-ok").textContent = label;
    d.returnValue = "";
    return new Promise((resolve) => {
      d.addEventListener("close", () => {
        row.hidden = true;
        resolve({ ok: d.returnValue === "ok", checked: box.checked });
      }, { once: true });
      d.showModal();
      $("cdlg-cancel").focus();
    });
  }

  // Move to a project. In the app, a chat that started somewhere other than the project's folder asks whether its
  // history moves there too (ticked by default for the home folder, a drive root or another profile). Groups, a chat
  // already there, and the preview only assign the project, as before. assignOnly does that assignment.
  async function moveTo(c, p, assignOnly) {
    if (!CZ.isApp() || !p.path) return assignOnly();
    const plan = await window.pywebview.api.plan_relocate_chat(c.id, p.key);
    if (plan.noop) return assignOnly();
    if (plan.stoppable) {  // a running chat holds its folder: offer the same Stop as the chat's menu, then move it again
      const stop = await confirmAction("Stop this chat first?",
        `“${c.title}” is running in the background. Stop it, then move it again.`, "Stop");
      if (stop) CZ.run(papi.stop(c));
      return;
    }
    if (!plan.ok) {
      CZ.toast(`Moved to ${p.name}, but its history stayed where it was: ${plan.message}`);
      return assignOnly();
    }
    const answer = await confirmWithCheck(`Move “${c.title}” to ${p.name}?`,
      `It started in ${plan.from}. Moving its history means its next Open starts in ${p.name}’s folder.`,
      "Move", { label: `Also move the chat into ${p.name}’s folder`, checked: plan.default });
    if (!answer.ok) return;
    if (answer.checked) return CZ.run(window.pywebview.api.relocate_chat(c.id, p.key));
    return assignOnly();
  }

  // In-page rename. Resolves the name typed (empty means the chat's own title), or null when cancelled.
  function askName(c) {
    const d = $("rndlg");
    const input = $("rn-name");
    input.value = c.title;
    d.returnValue = "";
    return new Promise((resolve) => {
      d.addEventListener("close", () => resolve(d.returnValue === "ok" ? input.value : null), { once: true });
      input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); d.close("ok"); } };
      d.showModal();
      input.select();
    });
  }

  // ----- the ⋯ menu -----

  function placeMenu(at) {
    const m = $("menu");
    const r = at.getBoundingClientRect();
    m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 10) + "px";
    m.style.left = Math.max(10, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 10)) + "px";
  }

  // Pin, Stop and Remove appear only when they apply. Stop and Remove ask first.
  function openMenu(btn, c) {
    const m = $("menu");
    if (!m.hidden && anchor === btn) { m.hidden = true; anchor = null; return; }
    const live = !!CZ.getData().live[c.id];
    const items = [];
    if (!c.archived) items.push(["pin", c.pinned ? "Unpin" : "Pin", PIN_TIP]);
    if (live) items.push(["stop", "Stop…", ""]);
    items.push(["archive", c.archived ? "Unarchive" : "Archive", ""]);
    if (c.job && !live) items.push(["remove", "Remove from ← list…", ""]);
    items.push(["rename", "Rename…", ""]);
    items.push(["move", "Move…", ""]);
    anchor = btn;
    m.setAttribute("role", "menu");
    m.innerHTML = `<div class="lbl">${esc(c.title)}</div>` + items.map(([act, label, tip]) =>
      `<button class="ritem" type="button" role="menuitem" data-act="${act}"${tip ? ` title="${esc(tip)}"` : ""}><span class="nm">${esc(label)}</span></button>`).join("");
    m.onclick = (e) => { const b = e.target.closest("[data-act]"); if (b) choose(b.dataset.act, c); };
    m.hidden = false;
    placeMenu(btn);
    const first = m.querySelector("button");
    if (first) first.focus();
  }

  async function choose(act, c) {
    const btn = anchor;
    anchor = null;
    $("menu").hidden = true;
    if (act === "move") return CZ.moveChat(btn, c);
    if (act === "pin") return CZ.run(papi.pin(c, !c.pinned));
    if (act === "archive") return CZ.run(papi.archive(c, !c.archived));
    if (act === "rename") {
      const name = await askName(c);
      if (name !== null) CZ.run(papi.rename(c, name));
      return;
    }
    if (act === "stop") {
      const ok = await confirmAction("Stop this chat?",
        `“${c.title}” stops running in the background. Its conversation is kept — Open resumes it.`, "Stop");
      if (ok) CZ.run(papi.stop(c));
    }
    if (act === "remove") {
      const ok = await confirmAction("Remove from Claude's ← list?",
        `“${c.title}” leaves Claude's ← list. Its conversation is kept — Open resumes it.`, "Remove");
      if (ok) CZ.run(papi.remove(c));
    }
  }

  // ----- the Archived chats page -----

  function archivedPage() {
    const d = CZ.getData();
    const archived = d.chats.filter((c) => c.archived);
    const scope = CZ.getView().startsWith("archived:") ? CZ.getView().slice("archived:".length) : "";
    const only = d.projects.find((p) => p.key === scope);
    const groups = d.projects
      .filter((p) => !only || p.key === only.key)
      .map((p) => ({ p, list: archived.filter((c) => c.project === p.key).sort((a, b) => b.mtime - a.mtime) }))
      .filter((g) => g.list.length);
    const crumbs = `<nav class="crumbs" aria-label="Breadcrumb"><button class="crumb" type="button" data-view="home">Home</button>` +
      (only ? `<span class="sep" aria-hidden="true">›</span><button class="crumb" type="button" data-view="${only.key}">${esc(only.name)}</button>` : "") +
      `<span class="sep" aria-hidden="true">›</span><span class="crumb cur" aria-current="page">Archived chats</span></nav>`;
    const body = groups.length ? groups.map(({ p, list }) => `
      <div class="sect"><h4><span class="dot-s" style="--c:${p.color}"></span>${esc(p.name)}</h4><span class="note">${list.length}</span></div>
      <div class="list">${list.map((c) => `
        <div class="row"><div style="min-width:0"><div class="t" title="${esc(c.title)}">${esc(c.title)}</div><div class="sub">${c.msgs} prompts</div></div>
          <span class="pillcell">${CZ.pill(c)}</span><span class="w">${CZ.ago(c.mtime)}</span>
          <span class="acts"><button class="btn sm" type="button" data-open="${c.id}">Open</button><button class="btn sm primary" type="button" data-chat-unarchive="${c.id}">Unarchive</button>${CZ.moreBtn(c)}</span></div>`).join("")}</div>`).join("")
      : `<p class="note">${only ? `No archived chats in ${esc(only.name)}.` : "No archived chats."} Archive a chat from its ⋯ menu to hide it from the lists.</p>`;
    return `${crumbs}
      <div class="phead"><h2>Archived chats</h2><span class="grow"></span><span class="note">Hidden from Home, counts and project lists. Unarchive to bring one back.</span></div>
      ${body}`;
  }

  // ----- clicks and keys -----

  document.addEventListener("click", (e) => {
    if ($("menu").hidden) anchor = null;  // app.js has already closed the menu on an outside click
    const more = e.target.closest("[data-chatmenu]");
    if (more) { const c = chatById(more.dataset.chatmenu); if (c) openMenu(more, c); return; }
    const back = e.target.closest("[data-chat-unarchive]");
    if (back) { const c = chatById(back.dataset.chatUnarchive); if (c) CZ.run(papi.archive(c, false)); return; }
    const page = e.target.closest("[data-archived-view]");
    if (page) {
      CZ.setView(`archived:${page.dataset.archivedView}`);
      CZ.render();
      $("main").scrollTop = 0;
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && anchor) {  // app.js has hidden the menu; put focus back on its ⋯ button
      const back = anchor;
      anchor = null;
      if (back.isConnected) back.focus();
      return;
    }
    const m = $("menu");
    if (m.hidden || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
    const items = [...m.querySelectorAll("button")];
    if (!items.length) return;
    e.preventDefault();
    const i = items.indexOf(document.activeElement);
    const next = e.key === "ArrowDown" ? (i + 1) % items.length : (i <= 0 ? items.length - 1 : i - 1);
    items[next].focus();
  });

  CZ.chats = { archivedPage, onArchived, openMenu, confirmAction, moveTo };
})();
