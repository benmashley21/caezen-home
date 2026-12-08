/* The Local AI bridge as the preview (index.html opened without the app) and the browser tests see it: the same method
   names and answers as caezen_app_local_ai.py, kept in memory, every job finishing at once. CAEZEN_SNAPSHOT.local_ai
   can set what the pretend server has: {found, installed, windows, fail, hw}. hw picks the pretend computer:
   "cpu_only" (8 GB, built-in graphics), "small_gpu" (the default: 16 GB, a 4 GB card, little free disk) or "big_gpu"
   (64 GB, a 24 GB card); set installed: ["qwen3:14b", "llama3.3:70b", ...] to see every badge. Nothing here touches a network. */
(() => {
  const opts = () => (window.CAEZEN_SNAPSHOT || {}).local_ai || {};
  const TASKS = ["summarise", "extract", "classify", "draft", "search"];
  const MODEL = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$/;
  const S = { ok: true, message: "", mode: "off", engine: "ollama", url: "", address: "", default_url: "http://127.0.0.1:11434",
    models: Object.fromEntries(TASKS.map((t) => [t, ""])), problem: "", registered: null, token_saved: false, windows: true,
    install_link: "ollama.com/download",
    suggestions: [{ size: "Small (about 3 GB)", model: "qwen3:4b", for: "quick jobs" }, { size: "Medium (about 5 GB)", model: "qwen3:8b", for: "better summaries and extraction" },
      { size: "Large (about 9 GB)", model: "qwen3:14b", for: "harder reading, on a strong computer" },
      { size: "Embeddings (under 1 GB)", model: "nomic-embed-text", for: "searching your notes" }] };
  // A mirror of caezen_local_fit.py (the real app does the rating): same constants, same rule.
  const GB = 1024 ** 3;
  const APPROX = { "qwen3:4b": 2.6, "qwen3:8b": 5.2, "qwen3:14b": 9.3, "llama3.2:3b": 2.0, "nomic-embed-text": 0.3 };
  const SIZES = { ...APPROX, "nomic-embed-text:latest": 0.3, "llama3.3:70b": 43, "qwen3:1.7b": 1.4 };
  const LABEL = { fast: "Fast", slow: "Works, slower", too_big: "Too big", unknown: "Unknown" };
  const HW = {
    cpu_only: { ram: 8, disk: 120, gpus: [{ name: "Intel(R) UHD Graphics <i>preview</i>", vram: 0.5 * GB, integrated: true }] },
    small_gpu: { ram: 16, disk: 6, gpus: [{ name: "Invented GTX 1000 <b>4 GB</b>", vram: 4 * GB, integrated: false }] },
    big_gpu: { ram: 64, disk: 500, gpus: [{ name: "Invented RTX 9000", vram: 24 * GB, integrated: false }] },
  };
  const GPU_GB = { unknown: null, none: 0 };
  const rate = (bytes, hw) => {
    if (!bytes || !hw) return "unknown";
    const need = bytes * 1.2 + 0.75 * GB, vram = Math.max(0, ...hw.gpus.filter((g) => !g.integrated).map((g) => g.vram));
    if (vram && need <= vram) return "fast";
    if (hw.ram == null) return "unknown";
    if (need <= hw.ram - 4 * GB) return "slow";
    return hw.gpuUnsure ? "unknown" : "too_big";
  };
  const HINT = { fast: "Fits in the graphics card's memory, so it should answer quickly.", slow: "Fits in memory but runs on the processor, so answers take longer.",
    too_big: "More than this computer can hold comfortably; it may crawl or fail.", unknown: "Not enough is known to say." };
  const fitOf = (bytes, hw) => { const r = rate(bytes, hw); return { rating: r, label: LABEL[r], hint: HINT[r], bytes: bytes || 0 }; };
  let choice = { gpu: "unknown", ram: "unknown" };
  let job = null, seq = 0, found = null, installed = null;

  const state = () => ({ ...S, windows: opts().windows !== false, variant_reason: opts().variant ? "Set by the main Caezen Home window." : "", models: { ...S.models }, address: S.url || (S.mode === "this" ? S.default_url : "") });
  const start = (kind, result) => { seq += 1; job = { id: seq, kind, state: "done", progress: {}, result }; return { ok: true, message: "", job: seq }; };
  const names = () => installed || opts().installed || ["qwen3:8b", "nomic-embed-text:latest"];
  const here = () => (found === null ? opts().found !== false : found);

  const PV = {
    local_ai_state: () => state(),
    local_ai_save: (values) => {
      for (const [k, v] of Object.entries(values)) {
        if (k === "local_ai_mode" && !["off", "this", "other"].includes(v)) return { ok: false, message: "That isn't a valid value for Local AI." };
        if (k === "local_ai_engine" && !["ollama", "openai"].includes(v)) return { ok: false, message: "That isn't a valid value for Model server." };
        if (k === "local_ai_url" && v && !/^https?:\/\/[^\s@]+$/.test(v.trim())) return { ok: false, key: k, message: "The address must start with http:// or https:// and name a computer." };
        if (k === "local_ai_url" && /^http:\/\/(?!(127\.|10\.|192\.168\.|100\.6|localhost))/.test(v.trim())) return { ok: false, key: k, message: "That address is not on this computer or a private network, so it must use https://." };
        if (k.startsWith("local_ai_model_") && v && !MODEL.test(v.trim())) return { ok: false, key: k, message: "A model name can use letters, digits and . : _ / - only (up to 100 characters), and starts with a letter or digit." };
      }
      if ((values.local_ai_mode || S.mode) === "other" && !(("local_ai_url" in values ? values.local_ai_url : S.url) || "").trim()) return { ok: false, key: "local_ai_url", message: "Type the address of the other computer." };
      for (const [k, v] of Object.entries(values)) {
        const key = k.slice("local_ai_".length);
        if (key.startsWith("model_")) S.models[key.slice(6)] = v.trim(); else S[key] = v.trim();
      }
      return { ...state(), message: "Saved" };
    },
    local_ai_hardware: (c) => {
      const remote = S.mode === "other";
      let hw, hardware = null;
      if (remote) {
        choice = { ...choice, ...(c || {}) };
        const ram = choice.ram === "unknown" ? null : Number(choice.ram) * GB, gpu = choice.gpu in GPU_GB ? GPU_GB[choice.gpu] : Number(choice.gpu);
        hw = { ram, disk: null, gpuUnsure: gpu === null, gpus: gpu ? [{ name: "Graphics card", vram: gpu * GB, integrated: false }] : [] };
      } else {
        const p = HW[opts().hw] || HW.small_gpu;
        hw = { ram: p.ram * GB, disk: p.disk * GB, gpus: p.gpus };
        hardware = { os: "Windows", ram_total: p.ram * GB, ram_available: p.ram * GB * 0.4, disk_free: p.disk * GB, notes: opts().hw === "cpu_only" ? ["Couldn't read the memory of a second adapter."] : [],
          gpus: p.gpus.map((g) => ({ ...g, unified: false, vram_known: true })) };
      }
      const dl = (m) => (hw.disk != null && APPROX[m] && hw.disk < (APPROX[m] + 1) * GB ? `Only ${(hw.disk / GB).toFixed(1)} GB is free for models; this download needs about ${APPROX[m].toFixed(1)} GB plus 1 GB to spare.` : "");
      return { ok: true, message: "", remote, hardware, choices: {}, note: remote ? "Can't check another computer's hardware from here. Say what it has and the ratings will follow." : "",
        fits: { installed: Object.fromEntries(names().map((n) => [n, fitOf((SIZES[n] || 0) * GB, hw)])),
          suggestions: Object.fromEntries(S.suggestions.map((x) => [x.model, { ...fitOf(APPROX[x.model] * GB, hw), disk: dl(x.model) }])) } };
    },
    local_ai_set_token: (t) => (t && t.trim() ? (S.token_saved = true, { ok: true, message: "A token is saved", token_saved: true }) : { ok: false, message: "Type the token first." }),
    local_ai_clear_token: () => { S.token_saved = false; return { ok: true, message: "No token", token_saved: false }; },
    local_ai_job: () => ({ ok: true, job }),
    local_ai_cancel: () => ({ ok: true, message: "Cancelling" }),
    local_ai_detect: () => {
      return start("detect", { ok: true, status: { model_sizes: {}, reachable: here(), version: here() ? "0.0.preview" : "", url: S.url || S.default_url, reason: here() ? "" : "Cannot reach the model server.", models_installed: here() ? names() : [] } });
    },
    local_ai_install_ollama: () => (opts().windows === false ? { ok: false, message: "Installing from here works on Windows only. Download Ollama from ollama.com/download." }
      : (found = true, start("install", opts().fail ? { ok: false, error: "The install did not finish: preview failure" } : { ok: true, error: "" }))),
    local_ai_pull: (m) => (MODEL.test((m || "").trim()) ? (installed = [...names(), m.trim()], start("pull", { ok: true, error: "", model: m.trim() })) : { ok: false, message: "Type the name of the model to download." }),
    local_ai_trial: (t) => start("trial", !S.models[t] ? { ok: false, error: "No model is chosen for this job." } : (() => {
      const slow = opts().speed === "slow";  // set speed: "slow" for a slow, partly-on-the-card run with advice
      const placement = slow ? "Ran partly on the graphics card (40%)" : opts().hw === "cpu_only" ? "Ran on the processor" : opts().hw === "big_gpu" ? "Ran fully on the graphics card" : "Ran partly on the graphics card (62%)";
      const have = names().includes("qwen3:4b");
      const advice = slow ? [{ text: "This model is bigger than your graphics card's memory, so part of it runs on the processor. A smaller model that fits will be much faster. Try qwen3:4b (" + (have ? "already installed" : "a download of about 2.6 GB") + ").", action: { kind: have ? "use" : "download", model: "qwen3:4b" } },
        { text: "Loading took 45 s; that only happens after the model has been idle. Keeping it loaded longer (Ollama's keep_alive setting) avoids this." }] : [];
      return { ok: true, reply: "I am working. <b>(shown as plain text)</b>", seconds: 1.2, input_tokens: 11, output_tokens: 24, error: "", placement,
        writing_tokens_per_second: slow ? 1.4 : 24.5, reading_tokens_per_second: slow ? 30.2 : 310, load_seconds: slow ? 45 : 0.6, approximate: false,
        verdict: slow ? "Too slow to be useful: try a smaller model or check it runs on the graphics card." : "Good.", advice };
    })()),
    local_ai_check_registration: () => start("check_registration", { ok: true, registered: !!S.registered, current: !!S.registered, error: "" }),
    local_ai_register: () => (opts().claudeMissing ? start("register", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }) : (S.registered = true, start("register", { ok: true, changed: true, error: "" }))),
    local_ai_unregister: () => (S.registered = false, start("unregister", { ok: true, changed: true, error: "" })),
    local_ai_turn_off: () => { S.mode = "off"; if (opts().claudeMissing) start("unregister", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }); else PV.local_ai_unregister(); return { ok: true, started: true, message: "Local AI is off" }; },
  };
  window.CZ.localaiPreview = PV;
})();
