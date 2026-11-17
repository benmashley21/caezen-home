"""Memory notes through the Caezen Home bridge: save, edit, delete, and the refusals the page can see.

The project folder and Claude's projects folder are temp folders; nothing real is read or written.
"""
from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_memory import encode


def _api(tmp, *, with_memory=True):
    repo = tmp / "Work1"
    repo.mkdir()
    root = tmp / "projects"
    if with_memory:
        (root / encode(str(repo)) / "memory").mkdir(parents=True)
    projects = [
        Project("work1", "WORK1", str(repo), "#0062cc"),
        Project("grp", "Group", "", "#999999"),
        Project("misc", "Misc", str(tmp / "misc"), "#8a94a6", (), "", True),
    ]
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        memory_root=root,
        apps_root=tmp,
        home_dir=tmp,
    )
    return api, root


def _note(name="gantt-export", description="Dates", type_="feedback", body="Use ISO dates."):
    return {"name": name, "description": description, "type": type_, "body": body}


def _files(result):
    return [f["slug"] for f in result["memory"]["files"]]


def test_saving_a_note_writes_it_and_returns_the_refreshed_memory(short_tmp):
    api, _ = _api(short_tmp)
    result = api.save_memory_note("work1", _note())
    assert result["ok"], result["message"]
    assert _files(result) == ["gantt-export"]
    assert result["memory"]["files"][0]["description"] == "Dates"


def test_a_project_with_no_memory_folder_gets_a_plain_one_when_a_note_is_added(short_tmp):
    api, root = _api(short_tmp, with_memory=False)
    result = api.save_memory_note("work1", _note())
    assert result["ok"], result["message"]
    assert (root / encode(str(short_tmp / "Work1")) / "memory" / "gantt-export.md").is_file()


def test_editing_renames_the_note_when_its_name_changes(short_tmp):
    api, _ = _api(short_tmp)
    api.save_memory_note("work1", _note())
    result = api.save_memory_note("work1", _note(name="gantt-dates", body="Changed."), original="gantt-export")
    assert result["ok"], result["message"]
    assert _files(result) == ["gantt-dates"]


def test_deleting_removes_the_note_from_the_refreshed_memory(short_tmp):
    api, _ = _api(short_tmp)
    api.save_memory_note("work1", _note())
    result = api.delete_memory_note("work1", "gantt-export")
    assert result["ok"] and _files(result) == []


def test_a_bad_name_is_refused_with_the_reason_and_nothing_is_saved(short_tmp):
    api, root = _api(short_tmp)
    result = api.save_memory_note("work1", _note(name="Gantt Export"))
    assert result["ok"] is False and "lowercase" in result["message"]
    assert not (root / encode(str(short_tmp / "Work1")) / "memory" / "Gantt Export.md").exists()


def test_a_group_has_no_memory_and_an_unknown_project_is_refused(short_tmp):
    api, _ = _api(short_tmp)
    assert api.save_memory_note("grp", _note())["ok"] is False
    assert api.save_memory_note("nope", _note())["ok"] is False


def test_a_note_that_is_not_an_object_is_refused(short_tmp):
    api, _ = _api(short_tmp)
    result = api.save_memory_note("work1", "just text")
    assert result["ok"] is False


def test_deleting_from_a_project_with_no_memory_folder_says_so(short_tmp):
    api, _ = _api(short_tmp, with_memory=False)
    result = api.delete_memory_note("work1", "gantt-export")
    assert result["ok"] is False and "no memory folder" in result["message"]
