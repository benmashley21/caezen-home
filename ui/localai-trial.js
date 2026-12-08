/* What the wizard's test step shows once the test has run: the writing and reading speeds, the model load time, a plain
   verdict, and advice with buttons when it was slow. The app does the measuring and the advising (caezen_local_manage
   trial_run, caezen_local_advice); this file only draws what it says, and every string is escaped. The sample reply is
   filled in afterwards as text by the wizard. The buttons are handled by localai-wizard.js. */
(() => {
  const { esc } = window.CZ;
  const LOAD_NOTE = 2;  // seconds: show the load time only when it was longer than this

  const speed = (label, v, approx) => (v == null ? "" : `${label}: ${approx ? "about " : ""}${esc(v)} tokens/s`);
  const speeds = (t) => [speed("Writing", t.writing_tokens_per_second, t.approximate), speed("Reading", t.reading_tokens_per_second)].filter(Boolean).join(" · ");
  const loadLine = (t) => (t.load_seconds != null && t.load_seconds > LOAD_NOTE ? `Loading the model took ${esc(t.load_seconds)} s (only the first time after it has been idle).` : "");

  // One action as a button: "use" a model already installed for the tested job, or "download" one first.
  function button(a, W, label) {
    const have = ((W.detect && W.detect.models_installed) || []).some((m) => m === a.model || m === a.model + ":latest" || m + ":latest" === a.model);
    const use = a.kind === "use" || have;
    return `<button class="btn sm" type="button" data-lai-act="${use ? "advice-use" : "advice-download"}" data-lai-model="${esc(a.model)}"${W.busy ? " disabled" : ""}>${use ? `Use ${esc(a.model)} for ${esc(label)}` : `Download ${esc(a.model)}`}</button>`;
  }

  // Everything under the test step's button: the result (or the failure), the verdict, the advice and the sample's box.
  function result(t, W, jobLabel, progress) {
    if (!t.ok) return `<p class="slai-bad" role="alert">The test failed: ${esc(t.error || "no reason given")}</p>`;
    const items = (t.advice || []).map((a) => `<li>${esc(a.text)}${a.action ? " " + button(a.action, W, jobLabel) : ""}</li>`).join("");
    const running = W.busy === "pull" ? `<div class="slai-bar"><progress id="lai-prog" max="100" value="${progress.pct}" aria-label="Download progress"></progress> <span id="lai-prog-t">${esc(progress.text)}</span> <button class="btn sm" type="button" data-lai-act="cancel-pull">Cancel</button></div>` : "";
    return `<p class="slai-ok" role="status">It works. ${speeds(t) || "The speed could not be measured."}${t.approximate ? " (approximate: includes reading time)" : ""}. ${esc(t.placement || "Not reported by this engine")}.</p>
      ${t.verdict ? `<p class="slai-verdict" role="status"><b>${esc(t.verdict)}</b></p>` : ""}${loadLine(t) ? `<p class="shelp">${loadLine(t)}</p>` : ""}
      ${items ? `<ul class="slai-advice" aria-label="Advice">${items}</ul>` : ""}${running}${W.pull.note ? `<p class="shelp ${W.pull.noteErr ? "serr" : ""}" role="${W.pull.noteErr ? "alert" : "status"}">${esc(W.pull.note)}</p>` : ""}
      <p class="shelp">A sample of what it said:</p><pre class="slai-sample" id="lai-sample" tabindex="0" aria-label="Sample reply"></pre>`;
  }

  // The one line for the summary.
  function line(t) {
    if (!t.ok) return "Failed: " + esc(t.error || "no reason given");
    const first = (t.advice || [])[0];
    return `Worked. ${speeds(t) || "Speed not measured."}${t.approximate ? " (approximate)" : ""} ${esc(t.verdict || "")} ${esc(t.placement || "Not reported by this engine")}${first ? ". Advice: " + esc(first.text.split(". ")[0].replace(/\.$/, "")) : ""}`;
  }

  window.CZ.localaiTrial = { result, line };
})();
