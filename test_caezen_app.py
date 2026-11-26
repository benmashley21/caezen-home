"""Tests for the Caezen Home desktop bridge (caezen_app.Api).

No real processes or windows: the process spawner, loaders and clock are injected, and the
chat folders are real temp directories so the folder checks behave as in the app.
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from caezen_app import Api, _tab_title
from caezen_data import Chat, ConfigError, Live, Project, Snapshot, load_projects
from caezen_projects import ProjectStore

NOW = int(datetime(2026, 11, 16, 15, 0).timestamp() * 1000)
MIN = 60_000


def make_projects(tmp: Path) -> list[Project]:
    apps = tmp / "Apps"
    (apps / "ZETA_WORK1").mkdir(parents=True)
    (apps / "AlphaApp").mkdir(parents=True)
    (tmp / "Misc").mkdir()
    return [
        Project("alphaapp", "AlphaApp", str(apps / "AlphaApp"), "#8b7fe0", ("alphaapp",)),
        Project("work1", "WORK1 · Beta", str(apps / "ZETA_WORK1"), "#5b96ad", ("work1", "beta")),
        Project("misc", "Misc", str(tmp / "Misc"), "#8a94a6", (), "laptop & ad-hoc", True),
    ]


class Harness:
    """Builds an Api over fixed chats, recording every process the Api would start."""

    def __init__(self, tmp: Path, chats=None, live=None, projects=None, terms=None, claude_path=None):
        self.tmp = tmp
        self.projects = projects if projects is not None else make_projects(tmp)
        self.chats = chats if chats is not None else default_chats(tmp)
        self.live = live if live is not None else {"c1": Live("abcd1234", "busy")}
        self.assign_path = tmp / "assign.json"
        self.spawned = []
        self.snapshot_calls = 0
        self.fail_spawn = None
        self.api = Api(
            snapshot_loader=self._snapshot,
            projects_loader=lambda: self.projects,
            assign_path=self.assign_path,
            spawn=self._spawn,
            now_ms=lambda: NOW,
            apps_root=tmp / "Apps",
            memory_root=tmp / "claude-projects",
            home_dir=tmp,
            terms=terms,
            claude_path=claude_path,
        )

    def _snapshot(self):
        self.snapshot_calls += 1
        return Snapshot(chats=list(self.chats), live=dict(self.live), errors=[])

    def _spawn(self, argv, cwd=None):
        if self.fail_spawn is not None:
            raise self.fail_spawn
        self.spawned.append((argv, cwd))


def default_chats(tmp: Path) -> list[Chat]:
    apps = tmp / "Apps"
    return [
        Chat("c1", "Beta Logic App", NOW - 5 * MIN, 12, str(apps / "ZETA_WORK1")),
        Chat("c2", "Fix alphaapp build", NOW - 3 * 60 * MIN, 4, str(apps / "AlphaApp")),
        Chat("c3", "Random thing", NOW - 2 * 24 * 60 * MIN, 2, str(tmp / "Gone")),
    ]


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path)


def chat_by_id(data, cid):
    return next(c for c in data["chats"] if c["id"] == cid)


# ----- get_data / refresh -----


def test_get_data_has_the_ui_shape_with_assignment_and_session_keyed_live(h):
    data = h.api.get_data()

    assert set(data) == {"projects", "chats", "live", "now", "suggestions", "projects_folder", "needs", "variant", "scan_failed", "term_chats"}
    assert data["now"] == NOW
    assert chat_by_id(data, "c1")["project"] == "work1"
    assert chat_by_id(data, "c2")["project"] == "alphaapp"
    assert chat_by_id(data, "c3")["project"] == "misc"
    assert set(chat_by_id(data, "c1")) == {"id", "title", "mtime", "msgs", "cwd", "project", "pinned", "archived", "job"}
    assert set(data["projects"][0]) == {"key", "name", "path", "color", "sub", "misc", "keywords", "archived",
                                        "memory_count", "has_claude_md", "agent_count", "git", "health", "parent", "children", "depth",
                                        "is_group", "hidden", "total_chats", "total_memory"}
    assert data["projects"][0]["keywords"] == ["alphaapp"]
    assert data["live"] == {"c1": {"id": "abcd1234", "status": "busy"}}
    json.dumps(data)  # must be JSON-serialisable for pywebview


def test_get_data_applies_manual_override_from_assign_file(h):
    h.assign_path.write_text(json.dumps({"c3": "alphaapp"}), encoding="utf-8")

    assert chat_by_id(h.api.get_data(), "c3")["project"] == "alphaapp"


def test_get_data_is_cached_and_refresh_reloads(h):
    h.api.get_data()
    h.api.get_data()
    assert h.snapshot_calls == 1

    h.chats.append(Chat("c9", "New one", NOW, 1, ""))
    assert len(h.api.get_data()["chats"]) == 3  # cache still in use
    data = h.api.refresh()

    assert h.snapshot_calls == 2
    assert len(data["chats"]) == 4


def test_bad_projects_file_returns_empty_payload_with_message(h):
    def broken():
        raise ConfigError("projects.json is invalid: boom")

    h.api._projects_loader = broken
    data = h.api.get_data()

    assert data["ok"] is False
    assert "projects.json is invalid" in data["message"]
    assert data["projects"] == [] and data["chats"] == []


def test_unexpected_loader_error_never_raises_into_js(h):
    def explode():
        raise RuntimeError("disk on fire")

    h.api._snapshot_loader = explode
    data = h.api.refresh()

    assert data["ok"] is False
    assert "disk on fire" in data["message"]


# ----- open_chat -----


def test_open_live_chat_attaches_in_a_new_windows_terminal_tab(h):
    result = h.api.open_chat("c1")

    assert result == {"ok": True, "message": "Opened “Beta Logic App” in a new tab"}
    argv, cwd = h.spawned[0]
    folder = str(h.tmp / "Apps" / "ZETA_WORK1")
    assert argv == [
        "wt.exe", "-w", "0", "nt", "--title", "Beta Logic App", "--suppressApplicationTitle",
        "-d", folder, "pwsh", "-NoLogo", "-NoExit", "-Command", "claude attach abcd1234",
    ]
    assert cwd == folder


def test_open_idle_chat_resumes_in_its_own_folder(h):
    result = h.api.open_chat("c2")

    assert result["ok"] is True
    argv, cwd = h.spawned[0]
    folder = str(h.tmp / "Apps" / "AlphaApp")
    assert argv[-1] == "claude --resume c2"
    assert argv[argv.index("-d") + 1] == folder
    assert cwd == folder


def test_open_idle_chat_with_missing_folder_is_refused(h):
    result = h.api.open_chat("c3")

    assert result["ok"] is False
    assert "Folder not found" in result["message"]
    assert h.spawned == []


def test_open_live_chat_with_missing_folder_falls_back_to_home(h):
    h.chats[0] = Chat("c1", "Beta Logic App", NOW, 12, str(h.tmp / "Gone"))
    h.api.open_chat("c1")

    argv, cwd = h.spawned[0]
    assert argv[argv.index("-d") + 1] == str(Path.home())
    assert cwd == str(Path.home())


def test_open_chat_unknown_id_is_refused(h):
    result = h.api.open_chat("nope")

    assert result["ok"] is False
    assert h.spawned == []


def test_open_live_chat_with_unsafe_short_id_is_refused(h):
    h.live = {"c1": Live("abc; calc", "busy")}
    result = h.api.open_chat("c1")

    assert result["ok"] is False
    assert h.spawned == []


def test_semicolons_are_stripped_and_long_titles_truncated_in_tab_titles(h):
    h.chats[1] = Chat("c2", "Fix; the; build " + "x" * 40, NOW, 4, str(h.tmp / "Apps" / "AlphaApp"))
    h.api.open_chat("c2")

    argv, _ = h.spawned[0]
    title = argv[argv.index("--title") + 1]
    assert ";" not in title
    assert len(title) <= 40
    assert title.endswith("…")


def test_tab_title_collapses_spaces_and_keeps_short_titles(h):
    assert _tab_title("Fix;  a   build") == "Fix a build"
    assert _tab_title("x" * 41) == "x" * 39 + "…"


def test_spawn_failure_becomes_a_message_not_an_exception(h):
    h.fail_spawn = FileNotFoundError("no wt")
    result = h.api.open_chat("c2")

    assert result["ok"] is False
    assert "wt.exe" in result["message"]


# ----- new_chat / open_folder -----


def test_new_chat_runs_claude_in_the_project_folder(h):
    result = h.api.new_chat("alphaapp")

    assert result == {"ok": True, "message": "Started a new AlphaApp chat"}
    argv, cwd = h.spawned[0]
    folder = str(h.tmp / "Apps" / "AlphaApp")
    assert argv[-5:] == ["pwsh", "-NoLogo", "-NoExit", "-Command", "claude"]
    assert argv[argv.index("-d") + 1] == folder
    assert cwd == folder


def test_new_chat_with_missing_folder_is_refused(h):
    h.projects[0] = Project("alphaapp", "AlphaApp", str(h.tmp / "Nope"), "#8b7fe0", ("alphaapp",))
    result = h.api.new_chat("alphaapp")

    assert result["ok"] is False
    assert "Folder not found" in result["message"]
    assert h.spawned == []


def test_new_chat_unknown_project_is_refused(h):
    assert h.api.new_chat("nope")["ok"] is False
    assert h.spawned == []


def test_open_folder_starts_explorer_on_the_project_path(h):
    result = h.api.open_folder("work1")

    assert result["ok"] is True
    argv, _ = h.spawned[0]
    assert argv == ["explorer.exe", str(h.tmp / "Apps" / "ZETA_WORK1")]


def test_open_folder_unknown_project_is_refused(h):
    assert h.api.open_folder("nope")["ok"] is False
    assert h.spawned == []


# ----- move_chat -----


def test_move_chat_saves_override_and_returns_fresh_data(h):
    result = h.api.move_chat("c3", "work1")

    assert result["ok"] is True
    assert result["message"] == "Moved “Random thing” to WORK1 · Beta"
    assert json.loads(h.assign_path.read_text(encoding="utf-8")) == {"c3": "work1"}
    assert chat_by_id(result["data"], "c3")["project"] == "work1"
    assert chat_by_id(h.api.get_data(), "c3")["project"] == "work1"


def test_move_chat_unknown_chat_or_project_is_refused_and_writes_nothing(h):
    assert h.api.move_chat("nope", "work1")["ok"] is False
    assert h.api.move_chat("c3", "nope")["ok"] is False
    assert not h.assign_path.exists()


def test_move_chat_refuses_to_overwrite_an_unreadable_assign_file(h):
    h.assign_path.write_text("[not a dict", encoding="utf-8")
    result = h.api.move_chat("c3", "work1")

    assert result["ok"] is False
    assert h.assign_path.read_text(encoding="utf-8") == "[not a dict"


# ----- project management -----


class PM:
    """An Api whose projects live in a real temp projects.json, so edits round-trip through disk."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        apps = tmp / "Apps"
        for folder in ("AlphaApp", "ZETA_WORK1", "Acorn Farms", "WLM"):
            (apps / folder).mkdir(parents=True)
        (tmp / "Misc").mkdir()
        self.path = tmp / "projects.json"
        self.path.write_text(json.dumps([
            {"key": "alphaapp", "name": "AlphaApp", "path": str(apps / "AlphaApp"), "color": "#8b7fe0",
             "keywords": ["alphaapp"]},
            {"key": "work1", "name": "WORK1 · Beta", "path": str(apps / "ZETA_WORK1"), "color": "#5b96ad",
             "keywords": ["work1"]},
            {"key": "misc", "name": "Misc", "sub": "laptop & ad-hoc", "path": str(tmp / "Misc"),
             "color": "#8a94a6", "keywords": [], "misc": True},
        ], indent=2), encoding="utf-8")
        self.picked = []
        self.picker_result = [str(apps / "WLM")]
        self.api = Api(
            snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]),
            projects_loader=lambda: load_projects(self.path),
            assign_path=tmp / "assign.json",
            spawn=lambda argv, cwd=None: None,
            now_ms=lambda: NOW,
            store=ProjectStore(self.path),
            apps_root=apps,
            folder_picker=self._picker,
        )

    def _picker(self, start):
        self.picked.append(start)
        if isinstance(self.picker_result, Exception):
            raise self.picker_result
        return self.picker_result


