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
    models: Object.fromEntries(TASKS.map((t) => [t, ""])), problem: "", registered: null, token_saved: false, windows: true, share: false,
    install_link: "ollama.com/download",
    suggestions: [{ size: "Small (about 2 GB)", model: "llama3.2:3b", for: "quick summaries, extraction and drafts" }, { size: "Medium (about 5 GB)", model: "qwen3:8b", for: "most careful reading and sorting (classify)" },
      { size: "Large (about 9 GB)", model: "qwen3:14b", for: "harder reading, on a strong computer" },
      { size: "Embeddings (under 1 GB)", model: "nomic-embed-text", for: "searching your notes" }] };
  // A mirror of caezen_local_fit.py (the real app does the rating): same constants, same rule.
  const GB = 1024 ** 3;
  const APPROX = { "llama3.2:3b": 2.0, "qwen3:8b": 5.2, "qwen3:14b": 9.3, "nomic-embed-text": 0.3 };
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
  let job = null, seq = 0, found = null, installed = null, rule = null;
  const fw = () => rule || (opts().share || {}).firewall || "missing";

  const state = () => ({ ...S, windows: opts().windows !== false, variant_reason: opts().variant ? "Set by the main Caezen Home window." : "", models: { ...S.models }, address: S.url || (S.mode === "this" ? S.default_url : "") });
  const start = (kind, result, progress) => { seq += 1; job = { id: seq, kind, state: "done", progress: progress || {}, result }; return { ok: true, message: "", job: seq }; };
  const names = () => installed || opts().installed || ["qwen3:8b", "nomic-embed-text:latest"];
  const here = () => (found === null ? opts().found !== false : found);

  // The test step's rows: what the app's run_all would say for a model of a given profile (good, ok, slow, too_slow), set with
  // CAEZEN_SNAPSHOT.local_ai.profiles = { "qwen3:8b": "slow" }. A mirror of caezen_local_advice.NEEDS and job_verdict.
  const norm = (m) => (m || "").replace(/:latest$/, "");
  const NEEDS = { summarise: { reading: [100, 50, 20], writing: [8, 8, 2] }, extract: { reading: [100, 50, 20], writing: [10, 5, 2] }, classify: { reading: [100, 50, 20], writing: [2, 2, 0.5] }, draft: { writing: [20, 8, 2] }, search: { reading: [300, 100, 30] } };
  const WORDS = ["Too slow", "Slow", "Fast enough", "Good"], LEVELS = ["too_slow", "slow", "ok", "good"];
  const CHAT = { good: [24.5, 310, 0.6], ok: [9, 60, 3.4], slow: [4.1, 22, 1], too_slow: [1.4, 30, 45] };
  const EMBED = { good: [null, 350, 0.5], ok: [null, 150, 1.2], slow: [null, 40, 2], too_slow: [null, 12, 40] };
  function testRow(task, model, profile, jobs) {
    const embed = task === "search" && !jobs.some(([t, m]) => t !== "search" && m === model);
    const [writing, reading, load] = (embed ? EMBED : CHAT)[profile] || CHAT.good;
    const got = { writing, reading };
    const scored = Object.entries(NEEDS[task]).filter(([m]) => got[m] != null).map(([m, n]) => [got[m] >= n[0] ? 3 : got[m] >= n[1] ? 2 : got[m] >= n[2] ? 1 : 0, m, n]);
    const [level, metric, need] = scored.reduce((a, b) => (b[0] < a[0] ? b : a));
    const reason = level === 3 ? "Faster than this job needs: " + Object.entries(got).filter(([, v]) => v != null).map(([m, v]) => m + " " + v + " tokens/s").join(" and ") + "."
      : level === 2 ? `${metric[0].toUpperCase() + metric.slice(1)} is ${got[metric]} tokens/s, enough for this job (${need[0]} or more would be good).`
      : `${metric[0].toUpperCase() + metric.slice(1)} is ${got[metric]} tokens/s; this job needs ${need[1]} or more to be fast enough.`;
    const placement = level < 2 ? "Ran partly on the graphics card (40%)" : opts().hw === "cpu_only" ? "Ran on the processor" : opts().hw === "big_gpu" ? "Ran fully on the graphics card" : "Ran partly on the graphics card (62%)";
    const pick = task === "classify" ? "qwen3:8b" : "llama3.2:3b"; // a mirror of pick_model: the quick model is not offered for classify
    const have = names().some((n) => norm(n) === pick);
    const advice = [];
    if (level < 2 && !embed) advice.push({ text: "This model is bigger than your graphics card's memory, so part of it runs on the processor. A smaller model that fits will be much faster. Try " + pick + " (" + (have ? "already installed" : "a download of about " + APPROX[pick].toFixed(1) + " GB") + ").", action: { kind: have ? "use" : "download", model: pick, task } });
    if (load > 30) advice.push({ text: "Loading took " + load + " s; that only happens after the model has been idle. Keeping it loaded longer (Ollama's keep_alive setting) avoids this." });
    return { task, model, ok: true, error: "", reply: embed ? "" : "I am working. <b>(shown as plain text)</b>", seconds: 1.2, input_tokens: 11, output_tokens: embed ? 0 : 24, placement,
      writing_tokens_per_second: writing, reading_tokens_per_second: reading, load_seconds: load, approximate: false, advice, size_bytes: Math.round((SIZES[model] || 0) * GB),
      shared_with: jobs.filter(([t, m]) => m === model && t !== task).map((j) => j[0]), verdict: { level: LEVELS[level], word: WORDS[level], reason } };
  }

  const PV = {
    local_ai_state: () => state(),
    local_ai_save: (values) => {
      for (const [k, v] of Object.entries(values)) {
        if (k === "local_ai_mode" && !["off", "this", "other"].includes(v)) return { ok: false, message: "That isn't a valid value for Local AI." };
        if (k === "local_ai_engine" && !["ollama", "openai"].includes(v)) return { ok: false, message: "That isn't a valid value for Model server." };
        if (k === "local_ai_url" && v && !/^https?:\/\/[^\s@]+$/.test(v.trim())) return { ok: false, key: k, message: "The address must start with http:// or https:// and name a computer." };
        if (k === "local_ai_url" && /^http:\/\/(?!(127\.|10\.|192\.168\.|100\.6|localhost))/.test(v.trim())) return { ok: false, key: k, message: "That address is not on this computer or a private network, so it must use https://." };
        if (k === "local_ai_share" && typeof v !== "boolean") return { ok: false, key: k, message: "That isn't a valid value for Let other computers use this one." };
        if (k.startsWith("local_ai_model_") && v && !MODEL.test(v.trim())) return { ok: false, key: k, message: "A model name can use letters, digits and . : _ / - only (up to 100 characters), and starts with a letter or digit." };
      }
      if ((values.local_ai_mode || S.mode) === "other" && !(("local_ai_url" in values ? values.local_ai_url : S.url) || "").trim()) return { ok: false, key: "local_ai_url", message: "Type the address of the other computer." };
      for (const [k, v] of Object.entries(values)) {
        const key = k.slice("local_ai_".length);
        if (key === "share") S.share = v; else if (key.startsWith("model_")) S.models[key.slice(6)] = v.trim(); else S[key] = v.trim();
      }
      return { ...state(), message: "Saved" };
    },
    // Sharing with other computers. CAEZEN_SNAPSHOT.local_ai.share = { firewall: "allowed"|"missing"|"unknown"|"not_managed", error: "...", addresses: [{url, label}], decline: true }.
    local_ai_share_state: () => {
      if (opts().variant) return { ok: false, message: "Set by the main Caezen Home window." };
      const o = opts().share || {}, on = S.share && S.mode === "this";
      return { ok: true, message: "", on, running: on && !o.error, error: on ? o.error || "" : "", port: 11435, firewall: fw(),
        addresses: !on ? [] : o.addresses || [{ url: "http://192.168.1.20:11435", label: "Home network" }, { url: "http://100.101.5.6:11435", label: "Tailscale" }] };
    },
    local_ai_share_allow_firewall: () => (opts().variant ? { ok: false, message: "Set by the main Caezen Home window." }
      : opts().share && opts().share.decline ? start("firewall_allow", { ok: false, error: "Windows permission wasn't given, so nothing was changed.", firewall: fw() })
      : (rule = "allowed", start("firewall_allow", { ok: true, error: "", firewall: "allowed" }))),
    local_ai_share_remove_firewall: () => (opts().variant ? { ok: false, message: "Set by the main Caezen Home window." } : (rule = "missing", start("firewall_remove", { ok: true, error: "", firewall: "missing" }))),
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
    local_ai_test_all: () => {
      const jobs = TASKS.filter((t) => S.models[t]).map((t) => [t, S.models[t]]);
      if (!jobs.length) return start("test", { ok: false, error: "No model is chosen yet.", rows: [] });
      const profiles = opts().profiles || {};
      const rows = jobs.map(([task, model]) => testRow(task, model, profiles[model] || "good", jobs));
      const distinct = new Set(jobs.map((j) => j[1])).size;
      return start("test", { ok: true, error: "", rows }, { index: distinct, total: distinct, model: jobs[jobs.length - 1][1] });
    },
    local_ai_delete_model: (m) => {
      if (opts().variant) return { ok: false, message: "This window can't change settings." };
      if (S.mode === "other") return { ok: false, message: "Delete it on that computer: Caezen Home won't remove models from another computer." };
      if (TASKS.some((t) => norm(S.models[t]) === norm(m))) return { ok: false, message: "A job still uses that model. Remove it from the job first." };
      if (!names().some((n) => norm(n) === norm(m))) return { ok: false, message: "That model isn't installed on this computer." };
      installed = names().filter((n) => norm(n) !== norm(m));
      return { ok: true, message: "Deleted " + m + "." };
    },
    local_ai_check_registration: () => start("check_registration", { ok: true, registered: !!S.registered, current: !!S.registered, error: "" }),
    local_ai_register: () => (opts().claudeMissing ? start("register", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }) : (S.registered = true, start("register", { ok: true, changed: true, error: "" }))),
    local_ai_unregister: () => (S.registered = false, start("unregister", { ok: true, changed: true, error: "" })),
    local_ai_turn_off: () => { S.mode = "off"; if (opts().claudeMissing) start("unregister", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }); else PV.local_ai_unregister(); return { ok: true, started: true, message: "Local AI is off" }; },
  };
  window.CZ.localaiPreview = PV;
})();
