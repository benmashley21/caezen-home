"""The People page's company structure: which companies exist, how they nest, who leads them, and where each person
sits (company, role, who they report to, extra roles). It lives in one file, people/structure.json in the data folder
(env CAEZEN_PEOPLE_STRUCTURE moves it). The person notes themselves are in caezen_people_notes.

Every change re-reads the file first (another window may have written), checks the whole result (ids, lengths, loops
in the companies and in who-reports-to-whom), then writes atomically (a temp file, then os.replace). A missing file is
an empty structure. A file that cannot be read is also treated as empty, but the original is copied to structure.json.bak
(or .bak2, ...) before anything is written over it, so nothing is lost silently.
"""
import copy
import json
import os
import re
import secrets
import shutil
import threading
import unicodedata
from pathlib import Path

import caezen_data

VERSION = 1
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
NAME_MAX, ROLE_MAX, ABOUT_MAX, ALSO_MAX = 120, 120, 500, 10
LOCK = threading.RLock()


# Names Windows will not let a file have; a person called Con would otherwise become con.md
RESERVED = {"memory", "con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}


class PeopleError(Exception):
    """A change was refused before anything was written; the message is user-facing."""


class ConflictError(PeopleError):
    """The note changed on disk since the page read it."""


class PartialError(PeopleError):
    """The main change was made but a follow-up was not; the message says which. slug is the note's name."""

    def __init__(self, message, slug=""):
        super().__init__(message)
        self.slug = slug


def slugify(text, cap=60) -> str:
    """Lower-case letters, digits and single hyphens; common accents are folded (José -> jose). "" if nothing is left."""
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:cap].strip("-")


def write_bytes(path: Path, data: bytes) -> None:
    """Atomic write through a temp file no other writer shares (its name has this process and a random part)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def snapshot(path=None):
    """The file's bytes, or None when there is none (to put back after a failed multi-step change)."""
    try:
        return Path(path or structure_path()).read_bytes()
    except FileNotFoundError:
        return None


def restore(path, data) -> None:
    path = Path(path or structure_path())
    if data is None:
        path.unlink(missing_ok=True)
    else:
        write_bytes(path, data)


def structure_path() -> Path:
    env = os.environ.get("CAEZEN_PEOPLE_STRUCTURE")
    return Path(env) if env else caezen_data.DATA_DIR / "people" / "structure.json"


def empty() -> dict:
    return {"version": VERSION, "companies": [], "people": []}


def check_id(value, what="name") -> str:
    text = str(value or "")
    if not ID.fullmatch(text):
        raise PeopleError(f"A {what} id is lowercase letters, digits and hyphens, starting with a letter or digit, at most 80 characters.")
    return text


def _text(value, cap) -> str:
    return " ".join(str(value if value is not None else "").split())[:cap]


def _ref(value):
    text = str(value or "").strip()
    return text if ID.fullmatch(text) else None


def _also(value) -> list:
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and _ref(item.get("company")):
            out.append({"company": item["company"], "role": _text(item.get("role"), ROLE_MAX)})
    return out[:ALSO_MAX]


def _company(raw):
    if not isinstance(raw, dict) or not _ref(raw.get("id")):
        return None
    name = _text(raw.get("name"), NAME_MAX) or raw["id"]
    return {**raw, "id": raw["id"], "name": name, "parent": _ref(raw.get("parent")), "lead": _ref(raw.get("lead")),
            "about": _text(raw.get("about"), ABOUT_MAX)}


def _person(raw):
    if not isinstance(raw, dict) or not _ref(raw.get("slug")):
        return None
    return {**raw, "slug": raw["slug"], "company": _ref(raw.get("company")), "role": _text(raw.get("role"), ROLE_MAX),
            "reports_to": _ref(raw.get("reports_to")), "also": _also(raw.get("also"))}


def _break_loops(companies: list, key: str, link: str) -> bool:
    """Cuts any loop in the parent (or reports-to) links by clearing the link that closes it; True if it cut one."""
    by = {c[key]: c for c in companies}
    cut = False
    for start in by:
        seen, cur = {start}, by[start].get(link)
        while cur in by:
            if cur in seen:
                by[cur][link] = None
                cut = True
                break
            seen.add(cur)
            cur = by[cur].get(link)
    return cut


def load(path=None) -> tuple:
    """(structure, issue). issue is "" when the file was read cleanly, "missing" when there is none, "corrupt" when it
    could not be read, and "partial" when some entries were dropped or repaired (the next write keeps a backup)."""
    path = Path(path or structure_path())
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return empty(), "missing"
    except UnicodeDecodeError:
        return empty(), "corrupt"
    except OSError:  # a lock or permission problem is not a damaged file: never write over it
        raise PeopleError("Couldn't read the structure file just now. Try again in a moment.")
    try:
        data = json.loads(raw)
    except ValueError:
        return empty(), "corrupt"
    if not isinstance(data, dict) or not isinstance(data.get("companies", []), list) or not isinstance(data.get("people", []), list):
        return empty(), "corrupt"
    companies = [_company(c) for c in data.get("companies", [])]
    people = [_person(p) for p in data.get("people", [])]
    asked = len(companies) + len(people)
    companies = list({c["id"]: c for c in companies if c}.values())
    people = list({p["slug"]: p for p in people if p}.values())
    partial = len(companies) + len(people) != asked
    partial = _break_loops(companies, "id", "parent") or partial
    partial = _break_loops(people, "slug", "reports_to") or partial
    return {**{k: v for k, v in data.items() if k not in ("companies", "people")}, "version": VERSION,
            "companies": companies, "people": people}, ("partial" if partial else "")