@pytest.fixture
def pm(tmp_path):
    return PM(tmp_path)


def project_by_key(data, key):
    return next(p for p in data["projects"] if p["key"] == key)


def test_get_data_marks_archived_projects_and_lists_suggestions(pm):
    pm.api.set_archived("work1", True)
    data = pm.api.get_data()

    assert project_by_key(data, "work1")["archived"] is True
    assert project_by_key(data, "alphaapp")["archived"] is False
    assert [s["name"] for s in data["suggestions"]] == ["Acorn Farms", "WLM"]


def test_add_project_returns_ok_message_and_fresh_data_with_the_new_project(pm):
    result = pm.api.add_project("WLM", str(pm.tmp / "Apps" / "WLM"), "#c9a24a", ["welsh hills"])

    assert result["ok"] is True
    assert result["message"] == "Added WLM"
    assert [p["key"] for p in result["data"]["projects"]][-2:] == ["wlm", "misc"]
    assert project_by_key(result["data"], "wlm")["keywords"] == ["welsh hills"]
    assert [s["name"] for s in result["data"]["suggestions"]] == ["Acorn Farms"]


def test_add_project_with_a_duplicate_folder_is_refused_without_raising(pm):
    result = pm.api.add_project("Again", str(pm.tmp / "Apps" / "AlphaApp"), "#8b7fe0", [])

    assert result["ok"] is False
    assert "already belongs to AlphaApp" in result["message"]
    assert "data" not in result


