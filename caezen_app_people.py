"""People page methods for the Caezen Home bridge, mixed into caezen_app.Api: list, read, add, edit and delete the person
notes (caezen_people_notes) and change the company structure (caezen_people_structure). Allowed in every window,
variants included. Refusals come back as ok: false with a plain-English message. The page asks people_stamp every few
seconds and reloads when it changes, so edits made by Claude or another window show up.
"""
import caezen_people_notes as notes
import caezen_people_structure as structure
from caezen_app_util import _fail, _ok
from caezen_people_structure import ConflictError, PartialError, PeopleError


def _search_text(person: dict, place: dict, companies: dict) -> str:
    firm = companies.get(place.get("company") or "", {}).get("name", "")
    also = " ".join(f"{companies.get(a['company'], {}).get('name', '')} {a['role']}" for a in place.get("also", []))
    return " ".join([person["name"], person["description"], place.get("role", ""), firm, also, person["text"]]).lower()


class PeopleActions:
    def people_list(self) -> dict:
        return self._run(self._people_refused, self._people_list)

    def people_get(self, slug: str) -> dict:
        return self._run(self._people_refused, self._people_get, str(slug or ""))

    def people_save_note(self, slug: str, name: str, description: str, body: str, emails=None, phones=None, version: str = "") -> dict:
        return self._run(self._people_refused, self._people_save_note, str(slug or ""), name, description, body, emails, phones, str(version or ""))

    def people_delete_note(self, slug: str, version: str = "") -> dict:
        return self._run(self._people_refused, self._people_delete_note, str(slug or ""), str(version or ""))

    def people_set_placement(self, slug: str, company, role, reports_to, also) -> dict:
        return self._run(self._people_refused, self._people_set_placement, str(slug or ""), company, role, reports_to, also)

    def people_save_company(self, fields: dict) -> dict:
        return self._run(self._people_refused, self._people_save_company, fields)

    def people_delete_company(self, company_id: str) -> dict:
        return self._run(self._people_refused, self._people_delete_company, str(company_id or ""))

    def people_stamp(self) -> dict:
        return {"ok": True, "message": "", "stamp": f"{notes.stamp()}|{structure.stamp()}"}

    # ----- the work; PeopleError is the user-facing refusal -----

    def _people_refused(self, fn, *args) -> dict:
        try:
            return fn(*args)
        except ConflictError as exc:
            return {**_fail(str(exc)), "conflict": True}
        except PartialError as exc:
            return {**_fail(str(exc)), "saved": True, "slug": exc.slug}
        except PeopleError as exc:
            return _fail(str(exc))
        except OSError as exc:
            return _fail(f"Couldn't read or write the people files just now ({exc.strerror or exc}). Try again.")

    def _people_list(self) -> dict:
        struct, issue = structure.load()
        found = notes.list_notes()
        companies = {c["id"]: c for c in struct["companies"]}
        placed = {p["slug"]: p for p in struct["people"]}
        note_of = {c["id"]: c["id"] for c in struct["companies"] if any(n["slug"] == c["id"] for n in found)}
        people = []
        for n in found:
            place = placed.get(n["slug"])
            people.append({"slug": n["slug"], "name": n["name"], "description": n["description"], "type": n["type"], "mtime": n["mtime"],
                           "emails": n["emails"], "phones": n["phones"], "readonly": n["readonly"], "placement": ({k: place[k] for k in ("company", "role", "reports_to", "also")} if place else None),
                           "company_note": note_of.get(n["slug"], ""), "search": _search_text(n, place or {}, companies)})
        problem = {"corrupt": "The structure file couldn't be read, so it is shown empty. Saving keeps a .bak copy first.",
                   "partial": "Some entries in the structure file were repaired or ignored. Saving keeps a .bak copy first."}.get(issue, "")
        return {"ok": True, "message": "", "people": people, "companies": struct["companies"], "backlinks": notes.backlinks(found),
                "problem": problem, "stamp": self.people_stamp()["stamp"]}

    def _people_get(self, slug) -> dict:
        note = notes.get_note(slug)
        return {"ok": True, "message": "", "note": note, "backlinks": notes.backlinks(notes.list_notes()).get(slug, [])}

    def _people_save_note(self, slug, name, description, body, emails=None, phones=None, version="") -> dict:
        saved = notes.save_note(slug, name, description, body, emails=emails, phones=phones, version=version)
        return {**_ok(f"Saved {saved}"), "slug": saved}

    def _people_delete_note(self, slug, version="") -> dict:
        notes.delete_note(slug, version=version)  # the note, its index line and its placement go together
        return _ok("Deleted")

    def _people_set_placement(self, slug, company, role, reports_to, also) -> dict:
        structure.set_placement(slug, company, role, reports_to, also)
        return _ok("Saved")

    def _people_save_company(self, fields) -> dict:
        _, cid = structure.save_company(fields)
        return {**_ok("Saved"), "id": cid}

    def _people_delete_company(self, company_id) -> dict:
        structure.delete_company(company_id)
        return _ok("Deleted")
