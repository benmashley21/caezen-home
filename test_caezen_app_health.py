"""Health through the Caezen Home bridge: get_data's health field, refresh starting it over, and the fetch setting.

Git and gh are fakes from test_caezen_health; only the repo folder answers as a repo, as in test_caezen_app_git.
"""
import subprocess

from caezen_app import Api
from caezen_data import Project, Snapshot
from caezen_git import GitCache
from caezen_health import HealthCache
from test_caezen_health import PORCELAIN, Fake

ALERTS_OFF = {"git_fetch": False, "needs_input": True, "finished": True, "usage": True}


class RepoOnly(Fake):
    """Git answers as a repo only for the one folder; every other folder is not a repo."""

    def __init__(self, repo, **kwargs):
        super().__init__(**kwargs)
        self.repo = str(repo)

    def run(self, argv, **kwargs):
        if argv[0] == "git" and argv[3:] == ["rev-parse", "--show-toplevel"] and argv[2] != self.repo:
            self.calls.append((list(argv), kwargs))
            return subprocess.CompletedProcess(argv, 128, "", "fatal")
        return super().run(argv, **kwargs)


def _api(tmp, fake, *, settings=None):
    repo, misc = tmp / "repo", tmp / "misc"
    for folder in (repo, misc):
        folder.mkdir(parents=True, exist_ok=True)
    projects = [
        Project("repo", "Repo", str(repo), "#0062cc"),
        Project("misc", "Misc", str(misc), "#8a94a6", (), "", True),
        Project("grp", "Group", "", "#999999"),
    ]
    health = HealthCache(which=fake.which, run=fake.run)
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=[], live={}, errors=[]),
        projects_loader=lambda: projects,
        assign_path=tmp / "assign.json",
        apps_root=tmp,
        memory_root=tmp / "claude-projects",
        home_dir=tmp,
        git=GitCache(which=fake.which, run=fake.run),
        health=health,
    )
    if settings is not None:
        api._alert_settings = lambda: settings
    return api, health


def _settle(api, health):
    """Two rounds: the first starts the git checks, the second starts the health checks that need them."""
    for _ in range(2):
        api.get_data()
        api._git.wait()
        health.wait()


def _health(api, key):
    return next(p["health"] for p in api.get_data()["projects"] if p["key"] == key)


def _repo_fake(tmp, **kwargs):
    fake = RepoOnly(tmp / "repo", **kwargs)
    fake.answers[PORCELAIN] = " M a\n M b\n"
    fake.answers[("rev-parse", "--show-toplevel")] = str(tmp / "repo")
    return fake


def test_get_data_shows_health_pending_then_the_checked_facts(short_tmp):
    fake = _repo_fake(short_tmp, gh_present=False)
    api, health = _api(short_tmp, fake, settings=ALERTS_OFF)
    assert _health(api, "repo") == {"pending": True}
    _settle(api, health)
    facts = _health(api, "repo")
    assert facts["changes"] == 2
    assert facts["prs"] is None  # no GitHub remote in the fake, so no PR answer


def test_a_non_repo_project_and_a_group_have_no_health(short_tmp):
    fake = _repo_fake(short_tmp)
    api, health = _api(short_tmp, fake, settings=ALERTS_OFF)
    _settle(api, health)
    assert _health(api, "misc") == {}
    assert _health(api, "grp") == {}


def _status_runs(fake):
    return sum(1 for argv, _ in fake.calls if argv[3:] == list(PORCELAIN))


def test_refresh_checks_the_repo_again_instead_of_showing_the_old_answer(short_tmp):
    fake = _repo_fake(short_tmp)
    api, health = _api(short_tmp, fake, settings=ALERTS_OFF)
    _settle(api, health)
    before = _status_runs(fake)
    api.refresh()
    health.wait()
    assert _status_runs(fake) > before


def test_the_fetch_setting_off_stops_background_fetches(short_tmp):
    fake = _repo_fake(short_tmp)
    api, health = _api(short_tmp, fake, settings=ALERTS_OFF)
    _settle(api, health)
    assert fake.fetches() == []


def test_the_fetch_setting_is_on_by_default_and_fetches_the_repo_once(short_tmp):
    fake = _repo_fake(short_tmp)
    api, health = _api(short_tmp, fake)
    _settle(api, health)
    assert fake.fetches() == [["git", "-C", str(short_tmp / "repo"), "fetch", "--quiet"]]
