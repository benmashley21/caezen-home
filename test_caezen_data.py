"""Tests for caezen_data: assignment rules, grouping, ago formatting, and the config and chat loaders.

No real subprocesses run here: loaders take an injected runner, and files live in temp folders.
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

import caezen_data
from caezen_data import (
    PROJECTS_EXAMPLE,
    Chat,
    ConfigError,
    Job,
    Live,
    Project,
    Snapshot,
    ago,
    assign_project,
    group_chats,
    load_chats,
    load_live,
    load_overrides,
    load_projects,
    save_overrides,
)

NOW = int(datetime(2026, 11, 16, 15, 0).timestamp() * 1000)
MIN = 60_000
HOUR = 60 * MIN

def sample_projects(tmp: Path) -> list[Project]:
    """Small project list whose folders exist, so resume/new actions pass the folder check."""
    apps = tmp / "Apps"
    folders = {
        "alphaapp": apps / "AlphaApp",
        "gammaapp": apps / "GammaApp",
        "kent": apps / "kent-bakery",
        "exe": tmp / "Sigma Studios",
        "misc": tmp / "Misc",
    }
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    return [
        Project("alphaapp", "AlphaApp", str(folders["alphaapp"]), "#8b7fe0", ("alphaapp", "github token")),
        Project("exe", "Sigma · Exe estuary", str(folders["exe"]), "#3fa58a", ("sigma", "tide")),
        Project("gammaapp", "GammaApp", str(folders["gammaapp"]), "#d2645a", ("gammaapp",)),
        Project("kent", "kent-bakery", str(folders["kent"]), "#b07cc6", ("kent",)),
        Project("misc", "Misc", str(folders["misc"]), "#8a94a6", (), sub="laptop & ad-hoc", misc=True),
    ]


def chat(cid, title, age_ms, cwd, msgs=5):
    return Chat(id=cid, title=title, mtime=NOW - age_ms, msgs=msgs, cwd=str(cwd))


# ---------- ago formatting ----------

def test_ago_minutes_hours_days_then_date():
    assert ago(NOW, NOW) == "0m"
    assert ago(NOW - 59 * MIN, NOW) == "59m"
    assert ago(NOW - 60 * MIN, NOW) == "1h"
    assert ago(NOW - 23 * HOUR, NOW) == "23h"
    assert ago(NOW - 24 * HOUR, NOW) == "1d"
    assert ago(NOW - 13 * 24 * HOUR, NOW) == "13d"
    assert ago(NOW - 14 * 24 * HOUR, NOW) == "2 Nov"


def test_ago_future_mtime_clamps_to_zero_minutes():
    assert ago(NOW + 5 * MIN, NOW) == "0m"


# ---------- assignment rules ----------

def test_keyword_match_wins_over_cwd_and_is_case_insensitive(tmp_path):
    projects = sample_projects(tmp_path)
    c = chat("1", "Sigma Studios", 0, tmp_path / "Apps" / "GammaApp")
    assert assign_project(c, projects, {}).key == "exe"


def test_first_keyword_project_in_list_order_wins(tmp_path):
    projects = sample_projects(tmp_path)
    c = chat("1", "GitHub Token auth check for GammaApp", 0, tmp_path)
    assert assign_project(c, projects, {}).key == "alphaapp"


def test_cwd_prefix_is_used_when_no_keyword_matches(tmp_path):
    projects = sample_projects(tmp_path)
    inside = tmp_path / "apps" / "gammaapp" / "src"  # different case, deeper folder
    c = chat("1", "something unrelated", 0, inside)
    assert assign_project(c, projects, {}).key == "gammaapp"


def test_cwd_prefix_respects_path_components(tmp_path):
    projects = sample_projects(tmp_path)
    sibling = tmp_path / "Apps" / "GammaAppOld"  # shares the text prefix but is another folder
    c = chat("1", "something unrelated", 0, sibling)
    assert assign_project(c, projects, {}).key == "misc"


def test_unmatched_chat_goes_to_misc(tmp_path):
    projects = sample_projects(tmp_path)
    c = chat("1", "laptop fan noise", 0, Path("C:/Users/Jane Smith"))
    assert assign_project(c, projects, {}).key == "misc"


def test_manual_override_beats_keyword_and_cwd(tmp_path):
    projects = sample_projects(tmp_path)
    c = chat("abc", "Sigma Studios", 0, tmp_path)
    assert assign_project(c, projects, {"abc": "misc"}).key == "misc"


def test_override_for_unknown_project_is_ignored(tmp_path):
    projects = sample_projects(tmp_path)
    c = chat("abc", "Sigma Studios", 0, tmp_path)
    assert assign_project(c, projects, {"abc": "gone"}).key == "exe"


# ---------- grouping and section order ----------

def test_sections_projects_then_no_chats_then_everything_else(tmp_path):
    projects = sample_projects(tmp_path)
    chats = [
        chat("old", "Sigma Studios", 3 * HOUR, tmp_path),
        chat("new", "github token auth", 1 * HOUR, tmp_path),
        chat("misc", "laptop fan", 2 * HOUR, Path("C:/")),
    ]
    g = group_chats(chats, projects, {})
    assert [grp.project.key for grp in g.active] == ["alphaapp", "exe"]  # newest chat first
    assert [p.key for p in g.empty] == ["gammaapp", "kent"]
    assert [grp.project.key for grp in g.other] == ["misc"]
    assert [c.id for c in g.other[0].chats] == ["misc"]


def test_misc_is_always_in_everything_else_even_when_empty(tmp_path):
    projects = sample_projects(tmp_path)
    g = group_chats([], projects, {})
    assert g.active == []
    assert [grp.project.key for grp in g.other] == ["misc"]
    assert g.other[0].chats == []


def test_chats_inside_a_project_are_newest_first(tmp_path):
    projects = sample_projects(tmp_path)
    chats = [chat("a", "tide one", 5 * HOUR, tmp_path), chat("b", "tide two", 1 * HOUR, tmp_path)]
    g = group_chats(chats, projects, {})
    assert [c.id for c in g.active[0].chats] == ["b", "a"]


# ---------- config and loaders (fake runners) ----------

def test_the_example_projects_file_is_valid_with_misc_last():
    # projects.example.json documents the file format; it is not copied on first run.
    projects = load_projects(PROJECTS_EXAMPLE)
    assert [p.key for p in projects][-1] == "misc"
    assert len(projects) >= 2
    assert len({p.key for p in projects}) == len(projects)
    assert sum(p.misc for p in projects) == 1
    assert projects[0].path.endswith(r"Projects\website")


def test_load_chats_drops_caezen_home_and_bad_rows(tmp_path):
    rows = [
        {"id": "1", "title": "Caezen Home", "mtime": 1, "msgs": 3, "cwd": "C:\\"},
        {"id": "2", "title": "tide", "mtime": 2, "msgs": 3, "cwd": "C:\\x"},
        "junk",
        {"id": "3", "title": "", "mtime": 3, "msgs": 3, "cwd": ""},
    ]

    def fake(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(rows), stderr="")

    chats, err = load_chats(run=fake)
    assert err is None
    assert [c.id for c in chats] == ["2"]


def test_load_chats_reports_invalid_json_without_raising():
    def fake(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout="not json", stderr="")

    chats, err = load_chats(run=fake)
    assert chats == [] and "JSON" in err


def test_load_chats_reports_missing_helper_failure():
    def fake(cmd, **kw):
        raise OSError("boom")

    chats, err = load_chats(run=fake)
    assert chats == [] and "boom" in err


def test_load_chats_gives_a_background_chat_with_no_prompt_its_job_name_and_folder():
    rows = [
        {"id": "s1", "title": "", "mtime": 5, "msgs": 0, "cwd": ""},
        {"id": "s2", "title": "", "mtime": 6, "msgs": 0, "cwd": ""},  # no job record: not listed
        {"id": "s3", "title": "tide", "mtime": 7, "msgs": 1, "cwd": r"C:\x"},
    ]
    jobs = {"s1": Job("56939c3a", "idle", "blocked", name="folder-moves-projects-json", cwd=r"C:\Users\Jane Smith\Misc")}

    def fake(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(rows), stderr="")

    chats, err = load_chats(run=fake, jobs=jobs)
    assert err is None
    assert [(c.id, c.title, c.cwd) for c in chats] == [  # the helper's order is kept: it sorts newest first
        ("s1", "folder-moves-projects-json", r"C:\Users\Jane Smith\Misc"),
        ("s3", "tide", r"C:\x"),
    ]


def test_load_chats_keeps_the_helper_title_and_folder_over_the_job_record(tmp_path):
    rows = [{"id": "s1", "title": "from the transcript", "mtime": 1, "msgs": 2, "cwd": r"C:\x"}]
    jobs = {"s1": Job("56939c3a", "idle", "blocked", name="job name", cwd=r"C:\y")}

    chats, _ = load_chats(run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps(rows), ""), jobs=jobs)

    assert [(c.title, c.cwd) for c in chats] == [("from the transcript", r"C:\x")]


def test_load_live_reads_the_job_name_and_folder_from_the_record():
    rows = [{"id": "56939c3a", "sessionId": "s1", "kind": "background", "status": "idle", "state": "blocked",
             "name": "folder-moves-projects-json", "cwd": r"C:\Users\Jane Smith\Misc"}]

    live, jobs, err = load_live(run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps(rows), ""))

    assert jobs["s1"].name == "folder-moves-projects-json"
    assert jobs["s1"].cwd == r"C:\Users\Jane Smith\Misc"


def test_load_live_runs_the_claude_found_on_path_so_an_npm_shim_works(monkeypatch):
    """Windows runs only an .exe from a bare name, so npm's claude.cmd is found through PATH first."""
    import caezen_data
    shim = r"C:\Users\x\AppData\Roaming\npm\claude.CMD"
    monkeypatch.setattr(caezen_data.shutil, "which", lambda name: shim if name == "claude" else None)
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")

    load_live(run=fake)
    assert seen == [[shim, "agents", "--json", "--all"]]