def test_add_project_with_a_corrupt_file_returns_a_message(pm):
    pm.path.write_text("[oops", encoding="utf-8")
    result = pm.api.add_project("X", str(pm.tmp / "Apps" / "WLM"), "#c9a24a", [])

    assert result["ok"] is False
    assert "projects.json is invalid" in result["message"]


def test_add_project_without_a_store_is_refused(h):
    result = h.api.add_project("X", str(h.tmp / "Apps" / "AlphaApp"), "#c9a24a", [])

    assert result["ok"] is False
    assert h.spawned == []


def test_edit_project_returns_fresh_data_with_the_change(pm):
    result = pm.api.edit_project("work1", {"name": "WORK1", "color": "#0062cc"})

    assert result["ok"] is True
    assert project_by_key(result["data"], "work1")["name"] == "WORK1"
    assert project_by_key(result["data"], "work1")["color"] == "#0062cc"


def test_edit_project_rejects_a_bad_colour_with_a_message(pm):
    result = pm.api.edit_project("work1", {"color": "blue"})

    assert result["ok"] is False
    assert "colour" in result["message"]


def test_set_archived_round_trips_and_misc_is_refused(pm):
    archived = pm.api.set_archived("alphaapp", True)
    assert archived["ok"] is True
    assert project_by_key(archived["data"], "alphaapp")["archived"] is True
    assert archived["message"] == "Archived AlphaApp"

    back = pm.api.set_archived("alphaapp", False)
    assert project_by_key(back["data"], "alphaapp")["archived"] is False
    assert back["message"] == "Unarchived AlphaApp"

    refused = pm.api.set_archived("misc", True)
    assert refused["ok"] is False
    assert "Misc can't be archived" in refused["message"]


