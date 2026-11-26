"""Tests for the safety net when no Projects folder is chosen (no setting, no %USERPROFILE%\\Projects), so the
projects folder falls back to the home folder: project sync pauses, claude-memory {apps} links are left alone,
and folder suggestions are empty. Move plans still work and show full paths."""
import json
from datetime import datetime, timezone
from pathlib import Path

from caezen_app import Api
from caezen_data import Snapshot
from caezen_move import plan_move
from caezen_move_config import memory_changes
from caezen_move_roots import default_roots
from caezen_projects import folder_configured
from caezen_settings import SYNC_PAUSED_NOTE
from caezen_sync import CaezenSync, default_sync
from test_caezen_move_plan import _roots as plan_roots, _row

HOME = r"C:\Users\Jane Smith"
T1 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)


# ----- what counts as chosen -----

def test_a_projects_folder_is_chosen_by_the_setting_or_by_an_existing_home_projects_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert folder_configured({}, home) is False
    assert folder_configured({"projects_folder": str(tmp_path / "Gone")}, home) is False
    (tmp_path / "Work").mkdir()
    assert folder_configured({"projects_folder": str(tmp_path / "Work")}, home) is True
    (home / "Projects").mkdir()
    assert folder_configured({}, home) is True


# ----- a: project sync -----

def _repo_with_newer_copy(tmp_path):
    repo = tmp_path / "claude-memory"
    sync = repo / "_caezen-home"
    sync.mkdir(parents=True)
    (sync / "projects.json").write_text(json.dumps([{"key": "a", "name": "A", "path": "{apps}\\A"}]), encoding="utf-8")
    (sync / "meta.json").write_text(json.dumps({"saved_at": T2.isoformat(), "machine": "other"}), encoding="utf-8")
    return repo


