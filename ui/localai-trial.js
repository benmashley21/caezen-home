/* What the wizard's test step shows once the tests have run: one row per job with its model, speeds, where it ran, a
   verdict in words, advice with buttons when it was slow, and Keep / Remove. The app does the measuring and the judging
   (caezen_local_testall, caezen_local_advice); this file only draws what it says, and every string is escaped. Sample
   replies are filled in afterwards as text by the wizard (see samples). The buttons are handled by localai-wizard.js.
   W is the wizard's state; ctx supplies its helpers: label(task), progress(), canDelete(model), variant. */
(() => {
  const { esc, $ } = window.CZ;
  const LOAD_NOTE = 2;   // seconds: show the load time only when it was longer than this ...
  const LOAD_LONG = 30;  // ... and up to this; beyond it the advice says so instead, so it is never said twice
  const GB = 1024 ** 3;

  const speed = (label, v, approx) => (v == null ? "" : `${label}: ${approx ? "about " : ""}${esc(v)} tokens/s`);
  const speeds = (t) => [speed("Writing", t.writing_tokens_per_second, t.approximate), speed("Reading", t.reading_tokens_per_second, t.approximate && t.writing_tokens_per_second == null)].filter(Boolean).join(" · ");
  const slow = (t) => !!t.verdict && (t.verdict.level === "slow" || t.verdict.level === "too_slow");
  const loadLine = (t) => (t.load_seconds != null && t.load_seconds > LOAD_NOTE && t.load_seconds <= LOAD_LONG ? `Loading the model took ${esc(t.load_seconds)} s (only the first time after it has been idle).` : "");

  const installedHas = (W, model) => ((W.detect && W.detect.models_installed) || []).some((m) => m === model || m === model + ":latest" || m + ":latest" === model);

  // One advice action as a button: "use" a model already installed for the job it was advised for, or "download" it first.
  function button(a, W, ctx, task) {
    const job = a.task || task;
    const use = a.kind === "use" || installedHas(W, a.model);
    return `<button class="btn sm" type="button" data-lai-act="${use ? "advice-use" : "advice-download"}" data-lai-model="${esc(a.model)}" data-lai-task="${esc(job)}"${W.busy ? " disabled" : ""}>${use ? `Use ${esc(a.model)} for ${esc(ctx.label(job))}` : `Download ${esc(a.model)}`}</button>`;
  }

  // The end of a row: Keep and Remove, or what was decided, and the offer to delete a model nothing uses any more.
  function decision(r, W, ctx) {
    const task = r.task;
    if (W.switched[task]) return `<p class="shelp" role="status">Now using ${esc(W.switched[task])} for ${esc(ctx.label(task))}. Press Test again to see the difference.</p>`;
    if (W.kept[task] === "kept") return `<p class="shelp" role="status">Kept.</p>`;
    if (W.kept[task] !== "removed") {
      const off = W.busy ? " disabled" : "";
      return `<div class="slai-line"><button class="btn sm" type="button" data-lai-act="job-keep" data-lai-task="${esc(task)}"${off}>Keep</button>
        <button class="btn sm" type="button" data-lai-act="job-remove" data-lai-task="${esc(task)}"${off || (ctx.variant ? " disabled" : "")}>Remove</button>
        ${ctx.variant ? `<span class="shelp">Changing jobs isn't available in this window.</span>` : ""}</div>`;
    }
    const m = W.removed[task] || r.model, note = W.delNote[m];
    let offer = "";
    if (ctx.canDelete(m)) {
      const free = r.size_bytes ? ` (frees ${(r.size_bytes / GB).toFixed(1)} GB)` : "";
      offer = W.confirmDel === m
        ? `<span class="slai-confirm" role="group" aria-label="Confirm deleting ${esc(m)}"><b>Are you sure?</b> <button class="btn sm" type="button" data-lai-act="del-yes" data-lai-model="${esc(m)}" data-lai-task="${esc(task)}">Delete</button> <button class="btn sm" type="button" data-lai-act="del-no" data-lai-task="${esc(task)}">Cancel</button></span>`
        : `<button class="btn sm" type="button" data-lai-act="del-ask" data-lai-model="${esc(m)}" data-lai-task="${esc(task)}"${W.busy ? " disabled" : ""}>Also delete ${esc(m)} from this computer${esc(free)}</button>`;
    } else if (ctx.otherComputer && installedHas(W, m)) offer = `<span class="shelp">To free the space, delete ${esc(m)} on that computer.</span>`;
    return `<p class="shelp" role="status">Removed from this job.</p>${offer ? `<div class="slai-line">${offer}</div>` : ""}${note ? `<p class="shelp ${note.err ? "serr" : ""}" role="${note.err ? "alert" : "status"}">${esc(note.text)}</p>` : ""}`;
  }

  const norm = (m) => (m || "").replace(/:latest$/, "");

  function row(r, W, ctx, earlier) {
    const head = `<h5 id="lai-job-h-${esc(r.task)}" tabindex="-1">${esc(ctx.label(r.task))}: ${esc(r.model)}</h5>`;
    if (W.kept[r.task] === "removed") return `<li class="slai-job">${head}${decision(r, W, ctx)}</li>`;
    if (!r.ok) return `<li class="slai-job">${head}<p class="slai-bad" role="alert">The test failed: ${esc(r.error || "no reason given")}</p></li>`;
    const v = r.verdict || { level: "unknown", word: "Not measured", reason: "" };
    const items = (r.advice || []).map((a) => `<li>${esc(a.text)}${a.action ? " " + button(a.action, W, ctx, r.task) : ""}</li>`).join("");
    const verdict = `<p class="slai-verdict slai-v-${esc(v.level)}" role="status"><b>${esc(v.word)}</b>. ${slow(r) ? "" : "It works. "}${esc(v.reason)}</p>`;
    if (earlier) return `<li class="slai-job">${head}<p class="shelp">Same model as ${esc(ctx.label(earlier.task))}, tested once: see above for the speeds.</p>${verdict}${decision(r, W, ctx)}</li>`;
    return `<li class="slai-job">${head}
      ${verdict}
      <p class="shelp">${speeds(r) || "The speed could not be measured."}${r.approximate ? " (approximate: includes reading time)" : ""} · ${esc(r.placement || "Not reported by this engine")}</p>
      ${loadLine(r) ? `<p class="shelp">${loadLine(r)}</p>` : ""}${items ? `<ul class="slai-advice" aria-label="Advice for ${esc(ctx.label(r.task))}">${items}</ul>` : ""}
      ${r.task === "search" ? "" : `<pre class="slai-sample" id="lai-sample-${esc(r.task)}" tabindex="0" aria-label="Sample reply from ${esc(r.model)}"></pre>`}
      ${decision(r, W, ctx)}</li>`;
  }

  // Everything under the test step's button: progress while it runs, then the rows.
  function rows(W, ctx) {
    const p = ctx.progress();
    const run = W.busy === "test" ? `<div class="slai-bar"><span id="lai-test-prog" role="status">${esc(p)}</span> <button class="btn sm" type="button" data-lai-act="cancel-pull">Cancel</button></div>` : "";
    const t = W.tests;
    const err = t && t.error ? `<p class="${t.cancelled ? "shelp" : "slai-bad"}" role="${t.cancelled ? "status" : "alert"}">${esc(t.error)}</p>` : "";
    const list = t && t.rows.length ? `<ul class="slai-jobs">${t.rows.map((r, i) => row(r, W, ctx, t.rows.slice(0, i).find((e) => e.ok && norm(e.model) === norm(r.model)))).join("")}</ul>` : "";
    const running = W.busy === "pull" ? `<div class="slai-bar"><progress id="lai-prog" max="100" value="${ctx.pct}" aria-label="Download progress"></progress> <span id="lai-prog-t">${esc(ctx.pullText)}</span> <button class="btn sm" type="button" data-lai-act="cancel-pull">Cancel</button></div>` : "";
    const note = W.pull.note ? `<p class="shelp ${W.pull.noteErr ? "serr" : ""}" role="${W.pull.noteErr ? "alert" : "status"}">${esc(W.pull.note)}</p>` : "";
    return run + err + list + running + note;
  }

  // Sample replies are model output: put in as text, never as HTML.
  function samples(W) {
    ((W.tests && W.tests.rows) || []).forEach((r) => { const el = r.ok && r.task !== "search" ? $("lai-sample-" + r.task) : null; if (el) el.textContent = r.reply; });
  }

  // One line per job for the summary.
  function summary(W, ctx) {
    const lines = [];
    const rowsByTask = Object.fromEntries(((W.tests && W.tests.rows) || []).map((r) => [r.task, r]));
    for (const [task, label] of ctx.tasks) {
      const r = rowsByTask[task], gone = W.removed[task];
      if (!r && !gone) continue;
      const fate = W.kept[task] === "removed" ? (W.deleted[gone] ? "Removed; model deleted" : "Removed") : W.kept[task] === "kept" ? "Kept" : W.switched[task] ? "Switched to " + W.switched[task] : "Not decided";
      const said = !r ? "" : !r.ok ? `Failed: ${esc(r.error || "no reason given")}.` : `${slow(r) ? "" : "Worked: "}${esc(r.verdict ? r.verdict.word : "Not measured")} (${esc(speeds(r) || "speed not measured")}; ${esc(r.placement || "Not reported by this engine")}).`;
      lines.push(`<li><b>${esc(label)}</b> ${esc((r && r.model) || gone)}: ${said} ${fate}.</li>`);
    }
    return lines;
  }

  window.CZ.localaiTrial = { rows, samples, summary };
})();
