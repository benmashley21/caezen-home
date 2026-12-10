/* Move project: the confirmation shown before a project moves inside another. It lists every change in plain
   words, blocks the move while anything is in the way, and runs it with a spinner. Opened by projects.js on Save. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const dlg = $("mvdlg");
  const fail = (message) => ({ ok: false, message });

  // In preview there is no folder to move, so the dialog says so and Move stays off.
  // parent is null when gathering: the project stays put and its sub-project folders move inside it.
  const api = {
    plan: (key, parent) => !CZ.isApp() ? Promise.resolve(fail("Moving folders needs the app window."))
      : parent === null ? window.pywebview.api.plan_gather(key) : window.pywebview.api.plan_move(key, parent),
    apply: (key, parent, stopChats) => !CZ.isApp() ? Promise.resolve(fail("Moving folders needs the app window."))
      : parent === null ? window.pywebview.api.apply_gather(key, stopChats) : window.pywebview.api.apply_move(key, parent, stopChats),
  };

  let current = null; // {key, parent, resolve, done} while the dialog is open
  let busy = false;   // a move is running: Escape and Cancel do nothing until it has finished
  let interrupted = []; // moves that were still running when the app last stopped, until dismissed

  const nameOf = (key) => (CZ.getData().projects.find((p) => p.key === key) || {}).name || key;

  function finish(result) {
    if (!current) return;
    const c = current;
    current = null;
    c.done = true;
    c.resolve(result);
    if (dlg.open) dlg.close();
  }

  // The "stop the chats" checkbox: offered only when running chats are the sole blocker. Ticked, each chat
  // becomes a step, its blocker goes, and Move stops those chats before the folders move.
  const stopping = () => !$("mv-stop").hidden && $("mv-stop-check").checked;

  function showPlan(plan) {
    if (current) current.plan = plan;
    if (current && current.parent === null && (plan.targets || []).length) {  // say where the folders will go
      const name = nameOf(current.key);
      $("mv-intro").textContent = `Move the folders of ${name}'s sub-projects into ${plan.targets.join(", ")}. ${name} stays where it is. Nothing changes until you press Move.`;
    }
    const stoppable = plan.stoppable || [];
    const offer = stoppable.length > 0 && !!plan.stop_only;
    const stop = offer && stopping();
    const steps = (plan.steps || []).map((s) => `<li>${esc(s.detail)}</li>`);
    if (stop) steps.unshift(...stoppable.map((s) => `<li>${esc(`Stop “${s.title}”`)}</li>`));
    $("mv-steps").innerHTML = steps.join("");
    const blockers = stop ? [] : (plan.blockers || []);
    $("mv-blockers").innerHTML = blockers.map((b) => `<li>${esc(b)}</li>`).join("");
    $("mv-blockers").hidden = blockers.length === 0;
    $("mv-stop").hidden = !offer;
    if (offer) {
      const n = stoppable.length;
      $("mv-stop-text").textContent = `Stop the ${n} chat${n === 1 ? "" : "s"} running here first`;
      $("mv-stop-list").innerHTML = stoppable.map((s) => `<li>${esc(s.title)}</li>`).join("");
    }
    const warnings = plan.warnings || [];
    $("mv-warnings").textContent = warnings.join(" ");
    $("mv-warnings").hidden = warnings.length === 0;
    $("mv-go").disabled = !(plan.ok || stop);
  }

  async function replan() {
    const c = current;
    const plan = await api.plan(c.key, c.parent);
    if (current !== c) return; // closed or replaced while the plan was being made
    if (!plan || plan.message) {
      $("mv-steps").innerHTML = "";
      $("mv-blockers").hidden = true;
      $("mv-warnings").hidden = true;
      $("mv-err").textContent = (plan && plan.message) || "Couldn't plan the move.";
      $("mv-err").hidden = false;
      $("mv-go").disabled = true;
      return;
    }
    showPlan(plan);
  }

  async function go() {
    if (!current) return;
    const c = current;
    $("mv-err").hidden = true;
    $("mv-go").disabled = true;
    $("mv-cancel").disabled = true;
    $("mv-go").innerHTML = `<span class="spin" aria-hidden="true"></span>Moving…`;
    busy = true;
    let r;
    try {
      r = await api.apply(c.key, c.parent, stopping());
    } finally {
      busy = false;
    }
    if (current !== c) return;
    $("mv-go").textContent = "Move";
    $("mv-cancel").disabled = false;
    if (r && r.ok) {
      CZ.setData(r.data);
      CZ.render();
      CZ.toast([r.message, ...(r.warnings || [])].join(" "));
      finish({ ok: true, message: r.message });
      return;
    }
    // Nothing is left half-moved: the server put back what it had changed. Show why, then plan again.
    $("mv-err").textContent = (r && r.message) || "The move did not happen.";
    $("mv-err").hidden = false;
    replan();
  }

  // Opens the confirmation for moving key inside parent ("" for top level). Resolves {ok, message} when the move
  // happened, or {ok: false} when it was cancelled.
  const open = (key, parent) => new Promise((resolve) => {
    if (current) current.resolve({ ok: false });
    current = { key, parent, resolve, done: false };
    const name = nameOf(key);
    $("mv-intro").textContent = parent === null
      ? `Move the folders of ${name}'s sub-projects to where they belong under ${name}. ${name} stays where it is. Nothing changes until you press Move.`
      : parent
        ? `Put ${name} inside ${nameOf(parent)}. Nothing changes until you press Move.`
        : `Move ${name} to the top level. Nothing changes until you press Move.`;
    $("mv-steps").innerHTML = "";
    $("mv-blockers").hidden = true;
    $("mv-warnings").hidden = true;
    $("mv-stop").hidden = true;
    $("mv-stop-check").checked = false;
    $("mv-err").hidden = true;
    $("mv-go").disabled = true;
    $("mv-go").textContent = "Move";
    $("mv-cancel").disabled = false;
    if (!dlg.open) dlg.showModal();
    replan();
  });
  CZ.moveProject = open;
  CZ.gatherProject = (key) => open(key, null);

  // ----- an interrupted move from an earlier run: a banner until the user dismisses it -----

  function interruptedText(m) {
    const steps = (m.steps || []).map((s) => s.detail).filter(Boolean);
    return `Caezen Home stopped part-way through ${m.gather ? "gathering the sub-project folders of" : "moving"} ${nameOf(m.key)}, and nothing was put back automatically. ` +
      `Your originals are in ${m.folder}. Open manifest.json there: it lists each step in order` +
      (steps.length ? ` (${steps.join("; ")})` : "") +
      `. Check the folders it names, move any that were moved back by hand, then press Dismiss.`;
  }

  function showInterrupted() {
    const host = $("interrupted");
    host.innerHTML = interrupted.map((m, i) => `<div class="banner" style="--c:var(--bad)">
      <span>${esc(interruptedText(m))}</span><span class="grow"></span>
      <button class="btn sm" type="button" data-dismiss="${i}">Dismiss</button></div>`).join("");
    host.hidden = interrupted.length === 0;
  }

  async function dismissInterrupted(i) {
    const m = interrupted[i];
    if (!m) return;
    const r = await window.pywebview.api.dismiss_interrupted_move(m.folder);
    if (r && r.ok) {
      interrupted = interrupted.filter((x) => x !== m);
      showInterrupted();
    } else {
      CZ.toast((r && r.message) || "Couldn't dismiss that move.");
    }
  }

  function checkInterrupted() {
    if (!CZ.isApp()) return;
    window.pywebview.api.interrupted_moves().then((r) => {
      interrupted = (r && r.ok && r.data) || [];
      showInterrupted();
    }).catch(() => {});
  }

  $("mv-go").addEventListener("click", go);
  $("mv-stop-check").addEventListener("change", () => { if (current && current.plan) showPlan(current.plan); });
  $("mv-cancel").addEventListener("click", () => finish({ ok: false }));
  dlg.addEventListener("cancel", (e) => { if (busy) e.preventDefault(); }); // Escape does nothing mid-move
  dlg.addEventListener("close", () => finish({ ok: false })); // Escape closes it the same as Cancel
  $("interrupted").addEventListener("click", (e) => {
    const b = e.target.closest("[data-dismiss]");
    if (b) dismissInterrupted(Number(b.dataset.dismiss));
  });
  if (CZ.isApp()) checkInterrupted();
  else window.addEventListener("pywebviewready", checkInterrupted);
})();