def test_claude_command_is_the_bare_name_when_claude_is_not_on_path(monkeypatch):
    import caezen_data
    monkeypatch.setattr(caezen_data.shutil, "which", lambda name: None)
    assert caezen_data.claude_command() == "claude"


def test_load_live_keeps_running_background_sessions_and_lists_every_background_record(monkeypatch):
    import caezen_data
    monkeypatch.setattr(caezen_data.shutil, "which", lambda name: None)
    rows = [
        {"id": "540cfc33", "sessionId": "s1", "kind": "background", "status": "busy", "state": "working"},
        {"id": "9fc45b77", "sessionId": "s2", "kind": "interactive", "status": "busy", "state": "working"},
        {"id": "ac389bdc", "sessionId": "s3", "kind": "background", "state": "done"},
        {"id": "d4993754", "sessionId": "s4", "kind": "background", "status": "idle", "state": "done"},
        {"id": "ab12cd34", "sessionId": "s5", "kind": "background", "status": "idle", "state": "blocked"},
    ]

    def fake(cmd, **kw):
        assert cmd == ["claude", "agents", "--json", "--all"]
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(rows), stderr="")

    live, jobs, err = load_live(run=fake)
    assert err is None
    assert live == {"s1": Live(short_id="540cfc33", status="busy"),
                    "s5": Live(short_id="ab12cd34", status="idle")}
    assert jobs == {"s1": Job("540cfc33", "busy", "working"),
                    "s3": Job("ac389bdc", "", "done"),
                    "s4": Job("d4993754", "idle", "done"),
                    "s5": Job("ab12cd34", "idle", "blocked")}
    assert jobs["s1"].running and not jobs["s3"].running and not jobs["s4"].running


