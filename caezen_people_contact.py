"""Contact details inside a person note: a "## Contact" section (one block of lines, ending at a blank line or heading) whose lines are "- Email: value (label)" and
"- Phone: value (label)". The section lives in the note body so it syncs with the note. Parsing is case-insensitive;
any other line in the section is kept on save. The edit form shows the details as rows, so the note text it edits has
the section taken out (strip) and put back where it was (apply), or after the note's first block when it is new.
"""
import re

from caezen_people_structure import PeopleError

HEAD = re.compile(r"^##[ \t]+contact[ \t]*$", re.I)
ANY_HEAD = re.compile(r"^#{1,6}[ \t]")
ITEM = re.compile(r"^[ \t]*[-*][ \t]+(email|phone)[ \t]*:[ \t]*(.*?)[ \t]*$", re.I)
LABEL = re.compile(r"^(.*?)[ \t]*\(([^()]*)\)$")
EMAIL = re.compile(r"^[^@\s()<>,;]+@[^@\s()<>,;]+\.[^@\s()<>,;]+$")
PHONE = re.compile(r"^[0-9+() .-]{6,25}$")
LABEL_MAX, EACH_MAX = 30, 10


def _span(lines):
    for i, line in enumerate(lines):
        if HEAD.match(line):
            end, seen = len(lines), False  # the section is one block: it ends at a heading or at a blank line after its content
            for j in range(i + 1, len(lines)):
                if ANY_HEAD.match(lines[j]) or (seen and not lines[j].strip()):
                    end = j
                    break
                seen = seen or bool(lines[j].strip())
            return i, end
    return None


def _lines(text) -> list:
    return str(text or "").replace("\r\n", "\n").split("\n")


def parse(body) -> tuple:
    """(emails, phones), each a list of {value, label}."""
    lines = _lines(body)
    span = _span(lines)
    out = {"email": [], "phone": []}
    for line in lines[span[0] + 1:span[1]] if span else []:
        m = ITEM.match(line)
        if not m:
            continue
        value, label = m.group(2), ""
        lm = LABEL.match(value)
        if lm:
            value, label = lm.group(1).strip(), lm.group(2).strip()
        if value:
            out[m.group(1).lower()].append({"value": value, "label": label})
    return out["email"], out["phone"]


def strip(body) -> str:
    """The body without its Contact section (and the blank line it leaves behind)."""
    lines = _lines(body)
    span = _span(lines)
    if not span:
        return str(body or "")
    rest = lines[:span[0]] + lines[span[1]:]
    i = span[0]
    if 0 < i < len(rest) and not rest[i - 1].strip() and not rest[i].strip():
        del rest[i]
    return "\n".join(rest).strip("\n")


def _extras(body) -> list:
    lines = _lines(body)
    span = _span(lines)
    return [x for x in (lines[span[0] + 1:span[1]] if span else []) if x.strip() and not ITEM.match(x)]


def clean(items, kind) -> list:
    """Validated [{value, label}] for kind "email" or "phone"; raises PeopleError with a plain message."""
    if items is None:
        return []
    items = items if isinstance(items, list) else []
    out = []
    for it in items:
        value = " ".join(str((it or {}).get("value", "")).split())
        label = " ".join(str((it or {}).get("label", "")).split())
        if not value and not label:
            continue  # an empty row is just dropped
        if kind == "email" and not EMAIL.match(value):
            raise PeopleError(f"“{value}” doesn't look like an email address.")
        if kind == "phone" and not PHONE.match(value):
            raise PeopleError(f"“{value}” doesn't look like a phone number (digits, + ( ) . - and spaces, 6 to 25 characters).")
        if len(label) > LABEL_MAX or re.search(r"[()]", label):
            raise PeopleError(f"A label is at most {LABEL_MAX} characters and has no brackets.")
        out.append({"value": value, "label": label})
    if len(out) > EACH_MAX:
        raise PeopleError(f"At most {EACH_MAX} {kind} entries.")
    return out


def _section(emails, phones, extras) -> list:
    item = lambda kind, c: f"- {kind}: {c['value']}" + (f" ({c['label']})" if c["label"] else "")  # noqa: E731
    return ["## Contact", *[item("Email", c) for c in emails], *[item("Phone", c) for c in phones], *extras]


def apply(new_body, existing_body, emails, phones) -> str:
    """new_body (no Contact section) with the section written back. Where it goes: where existing_body had it, else
    after the first block of text. No emails and no phones removes it (other lines in it go with it only if empty)."""
    new_body = strip(new_body) if _span(_lines(new_body)) else str(new_body or "").strip("\n")
    extras = _extras(existing_body)
    if not emails and not phones and not extras:
        return new_body
    lines = _lines(new_body) if new_body else []
    old = _span(_lines(existing_body))
    if old is not None:
        at = min(old[0], len(lines))
    else:
        at = next((i for i, x in enumerate(lines) if x.strip()), len(lines))
        while at < len(lines) and lines[at].strip():
            at += 1
    block = _section(emails, phones, extras)
    before, after = lines[:at], lines[at:]
    if before and before[-1].strip():
        block = [""] + block
    if after and after[0].strip():
        block = block + [""]
    return "\n".join(before + block + after).strip("\n")
