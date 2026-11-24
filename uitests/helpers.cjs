/* Small pure helpers for run.cjs and the cases*.cjs files, so they can be unit-tested without a browser. */

// A launch error that means "this browser isn't installed" (a skip), as opposed to "it is, but broke" (a failure).
const notInstalled = (msg) => /Executable doesn't exist/.test(msg) || /distribution '[^']*' is not found/.test(msg);

// require("playwright") failing because playwright itself is absent; a missing transitive dependency is a failure.
const playwrightMissing = (e) => !!e && e.code === "MODULE_NOT_FOUND" && /Cannot find module 'playwright'/.test(String(e.message));

// Blanks comments, string literals, regex literals and the text of template literals, keeping the code inside
// `${ ... }` (newlines survive, so line numbers hold). Good enough to scan app code for identifiers.
function stripNonCode(src) {
  let out = "";
  let i = 0;
  const n = src.length;
  const braces = []; // one entry per open template ${: the depth of plain { } inside it
  let lastSig = ""; // last significant (non-space) code character, to tell a regex from a division
  const blank = (s) => s.replace(/[^\n]/g, " ");
  const template = () => { // at the char after ` or after the } closing a ${; reads template text up to ${ or `
    const start = i;
    while (i < n && src[i] !== "`" && !(src[i] === "$" && src[i + 1] === "{")) i += src[i] === "\\" ? 2 : 1;
    out += blank(src.slice(start, Math.min(i, n)));
    if (src[i] === "$") { out += "  "; i += 2; braces.push(0); lastSig = "{"; } else { out += " "; i++; lastSig = "`"; }
  };
  while (i < n) {
    const ch = src[i];
    if (ch === "/" && src[i + 1] === "/") { const e = src.indexOf("\n", i); const end = e < 0 ? n : e; out += blank(src.slice(i, end)); i = end; continue; }
    if (ch === "/" && src[i + 1] === "*") { const e = src.indexOf("*/", i + 2); const end = e < 0 ? n : e + 2; out += blank(src.slice(i, end)); i = end; continue; }
    if (ch === '"' || ch === "'") {
      let j = i + 1;
      while (j < n && src[j] !== ch && src[j] !== "\n") j += src[j] === "\\" ? 2 : 1;
      j = Math.min(j + 1, n); out += blank(src.slice(i, j)); i = j; lastSig = ch; continue;
    }
    if (ch === "`") { i++; out += " "; template(); continue; }
    if (ch === "/" && (lastSig === "" || /[(,=:[!&|?{};+\-*%<>~^]/.test(lastSig))) { // a regex literal
      let j = i + 1, inClass = false;
      while (j < n && src[j] !== "\n" && (inClass || src[j] !== "/")) {
        if (src[j] === "\\") j++; else if (src[j] === "[") inClass = true; else if (src[j] === "]") inClass = false;
        j++;
      }
      j = Math.min(j + 1, n); out += blank(src.slice(i, j)); i = j; lastSig = "/"; continue;
    }
    if (braces.length) {
      if (ch === "{") braces[braces.length - 1]++;
      else if (ch === "}") { if (braces[braces.length - 1] === 0) { braces.pop(); out += " "; i++; template(); continue; } braces[braces.length - 1]--; }
    }
    out += ch; i++;
    if (!/\s/.test(ch)) lastSig = ch;
  }
  return out;
}

module.exports = { notInstalled, playwrightMissing, stripNonCode };
