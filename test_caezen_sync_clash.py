"""Tests for sync opt-out safety: a key clash with a local-only project refuses the import (and says so), a move may not
silently change whether a project is shared, and an import that removes projects says how many.
"""
import json

import pytest

from caezen_sync import CaezenSync
from caezen_projects import ProjectError, ProjectStore
from caezen_move_plan import build_plan
from caezen_sync_scope import find_clash, sharing_changes
from test_caezen_sync import APPS_A, APPS_B, HOME_A, HOME_B, T1, T2, make_repo, sync_dir, syncer
from test_caezen_sync_optout import T3, a_and_b, keys, read, seed, write


@pytest.fixture
def broken_rename(monkeypatch):
    """The rename of this computer's local-only keys cannot be written: the fallback (refuse and flag) applies."""
    def boom(self, local, mapping):
        raise OSError("disk full")
    monkeypatch.setattr(CaezenSync, "_apply_rename", boom)


def clash_setup(tmp_path):
    """A shares a project 'secret' (and its sub-project); B has a local-only 'secret', in agreement with the older state."""
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    seed(data_a, APPS_A, HOME_A, secret=False)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    seed(data_b, APPS_B, HOME_B, secret=True)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b._write_local_state("2026-10-01T09:00:00+00:00", "DESKTOP", b._payload())
    return data_a, data_b, repo, b


def test_when_the_rename_fails_a_clashing_import_is_refused_and_flagged_and_nothing_is_written(tmp_path, caplog, broken_rename):
    _, data_b, repo, b = clash_setup(tmp_path)
    before = {p.name: p.read_bytes() for p in data_b.iterdir() if p.is_file()}
    with caplog.at_level("WARNING", logger="caezen_sync"):
        assert b.check() == "refused"
        assert b.check() == "refused"
    assert b.status()["clash"] == {"name": "Secret", "machine": "LAPTOP-A"}
    assert {p.name: p.read_bytes() for p in data_b.iterdir() if p.is_file()} == before
    assert not (data_b / "backups").exists()
    assert len([r for r in caplog.records if "clashes with a local-only" in r.getMessage()]) == 1


def test_when_the_rename_fails_an_export_while_the_clash_stands_leaves_the_shared_project_alone(tmp_path, broken_rename):
    _, data_b, repo, b = clash_setup(tmp_path)
    b.check()
    rows = read(data_b, "projects.json")
    rows[1]["name"] = "Shared edit on B"
    write(data_b, "projects.json", rows)

    assert b.export() is False
    assert "secret" in keys(sync_dir(repo))
    assert b.resolve("theirs") in ("same", "refused")
    assert b.status()["clash"] is not None  # choosing their version does not clear it


def test_when_the_rename_fails_use_theirs_during_a_conflict_cannot_clear_the_clash(tmp_path, broken_rename):
    _, data_b, repo, b = clash_setup(tmp_path)
    rows = read(data_b, "projects.json")
    rows[1]["name"] = "Edited"
    write(data_b, "projects.json", rows)
    assert b.check() == "conflict"
    assert b.resolve("theirs") == "refused"
    assert b.status()["clash"] == {"name": "Secret", "machine": "LAPTOP-A"}
    assert read(data_b, "projects.json")[1]["name"] == "Edited"
    assert b.resolve("mine") == "refused"  # keeping this side would remove their project
    assert "secret" in keys(sync_dir(repo)) and "secret-kid" in keys(sync_dir(repo))


def test_when_the_rename_fails_renaming_the_local_project_clears_the_clash_and_the_next_check_imports(tmp_path, broken_rename):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    assert b.check() == "refused"
    rows = read(data_b, "projects.json")
    for r in rows:
        if r["key"] == "secret":
            r["key"] = "secret-here"
        if r.get("parent") == "secret":
            r["parent"] = "secret-here"
        if r["key"] == "secret-kid":
            r["key"] = "secret-kid-here"
    write(data_b, "projects.json", rows)
    write(data_b, "assign.json", {"c1": "shared"})
    write(data_b, "chat-state.json", {})
    b2 = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b2._write_local_state("2026-10-01T09:00:00+00:00", "DESKTOP", b2._payload())

    assert b2.check() == "imported"
    assert b2.status()["clash"] is None
    assert "secret" in keys(data_b) and "secret-here" in keys(data_b)