def test_reorder_project_moves_among_siblings_and_refuses_misc_and_other_parents(pm):
    moved = pm.api.reorder_project("work1", "alphaapp")
    assert moved["ok"] is True
    assert [p["key"] for p in moved["data"]["projects"]][:2] == ["work1", "alphaapp"]

    refused = pm.api.reorder_project("misc", "alphaapp")
    assert refused["ok"] is False and "Misc" in refused["message"]


def test_choose_folder_returns_the_picked_path_and_starts_at_the_given_folder(pm):
    result = pm.api.choose_folder(str(pm.tmp / "Apps"))

    assert result == {"ok": True, "path": str(pm.tmp / "Apps" / "WLM"), "message": "Folder chosen"}
    assert pm.picked == [str(pm.tmp / "Apps")]


def test_choose_folder_when_cancelled_is_ok_false(pm):
    pm.picker_result = None
    result = pm.api.choose_folder("")

    assert result["ok"] is False
    assert "No folder" in result["message"]


def test_choose_folder_when_the_dialog_fails_never_raises(pm):
    pm.picker_result = RuntimeError("dialog broke")
    result = pm.api.choose_folder("")

    assert result["ok"] is False
    assert "dialog broke" in result["message"]


def test_suggestions_method_uses_the_ok_envelope(pm):
    result = pm.api.suggestions()

    assert result["ok"] is True
    assert [s["name"] for s in result["data"]] == ["Acorn Farms", "WLM"]


