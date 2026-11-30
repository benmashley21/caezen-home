"""Tests for how caezen_skill_switch writes: threads, non-UTF-8 files, a file another program holds, .gitignore, backup
names and project plugin notes. Every home and project is a throwaway folder; names are invented.
"""
import json
import subprocess
import threading

import pytest

import caezen_skill_switch as sw
from caezen_data import Project
from caezen_skill_switch import SwitchError, plugin_note, set_plugin, set_skill
from caezen_skills import collect
from test_caezen_skills import _project, _synced_plugin


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _leftovers(folder):
    return [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


# ----- threads -----


def test_eight_threads_on_different_names_all_land_without_error_or_temp_files(tmp_path):
    errors = []

    def work(i):
        try:
            set_skill(tmp_path, f"skill-{i}", False)
        except Exception as exc:  # the test reports whatever a thread raised
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert errors == []
    assert set(_read(tmp_path / ".claude" / "settings.json")["skillOverrides"]) == {f"skill-{i}" for i in range(8)}
    assert _leftovers(tmp_path / ".claude") == []


# ----- encoding -----


def test_a_file_that_is_not_utf8_is_refused_and_left_alone(tmp_path):
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"note": "caf\xe9"}')

    with pytest.raises(SwitchError, match=r"~/\.claude/settings\.json isn't valid UTF-8"):
        set_skill(tmp_path, "park", False)

    assert path.read_bytes() == b'{"note": "caf\xe9"}'


# ----- a file another program holds -----


@pytest.fixture
def real_replace(monkeypatch):
    monkeypatch.setattr(sw.time, "sleep", lambda _s: None)
    return sw.os.replace


def _held(monkeypatch, real, failures):
    calls = []

    def replace(src, dst):
        calls.append(1)
        if len(calls) <= failures:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(sw.os, "replace", replace)
    return calls


def test_a_file_held_for_a_moment_is_retried_with_one_backup(tmp_path, monkeypatch, real_replace):
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"model": "opus"}), encoding="utf-8")
    calls = _held(monkeypatch, real_replace, 3)

    set_skill(tmp_path, "park", False)

    assert len(calls) == 4 and _read(path)["skillOverrides"] == {"park": "off"}
    assert len(list((tmp_path / ".claude" / "caezen" / "backups" / "skills").iterdir())) == 1
    assert _leftovers(path.parent) == []


def test_a_file_that_stays_held_leaves_the_original_and_a_plain_message(tmp_path, monkeypatch, real_replace):
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"model": "opus"}), encoding="utf-8")
    calls = _held(monkeypatch, real_replace, 99)

    with pytest.raises(SwitchError) as caught:
        set_plugin(tmp_path, "x@synced", False)

    assert str(caught.value) == "Couldn't change it: ~/.claude/settings.json is in use or read-only. Try again in a moment."
    assert len(calls) == sw.REPLACE_TRIES and _read(path) == {"model": "opus"} and _leftovers(path.parent) == []


def test_a_settings_path_that_is_a_folder_gives_the_plain_message(tmp_path):
    (tmp_path / ".claude" / "settings.json").mkdir(parents=True)

    with pytest.raises(SwitchError, match="is in use or read-only|can't be read"):
        set_skill(tmp_path, "park", False)

    assert _leftovers(tmp_path / ".claude") == []


# ----- .gitignore -----


def _fake_git(monkeypatch, returncode):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs.get("cwd")))
        return subprocess.CompletedProcess(args, returncode)

    monkeypatch.setattr(sw.subprocess, "run", run)
    return calls


def _repo(tmp_path, gitignore=None):
    project = tmp_path / "Proj"
    (project / ".git").mkdir(parents=True)
    if gitignore is not None:
        (project / ".gitignore").write_bytes(gitignore)
    return project


def test_a_new_local_file_is_added_to_gitignore_when_git_would_not_ignore_it(tmp_path, monkeypatch):
    calls = _fake_git(monkeypatch, 1)
    project = _repo(tmp_path, b"node_modules\r\ndist")

    state = set_skill(tmp_path, "deploy", False, str(project))

    assert (project / ".gitignore").read_bytes() == b"node_modules\r\ndist\r\n.claude/settings.local.json\r\n"
    assert state["gitignore_added"] is True and calls[0][0][:3] == ["git", "check-ignore", "-q"] and calls[0][1] == project
    set_skill(tmp_path, "deploy", True, str(project))
    set_skill(tmp_path, "deploy", False, str(project))  # the file exists now: not added twice
    assert (project / ".gitignore").read_bytes().count(b"settings.local.json") == 1


