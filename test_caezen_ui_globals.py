"""Each ui/*.js module written as `const CZX = (() => { ... })();` must return its API.

If the function only sets window.CZX and returns nothing, the top-level `const CZX` is undefined and shadows
window.CZX for every other script, so callers get "Cannot read properties of undefined" (the Projects ⋯ menu
broke this way)."""
import re
from pathlib import Path

UI = Path(__file__).parent / "ui"


def test_iife_modules_return_their_api():
    broken = []
    for js in sorted(UI.glob("*.js")):
        text = js.read_text(encoding="utf-8")
        for name in re.findall(r"^const (CZ\w*) = \(\(\) =>", text, re.M):
            if re.search(rf"^\s*window\.{name}\s*=", text, re.M) and not re.search(r"^\s*return \{", text, re.M):
                broken.append(f"{js.name}: {name}")
    assert not broken, f"modules that set window.X but return nothing: {broken}"
