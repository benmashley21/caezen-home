"""Tests for live sync: a running app picks up (or flags a clash with) changes the other laptop saved to the synced copy.

Machine A saves; machine B (the one under test) agrees with it, then A saves again while B keeps running.
"""
import json
import os
from pathlib import Path
from datetime import datetime, timezone

from test_caezen_sync import (
    APPS_A, HOME_A, HOME_B, LOCAL_STATE, T1, T2, make_repo, sync_dir, syncer, write_local,
)

T3 = datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc)


def two_machines(tmp_path):
    """A saved at T1 and B has imported it; returns (data_a, data_b, repo)."""
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    write_local(data_a, APPS_A, HOME_A)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T1).reconcile() == "imported"
    return data_a, data_b, repo


def rename(data, name):
    rows = json.loads((data / "projects.json").read_text(encoding="utf-8"))
    rows[1]["name"] = name
    (data / "projects.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


def a_saves(data_a, repo):
    rename(data_a, "New Name")
    assert syncer(data_a, repo, HOME_A, "LAPTOP-A", T2).export() is True


def names(data):
    return json.loads((data / "projects.json").read_text(encoding="utf-8"))[1]["name"]


def drop_fingerprint(data):
    state = json.loads((data / LOCAL_STATE).read_text(encoding="utf-8"))
    del state["fingerprint"]
    (data / LOCAL_STATE).write_text(json.dumps(state), encoding="utf-8")


def test_an_incoming_change_with_no_local_change_is_imported_with_a_notice(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    seen = []
    b.on_import = seen.append

    assert b.check() == "imported"

    assert names(data_b) == "New Name"
    assert list((data_b / "backups").glob("*-sync-import"))
    assert b.status() == {"conflict": None, "clash": None, "notice": "Updated with changes from LAPTOP-A"}
    assert b.status()["notice"] is None  # shown once
    assert seen == ["LAPTOP-A"]
    assert b.check() == "same"


def test_nothing_waiting_is_a_no_op(tmp_path):
    _, data_b, repo = two_machines(tmp_path)
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).check() == "same"


def test_both_changed_is_a_conflict_and_nothing_is_written(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    synced_before = (sync_dir(repo) / "projects.json").read_text(encoding="utf-8")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert b.check() == "conflict"

    assert names(data_b) == "Edited on B"
    assert (sync_dir(repo) / "projects.json").read_text(encoding="utf-8") == synced_before
    assert b.status()["conflict"] == {"machine": "LAPTOP-A"}
    assert b.status()["notice"] is None
    assert not list((data_b / "backups").glob("*-sync-import"))


def test_export_stays_refused_during_a_conflict(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    synced_before = (sync_dir(repo) / "projects.json").read_text(encoding="utf-8")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert b.export() is False

    assert (sync_dir(repo) / "projects.json").read_text(encoding="utf-8") == synced_before
    assert names(data_b) == "Edited on B"
    assert b.status()["conflict"] == {"machine": "LAPTOP-A"}


def test_use_theirs_imports_and_keeps_a_backup(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b.check()

    assert b.resolve("theirs") == "imported"

    assert names(data_b) == "New Name"
    backup = next((data_b / "backups").glob("*-sync-import"))
    assert json.loads((backup / "projects.json").read_text(encoding="utf-8"))[1]["name"] == "Edited on B"
    assert b.status()["conflict"] is None
    assert b.check() == "same"


def test_keep_mine_exports_over_the_synced_copy_and_updates_the_agreed_state(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b.check()

    assert b.resolve("mine") == "exported"

    synced = json.loads((sync_dir(repo) / "projects.json").read_text(encoding="utf-8"))
    assert synced[1]["name"] == "Edited on B"
    meta = json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8"))
    assert meta["machine"] == "DESKTOP" and meta["saved_at"] == T3.isoformat(timespec="seconds")
    assert b.status()["conflict"] is None
    assert b.check() == "same"
    assert b.export() is False  # nothing is refused any more


def test_a_conflict_clears_when_the_local_change_is_undone(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    original = (data_b / "projects.json").read_text(encoding="utf-8")
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.check() == "conflict"

    (data_b / "projects.json").write_text(original, encoding="utf-8")

    assert b.check() == "imported"
    assert b.status()["conflict"] is None


def test_resolve_with_no_conflict_or_a_bad_choice_does_nothing(tmp_path):
    _, data_b, repo = two_machines(tmp_path)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.resolve("theirs") == "same"
    assert b.resolve("mine") == "same"
    assert b.resolve("whatever") == "same"


def test_paused_sync_does_nothing(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b._configured = False

    assert b.check() == "skipped"
    assert b.resolve("theirs") == "skipped"
    assert names(data_b) != "New Name"
    assert b._reconcile_pending is True


def test_a_missing_repo_or_unreadable_meta_is_not_a_conflict(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    (sync_dir(repo) / "meta.json").write_text("{not json", encoding="utf-8")

    assert b.check() == "same"
    assert b.status()["conflict"] is None
    assert syncer(data_b, tmp_path / "nowhere", HOME_B, "DESKTOP", T3).check() == "skipped"


def test_a_local_state_without_a_fingerprint_and_untouched_files_imports(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    drop_fingerprint(data_b)  # rewritten after the data files, as the old code did

    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).check() == "imported"


def test_a_local_state_without_a_fingerprint_and_files_saved_since_is_a_conflict(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    drop_fingerprint(data_b)
    rename(data_b, "Edited on B")
    later = (data_b / LOCAL_STATE).stat().st_mtime + 10
    os.utime(data_b / "projects.json", (later, later))

    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).check() == "conflict"


def test_export_with_a_newer_copy_waiting_imports_it_instead_of_just_refusing(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert b.export() is False  # nothing of B's own to write

    assert names(data_b) == "New Name"
    assert b.status()["notice"] == "Updated with changes from LAPTOP-A"


def test_the_fingerprint_is_recorded_at_export_and_import(tmp_path):
    data_a, data_b, _ = two_machines(tmp_path)
    prints = [json.loads((d / LOCAL_STATE).read_text(encoding="utf-8")).get("fingerprint") for d in (data_a, data_b)]
    assert prints[0] and prints[0] == prints[1]


# ----- review fixes -----


def test_a_refused_import_keeps_the_conflict(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b.check()
    (sync_dir(repo) / "projects.json").write_text("{broken", encoding="utf-8")

    assert b.resolve("theirs") == "refused"

    assert b.status()["conflict"] == {"machine": "LAPTOP-A"}
    assert names(data_b) == "Edited on B"


def test_pausing_or_losing_the_repo_clears_a_stale_conflict(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b.check()
    b._configured = False

    assert b.check() == "skipped"
    assert b.status()["conflict"] is None


def test_the_same_warning_is_logged_once_not_every_check(tmp_path, caplog):
    data_a, data_b, repo = two_machines(tmp_path)
    (sync_dir(repo) / "meta.json").write_text("{not json", encoding="utf-8")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    with caplog.at_level("WARNING", logger="caezen_sync"):
        for _ in range(3):
            b.check()
    assert len([r for r in caplog.records if "could not be read" in r.getMessage()]) == 1


def test_a_check_after_the_projects_folder_is_chosen_runs_the_pending_reconcile(tmp_path):
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    write_local(data_a, APPS_A, HOME_A)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    from caezen_data import ensure_data_dir

    ensure_data_dir(data_b, Path(HOME_B))  # a fresh install: only the seed
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    b._configured = False
    assert b.reconcile() == "skipped"
    b._configured = True

    assert b.check() == "imported"


def test_an_untouched_default_projects_file_counts_as_unchanged(tmp_path):
    from caezen_data import ensure_data_dir

    data_a, _, repo = two_machines(tmp_path)
    data_c = tmp_path / "c"
    ensure_data_dir(data_c, Path(HOME_B))
    c = syncer(data_c, repo, HOME_B, "DESKTOP", T3)

    assert c.check() == "imported"


def test_start_up_during_a_conflict_keeps_local_data_and_raises_it(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    rename(data_b, "Edited on B")
    restarted = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert restarted.reconcile() == "conflict"

    assert names(data_b) == "Edited on B"
    assert restarted.status()["conflict"] == {"machine": "LAPTOP-A"}
    assert not list((data_b / "backups").glob("*-sync-import"))


def test_start_up_with_unchanged_local_data_still_imports(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).reconcile() == "imported"


def test_an_old_state_gains_a_fingerprint_when_the_copies_agree(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    drop_fingerprint(data_b)
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    assert b.reconcile() == "same"
    assert json.loads((data_b / LOCAL_STATE).read_text(encoding="utf-8")).get("fingerprint")

    (data_b / "projects.json").write_text((data_b / "projects.json").read_text(encoding="utf-8"), encoding="utf-8")
    later = (data_b / LOCAL_STATE).stat().st_mtime + 10
    os.utime(data_b / "projects.json", (later, later))  # touched, same content
    a_saves(data_a, repo)

    assert b.check() == "imported"


def test_export_with_no_difference_also_adds_the_fingerprint(tmp_path):
    _, data_b, repo = two_machines(tmp_path)
    drop_fingerprint(data_b)
    assert syncer(data_b, repo, HOME_B, "DESKTOP", T3).export() is False
    assert json.loads((data_b / LOCAL_STATE).read_text(encoding="utf-8")).get("fingerprint")


def test_keep_mine_stamps_after_the_synced_copy_even_with_a_slow_clock_and_the_other_laptop_imports_it(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    a_saves(data_a, repo)  # synced saved_at is T2
    rename(data_b, "Edited on B")
    slow = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)  # B's clock is behind
    b = syncer(data_b, repo, HOME_B, "DESKTOP", slow)
    b.check()

    assert b.resolve("mine") == "exported"

    meta = json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8"))
    assert meta["saved_at"] == "2026-11-02T09:00:01+00:00"
    a = syncer(data_a, repo, HOME_A, "LAPTOP-A", T3)
    assert a.check() == "imported"
    assert names(data_a) == "Edited on B"
    assert a.status()["conflict"] is None


# ----- second review -----


def test_an_unexported_local_edit_is_not_stamped_as_agreed_at_start_up(tmp_path):
    data_a, data_b, repo = two_machines(tmp_path)
    drop_fingerprint(data_b)
    rename(data_b, "Edited on B")  # saved but never exported (a crash, say)
    later = (data_b / LOCAL_STATE).stat().st_mtime + 10
    os.utime(data_b / "projects.json", (later, later))
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert b.reconcile() == "same"
    assert not json.loads((data_b / LOCAL_STATE).read_text(encoding="utf-8")).get("fingerprint")

    a_saves(data_a, repo)

    assert b.check() == "conflict"
    assert names(data_b) == "Edited on B"


def test_a_warning_is_logged_again_when_the_problem_cleared_and_came_back(tmp_path, caplog):
    _, data_b, repo = two_machines(tmp_path)
    meta_path = sync_dir(repo) / "meta.json"
    good = meta_path.read_text(encoding="utf-8")
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)
    with caplog.at_level("WARNING", logger="caezen_sync"):
        meta_path.write_text("{not json", encoding="utf-8")
        b.check()
        b.check()
        meta_path.write_text(good, encoding="utf-8")
        b.check()
        meta_path.write_text("{not json", encoding="utf-8")
        b.check()
    assert len([r for r in caplog.records if "could not be read" in r.getMessage()]) == 2


def test_start_up_with_no_state_and_real_local_data_raises_a_conflict(tmp_path):
    repo = make_repo(tmp_path)
    data_a, data_b = tmp_path / "a", tmp_path / "b"
    write_local(data_a, APPS_A, HOME_A)
    syncer(data_a, repo, HOME_A, "LAPTOP-A", T1).export()
    write_local(data_b, APPS_A, HOME_B)  # this laptop's own work, never agreed with the synced copy
    b = syncer(data_b, repo, HOME_B, "DESKTOP", T3)

    assert b.reconcile() == "conflict"

    assert b.status()["conflict"] == {"machine": "LAPTOP-A"}
    assert not (data_b / LOCAL_STATE).exists()
    assert not list((data_b / "backups").glob("*-sync-import"))


def test_start_up_with_no_state_and_the_default_seed_imports(tmp_path):
    from caezen_data import ensure_data_dir

    data_a, _, repo = two_machines(tmp_path)
    data_c = tmp_path / "c"
    ensure_data_dir(data_c, Path(HOME_B))
    assert syncer(data_c, repo, HOME_B, "DESKTOP", T3).reconcile() == "imported"
