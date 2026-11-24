"""Tests for the quick task box: `claude --bg -n "<Project>: <first words>" "<task>"` run in the project folder.

The runner is a fake, so no background session is ever started. Every call is a list of arguments, never a shell string.
"""
import subprocess

from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_tasks import bg_argv, clean_task, task_title

CLAUDE = r"C:\Users\Jane Smith\.local\bin\claude.exe"


class Runner:
    def __init__(self, code=0, stderr=""):
        self.calls = []
        self.code = code
        self.stderr = stderr

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, self.code, stdout="", stderr=self.stderr)


def make_api(tmp_path, runner, projects):
    return Api(
        snapshot_loader=lambda: Snapshot(chats=[], live={}, jobs={}, errors=[]),
        projects_loader=lambda: projects,
        claude_path=CLAUDE,
        claude_run=runner,
    )


def project(tmp_path, name="Caezen Home", key="caezen-home"):
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    return Project(key=key, name=name, path=str(folder), color="#123456")


# ----- pure helpers -----


def test_the_title_is_the_project_and_the_first_six_words():
    assert task_title("Caezen Home", "Fix the build failing on CI please now") == \
        "Caezen Home: Fix the build failing on CI"


def test_a_short_task_keeps_all_its_words_and_whitespace_is_collapsed_in_the_title():
    assert task_title("Sigma", "  check\n the\tfolder  ") == "Sigma: check the folder"


def test_clean_task_trims_the_ends_but_keeps_quotes_and_newlines_inside():
    assert clean_task('  say "hi"\nthen stop \n') == 'say "hi"\nthen stop'


def test_bg_argv_is_a_list_with_the_task_as_one_element():
    task = 'say "hi"\nthen stop'
    assert bg_argv(CLAUDE, "P: say hi", task) == [CLAUDE, "--bg", "-n", "P: say hi", task]


# ----- the bridge -----


def test_a_task_starts_claude_in_the_project_folder_with_the_argv_list(tmp_path):
    runner = Runner()
    p = project(tmp_path)
    api = make_api(tmp_path, runner, [p])

    result = api.quick_task(p.key, "Fix the build failing on CI please now")

    assert result["ok"] is True
    argv, kwargs = runner.calls[0]
    assert argv == [CLAUDE, "--bg", "-n", "Caezen Home: Fix the build failing on CI",
                    "Fix the build failing on CI please now"]
    assert kwargs["cwd"] == p.path
    assert "shell" not in kwargs or kwargs["shell"] is False


def test_the_toast_says_where_the_task_will_show_and_the_data_is_sent_back(tmp_path):
    runner = Runner()
    p = project(tmp_path)
    api = make_api(tmp_path, runner, [p])

    result = api.quick_task(p.key, "Tidy the readme")

    assert result["message"] == "Started “Caezen Home: Tidy the readme” — it'll show here and in Claude's ← list"
    assert "projects" in result["data"]


def test_quotes_and_newlines_reach_claude_as_they_were_typed(tmp_path):
    runner = Runner()
    p = project(tmp_path)
    api = make_api(tmp_path, runner, [p])
    task = 'Rename "old" to new\n  and check $HOME & `x`'

    api.quick_task(p.key, task)

    assert runner.calls[0][0][-1] == 'Rename "old" to new\n  and check $HOME & `x`'
    assert runner.calls[0][0][3] == 'Caezen Home: Rename "old" to new and check'


def test_an_empty_task_starts_nothing(tmp_path):
    runner = Runner()
    p = project(tmp_path)
    api = make_api(tmp_path, runner, [p])

    assert api.quick_task(p.key, "   \n ")["ok"] is False
    assert runner.calls == []


def test_a_group_with_no_folder_is_refused_with_the_add_a_folder_message(tmp_path):
    runner = Runner()
    group = Project(key="grp", name="Group", path="", color="#000000")
    api = make_api(tmp_path, runner, [group])

    result = api.quick_task(group.key, "anything")

    assert result["ok"] is False
    assert result["message"] == "This group has no folder — add one in Edit"
    assert runner.calls == []


def test_a_missing_folder_or_unknown_project_is_refused(tmp_path):
    runner = Runner()
    gone = Project(key="gone", name="Gone", path=str(tmp_path / "missing"), color="#000000")
    api = make_api(tmp_path, runner, [gone])

    assert api.quick_task(gone.key, "x")["ok"] is False
    assert api.quick_task("nope", "x")["ok"] is False
    assert runner.calls == []


def test_a_failed_start_says_why_and_does_not_refresh(tmp_path):
    runner = Runner(code=1, stderr="not signed in")
    p = project(tmp_path)
    api = make_api(tmp_path, runner, [p])

    result = api.quick_task(p.key, "x")

    assert result["ok"] is False
    assert "not signed in" in result["message"]
    assert result.get("data") is None


def test_no_claude_on_the_path_is_said_plainly(tmp_path, monkeypatch):
    import caezen_app_tasks

    monkeypatch.setattr(caezen_app_tasks.shutil, "which", lambda name: None)
    runner = Runner()
    p = project(tmp_path)
    api = Api(snapshot_loader=lambda: Snapshot(chats=[], live={}, jobs={}, errors=[]), projects_loader=lambda: [p],
              claude_run=runner)

    assert api.quick_task(p.key, "x")["message"] == "claude was not found on PATH."
    assert runner.calls == []


def test_bg_argv_puts_the_mode_before_the_task():
    assert bg_argv(CLAUDE, "T", "do it", ["--permission-mode=plan"]) == [
        CLAUDE, "--bg", "-n", "T", "--permission-mode=plan", "do it"]