def test_when_the_rename_fails_sharing_it_here_clears_the_clash_by_itself(tmp_path, broken_rename):
    _, data_b, repo, b = clash_setup(tmp_path)
    b.check()
    assert b.status()["clash"]
    rows = read(data_b, "projects.json")
    del rows[2]["local_only"]
    write(data_b, "projects.json", rows)
    b._write_local_state("2026-10-01T09:00:00+00:00", "DESKTOP", b._payload())
    assert b.check() == "imported"
    assert b.status()["clash"] is None


def test_find_clash_checks_keys_parents_and_assign_targets():
    local = {"projects.json": [{"key": "p", "name": "Mine", "local_only": True}, {"key": "k", "name": "Kid", "parent": "p"}]}
    assert find_clash({"projects.json": [{"key": "p", "name": "Theirs"}]}, local) == "Theirs"
    assert find_clash({"projects.json": [{"key": "x", "name": "X", "parent": "p"}]}, local) == "X"
    assert find_clash({"projects.json": [{"key": "x", "name": "X"}], "assign.json": {"c": "k"}}, local) == "Kid"
    assert find_clash({"projects.json": [{"key": "x", "name": "X"}], "assign.json": {"c": "x"}}, local) is None
    assert find_clash({"projects.json": "bad", "assign.json": [1]}, local) is None
    assert find_clash({"projects.json": [{"key": "p"}]}, {"projects.json": [{"key": "p"}]}) is None


# ----- the notice says when projects disappear -----


def test_the_import_notice_counts_the_projects_that_were_removed(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path, secret_on_a=False)
    rows = read(data_a, "projects.json")
    rows[2]["local_only"] = True
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.check() == "imported"
    assert b.status()["notice"] == "Updated with changes from LAPTOP-A (2 projects removed)"


def test_the_notice_says_one_project_and_is_plain_when_none_were_removed(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path, secret_on_a=False)
    rows = read(data_a, "projects.json")
    del rows[3]
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export()
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b.check()
    assert b.status()["notice"] == "Updated with changes from LAPTOP-A (1 project removed)"
    rows = read(data_a, "projects.json")
    rows[1]["name"] = "n"
    write(data_a, "projects.json", rows)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T3).export()
    b2 = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b2.check()
    assert b2.status()["notice"] == "Updated with changes from LAPTOP-A"


# ----- a move may not change whether a project is shared -----

ROWS = [
    {"key": "m", "name": "M", "path": "C:\\M", "color": "#1", "misc": True},
    {"key": "s", "name": "S", "path": "C:\\S", "color": "#1"},
    {"key": "l", "name": "L", "path": "C:\\L", "color": "#1", "local_only": True},
    {"key": "sk", "name": "SK", "path": "C:\\S\\K", "color": "#1", "parent": "s"},
    {"key": "lk", "name": "LK", "path": "C:\\L\\K", "color": "#1", "parent": "l"},
    {"key": "o", "name": "O", "path": "C:\\O", "color": "#1"},
]


def test_sharing_changes_in_each_direction():
    assert sharing_changes(ROWS, "sk", "l") is True  # shared into local-only
    assert sharing_changes(ROWS, "lk", "s") is True  # local-only out into shared
    assert sharing_changes(ROWS, "lk", "") is True  # out to the top level with no own flag: now shared
    assert sharing_changes(ROWS, "lk", "", local_only=True) is False
    assert sharing_changes(ROWS, "o", "s") is False  # shared to shared
    assert sharing_changes(ROWS, "sk", "") is False
    assert sharing_changes(ROWS, "l", "o") is True  # a local-only top-level project becoming a sub-project of a shared one
    assert sharing_changes(ROWS, "o", "s", local_only="junk") is False  # bad data does not raise


