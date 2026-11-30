"""Tests for caezen_backups_prune: the age cut-off, keep-newest-5 per kind, interrupted moves, containment, variants."""
import json
import os
import subprocess
from datetime import datetime, timedelta

import pytest

import caezen_backups_prune as bp

NOW = datetime(2026, 11, 23, 12, 0, 0)


def stamp(days_ago, secs=0):
    return (NOW - timedelta(days=days_ago, seconds=secs)).strftime("%Y%m%d-%H%M%S")


def folder(root, name, payload=b"x" * 10):
    path = root / name
    path.mkdir(parents=True)
    (path / "f.bin").write_bytes(payload)
    return path


@pytest.fixture
def root(short_tmp):
    (short_tmp / "backups").mkdir()
    return short_tmp / "backups"


def test_only_old_backups_beyond_the_newest_five_go(root):
    old = [folder(root, f"{stamp(40 + i)}-move-p{i}") for i in range(8)]
    recent = folder(root, f"{stamp(2)}-move-new")
    result = bp.prune(root, NOW)
    # the newest 5 of the kind stay: the recent one plus the 4 newest old ones
    assert result["kinds"]["move"]["count"] == 4 and result["bytes"] == 40
    assert recent.exists() and all(p.exists() for p in old[:4])
    assert not any(p.exists() for p in old[4:])


def test_recent_backups_are_never_pruned_even_beyond_five(root):
    made = [folder(root, f"{stamp(1, i)}-chat-c{i}") for i in range(9)]
    assert bp.prune(root, NOW)["count"] == 0 and all(p.exists() for p in made)


def test_old_backups_are_kept_when_five_or_fewer(root):
    made = [folder(root, f"{stamp(90 + i)}-sync-import") for i in range(5)]
    assert bp.prune(root, NOW)["count"] == 0 and all(p.exists() for p in made)


def test_each_kind_keeps_its_own_newest_five(root):
    for kind in ("move-a", "chat-b", "sync-import"):
        for i in range(7):
            folder(root, f"{stamp(60 + i)}-{kind}")
    result = bp.prune(root, NOW)
    assert {k: v["count"] for k, v in result["kinds"].items()} == {"move": 2, "chat": 2, "sync-import": 2}


def test_agent_files_keep_five_per_agent_name_and_set_tier_is_its_own_kind(root):
    agents = root / "agents"
    agents.mkdir()
    for i in range(7):
        (agents / f"{stamp(50 + i)}-reviewer.md").write_text("r")
        (agents / f"{stamp(50 + i)}-set-tier.ps1").write_text("s")
    (agents / f"{stamp(50)}-scout.md").write_text("only one")
    (agents / f"{stamp(50, 1)}-2-set-tier.ps1").write_text("numbered copy")
    result = bp.prune(root, NOW)
    assert result["kinds"]["agent:reviewer.md"]["count"] == 2
    assert result["kinds"]["agent:set-tier.ps1"]["count"] == 3  # 8 files, 5 kept
    assert (agents / f"{stamp(50)}-scout.md").exists()


def test_skill_settings_backups_keep_five_per_file_and_other_names_are_left_alone(root):
    skills = root / "skills"
    skills.mkdir()
    for i in range(7):
        (skills / f"{stamp(50 + i)}-user-settings.json").write_text("u")
        (skills / f"{stamp(50 + i)}-project-settings.local.json").write_text("p")
    (skills / f"{stamp(90)}-notes.txt").write_text("not ours")
    result = bp.prune(root, NOW)
    assert result["kinds"]["skill:user-settings.json"]["count"] == 2
    assert result["kinds"]["skill:project-settings.local.json"]["count"] == 2
    assert (skills / f"{stamp(90)}-notes.txt").exists()


def test_dry_run_deletes_nothing_but_reports_the_same(root):
    for i in range(7):
        folder(root, f"{stamp(60 + i)}-move-p{i}")
    dry = bp.prune(root, NOW, dry_run=True)
    assert dry["count"] == 2 and len(list(root.iterdir())) == 7
    assert bp.prune(root, NOW)["count"] == 2 and len(list(root.iterdir())) == 5


def test_a_backup_an_interrupted_move_needs_is_kept(root):
    stuck = folder(root, f"{stamp(80)}-move-stuck")
    (stuck / "manifest.json").write_text(json.dumps({"key": "k", "status": "running", "steps": []}))
    for i in range(6):
        folder(root, f"{stamp(40 + i)}-move-p{i}")
    result = bp.prune(root, NOW)
    assert stuck.exists() and result["count"] == 1  # 7 moves: 5 newest stay, the oldest is protected, one other goes


def test_a_dismissed_move_is_not_protected(root):
    done = folder(root, f"{stamp(80)}-move-done")
    (done / "manifest.json").write_text(json.dumps({"key": "k", "status": "interrupted", "steps": []}))
    for i in range(5):
        folder(root, f"{stamp(40 + i)}-move-p{i}")
    bp.prune(root, NOW)
    assert not done.exists()


def test_unknown_names_and_malformed_stamps_are_left_alone(root):
    keep = [root / "settings.json.bak-20261123", root / "notes.txt", root / "20261301-999999-move-bad",
            root / "random-folder"]
    keep[0].write_text("x")
    keep[1].write_text("x")
    keep[2].mkdir()
    keep[3].mkdir()
    (root / "agents").mkdir()
    (root / "agents" / "readme.txt").write_text("x")
    bp.prune(root, NOW)
    assert all(p.exists() for p in keep) and (root / "agents" / "readme.txt").exists()


