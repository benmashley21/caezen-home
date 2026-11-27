"""Tests for the sync opt-outs: a project marked local_only (and its sub-projects) stays out of the synced copy and out
of every comparison, and the machine-wide "Sync projects with my other computers" switch holds all sync like a pause.

Machine A and machine B share one claude-memory folder, as in test_caezen_sync_live.
"""
import json
from datetime import datetime, timezone

from caezen_sync import CaezenSync, default_sync
from caezen_sync_scope import local_only_keys, merge_local_only, shared_view
from test_caezen_sync import APPS_A, APPS_B, HOME_A, HOME_B, LOCAL_STATE, T1, T2, make_repo, sync_dir, syncer

T3 = datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc)
T4 = datetime(2026, 11, 4, 9, 0, tzinfo=timezone.utc)


def rows_for(apps: str, home: str, secret=True) -> list:
    return [
        {"key": "home", "name": "Home", "path": "", "color": "#111111", "misc": True, "keywords": []},
        {"key": "shared", "name": "Shared", "path": apps + r"\Shared", "color": "#222222"},
        {"key": "secret", "name": "Secret", "path": apps + r"\Secret", "color": "#333333", **({"local_only": True} if secret else {})},
        {"key": "secret-kid", "name": "Secret kid", "path": apps + r"\Secret\Kid", "color": "#333333", "parent": "secret"},
        {"key": "dotfiles", "name": "Dotfiles", "path": home + r"\dotfiles", "color": "#444444"},
    ]


def write(data, name, obj):
    data.mkdir(parents=True, exist_ok=True)
    (data / name).write_text(json.dumps(obj, indent=2), encoding="utf-8")


def read(data, name):
    return json.loads((data / name).read_text(encoding="utf-8"))


def seed(data, apps, home, secret=True):
    write(data, "projects.json", rows_for(apps, home, secret))
    write(data, "assign.json", {"c1": "shared", "c2": "secret", "c3": "secret-kid"})
    write(data, "chat-state.json", {"c1": {"pinned": True}, "c2": {"pinned": True}, "c3": {"pinned": True},
                                    "c4": {"pinned": True}, "c5": {"pinned": True}})
    # c4 has no override but its folder is inside Secret; c5 is not known at all
    write(data, "chats-cache.json", {
        str(data / "projects" / "x" / "c4.jsonl"): {"key": "k", "data": {"title": "x", "msgs": 1, "cwd": apps + r"\Secret\deep", "stamp": 0}},
    })


def keys(data):
    return [r["key"] for r in read(data, "projects.json")]


def a_and_b(tmp_path, secret_on_a=True):
    """A holds a local-only 'secret' project and has exported; B has imported the shared copy."""
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    seed(data_a, APPS_A, HOME_A, secret_on_a)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T1).reconcile() == "imported"
    return data_a, data_b, repo


# ----- which projects are local-only -----


def test_local_only_covers_the_project_and_every_sub_project():
    rows = rows_for("C:\\A", "C:\\H")
    rows.append({"key": "deep", "name": "d", "path": "", "color": "#000000", "parent": "secret-kid"})
    assert local_only_keys(rows) == {"secret", "secret-kid", "deep"}


def test_a_flag_on_a_sub_project_or_on_misc_is_ignored():
    rows = [{"key": "m", "name": "M", "misc": True, "local_only": True, "path": "", "color": "#1"},
            {"key": "p", "name": "P", "path": "", "color": "#1"},
            {"key": "k", "name": "K", "path": "", "color": "#1", "parent": "p", "local_only": True}]
    assert local_only_keys(rows) == set()


def test_bad_rows_never_raise():
    assert local_only_keys("nope") == set()
    assert local_only_keys([1, None, {"key": ["x"], "parent": ["y"], "local_only": True}, {"key": "a", "local_only": "yes"}]) == set()
    assert shared_view({"projects.json": {"not": "a list"}, "assign.json": [1]}, None) == {"projects.json": {"not": "a list"}, "assign.json": [1]}


# ----- export -----


def test_export_leaves_out_local_only_projects_their_sub_projects_assignments_and_chat_state(tmp_path):
    data_a, _, repo = a_and_b(tmp_path)
    synced = sync_dir(repo)
    assert [r["key"] for r in read(synced, "projects.json")] == ["home", "shared", "dotfiles"]
    assert read(synced, "assign.json") == {"c1": "shared"}
    # c2, c3 by assign.json; c4 by its folder under the project; c5 maps nowhere known so it is shared
    assert sorted(read(synced, "chat-state.json")) == ["c1", "c5"]
    assert "Secret" not in (synced / "projects.json").read_text(encoding="utf-8")
    assert keys(data_a) == ["home", "shared", "secret", "secret-kid", "dotfiles"]  # local files are untouched


