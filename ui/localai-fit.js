/* The "what can this computer run" parts of the Local AI setup wizard: the "This computer" card, the rating badges
   (Fast, Works slower, Too big, Unknown) and, for another computer, the two choices that stand in for a reading. The
   app does the reading and the rating (local_ai_hardware); this file only draws what it says. Every string that came
   from the machine (graphics card names come from the registry) goes through esc() as text. Ratings are estimates.
   Only the wizard loads this; opening Settings never does. */
(() => {
  const CZ = window.CZ;
  const { esc } = CZ;
  const GPU_LABEL = [["unknown", "Don't know"], ["none", "None (processor only)"], ["4", "4 GB"], ["6", "6 GB"], ["8", "8 GB"], ["12", "12 GB"], ["16", "16 GB"], ["24", "24 GB or more"]];
  const RAM_LABEL = [["unknown", "Don't know"], ["8", "8 GB"], ["16", "16 GB"], ["32", "32 GB"], ["64", "64 GB or more"]];
  let F = { data: null, choice: { gpu: "unknown", ram: "unknown" }, failed: "" };

  const gb = (b) => { const v = b / 1024 ** 3; return (v >= 10 || Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1)) + " GB"; };
  const reset = () => { F = { data: null, choice: { gpu: "unknown", ram: "unknown" }, failed: "" }; };

  async function load() {
    const r = await CZ.localai.safe("local_ai_hardware", F.choice);
    if (r.ok) { F.data = r; F.failed = ""; } else F.failed = r.message || "Couldn't check this computer.";
    return r;
  }

  const fitOf = (name, installed) => (F.data && F.data.fits ? (installed ? F.data.fits.installed : F.data.fits.suggestions)[name] : null) || null;
  const badge = (f) => (f ? `<span class="slai-badge slai-fit-${esc(f.rating)}">${esc(f.label)}</span>` : "");
  const withHint = (f) => (f ? `${badge(f)} <span class="shelp">${esc(f.hint)}</span>` : "");

  function gpuLine(g) {
    const name = esc(g.name);
    if (g.vram_known === false && !g.integrated) return `${name}: its memory could not be read`;
    if (g.unified) return `${name}: shares the computer's memory, so the graphics can use most of it`;
    if (g.integrated) return `${name}: built-in graphics (shares memory), so models run on the processor`;
    return `${name}: ${gb(g.vram)} of its own memory`;
  }

  function select(id, label, key, labels) {
    const opts = labels.map(([v, t]) => `<option value="${esc(v)}"${String(F.choice[key]) === v ? " selected" : ""}>${esc(t)}</option>`).join("");
    return `<div class="slai-pick"><label for="${id}">${label}</label><select id="${id}" data-lai-fit="${key}">${opts}</select></div>`;
  }

  // The card (this computer) or the two choices (another computer), shown at the top of the Models step.
  function card(busy) {
    const d = F.data;
    if (!d) return F.failed ? `<p class="slai-bad" role="alert">${esc(F.failed)}</p>` : `<p class="shelp" role="status">${busy ? "Checking this computer…" : ""}</p>`;
    if (d.remote) {
      return `<div class="slai-hw" role="group" aria-labelledby="lai-hw-h"><h5 id="lai-hw-h">Another computer</h5><p class="shelp">${esc(d.note)}</p>
        <div class="slai-picks">${select("lai-hw-gpu", "Its graphics card memory", "gpu", GPU_LABEL)}${select("lai-hw-ram", "Its memory (RAM)", "ram", RAM_LABEL)}</div></div>`;
    }
    const h = d.hardware || {};
    const row = (k, v) => `<div class="slai-r"><dt>${k}</dt><dd>${v}</dd></div>`;
    const gpus = (h.gpus || []).length ? h.gpus.map((g) => `<div>${gpuLine(g)}</div>`).join("") : "No graphics card found";
    const ram = h.ram_total ? `${gb(h.ram_total)}${h.ram_available ? ` (${gb(h.ram_available)} free now)` : ""}` : "Couldn't read it";
    const notes = (h.notes || []).map((n) => `<p class="shelp">${esc(n)}</p>`).join("");
    return `<div class="slai-hw" role="group" aria-labelledby="lai-hw-h"><h5 id="lai-hw-h">This computer</h5>
      <dl class="slai-dl slai-hwl">${row("Memory (RAM)", ram)}${row("Graphics", gpus)}${row("Free disk for models", h.disk_free == null ? "Couldn't read it" : gb(h.disk_free))}</dl>${notes}
      <p class="shelp">The ratings below are estimates from these figures; real speed depends on the model and what else is running.</p></div>`;
  }

  // What goes beside an installed model, and beside a download suggestion.
  const installed = (name) => withHint(fitOf(name, true));
  function suggestion(model) {
    const f = fitOf(model, false);
    if (!f) return "";
    return `${f.bytes ? ` <span class="shelp">(about ${gb(f.bytes)}, approximate)</span>` : ""} ${withHint(f)}${f.disk ? ` <span class="slai-bad slai-disk" role="note">${esc(f.disk)}</span>` : ""}`;
  }
  const optionText = (name) => { const f = fitOf(name, true); return f ? ` (${f.label})` : ""; };

  document.getElementById("main").addEventListener("change", async (e) => {
    const k = e.target.dataset && e.target.dataset.laiFit;
    if (!k || !F.data) return;
    F.choice[k] = e.target.value;
    await load();
    CZ.localai.paint();
    const again = document.getElementById(k === "gpu" ? "lai-hw-gpu" : "lai-hw-ram");
    if (again) again.focus({ preventScroll: true });
  });

  CZ.localaiFit = { choice: () => F.choice, load, reset, card, badge, installed, suggestion, optionText, fitOf };
})();
