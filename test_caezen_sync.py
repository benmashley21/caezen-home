"""Tests for caezen_sync: Caezen Home's shared data copy inside the user's claude-memory repo.

Everything runs against temp folders. Machine A and machine B have different home folders, so the
tokenised copy must come back as the right absolute paths on the other machine.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from caezen_sync import (
    APPS_TOKEN, HOME_TOKEN, LOCAL_STATE, SYNC_FOLDER, CaezenSync, default_sync, detokenise, tokenise,
)

HOME_A = r"C:\Users\Jane Smith"
HOME_B = r"D:\Users\alex"
APPS_A = HOME_A + r"\ExampleCloud\ExampleCloud - Documents\Studio\Apps"
APPS_B = HOME_B + r"\ExampleCloud\ExampleCloud - Documents\Studio\Apps"
T1 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)


def projects_for(apps: str, home: str) -> list:
    return [
        {"key": "home", "name": "Home", "path": "", "color": "#111111", "misc": True, "keywords": []},
        {"key": "caezen-home", "name": "Caezen Home", "path": apps + r"\Caezen\CaezenHome", "color": "#222222"},
        {"key": "dotfiles", "name": "Dotfiles", "path": home + r"\dotfiles", "color": "#333333"},
        {"key": "elsewhere", "name": "Elsewhere", "path": r"E:\Projects\Else", "color": "#444444"},
    ]


def write_local(data_dir: Path, apps: str, home: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "projects.json").write_text(json.dumps(projects_for(apps, home), indent=2), encoding="utf-8")
    (data_dir / "assign.json").write_text(json.dumps({"chat-1": "caezen-home"}), encoding="utf-8")
    (data_dir / "chat-state.json").write_text(json.dumps({"chat-1": {"pinned": True}}), encoding="utf-8")


def make_repo(root: Path) -> Path:
    repo = root / "claude-memory"
    repo.mkdir(parents=True)
    (repo / "projects.json").write_text("{}", encoding="utf-8")
    return repo


def syncer(data_dir: Path, repo: Path, home: str, machine: str, now: datetime) -> CaezenSync:
    return CaezenSync(data_dir=data_dir, repo_dir=repo, home=Path(home), machine=machine, clock=lambda: now)


def sync_dir(repo: Path) -> Path:
    return repo / SYNC_FOLDER


# ----- tokens -----


def test_apps_and_home_paths_are_tokenised():
    assert tokenise(APPS_A + r"\Caezen\CaezenHome", HOME_A) == APPS_TOKEN + r"\Caezen\CaezenHome"
    assert tokenise(HOME_A + r"\dotfiles", HOME_A) == HOME_TOKEN + r"\dotfiles"


def test_other_absolute_paths_stay_as_they_are():
    assert tokenise(r"E:\Projects\Else", HOME_A) == r"E:\Projects\Else"


def test_a_prefix_only_counts_at_a_folder_boundary_and_ignores_case():
    assert tokenise(HOME_A + "X\\thing", HOME_A) == HOME_A + "X\\thing"
    assert tokenise(HOME_A.upper() + r"\dotfiles", HOME_A) == HOME_TOKEN + r"\dotfiles"


def test_detokenise_puts_the_paths_back_for_this_machine():
    tokenised = tokenise(APPS_A + r"\Caezen\CaezenHome", HOME_A)
    assert detokenise(tokenised, HOME_B) == APPS_B + r"\Caezen\CaezenHome"
    assert detokenise(tokenise(HOME_A + r"\dotfiles", HOME_A), HOME_B) == HOME_B + r"\dotfiles"


def test_a_round_trip_through_the_tokens_is_lossless_on_the_same_machine():
    for path in (APPS_A, APPS_A + r"\x\y", HOME_A + r"\a b\c", r"E:\Projects\Else", ""):
        assert detokenise(tokenise(path, HOME_A), HOME_A) == path


# ----- export -----


def test_export_writes_a_tokenised_copy_with_meta_and_no_absolute_user_paths(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_A, HOME_A)

    assert syncer(data, repo, HOME_A, "LAPTOP-B", T1).export() is True

    folder = sync_dir(repo)
    rows = json.loads((folder / "projects.json").read_text(encoding="utf-8"))
    assert rows[1]["path"] == APPS_TOKEN + r"\Caezen\CaezenHome"
    assert rows[2]["path"] == HOME_TOKEN + r"\dotfiles"
    assert rows[3]["path"] == r"E:\Projects\Else"
    assert "Jane Smith" not in (folder / "projects.json").read_text(encoding="utf-8")
    assert json.loads((folder / "assign.json").read_text(encoding="utf-8")) == {"chat-1": "caezen-home"}
    assert json.loads((folder / "chat-state.json").read_text(encoding="utf-8")) == {"chat-1": {"pinned": True}}
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta == {"saved_at": T1.isoformat(timespec="seconds"), "machine": "LAPTOP-B"}
    assert not (data / "backups").exists()


def test_export_does_nothing_when_the_synced_copy_is_already_current(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_A, HOME_A)
    syncer(data, repo, HOME_A, "LAPTOP-B", T1).export()

    assert syncer(data, repo, HOME_A, "LAPTOP-B", T2).export() is False

    meta = json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8"))
    assert meta["saved_at"] == T1.isoformat(timespec="seconds")


def test_export_skips_a_local_file_that_does_not_exist(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_A, HOME_A)
    (data / "assign.json").unlink()

    syncer(data, repo, HOME_A, "LAPTOP-B", T1).export()

    assert not (sync_dir(repo) / "assign.json").exists()
    assert (sync_dir(repo) / "projects.json").exists()


# ----- reconcile: newer wins both ways -----


def test_reconcile_with_no_synced_copy_exports_the_local_data(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_A, HOME_A)

    assert syncer(data, repo, HOME_A, "LAPTOP-B", T1).reconcile() == "exported"
    assert (sync_dir(repo) / "projects.json").exists()


def test_a_newer_synced_copy_is_imported_for_this_machine(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_B, HOME_B)  # this machine's own older copy
    (data / LOCAL_STATE).write_text(json.dumps({"saved_at": T1.isoformat(timespec="seconds"), "machine": "OLD"}))
    write_local(tmp_path / "other", APPS_A, HOME_A)
    syncer(tmp_path / "other", repo, HOME_A, "LAPTOP-B", T2).export()

    assert syncer(data, repo, HOME_B, "DESKTOP", T2).reconcile() == "imported"

    rows = json.loads((data / "projects.json").read_text(encoding="utf-8"))
    assert rows[1]["path"] == APPS_B + r"\Caezen\CaezenHome"
    assert rows[2]["path"] == HOME_B + r"\dotfiles"
    state = json.loads((data / LOCAL_STATE).read_text(encoding="utf-8"))
    assert state["saved_at"] == T2.isoformat(timespec="seconds")
    assert state["machine"] == "LAPTOP-B"


def test_a_newer_local_copy_is_exported_over_an_older_synced_one(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(tmp_path / "old", APPS_A, HOME_A)
    syncer(tmp_path / "old", repo, HOME_A, "LAPTOP-B", T1).export()
    write_local(data, APPS_B, HOME_B)
    (data / LOCAL_STATE).write_text(json.dumps({"saved_at": T2.isoformat(timespec="seconds"), "machine": "DESKTOP"}))

    assert syncer(data, repo, HOME_B, "DESKTOP", T2).reconcile() == "exported"

    meta = json.loads((sync_dir(repo) / "meta.json").read_text(encoding="utf-8"))
    assert meta["saved_at"] == T2.isoformat(timespec="seconds")
    assert meta["machine"] == "DESKTOP"
    rows = json.loads((sync_dir(repo) / "projects.json").read_text(encoding="utf-8"))
    assert rows[1]["path"] == APPS_TOKEN + r"\Caezen\CaezenHome"
    assert not (data / "backups").exists()


def test_equal_timestamps_change_nothing(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_A, HOME_A)
    syncer(data, repo, HOME_A, "LAPTOP-B", T1).reconcile()
    before = (data / "projects.json").read_text(encoding="utf-8")

    assert syncer(data, repo, HOME_A, "LAPTOP-B", T2).reconcile() == "same"
    assert (data / "projects.json").read_text(encoding="utf-8") == before


# ----- import safety -----


def test_an_import_backs_up_the_local_files_first_and_deletes_nothing(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_B, HOME_B)
    write_local(tmp_path / "other", APPS_A, HOME_A)
    syncer(tmp_path / "other", repo, HOME_A, "LAPTOP-B", T2).export()
    local_before = {n: (data / n).read_text(encoding="utf-8") for n in ("projects.json", "assign.json", "chat-state.json")}

    assert syncer(data, repo, HOME_B, "DESKTOP", T2).reconcile() == "imported"

    backups = list((data / "backups").glob("*-sync-import"))
    assert len(backups) == 1
    for name, text in local_before.items():
        assert (backups[0] / name).read_text(encoding="utf-8") == text


def test_an_import_is_refused_when_the_synced_json_is_broken(tmp_path):
    data, repo = tmp_path / "data", make_repo(tmp_path)
    write_local(data, APPS_B, HOME_B)
    folder = sync_dir(repo)
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"saved_at": T2.isoformat(timespec="seconds"), "machine": "X"}))
    (folder / "projects.json").write_text("{not json", encoding="utf-8")
    before = (data / "projects.json").read_text(encoding="utf-8")

    assert syncer(data, repo, HOME_B, "DESKTOP", T2).reconcile() == "refused"
    assert (data / "projects.json").read_text(encoding="utf-8") == before


# ----- missing repo and settings -----


def test_a_missing_claude_memory_repo_is_a_no_op(tmp_path):
    data = tmp_path / "data"
    write_local(data, APPS_A, HOME_A)
    repo = tmp_path / "no-such-repo"

    s = syncer(data, repo, HOME_A, "LAPTOP-B", T1)

    assert s.reconcile() == "skipped"
    assert s.export() is False
    assert not repo.exists()


def test_default_sync_takes_the_sync_folder_from_the_environment(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    elsewhere = tmp_path / "custom-sync"
    monkeypatch.setenv("CAEZEN_HOME_SYNC_DIR", str(elsewhere))

    s = default_sync(data_dir=tmp_path / "data", repo_dir=repo)

    assert s.sync_dir == elsewhere


def test_default_sync_uses_the_folder_inside_claude_memory_without_the_variable(tmp_path, monkeypatch):
    monkeypatch.delenv("CAEZEN_HOME_SYNC_DIR", raising=False)
    repo = make_repo(tmp_path)

    assert default_sync(data_dir=tmp_path / "data", repo_dir=repo).sync_dir == repo / SYNC_FOLDER


# ----- wiring: the app shares its data after each successful action -----


class CountingSync:
    def __init__(self):
        self.exports = 0

    def export(self) -> bool:
        self.exports += 1
        return False


def test_a_successful_action_shares_the_data_and_a_failed_one_does_not():
    from caezen_app import Api

    sync = CountingSync()
    api = Api(snapshot_loader=lambda: None, projects_loader=lambda: [], sync=sync)

    assert api.term_list()["ok"] is True  # no terminal manager: an empty list, still a success
    assert sync.exports == 1
    assert api.term_info()["ok"] is False  # no terminal server running: refused
    assert sync.exports == 1
