"""Tests for folder trust: a chat or task opened in a project folder marks that folder trusted in Claude Code's config,
and the app marks every project folder trusted when it starts. The home folder is never marked.

Every config file here is a temp file shaped like ~/.claude.json. Nothing reads or writes the real one.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import caezen_projects
from caezen_app import Api
from caezen_data import Chat, Project, Snapshot
from caezen_projects import ProjectStore, ensure_trusted, is_trusted


def write_config(path: Path, projects: dict) -> Path:
    path.write_text(json.dumps({"numStartups": 3, "projects": projects}, indent=2), encoding="utf-8")
    return path


def read_projects(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["projects"]


def test_a_folder_that_is_not_trusted_is_marked_and_the_other_entries_are_kept(tmp_path):
    folder = tmp_path / "AlphaApp"
    folder.mkdir()
    config = write_config(tmp_path / "claude.json", {"C:/Other": {"allowedTools": ["Bash"]}})

    assert ensure_trusted(config, str(folder), home=tmp_path / "home") is True

    entries = read_projects(config)
    assert entries[folder.as_posix()]["hasTrustDialogAccepted"] is True
    assert entries["C:/Other"] == {"allowedTools": ["Bash"]}


def test_a_folder_already_trusted_is_not_written_again(tmp_path, monkeypatch):
    folder = tmp_path / "Tide"
    folder.mkdir()
    config = write_config(tmp_path / "claude.json", {folder.as_posix(): {"hasTrustDialogAccepted": True}})
    calls = []
    monkeypatch.setattr(caezen_projects, "mark_trusted", lambda *a: calls.append(a) or True)

    assert ensure_trusted(config, str(folder), home=tmp_path / "home") is True

    assert calls == []


def test_the_home_folder_is_never_marked_because_claude_code_will_not_keep_it(tmp_path):
    home = tmp_path / "Jane Smith"
    home.mkdir()
    config = write_config(tmp_path / "claude.json", {})
    before = config.read_text(encoding="utf-8")

    assert ensure_trusted(config, str(home), home=home) is False
    assert ensure_trusted(config, str(home).upper(), home=home) is False
    assert config.read_text(encoding="utf-8") == before


def test_a_missing_or_unusable_config_is_left_alone(tmp_path):
    folder = tmp_path / "Folder"
    folder.mkdir()
    missing = tmp_path / "none.json"
    assert ensure_trusted(missing, str(folder), home=tmp_path / "home") is False
    assert not missing.exists()

    no_map = tmp_path / "bad.json"
    no_map.write_text('{"numStartups": 1}', encoding="utf-8")
    assert ensure_trusted(no_map, str(folder), home=tmp_path / "home") is False
    assert no_map.read_text(encoding="utf-8") == '{"numStartups": 1}'


def test_is_trusted_reads_the_flag_and_ignores_a_missing_or_broken_file(tmp_path):
    folder = tmp_path / "Folder"
    config = write_config(tmp_path / "claude.json", {folder.as_posix(): {"hasTrustDialogAccepted": False}})
    assert is_trusted(config, str(folder)) is False
    assert is_trusted(tmp_path / "absent.json", str(folder)) is False


def test_the_project_store_exposes_its_claude_config_path(tmp_path):
    config = tmp_path / "claude.json"
    assert ProjectStore(tmp_path / "projects.json", claude_config=config).claude_config == config
    assert ProjectStore(tmp_path / "projects.json").claude_config is None


def make_trust_api(tmp_path, chats=(), config=None):
    """An Api with a real ProjectStore whose config is a temp file, and a spawner that records each start."""
    config = config or write_config(tmp_path / "claude.json", {})
    spawned = []
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, jobs={}, errors=[]),
        projects_loader=lambda: [],
        store=ProjectStore(tmp_path / "projects.json", claude_config=config),
        spawn=lambda argv, cwd=None: spawned.append((argv, cwd)),
        home_dir=tmp_path / "home",
        now_ms=lambda: 1_800_000_000_000,
    )
    return api, config, spawned


def test_opening_a_chat_in_a_folder_trusts_that_folder_before_claude_starts(tmp_path):
    folder = tmp_path / "Beta"
    folder.mkdir()
    chat = Chat("c1" * 8, "Beta Logic App", 0, 3, str(folder))
    api, config, spawned = make_trust_api(tmp_path, chats=[chat])

    assert api.open_chat(chat.id)["ok"]

    assert is_trusted(config, str(folder))
    assert spawned and spawned[0][1] == str(folder)


def test_opening_a_chat_in_the_home_folder_leaves_the_config_alone(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    chat = Chat("d1" * 8, "Claude Styling", 0, 3, str(home))
    api, config, spawned = make_trust_api(tmp_path, chats=[chat])
    before = config.read_text(encoding="utf-8")

    assert api.open_chat(chat.id)["ok"]

    assert config.read_text(encoding="utf-8") == before


def project_api(tmp_path, name):
    folder = tmp_path / "Apps" / name
    folder.mkdir(parents=True)
    project = Project(key=name.lower(), name=name, path=str(folder), color="#000000")
    api, config, spawned = make_trust_api(tmp_path)
    api._projects_loader = lambda: [project]
    return api, config, spawned, folder


def test_a_new_chat_in_a_project_folder_trusts_that_folder(tmp_path):
    api, config, spawned, folder = project_api(tmp_path, "Tide")

    assert api.new_chat("tide")["ok"]

    assert is_trusted(config, str(folder))


def test_a_quick_task_trusts_the_project_folder_before_it_starts(tmp_path):
    api, config, _, folder = project_api(tmp_path, "Quick")
    runs = []
    api._claude_run = lambda argv, **kw: runs.append((argv, kw)) or SimpleNamespace(returncode=0, stdout="", stderr="")
    api._claude_path = "claude"
    assert not is_trusted(config, str(folder))

    assert api.quick_task("quick", "check the tide tables")["ok"]

    assert is_trusted(config, str(folder)) and runs[0][1]["cwd"] == str(folder)


def test_a_chat_in_a_new_terminal_tab_trusts_the_folder_too(tmp_path):
    folder = tmp_path / "Folder"
    folder.mkdir()
    chat = Chat("e1" * 8, "Pop-out", 0, 3, str(folder))
    api, config, _ = make_trust_api(tmp_path, chats=[chat])
    started = []
    api._terms = SimpleNamespace(start=lambda *a, **kw: started.append(a) or SimpleNamespace(id="t1", attached=False))
    api._claude_path = "claude"

    assert api.term_open("chat", chat.id)["ok"]

    assert is_trusted(config, str(folder)) and started[0][3] == str(folder)


def test_at_start_every_project_folder_is_trusted_once_and_groups_and_home_are_skipped(tmp_path, caplog):
    tide, caezen, home = tmp_path / "Tide", tmp_path / "Caezen", tmp_path / "home"
    for folder in (tide, caezen, home):
        folder.mkdir()
    projects = [
        Project(key="tide", name="Tide", path=str(tide), color="#000000"),
        Project(key="group", name="Group", path="", color="#000000"),
        Project(key="caezen", name="Caezen", path=str(caezen), color="#000000"),
        Project(key="me", name="Me", path=str(home), color="#000000"),
    ]
    config = write_config(tmp_path / "claude.json", {})
    api, _, _ = make_trust_api(tmp_path, config=config)
    api._projects_loader = lambda: projects
    api._home = home

    with caplog.at_level("INFO", logger="caezen_app"):
        api._trust_projects_at_start()
    entries = read_projects(config)

    assert set(entries) == {tide.as_posix(), caezen.as_posix()}
    assert "Tide" in caplog.text and "Caezen" in caplog.text

    caplog.clear()
    with caplog.at_level("INFO", logger="caezen_app"):
        api._trust_projects_at_start()  # the second launch-time pass changes nothing
    assert "marked 0" in caplog.text


def test_a_failed_trust_never_stops_the_chat_from_opening(tmp_path, monkeypatch):
    folder = tmp_path / "Folder"
    folder.mkdir()
    chat = Chat("f1" * 8, "Still opens", 0, 3, str(folder))
    api, _, spawned = make_trust_api(tmp_path, chats=[chat])

    def boom(*args):
        raise OSError("disk gone")

    monkeypatch.setattr(caezen_projects, "mark_trusted", boom)

    assert api.open_chat(chat.id)["ok"]
    assert spawned