@pytest.fixture
def store(tmp_path):
    rows = [dict(r) for r in ROWS]
    for r in rows:
        if r["path"]:
            (tmp_path / r["key"]).mkdir()
            r["path"] = str(tmp_path / r["key"])
    p = tmp_path / "projects.json"
    p.write_text(json.dumps(rows), encoding="utf-8")
    return ProjectStore(p)


def test_edit_refuses_a_move_that_changes_sharing_and_allows_the_rest(store):
    for key, parent in (("sk", "l"), ("lk", "s"), ("lk", "")):
        with pytest.raises(ProjectError, match="Tick or untick"):
            store.edit(key, {"parent": parent})
    store.edit("lk", {"parent": "", "local_only": True})  # stays kept here
    store.edit("o", {"parent": "s"})  # shared into shared
    store.edit("sk", {"parent": ""})


def test_the_move_plan_blocks_a_move_that_changes_sharing():
    for key, parent in (("sk", "l"), ("lk", "s")):
        plan = build_plan(ROWS, key, parent, None)
        assert any("Tick or untick" in b for b in plan.blockers), (key, parent)


# ----- keep both: the local-only project is renamed so nothing clashes -----


def test_a_clash_with_an_unsaved_edit_keeps_both_and_keep_mine_cannot_remove_theirs(tmp_path, caplog):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    (data_b / "ui-state.json").write_text(json.dumps({"collapsed": ["secret", "dotfiles"]}), encoding="utf-8")
    rows = read(data_b, "projects.json")
    rows[1]["name"] = "Edited on B"  # an unsaved shared edit: a conflict
    write(data_b, "projects.json", rows)
    with caplog.at_level("INFO", logger="caezen_sync"):
        assert b.check() == "conflict"
        b.check()

    assert b.status()["clash"] is None
    local = read(data_b, "projects.json")
    assert [r["key"] for r in local] == ["home", "shared", "secret-2", "secret-kid-2", "dotfiles"]
    assert local[3]["parent"] == "secret-2" and local[2]["local_only"] is True
    assert read(data_b, "assign.json") == {"c1": "shared", "c2": "secret-2", "c3": "secret-kid-2"}
    assert read(data_b, "ui-state.json")["collapsed"] == ["secret-2", "dotfiles"]
    assert list((data_b / "backups").glob("*-sync-keep-both"))
    assert len([r for r in caplog.records if "separate from LAPTOP-A's by renaming its id to secret-2" in r.getMessage()]) == 1
    assert "secret" in keys(sync_dir(repo)) and "secret-kid" in keys(sync_dir(repo))

    # Keep this laptop's is the usual choice: the synced copy becomes this computer's shared data (so any project
    # only the other computer has goes, as in any conflict). The local-only projects stay out of it either way.
    assert b.resolve("mine") == "exported"
    assert keys(sync_dir(repo)) == ["home", "shared", "dotfiles"]
    assert keys(data_b) == ["home", "shared", "secret-2", "secret-kid-2", "dotfiles"]


def test_a_clean_import_keeps_both_projects_and_the_rename_is_not_a_shared_change(tmp_path):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    b._keep_both()
    assert b._local_changed(b._payload()) is False  # only local-only data moved
    assert b.check() == "imported"
    got = read(data_b, "projects.json")
    assert [r["key"] for r in got] == ["home", "shared", "secret-2", "secret-kid-2", "secret", "secret-kid", "dotfiles"]
    assert got[4]["path"] == APPS_B + "\\Secret" and "local_only" not in got[4]  # theirs, for this computer
    assert got[2]["local_only"] is True and got[2]["path"] == APPS_B + "\\Secret"  # ours, kept in its place
    assign = read(data_b, "assign.json")
    assert assign["c2"] == "secret-2" and assign["c1"] == "shared"
    assert b.status()["clash"] is None