def test_load_live_treats_stopped_or_failed_states_as_not_running():
    rows = [
        {"id": "aaaa1111", "sessionId": "s1", "kind": "background", "status": "busy", "state": "stopped"},
        {"id": "bbbb2222", "sessionId": "s2", "kind": "background", "status": "idle", "state": "failed"},
    ]

    live, jobs, err = load_live(run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps(rows), ""))

    assert live == {} and set(jobs) == {"s1", "s2"}


def test_load_live_reports_missing_claude():
    def fake(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    live, jobs, err = load_live(run=fake)
    assert live == {} and jobs == {} and "claude" in err and "PATH" in err


def test_load_live_reports_a_bad_exit_without_raising():
    live, jobs, err = load_live(run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, "", "boom"))

    assert live == {} and jobs == {} and err == "claude agents --json failed"


def test_overrides_round_trip_and_bad_file_is_ignored(tmp_path):
    path = tmp_path / "assign.json"
    assert load_overrides(path) == ({}, None)
    save_overrides({"abc": "misc"}, path)
    assert load_overrides(path) == ({"abc": "misc"}, None)
    path.write_text("{broken", encoding="utf-8")
    overrides, err = load_overrides(path)
    assert overrides == {} and err




# ---------- data folder, paths and first run ----------

APP_DIR = Path(__file__).resolve().parent
PY = [sys.executable]


