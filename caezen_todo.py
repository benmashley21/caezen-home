"""The project to-do list for Caezen Home: parse, show and change todo.md, the file the /todo skill and the app share.
Pure text in, text out; caezen_todo_store does the reading and writing of the file.

The file is Claude's memory note format (frontmatter, then items). An item is "- [ ] Title" (open) or "- [x] Title"
(done) followed by indented "key: value" lines: id (required, "t" and five lowercase letters or digits), added, done,
from, parked ("yes"; no line = not parked), waiting ("who - what"), next, note. Open items come first, newest last, then
the done ones. Anything else in the file (text, headings, comments, keys this app does not know) is left exactly as it
was: the text is kept as lines with their own line endings, and a change touches only the lines of the item it names
(plus the move between the open and done blocks), so a file the app did not change reads back byte for byte.

Reading is lenient: CRLF or LF, a BOM, tabs or spaces for the indent, "-  [X]" and the like. An item with no id, or
whose id appears twice, is shown but cannot be changed (readonly, with the reason). Changes are by id; an id that is not
in the text any more raises Gone, so the caller can say the list changed elsewhere.
"""
import re
import secrets
import unicodedata

TITLE_MAX = 200
VALUE_MAX = 300
EDIT_MAX = 2000  # an edit never shortens a title a chat wrote; this only stops absurd input
ID_CHARS = "0123456789abcdefghijklmnopqrstuvwxyz"
HEAD = re.compile(r"^-[ \t]+\[([ xX])\](?:[ \t]+(.*?))?[ \t]*$")
ATTR = re.compile(r"^([ \t]+)([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:[ \t]*(.*?)[ \t]*$")
INDENT = "  "
FROM_APP = "Caezen Home"
DESCRIPTION = "This project's to-do list (open, parked and done items). Read it when starting work here; change it with /todo."


class TodoError(Exception):
    """A change was refused before anything was written; the message is user-facing."""


class Gone(TodoError):
    """The item's id is not in the file any more (a chat or the other laptop changed it)."""


