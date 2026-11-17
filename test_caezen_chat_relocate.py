"""Tests for caezen_chat_relocate: moving one chat's Claude history into its project's folder.

Every folder is a temp root (MoveRoots built over tmp_path), so nothing touches the real ~/.claude. The cwd strings
are Windows paths kept as data; the folders they name need not exist.
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

import caezen_chat_relocate as relocate_mod
from caezen_chat_relocate import apply_relocate, default_relocate, plan_relocate
from caezen_chats import ChatError
from caezen_data import Chat, Job, Project
from caezen_memory import encode
from caezen_move_roots import MoveRoots

HOME = Path(r"C:\Users\Jane Smith")
OLD = r"C:\Users\Jane Smith"
NEW = r"C:\Users\Jane Smith\ExampleCloud\Apps\Tide"
SID = "11112222-3333-4444-5555-666677778888"
SHORT = "11112222"


def jl(obj) -> bytes:
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")


def make_roots(tmp: Path) -> MoveRoots:
    return MoveRoots(
        projects_file=tmp / "projects.json", apps_root=tmp / "Apps", claude_projects=tmp / "projects",
        memory_projects=tmp / "memory.json", claude_config=tmp / "claude.json", jobs_dir=tmp / "jobs",
        wt_settings=tmp / "wt.json", backup_root=tmp / "backups", home=HOME,
        running=lambda: [], git=lambda *a, **k: None, clock=lambda: datetime(2026, 11, 17, 12, 0, 0),
    )


def chat(cwd=OLD) -> Chat:
    return Chat(SID, "Tide prompt", 0, 3, cwd)


def project(path=NEW) -> Project:
    return Project(key="tide", name="Tide", path=path, color="#000000")


def setup_chat(tmp: Path):
    """A chat started in OLD: a transcript with a root-cwd line, a sub-folder line, a line with no cwd, a side
    folder with a subagent transcript, and a background job record that points at the transcript."""
    roots = make_roots(tmp)
    folder = roots.claude_projects / encode(OLD)
    folder.mkdir(parents=True)
    src = folder / f"{SID}.jsonl"
    src.write_bytes(
        jl({"type": "user", "cwd": OLD, "message": {"content": "start here"}})
        + jl({"type": "user", "cwd": OLD + "\\Misc", "message": {"content": "a sub folder"}})
        + jl({"type": "assistant", "message": {"content": "no cwd on this line"}})
        + jl({"type": "user", "cwd": OLD, "message": {"content": "back at the root"}}))
    side = folder / SID / "subagents"
    side.mkdir(parents=True)
    (side / "agent-1.jsonl").write_bytes(jl({"cwd": OLD, "type": "user"}) + jl({"cwd": OLD + "\\Misc"}))
    (folder / SID / "meta.json").write_text("{}", encoding="utf-8")
    job_dir = roots.jobs_dir / SHORT
    job_dir.mkdir(parents=True)
    state = {"state": "done", "sessionId": SID, "cwd": OLD, "originCwd": OLD, "name": "Tide",
             "linkScanPath": str(src), "linkScanOffset": src.stat().st_size}
    (job_dir / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    return roots, src, job_dir / "state.json"


def finished_job() -> Job:
    return Job(SHORT, "", "done", name="Tide", cwd=OLD)


# ----- which folders count as "the home folder" for the default tick -----

@pytest.mark.parametrize("cwd", [OLD, r"C:\\", r"C:", r"C:\Users\Jane.Smith", r"c:\users\jane smith"])
def test_the_box_is_ticked_for_the_home_folder_the_drive_root_or_another_profile(cwd):
    assert default_relocate(cwd, HOME) is True


@pytest.mark.parametrize("cwd", [NEW, r"C:\Users\Jane Smith\Misc", r"D:\Apps\Tide", "", None])
def test_the_box_is_not_ticked_for_a_real_project_folder_or_no_folder(cwd):
    assert default_relocate(cwd, HOME) is False


# ----- planning: reads only, and refuses what cannot be moved safely -----

def test_a_plan_finds_the_transcript_and_the_destination_and_counts_the_rewrites(tmp_path):
    roots, src, state = setup_chat(tmp_path)

    plan = plan_relocate(chat(), project(), finished_job(), roots)

    assert plan.blockers == []
    assert plan.src == src
    assert plan.dst == roots.claude_projects / encode(NEW) / f"{SID}.jsonl"
    assert plan.job_state == state
    assert plan.rewrites == 2  # the root-cwd lines only, not the sub-folder one
    assert plan.default is True


def test_a_running_chat_is_refused_and_offered_the_stop_first_flow(tmp_path):
    roots, _, _ = setup_chat(tmp_path)
    running = Job(SHORT, "busy", "working", name="Tide", cwd=OLD)

    plan = plan_relocate(chat(), project(), running, roots)

    assert plan.blockers == ["It's still running. Stop it first."]
    assert plan.stoppable is True


def test_a_group_has_no_folder_to_move_into(tmp_path):
    roots, _, _ = setup_chat(tmp_path)

    plan = plan_relocate(chat(), project(path=""), finished_job(), roots)

    assert plan.blockers and "no folder" in plan.blockers[0].lower()


def test_a_chat_whose_history_is_not_on_disk_is_refused(tmp_path):
    roots = make_roots(tmp_path)

    plan = plan_relocate(chat(), project(), finished_job(), roots)

    assert any("history" in b.lower() for b in plan.blockers)


def test_a_destination_that_already_holds_this_chat_is_refused(tmp_path):
    roots, _, _ = setup_chat(tmp_path)
    dst = roots.claude_projects / encode(NEW)
    dst.mkdir(parents=True)
    (dst / f"{SID}.jsonl").write_text("", encoding="utf-8")

    plan = plan_relocate(chat(), project(), finished_job(), roots)

    assert any("already" in b for b in plan.blockers)


def test_a_chat_already_in_the_project_folder_is_a_no_op(tmp_path):
    roots, _, _ = setup_chat(tmp_path)

    plan = plan_relocate(chat(cwd=NEW), project(), finished_job(), roots)

    assert plan.blockers == [] and plan.noop is True


# ----- moving: the copy is exact, the originals go, the backup keeps everything -----

def test_the_transcript_moves_with_only_the_root_cwd_lines_rewritten(tmp_path):
    roots, src, _ = setup_chat(tmp_path)
    original = src.read_bytes()
    plan = plan_relocate(chat(), project(), finished_job(), roots)

    apply_relocate(plan, roots)

    dst = roots.claude_projects / encode(NEW) / f"{SID}.jsonl"
    lines = dst.read_bytes().splitlines(keepends=True)
    assert len(lines) == len(original.splitlines(keepends=True)) == 4
    cwds = [json.loads(line).get("cwd") for line in lines]
    assert cwds == [NEW, OLD + "\\Misc", None, NEW]
    assert not src.exists()


def test_the_side_folder_moves_and_its_subagent_transcript_is_rewritten_too(tmp_path):
    roots, _, _ = setup_chat(tmp_path)
    plan = plan_relocate(chat(), project(), finished_job(), roots)

    apply_relocate(plan, roots)

    dst_side = roots.claude_projects / encode(NEW) / SID
    sub = [json.loads(line).get("cwd") for line in (dst_side / "subagents" / "agent-1.jsonl").read_bytes().splitlines()]
    assert sub == [NEW, OLD + "\\Misc"]
    assert (dst_side / "meta.json").read_text(encoding="utf-8") == "{}"
    assert not (roots.claude_projects / encode(OLD) / SID).exists()


def test_the_job_record_follows_the_chat_and_its_read_offset_is_shifted(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    old_size = src.stat().st_size
    plan = plan_relocate(chat(), project(), finished_job(), roots)

    apply_relocate(plan, roots)

    data = json.loads(state.read_text(encoding="utf-8"))
    new_transcript = roots.claude_projects / encode(NEW) / f"{SID}.jsonl"
    assert data["cwd"] == NEW and data["originCwd"] == NEW
    assert data["linkScanPath"] == str(new_transcript)
    # the read was at the very end of the old file, so it is at the very end of the new one
    assert old_size != new_transcript.stat().st_size  # the rewrite changed the length, so the shift is real
    assert data["linkScanOffset"] == new_transcript.stat().st_size
    assert data["name"] == "Tide"  # every other field is kept


def test_a_backup_keeps_the_transcript_the_side_folder_and_the_job_record_before_anything_changed(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    original = src.read_bytes()
    original_state = state.read_bytes()
    plan = plan_relocate(chat(), project(), finished_job(), roots)

    result = apply_relocate(plan, roots)

    backup = Path(result["backup"])
    assert backup.parent == roots.backup_root and backup.name == f"20261117-120000-chat-{SID}"
    assert (backup / f"{SID}.jsonl").read_bytes() == original
    assert (backup / SID / "subagents" / "agent-1.jsonl").is_file()
    assert (backup / "state.json").read_bytes() == original_state
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["old"] == OLD and manifest["new"] == NEW and manifest["chat"] == SID


def test_a_failure_part_way_puts_every_change_back(tmp_path, monkeypatch):
    roots, src, state = setup_chat(tmp_path)
    original, original_state = src.read_bytes(), state.read_bytes()
    dst_folder = roots.claude_projects / encode(NEW)
    plan = plan_relocate(chat(), project(), finished_job(), roots)

    def disk_full(path, text, undo):
        raise OSError("disk full")

    monkeypatch.setattr(relocate_mod, "atomic_write", disk_full)

    with pytest.raises(ChatError) as exc:
        apply_relocate(plan, roots)

    assert "disk full" in str(exc.value)
    assert src.read_bytes() == original
    assert state.read_bytes() == original_state
    assert not (dst_folder / f"{SID}.jsonl").exists()
    assert not (dst_folder / SID).exists()
    assert not dst_folder.exists()  # the folder this move created is removed again


def test_a_plan_with_blockers_is_never_applied(tmp_path):
    roots, src, _ = setup_chat(tmp_path)
    plan = plan_relocate(chat(), project(path=""), finished_job(), roots)

    with pytest.raises(ChatError) as exc:
        apply_relocate(plan, roots)

    assert "Nothing was moved" in str(exc.value)
    assert src.exists()


def test_a_chat_with_no_job_record_still_moves_its_transcript(tmp_path):
    roots, src, state = setup_chat(tmp_path)
    state.unlink()
    plan = plan_relocate(chat(), project(), None, roots)

    apply_relocate(plan, roots)

    assert (roots.claude_projects / encode(NEW) / f"{SID}.jsonl").is_file()
    assert not src.exists()