def test_a_paused_sync_neither_imports_nor_exports_and_leaves_local_files_unchanged(tmp_path):
    repo = _repo_with_newer_copy(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    local = json.dumps([{"key": "mine", "name": "Mine", "path": r"C:\Work\Mine"}])
    (data / "projects.json").write_text(local, encoding="utf-8")
    s = CaezenSync(data_dir=data, repo_dir=repo, home=Path(HOME), machine="B", clock=lambda: T1, configured=False)
    assert s.paused is True
    assert s.reconcile() == "skipped"
    assert (data / "projects.json").read_text(encoding="utf-8") == local
    assert not (data / "backups").exists() and not (data / "sync-state.json").exists()
    before = (repo / "_caezen-home" / "meta.json").read_text(encoding="utf-8")
    assert s.export() is False
    assert (repo / "_caezen-home" / "meta.json").read_text(encoding="utf-8") == before


def test_a_chosen_folder_lets_the_same_sync_import(tmp_path):
    repo = _repo_with_newer_copy(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "projects.json").write_text("[]", encoding="utf-8")
    s = CaezenSync(data_dir=data, repo_dir=repo, home=Path(HOME), machine="B", clock=lambda: T1, configured=lambda: True)
    assert s.paused is False and s.reconcile() == "imported"


def test_sync_is_not_paused_without_a_claude_memory_copy(tmp_path):
    s = CaezenSync(data_dir=tmp_path / "d", repo_dir=tmp_path / "none", home=Path(HOME), configured=False)
    assert s.paused is False  # nothing to pause: friends without claude-memory see no note


def test_default_sync_pauses_with_no_setting_and_no_home_projects_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.delenv("CAEZEN_HOME_MEMORY_APPS_DIR", raising=False)
    (tmp_path / "home").mkdir()
    repo = _repo_with_newer_copy(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    s = default_sync(data_dir=data, repo_dir=repo)
    assert s.paused is True
    (tmp_path / "home" / "Projects").mkdir()
    assert s.paused is False
    (tmp_path / "home" / "Projects").rmdir()
    monkeypatch.setenv("CAEZEN_HOME_MEMORY_APPS_DIR", str(tmp_path / "Shared"))
    assert s.paused is False  # the environment variable names the folder


# ----- the Settings note -----

class _Paused:
    def __init__(self, paused):
        self.paused = paused

    def export(self):
        return False


def _folder_row(api):
    sections = api.settings_page()["sections"]
    return next(e for sec in sections for e in sec["entries"] if e["key"] == "projects_folder")


def _api(tmp_path, sync):
    return Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
               home_dir=tmp_path / "Home", sync=sync)


def test_the_projects_folder_row_notes_a_paused_sync_only_when_there_is_a_sync(tmp_path):
    (tmp_path / "Home").mkdir()
    assert _folder_row(_api(tmp_path, _Paused(True)))["note"] == SYNC_PAUSED_NOTE
    assert "note" not in _folder_row(_api(tmp_path, _Paused(False)))
    assert "note" not in _folder_row(_api(tmp_path, None))  # no claude-memory: nothing to say


def test_the_note_wording():
    assert SYNC_PAUSED_NOTE == "Project sync between computers is paused until you choose a Projects folder."


# ----- b: claude-memory {apps} links in moves -----

def _memory_roots(tmp_path, known):
    roots = plan_roots(tmp_path, [])
    roots.apps_root = roots.home  # the fallback
    roots.memory_projects.parent.mkdir(parents=True, exist_ok=True)
    roots.memory_apps_known = known
    roots.memory_projects.write_text(json.dumps({"Foo": "{apps}/Foo", "Bar": "~/Bar", "_home": "~"}), encoding="utf-8")
    return roots


def test_apps_links_are_left_alone_with_a_warning_when_no_projects_folder_is_chosen(short_tmp):
    roots = _memory_roots(short_tmp, False)
    updates = [("foo", str(roots.home / "Foo"), str(roots.home / "Grp" / "Foo")),
               ("bar", str(roots.home / "Bar"), str(roots.home / "Grp" / "Bar"))]
    warnings = []
    changes = memory_changes(roots, updates, warnings)
    assert changes == [("Bar", "~/Bar", "~/Grp/Bar")]  # ~ links work as before
    assert warnings == ["claude-memory links that use {apps} weren't updated: choose a Projects folder in Settings."]


def test_apps_links_are_resolved_as_before_when_a_projects_folder_is_chosen(short_tmp):
    roots = _memory_roots(short_tmp, True)
    roots.apps_root = short_tmp / "Work"
    updates = [("foo", str(roots.apps_root / "Foo"), str(roots.apps_root / "Grp" / "Foo"))]
    warnings = []
    assert memory_changes(roots, updates, warnings) == [("Foo", "{apps}/Foo", "{apps}/Grp/Foo")]
    assert warnings == []


def test_no_warning_without_any_apps_link(short_tmp):
    roots = _memory_roots(short_tmp, False)
    roots.memory_projects.write_text(json.dumps({"Bar": "~/Bar"}), encoding="utf-8")
    warnings = []
    memory_changes(roots, [], warnings)
    assert warnings == []


def test_the_real_roots_know_the_folder_unless_told_otherwise(monkeypatch):
    monkeypatch.delenv("CAEZEN_HOME_MEMORY_APPS_DIR", raising=False)
    assert default_roots(apps_root=Path("E:/Work")).memory_apps_known is True
    assert default_roots(apps_root=Path.home(), apps_known=False).memory_apps_known is False
    monkeypatch.setenv("CAEZEN_HOME_MEMORY_APPS_DIR", "F:/Shared/Apps")
    assert default_roots(apps_root=Path.home(), apps_known=False).memory_apps_known is True


# ----- c: folder suggestions -----

def test_no_suggestions_while_the_projects_folder_is_the_home_folder(tmp_path):
    home = tmp_path / "Home"
    (home / "Documents").mkdir(parents=True)
    api = _api(tmp_path, None)
    assert api.get_data()["suggestions"] == []
    assert api.suggestions()["data"] == []
    (home / "Projects").mkdir()
    (home / "Projects" / "Site").mkdir()
    assert [s["name"] for s in api.get_data()["suggestions"]] == ["Site"]
    assert [s["name"] for s in api.suggestions()["data"]] == ["Site"]


# ----- d: moves still plan, with full paths shown -----

def test_a_plan_with_the_home_folder_as_projects_folder_shows_the_full_target_paths(short_tmp):
    rows = [_row("grp", "Group"), _row("alpha", "Alpha", "")]
    roots = plan_roots(short_tmp, rows)
    roots.apps_root = roots.home
    (roots.home / "Alpha").mkdir(parents=True)
    rows[1]["path"] = str(roots.home / "Alpha")
    roots.projects_file.write_text(json.dumps(rows), encoding="utf-8")
    result = plan_move("alpha", "grp", roots)
    assert result["ok"]
    details = [s["detail"] for s in result["steps"]]
    assert f"Create group folder {roots.home / 'Group'}" in details
    assert f"Move folder {roots.home / 'Alpha'} → {roots.home / 'Group' / 'Alpha'}" in details