# ----- window icon (Windows call returns False when there is nothing to set) -----


def test_apply_window_icon_is_false_when_the_icon_file_is_missing(tmp_path):
    from caezen_win import apply_window_icon

    assert apply_window_icon(icon=tmp_path / "missing.ico") is False


def test_apply_window_icon_is_false_when_no_window_has_that_title():
    from caezen_win import apply_window_icon

    assert apply_window_icon(title="No such Caezen window 4f1c") is False


def test_closing_the_window_is_refused_while_a_move_runs_and_allowed_otherwise(monkeypatch):
    import caezen_app

    shown = []
    monkeypatch.setattr(caezen_app, "tell_move_in_progress", lambda: shown.append(True))
    api = Api()
    assert caezen_app._close_allowed(api) is True
    api._moving = True
    assert caezen_app._close_allowed(api) is False
    assert shown == [True]


def test_get_data_carries_the_projects_folder_and_follows_the_setting(tmp_path):
    h = Harness(tmp_path)
    assert h.api.get_data()["projects_folder"] == str(tmp_path / "Apps")  # an injected folder wins
    live = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
               home_dir=tmp_path / "Home")
    (tmp_path / "Home").mkdir()
    assert live.get_data()["projects_folder"] == str(tmp_path / "Home")  # no setting, no Apps folder: the home folder
    (tmp_path / "Home").joinpath("ExampleCloud", "ExampleCloud - Documents", "Studio", "Apps").mkdir(parents=True)
    assert live.get_data()["projects_folder"].endswith("Apps")  # the automatic folder, as before on the main machine


def test_the_move_roots_use_the_projects_folder_in_effect(tmp_path):
    h = Harness(tmp_path)
    assert h.api._move_roots().apps_root == tmp_path / "Apps"


def test_the_real_move_roots_keep_memory_apps_fixed_under_home():
    from caezen_move_roots import default_roots
    from caezen_projects import AUTO_APPS_PARTS
    roots = default_roots(apps_root=Path("E:/Work"))
    assert roots.apps_root == Path("E:/Work")
    assert roots.memory_apps == Path.home().joinpath(*AUTO_APPS_PARTS)
