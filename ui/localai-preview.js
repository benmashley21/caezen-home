/* The Local AI bridge as the preview (index.html opened without the app) and the browser tests see it: the same method
   names and answers as caezen_app_local_ai.py, kept in memory, every job finishing at once. CAEZEN_SNAPSHOT.local_ai
   can set what the pretend server has: {found, installed, windows, fail}. Nothing here touches a network. */
(() => {
  const opts = () => (window.CAEZEN_SNAPSHOT || {}).local_ai || {};
  const TASKS = ["summarise", "extract", "classify", "draft", "search"];
  const MODEL = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$/;
  const S = { ok: true, message: "", mode: "off", engine: "ollama", url: "", address: "", default_url: "http://127.0.0.1:11434",
    models: Object.fromEntries(TASKS.map((t) => [t, ""])), problem: "", registered: null, token_saved: false, windows: true,
    install_link: "ollama.com/download",
    suggestions: [{ size: "Small (about 3 GB)", model: "qwen3:4b", for: "quick jobs" }, { size: "Medium (about 5 GB)", model: "qwen3:8b", for: "better summaries and extraction" },
      { size: "Embeddings (under 1 GB)", model: "nomic-embed-text", for: "searching your notes" }] };
  let job = null, seq = 0, found = null, installed = null;

  const state = () => ({ ...S, windows: opts().windows !== false, variant_reason: opts().variant ? "Set by the main Caezen Home window." : "", models: { ...S.models }, address: S.url || (S.mode === "this" ? S.default_url : "") });
  const start = (kind, result) => { seq += 1; job = { id: seq, kind, state: "done", progress: {}, result }; return { ok: true, message: "", job: seq }; };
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
    local_ai_set_token: (t) => (t && t.trim() ? (S.token_saved = true, { ok: true, message: "A token is saved", token_saved: true }) : { ok: false, message: "Type the token first." }),
    local_ai_clear_token: () => { S.token_saved = false; return { ok: true, message: "No token", token_saved: false }; },
    local_ai_job: () => ({ ok: true, job }),
    local_ai_cancel: () => ({ ok: true, message: "Cancelling" }),
    local_ai_detect: () => {
      const names = installed || opts().installed || ["qwen3:8b", "nomic-embed-text:latest"];
      return start("detect", { ok: true, status: { reachable: here(), version: here() ? "0.0.preview" : "", url: S.url || S.default_url, reason: here() ? "" : "Cannot reach the model server.", models_installed: here() ? names : [] } });
    },
    local_ai_install_ollama: () => (opts().windows === false ? { ok: false, message: "Installing from here works on Windows only. Download Ollama from ollama.com/download." }
      : (found = true, start("install", opts().fail ? { ok: false, error: "The install did not finish: preview failure" } : { ok: true, error: "" }))),
    local_ai_pull: (m) => (MODEL.test((m || "").trim()) ? (installed = [...(installed || opts().installed || ["qwen3:8b", "nomic-embed-text:latest"]), m.trim()], start("pull", { ok: true, error: "", model: m.trim() })) : { ok: false, message: "Type the name of the model to download." }),
    local_ai_trial: (t) => start("trial", S.models[t] ? { ok: true, reply: "I am working. <b>(shown as plain text)</b>", seconds: 1.2, input_tokens: 11, output_tokens: 24, tokens_per_second: 20, error: "" } : { ok: false, error: "No model is chosen for this job." }),
    local_ai_check_registration: () => start("check_registration", { ok: true, registered: !!S.registered, current: !!S.registered, error: "" }),
    local_ai_register: () => (opts().claudeMissing ? start("register", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }) : (S.registered = true, start("register", { ok: true, changed: true, error: "" }))),
    local_ai_unregister: () => (S.registered = false, start("unregister", { ok: true, changed: true, error: "" })),
    local_ai_turn_off: () => { S.mode = "off"; if (opts().claudeMissing) start("unregister", { ok: false, changed: false, error: "Claude Code could not be run (claude not found)." }); else PV.local_ai_unregister(); return { ok: true, started: true, message: "Local AI is off" }; },
  };
  window.CZ.localaiPreview = PV;
})();
