/* Move project: the confirmation shown before a project moves inside another. It lists every change in plain
   words, blocks the move while anything is in the way, and runs it with a spinner. Opened by projects.js on Save. */
(() => {
  const CZ = window.CZ;
  const $ = CZ.$;
  const esc = CZ.esc;
  const dlg = $("mvdlg");
  const fail = (message) => ({ ok: false, message });

  // In preview there is no folder to move, so the dialog says so and Move stays off.
  const api = {
    plan: (key, parent) => CZ.isApp()
      ? window.pywebview.api.plan_move(key, parent)
      : Promise.resolve(fail("Moving folders needs the app window.")),
    apply: (key, parent) => CZ.isApp()
      ? window.pywebview.api.apply_move(key, parent)
      : Promise.resolve(fail("Moving folders needs the app window.")),
  };

  let current = null; // {key, parent, resolve, done} while the dialog is open

  const nameOf = (key) => (CZ.getData().projects.find((p) => p.key === key) || {}).name || key;

  function finish(result) {
    if (!current) return;
    const c = current;
    current = null;
    c.done = true;
    c.resolve(result);
    if (dlg.open) dlg.close();
  }

  function showPlan(plan) {
    const blockers = plan.blockers || [];
    $("mv-steps").innerHTML = (plan.steps || []).map((s) => `<li>${esc(s.detail)}</li>`).join("");
    $("mv-blockers").innerHTML = blockers.map((b) => `<li>${esc(b)}</li>`).join("");
    $("mv-blockers").hidden = blockers.length === 0;
    const warnings = plan.warnings || [];
    $("mv-warnings").textContent = warnings.join(" ");
    $("mv-warnings").hidden = warnings.length === 0;
    $("mv-go").disabled = !plan.ok;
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
    const r = await api.apply(c.key, c.parent);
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
  CZ.moveProject = (key, parent) => new Promise((resolve) => {
    if (current) current.resolve({ ok: false });
    current = { key, parent, resolve, done: false };
    const name = nameOf(key);
    $("mv-intro").textContent = parent
      ? `Put ${name} inside ${nameOf(parent)}. Nothing changes until you press Move.`
      : `Move ${name} to the top level. Nothing changes until you press Move.`;
    $("mv-steps").innerHTML = "";
    $("mv-blockers").hidden = true;
    $("mv-warnings").hidden = true;
    $("mv-err").hidden = true;
    $("mv-go").disabled = true;
    $("mv-go").textContent = "Move";
    $("mv-cancel").disabled = false;
    if (!dlg.open) dlg.showModal();
    replan();
  });

  $("mv-go").addEventListener("click", go);
  $("mv-cancel").addEventListener("click", () => finish({ ok: false }));
  dlg.addEventListener("close", () => finish({ ok: false })); // Escape closes it the same as Cancel
})();