def _child_data_dir(env_extra: dict, drop_env: bool = False) -> str:
    env = {k: v for k, v in os.environ.items() if not (drop_env and k == "CAEZEN_HOME_DATA")}
    env.update(env_extra)
    code = "import caezen_data; print(caezen_data.DATA_DIR)"
    out = subprocess.run([sys.executable, "-c", code], cwd=APP_DIR, env=env, capture_output=True,
                         text=True, check=True)
    return out.stdout.strip()


def test_tests_run_against_a_temp_data_folder_not_the_real_one():
    data = Path(caezen_data.DATA_DIR).resolve()
    assert data.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert data != (Path.home() / ".claude" / "caezen").resolve()


def test_data_dir_follows_the_env_var(tmp_path):
    assert _child_data_dir({"CAEZEN_HOME_DATA": str(tmp_path)}) == str(tmp_path)


def test_data_dir_defaults_to_the_claude_caezen_folder():
    assert _child_data_dir({}, drop_env=True) == str(Path.home() / ".claude" / "caezen")


def test_chat_helper_lives_in_the_repo_and_exists():
    assert caezen_data.CHAT_HELPER == APP_DIR / "scripts" / "list_chats.py"
    assert caezen_data.CHAT_HELPER.is_file()


def test_no_production_file_points_at_the_claude_mods_folder():
    needle = "mods"  # the old helper lived under ~/.claude/mods
    checked = [p for p in APP_DIR.glob("*.py") if not p.name.startswith("test_")]
    checked += list((APP_DIR / "scripts").glob("*.py")) + list((APP_DIR / "ui").glob("*.js"))
    checked += list((APP_DIR / "ui").glob("*.html"))
    assert checked
    hits = [p.name for p in checked if needle in p.read_text(encoding="utf-8")]
    assert hits == []


def test_ensure_data_dir_starts_a_fresh_install_with_only_the_misc_project(tmp_path):
    data = tmp_path / "data"
    caezen_data.ensure_data_dir(data, tmp_path / "home")
    projects = load_projects(data / "projects.json")  # valid: exactly one misc project
    assert [(p.key, p.misc, p.path) for p in projects] == [("misc", True, str(tmp_path / "home"))]
    assert data.joinpath("projects.json").read_text(encoding="utf-8") != PROJECTS_EXAMPLE.read_text(encoding="utf-8")


def test_a_fresh_install_defaults_misc_to_the_real_home_folder(tmp_path):
    data = tmp_path / "data"
    caezen_data.ensure_data_dir(data)
    assert [p.path for p in load_projects(data / "projects.json")] == [str(Path.home())]


def test_ensure_data_dir_never_overwrites_an_existing_projects_json(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "projects.json").write_text('[{"key": "mine"}]', encoding="utf-8")
    caezen_data.ensure_data_dir(data, tmp_path / "home")
    assert (data / "projects.json").read_text(encoding="utf-8") == '[{"key": "mine"}]'