def clean(text, cap: int) -> str:
    """One line: whitespace runs become one space, control characters go, and the result is cut to cap."""
    flat = re.sub(r"\s+", " ", str(text or ""))
    flat = "".join(ch for ch in flat if unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp"))
    return flat.strip()[:cap].rstrip()


def new_file(eol: str = "\n") -> str:
    head = ["---", "name: todo", f"description: {DESCRIPTION}", "metadata:", "  type: project", "---", ""]
    return eol.join(head) + eol


def _body(line: str) -> str:
    return line.rstrip("\r\n")


def _eol(line: str) -> str:
    return line[len(_body(line)):]


class Item:
    """One item: lines[start:end] of the document, and what was read from them."""

    def __init__(self, start, end, done, title, fields):
        self.start, self.end, self.done, self.title, self.fields = start, end, done, title, fields
        self.id = fields.get("id", "")
        self.problem = ""

    def view(self) -> dict:
        f = self.fields
        return {"id": "" if self.problem else self.id, "title": self.title, "done": self.done,
                "parked": f.get("parked", "").lower() in ("yes", "true", "y"), "waiting": f.get("waiting", ""),
                "next": f.get("next", ""), "note": f.get("note", ""), "from": f.get("from", ""),
                "added": f.get("added", ""), "done_on": f.get("done", ""), "readonly": bool(self.problem),
                "problem": self.problem}


class Doc:
    def __init__(self, text: str):
        self.bom = text.startswith("﻿")
        self.lines = re.findall(r"[^\n]*\n|[^\n]+", text[1:] if self.bom else text)
        first = next((ln for ln in self.lines if ln.endswith("\n")), "")
        self.eol = "\r\n" if first.endswith("\r\n") else "\n"
        self.items, self.indent = [], None  # indent: what the file's own key lines start with
        self._scan()

    def render(self) -> str:
        return ("﻿" if self.bom else "") + "".join(self.lines)

    def _scan(self) -> None:
        self.items, i, n = [], 0, len(self.lines)
        self.indent = None
        while i < n:
            m = HEAD.match(_body(self.lines[i]))
            if not m:
                i += 1
                continue
            j, fields = i + 1, {}
            while j < n and _body(self.lines[j]).strip() and _body(self.lines[j])[0] in " \t":
                a = ATTR.match(_body(self.lines[j]))
                if a:
                    fields.setdefault(a.group(2).lower(), a.group(3))
                j += 1
            self.items.append(Item(i, j, m.group(1) != " ", m.group(2) or "", fields))
            if self.indent is None:
                a = next((ATTR.match(_body(x)) for x in self.lines[i + 1:j] if ATTR.match(_body(x))), None)
                self.indent = a.group(1) if a else None
            i = j
        ids = [it.id for it in self.items if it.id]
        for it in self.items:
            if not it.id:
                it.problem = "This item has no id, so it can only be changed in the file."
            elif ids.count(it.id) > 1:
                it.problem = "Another item has the same id, so this one can only be changed in the file."

    def views(self) -> list:
        return [it.view() for it in self.items]

    def _find(self, item_id: str) -> Item:
        found = [it for it in self.items if it.id and it.id == item_id]
        if not found:
            raise Gone("That item is not in the list any more.")
        if found[0].problem or len(found) > 1:
            raise TodoError("That item can only be changed in the file (its id is missing or used twice).")
        return found[0]

    def _tail(self, k: int) -> None:
        """Gives line k a line ending when it is the last line and has none, before more is put after it."""
        if 0 <= k < len(self.lines) and not _eol(self.lines[k]):
            self.lines[k] += self.eol

    def _attr_at(self, item: Item, key: str):
        for k in range(item.start + 1, item.end):
            a = ATTR.match(_body(self.lines[k]))
            if a and a.group(2).lower() == key:
                return k, a
        return None, None

    def _set(self, item: Item, key: str, value) -> None:
        """Sets key's line in item (a new one goes after the item's last key line), or removes it when value is None.
        Every line of that key is removed then, a second one of the same key included."""
        k, a = self._attr_at(item, key)
        if value is None:
            while k is not None:
                del self.lines[k]
                item.end -= 1
                k, a = self._attr_at(item, key)
            return
        if k is not None:
            self.lines[k] = f"{a.group(1)}{a.group(2)}: {value}{_eol(self.lines[k])}"
            return
        last = max([x for x in range(item.start + 1, item.end) if ATTR.match(_body(self.lines[x]))], default=item.start)
        a = next((ATTR.match(_body(self.lines[x])) for x in range(item.start + 1, item.end) if ATTR.match(_body(self.lines[x]))), None)
        self._tail(last)
        self.lines.insert(last + 1, f"{a.group(1) if a else INDENT}{key}: {value}{self.eol}")
        item.end += 1

    def _insert(self, block: list, at: int, spaced: bool = False) -> None:
        if at >= len(self.lines):
            self._tail(len(self.lines) - 1)
            if spaced and self.lines and _body(self.lines[-1]).strip():
                self.lines.append(self.eol)  # a blank line between the text above and the first item
            at = len(self.lines)
        self.lines[at:at] = block

    def _place(self, block: list, done: bool) -> None:
        """Puts an item's lines at the end of its block: after the last open item, or after the last item when done."""
        self._scan()
        opened = [it for it in self.items if not it.done]
        if done and self.items:
            at = self.items[-1].end
        elif opened:
            at = opened[-1].end
        elif self.items:
            at = self.items[0].start
        else:
            at = len(self.lines)
        self._insert(block, at, spaced=not self.items)
        self._scan()

    def _cut(self, item: Item) -> list:
        block = self.lines[item.start:item.end]
        del self.lines[item.start:item.end]
        at = item.start
        if at < len(self.lines) and not _body(self.lines[at]).strip() and (at == 0 or not _body(self.lines[at - 1]).strip()):
            del self.lines[at]  # the gap the item left: one blank line at most, none at the very top
        self._scan()
        return block

    # ----- the changes -----

    def new_id(self) -> str:
        used = {it.id for it in self.items}
        while True:
            candidate = "t" + "".join(secrets.choice(ID_CHARS) for _ in range(5))
            if candidate not in used:
                return candidate

    def add(self, title: str, today: str, waiting: str = "", next_: str = "") -> str:
        title = clean(title, TITLE_MAX)
        if not title:
            raise TodoError("Type what needs doing first.")
        item_id = self.new_id()
        rows = [("id", item_id), ("added", today), ("from", FROM_APP), ("waiting", clean(waiting, VALUE_MAX)),
                ("next", clean(next_, VALUE_MAX))]
        block = [f"- [ ] {title}{self.eol}"] + [f"{self.indent or INDENT}{k}: {v}{self.eol}" for k, v in rows if v]
        self._place(block, False)
        return item_id

    def set_done(self, item_id: str, done: bool, today: str) -> None:
        item = self._find(item_id)
        if item.done == done:
            return
        head = self.lines[item.start]
        self.lines[item.start] = head[:head.index("[") + 1] + ("x" if done else " ") + head[head.index("[") + 2:]
        self._set(item, "done", today if done else None)
        self._place(self._cut(item), done)

    def set_parked(self, item_id: str, parked: bool, waiting=None) -> None:
        item = self._find(item_id)
        self._set(item, "parked", "yes" if parked else None)
        if waiting is not None:
            text = clean(waiting, VALUE_MAX)
            self._set(item, "waiting", text or None)
        self._scan()

    def edit_title(self, item_id: str, title: str) -> None:
        item = self._find(item_id)
        title = clean(title, EDIT_MAX)
        if not title:
            raise TodoError("A to-do needs a title. Delete it instead if you don't need it.")
        if title == item.title:
            return
        head = self.lines[item.start]
        mark = head[:head.index("]") + 1]
        self.lines[item.start] = f"{mark} {title}{_eol(head)}"
        self._scan()

    def delete(self, item_id: str) -> None:
        self._cut(self._find(item_id))


def items(text: str) -> list:
    """The items in text as dicts for the page (see Item.view)."""
    return Doc(text).views()