def test_a_missing_backups_folder_is_fine(short_tmp):
    assert bp.prune(short_tmp / "nope", NOW)["count"] == 0


def _junction(link, target):
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        os.symlink(target, link, target_is_directory=True)


def test_a_link_inside_a_backup_is_unlinked_not_followed(root, short_tmp):
    outside = short_tmp / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep me")
    made = [folder(root, f"{stamp(60 + i)}-move-p{i}") for i in range(6)]
    _junction(made[-1] / "memory", outside)  # the oldest, so it is pruned
    bp.prune(root, NOW)
    assert not made[-1].exists() and (outside / "precious.txt").read_text() == "keep me"


def test_a_top_level_link_named_like_a_backup_is_never_touched(root, short_tmp):
    outside = short_tmp / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep me")
    for i in range(6):
        folder(root, f"{stamp(40 + i)}-move-p{i}")
    link = root / f"{stamp(90)}-move-link"
    _junction(link, outside)
    bp.prune(root, NOW)
    assert (outside / "precious.txt").exists() and os.path.lexists(link)


def test_the_agents_folder_as_a_link_is_never_followed(root, short_tmp):
    outside = short_tmp / "outside"
    outside.mkdir()
    for i in range(7):
        (outside / f"{stamp(60 + i)}-reviewer.md").write_text("x")
    _junction(root / "agents", outside)
    assert bp.prune(root, NOW)["count"] == 0 and len(list(outside.iterdir())) == 7


def test_containment_refuses_a_path_outside_the_backups_folder(root, short_tmp):
    outside = short_tmp / "elsewhere" / f"{stamp(90)}-move-x"
    outside.mkdir(parents=True)
    assert not bp._contained(root, outside)
    assert not bp._contained(root, root / ".." / "elsewhere" / outside.name)
    (root / f"{stamp(90)}-move-x").mkdir()
    assert bp._contained(root, root / f"{stamp(90)}-move-x")


def test_deep_folders_are_deleted(root):
    deep = root / f"{stamp(90)}-chat-deep"
    leaf = deep
    for _ in range(14):
        leaf = leaf / ("d" * 20)
    os.makedirs(bp.long_path(leaf))
    with open(bp.long_path(leaf / "f.txt"), "w") as fh:
        fh.write("x")
    for i in range(5):
        folder(root, f"{stamp(40 + i)}-chat-c{i}")
    assert bp.prune(root, NOW)["count"] == 1 and not os.path.exists(bp.long_path(deep))


def test_a_variant_window_never_prunes(root):
    assert bp.start_in_background(root, is_variant=True) is None


def test_the_main_window_prunes_in_the_background_and_logs(root, caplog):
    for i in range(7):
        folder(root, f"{stamp(400 + i)}-move-p{i}")
    with caplog.at_level("INFO", logger="caezen_backups_prune"):
        bp.start_in_background(root, is_variant=False).join(10)
    assert len(list(root.iterdir())) == 5 and "pruned 2 old backups" in caplog.text


def test_agent_names_parse_unambiguously():
    parse = lambda n: (m["name"] if (m := bp._AGENT_FILE.match(n)) else None)
    assert parse("20261118-102811-agent.md") == "agent.md"
    assert parse("20261118-102811-2-agent.md") == "agent.md"  # the writer's counter form
    assert parse("20261118-102811-12-set-tier.ps1") == "set-tier.ps1"
    # the writer never makes these (names start with a letter, counters start at 2): left alone
    for odd in ("20261118-102811-1-agent.md", "20261118-102811-007-agent.md", "20261118-102811-5-5-agent.md",
                "20261118-102811-2-.md", "20261118-102811-Agent.md", "20261118-102811-agent.txt"):
        assert parse(odd) is None


def test_a_file_with_a_digit_dash_name_is_not_pooled_with_another_agent(root):
    agents = root / "agents"
    agents.mkdir()
    for i in range(5):
        (agents / f"{stamp(50 + i)}-agent.md").write_text("a")
    odd = agents / f"{stamp(90)}-1-agent.md"
    odd.write_text("not the writer's")
    assert bp.prune(root, NOW)["count"] == 0 and odd.exists()


def test_one_bad_backup_is_an_error_and_the_run_continues(root, monkeypatch):
    paths = [folder(root, f"{stamp(40 + i)}-move-p{i}") for i in range(8)]  # 3 prunable: p5, p6, p7
    real = bp._remove_tree

    def flaky(path):
        if path.endswith("p6"):
            raise RecursionError("too deep")
        real(path)

    monkeypatch.setattr(bp, "_remove_tree", flaky)
    result = bp.prune(root, NOW)
    assert result["errors"] == 1 and result["count"] == 2 and result["bytes"] == 20
    assert paths[6].exists() and not paths[5].exists() and not paths[7].exists()


def test_a_very_deep_tree_is_removed_without_recursion(root):
    deep = root / f"{stamp(90)}-chat-deep"
    leaf = deep
    for _ in range(40):
        leaf = leaf / "d"
    os.makedirs(bp.long_path(leaf))
    for i in range(5):
        folder(root, f"{stamp(40 + i)}-chat-c{i}")
    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(60)
    try:
        bp._remove_tree(bp.long_path(deep))
    finally:
        sys.setrecursionlimit(old)
    assert not os.path.exists(bp.long_path(deep))