def test_the_new_key_avoids_keys_in_use_here_and_in_the_synced_copy(tmp_path):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    rows = read(data_b, "projects.json")
    rows.append({"key": "secret-2", "name": "Already", "path": APPS_B + "\\Already", "color": "#1"})
    write(data_b, "projects.json", rows)
    b._write_local_state("2026-10-01T09:00:00+00:00", "DESKTOP", b._payload())
    b._keep_both()
    assert "secret-3" in keys(data_b) and keys(data_b).count("secret-2") == 1


def test_when_the_rename_fails_it_is_rolled_back_and_flagged_then_clears_when_it_works(tmp_path, monkeypatch):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    before = (data_b / "projects.json").read_bytes()
    import caezen_sync

    real = caezen_sync._write_atomic

    def flaky(path, text):
        if path.name == "assign.json" and path.parent == data_b:
            raise OSError("locked")
        real(path, text)

    monkeypatch.setattr(caezen_sync, "_write_atomic", flaky)
    assert b.check() == "refused"
    assert (data_b / "projects.json").read_bytes() == before  # the one that was written is put back
    assert b.status()["clash"]["name"] == "Secret"
    monkeypatch.setattr(caezen_sync, "_write_atomic", real)
    assert b.check() == "imported"
    assert b.status()["clash"] is None


def test_rename_keys_rewrites_keys_parents_and_assignments_only():
    from caezen_sync_scope import free_key, rename_keys

    local = {"projects.json": [{"key": "a", "name": "A"}, {"key": "b", "parent": "a"}, {"key": "c", "parent": "z"}, 5],
             "assign.json": {"1": "a", "2": "c", "3": 7}, "chat-state.json": {"1": {"pinned": True}}}
    out = rename_keys(local, {"a": "a-2"})
    assert out["projects.json"] == [{"key": "a-2", "name": "A"}, {"key": "b", "parent": "a-2"}, {"key": "c", "parent": "z"}, 5]
    assert out["assign.json"] == {"1": "a-2", "2": "c", "3": 7}
    assert out["chat-state.json"] == local["chat-state.json"]
    assert free_key("a", {"a", "a-2"}) == "a-3"


def test_two_computers_with_the_same_key_each_keep_their_own_and_stay_in_step(tmp_path):
    data_a, data_b, repo, b = clash_setup(tmp_path)
    assert b.check() == "imported"
    rows = read(data_b, "projects.json")
    rows[1]["name"] = "Shared by B"
    write(data_b, "projects.json", rows)
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).export() is True
    assert keys(sync_dir(repo)) == ["home", "shared", "secret", "secret-kid", "dotfiles", ] or "secret" in keys(sync_dir(repo))
    assert "secret-2" not in keys(sync_dir(repo))

    from test_caezen_sync_optout import T4
    a = syncer(data_a, repo, HOME_A, "LAPTOP-A", T4)
    assert a.check() == "imported"
    assert "secret" in keys(data_a) and "secret-kid" in keys(data_a)  # A did not lose its project
    assert read(data_a, "projects.json")[1]["name"] == "Shared by B"
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T4).check() == "same"
    assert "secret-2" in keys(data_b)


def test_unticking_share_on_a_shared_project_exports_its_removal_without_renaming_it(tmp_path):
    data_a, data_b, repo = a_and_b(tmp_path, secret_on_a=False)
    rows = read(data_a, "projects.json")
    rows[2]["local_only"] = True
    write(data_a, "projects.json", rows)

    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True
    assert keys(data_a) == ["home", "shared", "secret", "secret-kid", "dotfiles"]  # the user's own keys are untouched
    assert not (data_a / "backups").exists() or not list((data_a / "backups").glob("*-sync-keep-both"))
    assert keys(sync_dir(repo)) == ["home", "shared", "dotfiles"]


def test_a_keep_both_rename_queues_a_notice_so_the_page_reloads(tmp_path):
    _, data_b, repo, b = clash_setup(tmp_path)
    b._keep_both()
    assert b.status()["notice"] == "Kept your project 'Secret' separate from LAPTOP-A's"
    assert b.status()["notice"] is None