def test_log_file_is_written_to_the_data_dir():
    from caezen_win import LOG_PATH
    assert LOG_PATH == caezen_data.DATA_DIR / "caezen_app.log"


# ---------- sub-projects, groups and the deepest folder ----------

def write_rows(tmp: Path, rows: list) -> Path:
    path = tmp / "projects.json"
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return path


def raw_row(key, name, path=None, parent=None, misc=False) -> dict:
    row = {"key": key, "name": name, "color": "#0062cc", "keywords": []}
    if path is not None:
        row["path"] = path
    if parent:
        row["parent"] = parent
    if misc:
        row["misc"] = True
    return row


def test_old_format_rows_load_unchanged_with_no_parent(tmp_path):
    folder = str(tmp_path / "AlphaApp")
    rows = [raw_row("alphaapp", "AlphaApp", folder, misc=False),
            raw_row("misc", "Misc", str(tmp_path / "Misc"), misc=True)]
    projects = load_projects(write_rows(tmp_path, rows))
    assert [(p.key, p.parent, p.path, p.is_group) for p in projects] == [
        ("alphaapp", "", folder, False), ("misc", "", str(tmp_path / "Misc"), False)]


def test_a_row_without_a_path_loads_as_a_group(tmp_path):
    rows = [raw_row("grp", "GRP"), raw_row("misc", "Misc", str(tmp_path / "Misc"), misc=True)]
    grp = load_projects(write_rows(tmp_path, rows))[0]
    assert grp.path == "" and grp.is_group is True


def test_parent_is_read_from_the_row(tmp_path):
    rows = [raw_row("grp", "GRP"), raw_row("zeta", "ZETA", str(tmp_path / "ZETA"), parent="grp"),
            raw_row("misc", "Misc", str(tmp_path / "Misc"), misc=True)]
    assert load_projects(write_rows(tmp_path, rows))[1].parent == "grp"


@pytest.mark.parametrize("rows", [
    lambda t: [raw_row("a", "A", str(t / "A"), parent="ghost"), raw_row("misc", "Misc", str(t / "M"), misc=True)],
    lambda t: [raw_row("a", "A", str(t / "A"), parent="b"), raw_row("b", "B", str(t / "B"), parent="a"),
               raw_row("misc", "Misc", str(t / "M"), misc=True)],
    lambda t: [raw_row("a", "A", str(t / "A")), raw_row("misc", "Misc", str(t / "M"), parent="a", misc=True)],
])
def test_a_broken_parent_in_projects_json_is_a_config_error(tmp_path, rows):
    with pytest.raises(ConfigError):
        load_projects(write_rows(tmp_path, rows(tmp_path)))


def test_chat_goes_to_the_deepest_folder_that_contains_its_cwd(tmp_path):
    apps = tmp_path / "Apps"
    wlm = Project("wlm", "WLM", str(apps / "WLM"), "#c9a24a")
    delta = Project("delta", "DELTA", str(apps / "WLM" / "DELTA"), "#3d8bfd", parent="wlm")
    misc = Project("misc", "Misc", str(tmp_path / "Misc"), "#8a94a6", misc=True)
    projects = [wlm, delta, misc]  # the parent is listed first, so list order alone would pick it
    deep = chat("1", "unrelated", 0, apps / "WLM" / "DELTA" / "src")
    shallow = chat("2", "unrelated", 0, apps / "WLM" / "notes")
    assert assign_project(deep, projects, {}).key == "delta"
    assert assign_project(shallow, projects, {}).key == "wlm"


def test_a_group_never_claims_chats_by_folder(tmp_path):
    grp = Project("grp", "GRP", "", "#5b96ad")
    misc = Project("misc", "Misc", str(tmp_path / "Misc"), "#8a94a6", misc=True)
    c = chat("1", "unrelated", 0, tmp_path)
    assert assign_project(c, [grp, misc], {}).key == "misc"
