/* Caezen Home quick task box: an inline "Describe a task to start in <project>" line on a project page and a
   "＋ Task" toggle on project tiles. Starting one runs claude --bg in the project folder (caezen_app_tasks). */
const CZTasks = (() => {
  const isApp = () => !!(window.pywebview && window.pywebview.api);
  const call = (name, ...args) => (isApp() ? window.pywebview.api[name](...args)
    : Promise.resolve({ ok: true, message: "Started a task (preview: the app starts it)" }));

  // The box for a project, or "" for a group (a group has no folder to start a task in). hidden starts it folded.
  function formHtml(p, hidden = false) {
    if (p.is_group || !p.path) return "";
    const name = CZ.esc(p.name);
    return `<form class="taskbox" data-task-form="${CZ.esc(p.key)}" autocomplete="off"${hidden ? " hidden" : ""}>
      <input class="inp" name="task" type="text" maxlength="4000" placeholder="Describe a task to start in ${name}…" aria-label="Describe a task to start in ${name}" aria-describedby="tw-${CZ.esc(p.key)}">
      <span class="note taskwarn" id="tw-${CZ.esc(p.key)}" data-task-warn></span>
      <button class="btn sm primary" type="submit">Start</button></form>`;
  }

  // A reminder beside the box when new chats and tasks run with Bypass permissions or Ultracode (from the settings).
  async function fillWarnings() {
    const spans = [...document.querySelectorAll("[data-task-warn]:not([data-ready])")];
    if (!spans.length) return;
    spans.forEach((s) => { s.dataset.ready = "1"; });
    const text = await CZNewChatOptions.taskNote();
    spans.forEach((s) => { s.textContent = text; });
  }
  new MutationObserver(fillWarnings).observe(document.body, { childList: true, subtree: true });

  document.addEventListener("click", (e) => {
    const toggle = e.target.closest("[data-task-toggle]");
    if (!toggle) return;
    const form = document.querySelector(`[data-task-form="${CSS.escape(toggle.dataset.taskToggle)}"]`);
    if (!form) return;
    form.hidden = !form.hidden;
    if (!form.hidden) form.querySelector("input").focus();
  });

  document.addEventListener("submit", (e) => {
    const form = e.target.closest && e.target.closest("[data-task-form]");
    if (!form) return;
    e.preventDefault();
    const input = form.querySelector("input");
    const text = input.value.trim();
    if (!text) { CZ.toast("Type a task first."); return; }
    const button = form.querySelector("button");
    button.disabled = true;
    call("quick_task", form.dataset.taskForm, text)
      .then((r) => CZ.run(Promise.resolve(r)))
      .finally(() => { button.disabled = false; });
  });

  return { formHtml };
})();