def test_an_assign_override_to_a_shared_project_beats_the_chats_folder(tmp_path):
    repo = make_repo(tmp_path)
    data = tmp_path / "a"
    seed(data, APPS_A, HOME_A)
    write(data, "assign.json", {"c4": "shared"})
    syncer(data, repo, HOME_A, "LAPTOP-A", T1).export()
    assert "c4" in read(sync_dir(repo), "chat-state.json")


def test_without_any_local_only_project_the_export_is_unchanged(tmp_path):
    repo = make_repo(tmp_path)
    data = tmp_path / "a"
    seed(data, APPS_A, HOME_A, secret=False)
    syncer(data, repo, HOME_A, "LAPTOP-A", T1).export()
    assert keys(sync_dir(repo)) == keys(data)
    assert sorted(read(sync_dir(repo), "assign.json")) == ["c1", "c2", "c3"]


# ----- import -----


def test_import_replaces_the_shared_part_and_keeps_local_only_rows_in_place(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    # B marks nothing; B has its own local-only project between shared and dotfiles
    rows = read(data_b, "projects.json")
    rows.insert(2, {"key": "mine", "name": "Mine", "path": APPS_B + r"\Mine", "color": "#555555", "local_only": True})
    rows.insert(3, {"key": "mine-kid", "name": "Mine kid", "path": APPS_B + r"\Mine\Kid", "color": "#555555", "parent": "mine"})
    write(data_b, "projects.json", rows)
    write(data_b, "assign.json", {**read(data_b, "assign.json"), "m1": "mine"})
    write(data_b, "chat-state.json", {**read(data_b, "chat-state.json"), "m1": {"pinned": True}})
    # A renames a shared project and saves
    rows_a = read(data_a, "projects.json")
    rows_a[1]["name"] = "Renamed"
    write(data_a, "projects.json", rows_a)
    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True

    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.check() == "imported"

    assert keys(data_b) == ["home", "shared", "mine", "mine-kid", "dotfiles"]
    assert read(data_b, "projects.json")[1]["name"] == "Renamed"
    assert read(data_b, "projects.json")[2]["path"] == APPS_B + r"\Mine"
    assert read(data_b, "assign.json")["m1"] == "mine"
    assert read(data_b, "chat-state.json")["m1"] == {"pinned": True}
    assert b.status()["conflict"] is None
    assert list((data_b / "backups").glob("*-sync-import"))


def test_a_local_only_block_with_no_anchor_goes_first_and_one_after_the_last_block_goes_after_its_sub_projects():
    local = [{"key": "mine", "name": "m", "local_only": True}, {"key": "a", "name": "a"}, {"key": "a-kid", "name": "k", "parent": "a"},
             {"key": "mine2", "name": "m2", "local_only": True}, {"key": "b", "name": "b"}]
    incoming = [{"key": "a", "name": "A2"}, {"key": "a-kid", "name": "K2", "parent": "a"}, {"key": "b", "name": "B2"},
                {"key": "new", "name": "N"}]
    out = merge_local_only({"projects.json": incoming}, {"projects.json": local}, None, lambda *a: None)["projects.json"]
    assert [r["key"] for r in out] == ["mine", "a", "a-kid", "mine2", "b", "new"]


def test_a_clashing_key_keeps_the_local_row_and_logs_once(tmp_path, caplog):
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    seed(data_a, APPS_A, HOME_A, secret=False)  # A shares a project with the key "secret"
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    seed(data_b, APPS_B, HOME_B, secret=True)  # B has its own local-only "secret"
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b._write_local_state(T1.isoformat(timespec="seconds"), "x", None)  # agreed earlier, so the copy is "newer" later
    with caplog.at_level("WARNING", logger="caezen_sync"):
        b._import(json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8")))
        b._import(json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8")))
    assert [r["name"] for r in read(data_b, "projects.json") if r["key"] == "secret"] == ["Secret"]
    assert read(data_b, "projects.json")[[r["key"] for r in read(data_b, "projects.json")].index("secret")]["path"] == APPS_B + r"\Secret"
    assert len([r for r in caplog.records if "key 'secret'," in r.getMessage()]) == 1


def test_bad_incoming_or_local_data_is_left_alone():
    assert merge_local_only({"projects.json": "x"}, {"projects.json": [{"key": "a", "local_only": True}]}, None, lambda *a: None) == {"projects.json": "x"}
    assert merge_local_only({"projects.json": [{"key": "b"}]}, {"projects.json": "x"}, None, lambda *a: None) == {"projects.json": [{"key": "b"}]}
    assert merge_local_only({"projects.json": [3, None]}, {"projects.json": [{"key": "a", "local_only": True}]}, None, lambda *a: None)["projects.json"] == [{"key": "a", "local_only": True}, 3, None]


# ----- the comparison works on the shared part only -----


def test_editing_a_local_only_project_neither_exports_nor_conflicts(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    before = (sync_dir(repo) / "meta.json").read_text(encoding="utf-8")
    rows = read(data_a, "projects.json")
    rows[2]["name"] = "Secret renamed"
    rows[3]["keywords"] = ["new"]
    write(data_a, "projects.json", rows)
    write(data_a, "assign.json", {**read(data_a, "assign.json"), "c9": "secret"})
    a = syncer(data_a, repo, HOME_A, "LAPTOP-A", T3)

    assert a.export() is False
    assert (sync_dir(repo) / "meta.json").read_text(encoding="utf-8") == before
    assert a.check() == "same" and a.status()["conflict"] is None


def test_a_local_only_edit_here_does_not_turn_the_other_computers_save_into_a_conflict(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    rows = read(data_a, "projects.json")
    rows[2]["name"] = "Secret renamed"  # local-only edit on A
    rows[1]["name"] = "Shared 2"  # shared edit on A
    write(data_a, "projects.json", rows)
    b_rows = read(data_b, "projects.json")  # B edits nothing shared but has its own local-only project
    b_rows.insert(2, {"key": "mine", "name": "Mine", "path": APPS_B + r"\Mine", "color": "#1", "local_only": True})
    write(data_b, "projects.json", b_rows)
    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True

    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.check() == "imported"
    assert b.status()["conflict"] is None
    assert "mine" in keys(data_b)


def test_making_a_project_local_only_exports_its_removal_and_the_other_computer_drops_it_with_a_backup(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path, secret_on_a=False)
    assert "secret" in keys(sync_dir(repo)) and "secret" in keys(data_b)
    rows = read(data_a, "projects.json")
    rows[2]["local_only"] = True
    write(data_a, "projects.json", rows)

    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True
    assert keys(sync_dir(repo)) == ["home", "shared", "dotfiles"]
    assert "c2" not in read(sync_dir(repo), "assign.json")

    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.check() == "imported"
    assert keys(data_b) == ["home", "shared", "dotfiles"]
    backup = next((data_b / "backups").glob("*-sync-import"))
    assert "secret" in [r["key"] for r in json.loads((backup / "projects.json").read_text(encoding="utf-8"))]


def test_sharing_it_again_exports_it_normally(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    assert "secret" not in keys(sync_dir(repo))
    rows = read(data_a, "projects.json")
    del rows[2]["local_only"]
    write(data_a, "projects.json", rows)

    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True
    assert keys(sync_dir(repo)) == ["home", "shared", "secret", "secret-kid", "dotfiles"]
    assert read(sync_dir(repo), "assign.json") == {"c1": "shared", "c2": "secret", "c3": "secret-kid"}
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).check() == "imported"
    assert keys(data_b) == ["home", "shared", "secret", "secret-kid", "dotfiles"]


def test_the_recorded_fingerprint_ignores_local_only_data(tmp_path):
    data_a, _, _ = a_and_b(tmp_path)
    before = read(data_a, LOCAL_STATE)["fingerprint"]
    rows = read(data_a, "projects.json")
    rows[2]["name"] = "changed"
    write(data_a, "projects.json", rows)
    a = syncer(data_a, tmp_path / "claude-memory", HOME_A, "LAPTOP-A", T3)
    assert a._local_changed(a._payload()) is False
    assert read(data_a, LOCAL_STATE)["fingerprint"] == before


def test_two_computers_through_one_shared_folder(tmp_path):
    """Each has its own local-only project; shared edits flow both ways; neither ever sees the other's local-only one."""
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    seed(data_a, APPS_A, HOME_A)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    syncer(data_b, repo, HOME_B, "DESKTOP", T1).reconcile()
    rows = read(data_b, "projects.json")
    rows.insert(1, {"key": "bsecret", "name": "B secret", "path": APPS_B + r"\BS", "color": "#9", "local_only": True})
    rows[2]["name"] = "Shared by B"
    write(data_b, "projects.json", rows)
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T2).export() is True
    assert "bsecret" not in keys(sync_dir(repo))

    a = syncer(data_a, repo, HOME_A, "LAPTOP-A", T3)
    assert a.check() == "imported"
    assert keys(data_a) == ["home", "shared", "secret", "secret-kid", "dotfiles"]
    assert read(data_a, "projects.json")[1]["name"] == "Shared by B"
    assert read(data_a, "assign.json")["c2"] == "secret"
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T4).check() == "same"
    assert "bsecret" in keys(data_b)


# ----- the machine-wide switch -----


def with_switch(data, repo, home, machine, now, on):
    s = syncer(data, repo, home, machine, now)
    s._switch = lambda: on[0]
    return s


def test_switched_off_means_no_import_no_export_no_check_and_no_banner(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    rows = read(data_a, "projects.json")
    rows[1]["name"] = "A news"
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()
    on = [True]
    b_rows = read(data_b, "projects.json")
    b_rows[2]["name"] = "B edit"
    write(data_b, "projects.json", b_rows)
    b = with_switch(data_b, repo, HOME_B, "DESKTOP", T3, on)
    assert b.check() == "conflict"
    assert b.status()["conflict"]

    on[0] = False
    snapshot = {p.name: p.read_bytes() for p in (sync_dir(repo)).iterdir()}
    local_before = (data_b / "projects.json").read_bytes()
    assert b.check() == "skipped"
    assert b.status()["conflict"] is None
    assert b.export() is False
    assert b.reconcile() == "skipped"
    assert b.resolve("theirs") == "skipped"
    assert {p.name: p.read_bytes() for p in sync_dir(repo).iterdir()} == snapshot
    assert (data_b / "projects.json").read_bytes() == local_before


def test_switching_back_on_runs_a_conflict_aware_reconcile_not_a_blind_overwrite(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    on = [False]
    b = with_switch(data_b, repo, HOME_B, "DESKTOP", T3, on)
    assert b.check() == "skipped"  # off: the reconcile is owed
    rows = read(data_a, "projects.json")
    rows[1]["name"] = "A news"
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()
    b_rows = read(data_b, "projects.json")
    b_rows[2]["name"] = "B edit while off"
    write(data_b, "projects.json", b_rows)

    on[0] = True
    assert b.export() is False  # the pending reconcile runs first and finds both sides changed
    assert b.status()["conflict"] == {"machine": "LAPTOP-A"}
    assert read(data_b, "projects.json")[2]["name"] == "B edit while off"
    assert read(sync_dir(repo), "projects.json")[1]["name"] == "A news"


def test_switching_back_on_with_only_the_other_side_changed_imports(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path)
    on = [False]
    b = with_switch(data_b, repo, HOME_B, "DESKTOP", T3, on)
    b.check()
    rows = read(data_a, "projects.json")
    rows[1]["name"] = "A news"
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()
    on[0] = True
    assert b.check() == "imported"
    assert read(data_b, "projects.json")[1]["name"] == "A news"


def test_the_switch_is_not_a_pause_for_a_missing_projects_folder(tmp_path):
    repo = make_repo(tmp_path)
    s = CaezenSync(data_dir=tmp_path / "d", repo_dir=repo, home=HOME_A, configured=False)
    assert s.paused is True and s.lacks_folder is True and s.switched_off is False
    s2 = CaezenSync(data_dir=tmp_path / "d", repo_dir=repo, home=HOME_A, switch=False)
    assert s2.paused is True and s2.lacks_folder is False and s2.switched_off is True
    assert CaezenSync(data_dir=tmp_path / "d", repo_dir=repo, home=HOME_A).paused is False


def test_default_sync_reads_the_switch_from_this_computers_settings(tmp_path):
    data = tmp_path / "d"
    data.mkdir()
    repo = tmp_path / "claude-memory"
    repo.mkdir()
    (data / "settings.json").write_text(json.dumps({"projects_folder": ""}), encoding="utf-8")
    s = default_sync(data_dir=data, repo_dir=repo)
    assert s.switched_off is False
    (data / "settings.json").write_text(json.dumps({"sync_projects": False}), encoding="utf-8")
    assert s.switched_off is True
    (data / "settings.json").write_text(json.dumps({"sync_projects": "nope"}), encoding="utf-8")
    assert s.switched_off is False  # a bad value is the default: on


# ----- the app: the setting, the project field and what the page is told -----


def test_the_sync_setting_is_a_machine_only_bool_that_defaults_on():
    import caezen_settings as cs

    e = cs.entry("sync_projects")
    assert (e["type"], e["default"], e["variants"], e["section"]) == ("bool", True, False, "Projects & Git")
    assert cs.DEFAULT_SETTINGS["sync_projects"] is True
    assert "keeps its own list" in e["help"]
    assert cs.check("sync_projects", "no") != "" and cs.check("sync_projects", False) == ""


def test_turning_the_setting_off_and_on_through_the_app_holds_and_then_reconciles(tmp_path, monkeypatch):
    from caezen_app import Api
    from caezen_data import Snapshot

    data_a, data_b, repo = a_and_b(tmp_path)
    monkeypatch.setenv("CAEZEN_HOME_MEMORY_APPS_DIR", APPS_B)  # {apps} on this computer, and a folder counts as chosen
    (data_b / "settings.json").write_text(json.dumps({}), encoding="utf-8")
    sync = default_sync(data_dir=data_b, repo_dir=repo)
    sync.home = HOME_B
    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]), projects_loader=lambda: [],
              home_dir=tmp_path / "home", sync=sync)
    api._alert_settings = lambda: __import__("caezen_alerts").load_settings(data_b / "settings.json")
    api._save_alert_settings = lambda changes: _save(data_b / "settings.json", changes)
    rows = read(data_a, "projects.json")
    rows[1]["name"] = "A news"
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()

    assert api.set_setting("sync_projects", False)["ok"] is True
    assert sync.switched_off is True
    assert sync.check() == "skipped"
    assert read(data_b, "projects.json")[1]["name"] != "A news"  # nothing came in while it was off

    assert api.set_setting("sync_projects", True)["ok"] is True
    assert read(data_b, "projects.json")[1]["name"] == "A news"  # turning it on reconciled (B had no changes: imported)


def _save(path, changes):
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")
    return {"ok": True, "settings": {"sync_projects": True, **data}}


def test_the_projects_folder_note_is_for_a_missing_folder_only_not_the_switch(tmp_path):
    from caezen_app_settings import SettingsActions

    class Stub(SettingsActions):
        _sync = CaezenSync(data_dir=tmp_path / "d", repo_dir=tmp_path, home=HOME_A, switch=False)

    assert Stub()._folder_note() == ""


def test_edit_sets_and_clears_local_only_and_refuses_misc_and_sub_projects(tmp_path):
    import pytest
    from caezen_projects import ProjectError, ProjectStore

    for name in ("A", "B", "M"):
        (tmp_path / name).mkdir()
    rows = [{"key": "a", "name": "A", "path": str(tmp_path / "A"), "color": "#111111"},
            {"key": "b", "name": "B", "path": str(tmp_path / "B"), "color": "#111111", "parent": "a"},
            {"key": "m", "name": "M", "path": str(tmp_path / "M"), "color": "#111111", "misc": True}]
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    store = ProjectStore(path)

    assert store.edit("a", {"local_only": True})["local_only"] is True
    assert json.loads(path.read_text(encoding="utf-8"))[0]["local_only"] is True
    store.edit("a", {"local_only": False})
    assert "local_only" not in json.loads(path.read_text(encoding="utf-8"))[0]  # absent means shared
    for key in ("m", "b"):
        with pytest.raises(ProjectError):
            store.edit(key, {"local_only": True})
    with pytest.raises(ProjectError):
        store.edit("a", {"local_only": "yes"})
    store.edit("b", {"local_only": False})  # harmless on a sub-project
    with pytest.raises(ProjectError):
        store.edit("a", {"parent": "b", "local_only": True})  # it would become a sub-project


def test_get_data_reports_the_own_flag_and_the_inherited_one(tmp_path):
    from caezen_data import Project
    from caezen_app_util import _project_json
    from caezen_tree import tree_fields

    top = Project("a", "A", "C:\\A", "#1", local_only=True)
    kid = Project("b", "B", "C:\\A\\B", "#1", parent="a")
    other = Project("c", "C", "C:\\C", "#1")
    fields = tree_fields([top, kid, other], {}, {})
    assert [fields[k]["local_only"] for k in "abc"] == [True, True, False]
    assert _project_json(top)["local_only_own"] is True and _project_json(kid)["local_only_own"] is False


def test_load_projects_reads_the_flag(tmp_path):
    from caezen_data import load_projects

    (tmp_path / "p.json").write_text(json.dumps([
        {"key": "m", "name": "M", "path": "C:\\M", "color": "#1", "misc": True},
        {"key": "a", "name": "A", "path": "C:\\A", "color": "#1", "local_only": True},
        {"key": "b", "name": "B", "path": "C:\\B", "color": "#1", "local_only": "yes"}]), encoding="utf-8")
    assert [p.local_only for p in load_projects(tmp_path / "p.json")] == [False, True, False]