def _backup(path: Path) -> None:
    if not path.exists():
        return
    for n in range(1, 100):
        bak = path.with_name(path.name + (".bak" if n == 1 else f".bak{n}"))
        if not bak.exists():
            shutil.copy2(path, bak)
            return
    shutil.copy2(path, path.with_name(path.name + ".bak99"))


def _write(path: Path, struct: dict, issue: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if issue in ("corrupt", "partial"):
        _backup(path)
    write_bytes(path, (json.dumps(struct, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _change(path, edit) -> dict:
    """Re-reads, applies edit(struct) (which raises PeopleError to refuse) and writes. Returns the new structure."""
    path = Path(path or structure_path())
    with LOCK:
        struct, issue = load(path)
        before = copy.deepcopy(struct)
        edit(struct)
        if struct != before:  # nothing to change: leave the file (even a damaged one) exactly as it is
            _write(path, struct, issue)
    return struct


def _up(struct_key, items, start, link):
    """The chain of keys above start, nearest first, following link; stops at a loop."""
    by, out, cur = {i[struct_key]: i for i in items}, [], start
    while cur in by and cur not in out:
        out.append(cur)
        cur = by[cur].get(link)
    return out


# ----- the public changes -----


def set_placement(slug, company, role, reports_to, also, path=None) -> dict:
    slug = check_id(slug, "person")
    company = _ref(company) if company else None
    boss = check_id(reports_to, "person") if reports_to else None
    if boss == slug:
        raise PeopleError("A person can't report to themselves.")
    role = _text(role, ROLE_MAX)
    extra = _also(also)
    if isinstance(also, list) and len(also) > ALSO_MAX:
        raise PeopleError(f"At most {ALSO_MAX} extra roles.")

    def edit(s):
        known = {c["id"] for c in s["companies"]}
        for cid in [company] + [a["company"] for a in extra]:
            if cid and cid not in known:
                raise PeopleError("That company isn't there any more. Refresh and try again.")
        if boss and slug in _up("slug", s["people"], boss, "reports_to"):
            raise PeopleError("That would make a loop: they already report, directly or not, to this person.")
        old = next((p for p in s["people"] if p["slug"] == slug), {})
        s["people"] = [p for p in s["people"] if p["slug"] != slug]
        if company or role or boss or extra:
            s["people"].append({**old, "slug": slug, "company": company, "role": role, "reports_to": boss, "also": extra})
    return _change(path, edit)


def save_company(fields, path=None) -> tuple:
    """Adds a company (no id, or an id not yet there) or edits one. Returns (structure, id)."""
    fields = fields if isinstance(fields, dict) else {}
    name = _text(fields.get("name"), NAME_MAX)
    if not name:
        raise PeopleError("A company needs a name.")
    if len(str(fields.get("about") or "")) > ABOUT_MAX * 4:
        raise PeopleError("That description is too long.")
    parent = check_id(fields["parent"], "company") if fields.get("parent") else None
    lead = check_id(fields["lead"], "person") if fields.get("lead") else None
    given = check_id(fields["id"], "company") if fields.get("id") else None
    out = {}

    def edit(s):
        ids = {c["id"] for c in s["companies"]}
        cid = given or _unique(slugify(name, 70) or "company", ids)
        if parent and parent not in ids:
            raise PeopleError("That parent company isn't there any more. Refresh and try again.")
        if parent and (parent == cid or cid in _up("id", s["companies"], parent, "parent")):
            raise PeopleError("A company can't sit inside itself or one of its own sub-companies.")
        old = next((c for c in s["companies"] if c["id"] == cid), {})
        row = {**old, "id": cid, "name": name, "parent": parent, "lead": lead, "about": _text(fields.get("about"), ABOUT_MAX)}
        if old:
            s["companies"] = [row if c["id"] == cid else c for c in s["companies"]]
        else:
            s["companies"].append(row)
        out["id"] = cid
    return _change(path, edit), out["id"]


def _unique(base, taken) -> str:
    cid, n = base, 2
    while cid in taken:
        cid, n = f"{base}-{n}", n + 1
    return cid


def delete_company(cid, path=None) -> dict:
    cid = check_id(cid, "company")

    def edit(s):
        if not any(c["id"] == cid for c in s["companies"]):
            raise PeopleError("That company isn't there any more. Refresh and try again.")
        if any(c["parent"] == cid for c in s["companies"]):
            raise PeopleError("This company has sub-companies. Move or delete them first.")
        s["companies"] = [c for c in s["companies"] if c["id"] != cid]
        for p in s["people"]:
            if p["company"] == cid:
                p["company"] = None
            p["also"] = [a for a in p["also"] if a["company"] != cid]
    return _change(path, edit)


def forget_person(slug, path=None) -> dict:
    """A person's note is gone: drop their placement and anything that pointed at them."""
    slug = check_id(slug, "person")

    def edit(s):
        s["people"] = [p for p in s["people"] if p["slug"] != slug]
        for p in s["people"]:
            if p["reports_to"] == slug:
                p["reports_to"] = None
        for c in s["companies"]:
            if c["lead"] == slug:
                c["lead"] = None
    return _change(path, edit)


def stamp(path=None) -> str:
    try:
        st = Path(path or structure_path()).stat()
        return f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        return "none"