def test_gitignore_is_created_when_missing(tmp_path, monkeypatch):
    _fake_git(monkeypatch, 1)
    project = _repo(tmp_path)

    set_skill(tmp_path, "deploy", False, str(project))

    assert (project / ".gitignore").read_bytes() == b".claude/settings.local.json\n"


def test_gitignore_is_untouched_when_git_already_ignores_the_file(tmp_path, monkeypatch):
    _fake_git(monkeypatch, 0)
    project = _repo(tmp_path, b"build\n")

    state = set_skill(tmp_path, "deploy", False, str(project))

    assert (project / ".gitignore").read_bytes() == b"build\n" and state["gitignore_added"] is False


def test_without_git_the_line_is_added_unless_it_is_already_there(tmp_path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(sw.subprocess, "run", missing)
    project = _repo(tmp_path, b".claude/settings.local.json\n")
    other = tmp_path / "Other"
    (other / ".git").mkdir(parents=True)

    set_skill(tmp_path, "deploy", False, str(project))
    set_skill(tmp_path, "deploy", False, str(other))

    assert (project / ".gitignore").read_bytes() == b".claude/settings.local.json\n"
    assert (other / ".gitignore").read_bytes() == b".claude/settings.local.json\n"


def test_a_folder_that_is_not_a_git_repo_is_left_alone(tmp_path, monkeypatch):
    calls = _fake_git(monkeypatch, 1)
    project = tmp_path / "Plain"
    project.mkdir()

    set_skill(tmp_path, "deploy", False, str(project))

    assert not (project / ".gitignore").exists() and calls == []


def test_the_bridge_message_mentions_gitignore(short_tmp, monkeypatch):
    from test_caezen_app_skills import _api
    _fake_git(monkeypatch, 1)
    home = short_tmp / "home"
    project = short_tmp / "GammaApp"
    (project / ".git").mkdir(parents=True)
    _skill_dir = project / ".claude" / "skills" / "deploy"
    from test_caezen_skills import _skill
    _skill(_skill_dir, "deploy")

    result = _api(short_tmp, home, [_project("gammaapp", project, "GammaApp")]).set_skill_on("gammaapp", "deploy", False)

    assert result["ok"] is True and "added to .gitignore" in result["message"] and "gitignore_added" not in result


# ----- backup names -----


def test_a_project_backup_is_named_after_the_project_folder(tmp_path):
    project = tmp_path / "My App (v2)"
    (project / ".claude").mkdir(parents=True)
    (project / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")

    set_skill(tmp_path, "deploy", False, str(project))

    names = [p.name for p in (tmp_path / ".claude" / "caezen" / "backups" / "skills").iterdir()]
    assert len(names) == 1 and names[0].endswith("-My-App-v2-settings.local.json")


# ----- project plugin notes -----


def _proj(name, path, archived=False):
    return Project(key=name.lower(), name=name, path=str(path), color="#000000", archived=archived)


def _enabled(project, local, mapping):
    (project / ".claude").mkdir(parents=True, exist_ok=True)
    (project / ".claude" / ("settings.local.json" if local else "settings.json")).write_text(
        json.dumps({"enabledPlugins": mapping}), encoding="utf-8")


def test_a_project_that_overrides_a_plugin_is_named_in_a_note(tmp_path):
    a, b, c, d = (tmp_path / n for n in "abcd")
    _enabled(a, False, {"tools@synced": False})
    _enabled(b, False, {"tools@synced": True})  # same as the user value: no note
    _enabled(c, False, {"tools@synced": True})
    _enabled(c, True, {"tools@synced": False})  # local wins
    _enabled(d, False, {"other@synced": False})
    projects = [_proj("A", a), _proj("B", b), _proj("C", c), _proj("D", d)]

    assert plugin_note("tools@synced", True, projects) == "Off in A, C"
    assert plugin_note("tools@synced", False, projects) == "On in B"
    assert plugin_note("none@synced", True, projects) == ""


def test_the_note_lists_two_names_and_a_count_and_skips_archived_projects(tmp_path):
    folders = [tmp_path / n for n in "abcde"]
    for f in folders:
        _enabled(f, False, {"tools@synced": False})
    projects = [_proj(n.upper(), f, archived=n == "e") for n, f in zip("abcde", folders)]

    assert plugin_note("tools@synced", True, projects) == "Off in A, B and 2 more"


def test_collect_puts_the_note_on_the_plugin_group_while_its_switch_stays_the_user_value(tmp_path):
    _synced_plugin(tmp_path, "tools~g2", "tools", ["one"])
    project = tmp_path / "Proj"
    _enabled(project, True, {"tools@synced": False})

    group = collect(tmp_path, [_project("proj", project)])["plugins"][0]

    assert group["on"] is True and group["note"] == "Off in Proj"
