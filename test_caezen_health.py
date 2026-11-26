"""Project health: uncommitted changes, ahead and behind the upstream, and open GitHub pull requests.

git and gh are faked; the clock is a list the test moves on. Nothing here runs a real git or gh.
"""
import subprocess

from caezen_health import FETCH_EVERY, FETCH_TIMEOUT, HealthCache, STALE, open_prs, status_facts

FOLDER = "C:\\Apps\\Repo"
GITHUB = {"is_repo": True, "host": "github.com", "owner": "example-owner", "repo": "repo"}


class Fake:
    """answers: git args (after -C folder) -> stdout. Anything else fails the way git does."""

    def __init__(self, answers=None, gh=None, git_present=True, gh_present=True, fetch_rc=0):
        self.answers = dict(answers or {})
        self.gh = gh
        self.git_present = git_present
        self.gh_present = gh_present
        self.fetch_rc = fetch_rc
        self.calls = []

    def which(self, name):
        if name == "git":
            return "git" if self.git_present else None
        if name == "gh":
            return "gh" if self.gh_present else None
        return None

    def run(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if argv[0] == "gh":
            if isinstance(self.gh, Exception):
                raise self.gh
            rc, out = self.gh if self.gh else (1, "")
            return subprocess.CompletedProcess(argv, rc, out, "")
        if argv[3:] == ["fetch", "--quiet"]:
            return subprocess.CompletedProcess(argv, self.fetch_rc, "", "")
        key = tuple(argv[3:])
        if key in self.answers:
            return subprocess.CompletedProcess(argv, 0, self.answers[key], "")
        return subprocess.CompletedProcess(argv, 128, "", "fatal")

    def fetches(self):
        return [c for c, _ in self.calls if c[3:] == ["fetch", "--quiet"]]


PORCELAIN = ("status", "--porcelain")
UPSTREAM = ("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
COUNTS = ("rev-list", "--left-right", "--count", "@{u}...HEAD")


def _clock(start=1000.0):
    now = [start]
    return now, (lambda: now[0])


# ----- status_facts -----


def test_uncommitted_changes_are_counted_one_per_porcelain_line():
    fake = Fake(answers={PORCELAIN: " M a.py\n?? new.txt\nD  old.txt\n"})
    facts = status_facts(FOLDER, fake.which, fake.run)
    assert facts["changes"] == 3


def test_a_clean_repo_has_no_changes_and_an_empty_listing_counts_zero():
    fake = Fake(answers={PORCELAIN: ""})
    assert status_facts(FOLDER, fake.which, fake.run)["changes"] == 0


def test_ahead_and_behind_read_left_as_behind_and_right_as_ahead():
    fake = Fake(answers={UPSTREAM: "origin/main\n", COUNTS: "2\t1\n"})
    facts = status_facts(FOLDER, fake.which, fake.run)
    assert (facts["behind"], facts["ahead"]) == (2, 1)
    assert facts["upstream"] == "origin/main"


def test_no_upstream_skips_the_count_and_reports_none():
    fake = Fake(answers={PORCELAIN: ""})
    facts = status_facts(FOLDER, fake.which, fake.run)
    assert (facts["ahead"], facts["behind"], facts["upstream"]) == (None, None, "")
    assert not [c for c, _ in fake.calls if COUNTS[1] in c]


def test_a_count_that_is_not_two_numbers_is_treated_as_unknown():
    fake = Fake(answers={UPSTREAM: "origin/main\n", COUNTS: "garbage"})
    facts = status_facts(FOLDER, fake.which, fake.run)
    assert (facts["ahead"], facts["behind"]) == (None, None)


def test_a_failed_status_is_unknown_not_zero():
    fake = Fake(answers={})
    assert status_facts(FOLDER, fake.which, fake.run)["changes"] is None


# ----- open_prs -----


def test_open_prs_are_listed_with_title_url_and_draft_flag():
    gh = (0, '[{"number": 7, "title": "Add health", "url": "https://github.com/a/b/pull/7", "isDraft": true}]')
    fake = Fake(gh=gh)
    prs = open_prs("example-owner", "repo", fake.which, fake.run)
    assert prs == [{"number": 7, "title": "Add health", "url": "https://github.com/a/b/pull/7", "draft": True}]
    argv = fake.calls[0][0]
    assert argv[:3] == ["gh", "pr", "list"] and "example-owner/repo" in argv and "20" in argv


def test_a_pr_with_an_unsafe_link_is_dropped():
    gh = (0, '[{"number": 1, "title": "x", "url": "javascript:alert(1)", "isDraft": false}]')
    fake = Fake(gh=gh)
    assert open_prs("o", "r", fake.which, fake.run) == []


def test_gh_missing_means_no_pr_information_at_all():
    fake = Fake(gh_present=False)
    assert open_prs("o", "r", fake.which, fake.run) is None


def test_gh_failing_or_giving_bad_json_means_unknown():
    for gh in ((1, ""), (0, "not json"), OSError("boom")):
        fake = Fake(gh=gh)
        assert open_prs("o", "r", fake.which, fake.run) is None


# ----- HealthCache -----


def _cache(fake, clock, auto=True, every=FETCH_EVERY):
    cache = HealthCache(which=fake.which, run=fake.run, clock=clock)
    cache.fetch_every = lambda: every if auto else 0
    return cache


def test_a_repo_with_nothing_known_yet_is_pending_then_filled_in(short_tmp):
    fake = Fake(answers={PORCELAIN: " M a\n", UPSTREAM: "origin/main\n", COUNTS: "0\t3\n"})
    cache = _cache(fake, _clock()[1])
    assert cache.peek(FOLDER, GITHUB) == {"pending": True}
    cache.wait()
    facts = cache.peek(FOLDER, GITHUB)
    assert facts["changes"] == 1 and facts["ahead"] == 3 and facts["behind"] == 0


def test_a_folder_that_is_not_a_repo_gets_no_checks_and_no_health(short_tmp):
    fake = Fake()
    cache = _cache(fake, _clock()[1])
    assert cache.peek(FOLDER, {"is_repo": False}) == {}
    assert cache.peek(FOLDER, {"pending": True}) == {"pending": True}
    cache.wait()
    assert fake.calls == []


def test_a_fetch_runs_quietly_with_a_20_second_limit_and_no_password_prompt(short_tmp):
    fake = Fake(answers={PORCELAIN: ""})
    cache = _cache(fake, _clock()[1])
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert fake.fetches() == [["git", "-C", FOLDER, "fetch", "--quiet"]]
    fetch_kwargs = [k for c, k in fake.calls if c[3:] == ["fetch", "--quiet"]][0]
    assert fetch_kwargs["timeout"] == FETCH_TIMEOUT == 20
    assert fetch_kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_fetch_is_not_repeated_within_fifteen_minutes_but_is_after(short_tmp):
    fake = Fake(answers={PORCELAIN: ""})
    now, clock = _clock()
    cache = _cache(fake, clock)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    now[0] += FETCH_EVERY - 1
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 1
    now[0] += 2
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 2


def test_the_fetch_interval_is_read_live_from_the_setting(short_tmp):
    fake = Fake(answers={PORCELAIN: ""})
    now, clock = _clock()
    cache = _cache(fake, clock, every=5 * 60)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    now[0] += 5 * 60 - 1
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 1
    now[0] += 2
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 2  # five minutes on, not fifteen
    cache.fetch_every = lambda: 60 * 60
    now[0] += 59 * 60
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 2  # a longer interval applies without a restart
    cache.fetch_every = lambda: 0
    now[0] += 10 * 60 * 60
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 2  # off: never, however long it has been


def test_auto_fetch_off_never_fetches_but_still_checks(short_tmp):
    fake = Fake(answers={PORCELAIN: " M a\n"})
    cache = _cache(fake, _clock()[1], auto=False)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert fake.fetches() == []
    assert cache.peek(FOLDER, GITHUB)["changes"] == 1


def test_a_failed_fetch_still_counts_as_the_attempt(short_tmp):
    fake = Fake(answers={PORCELAIN: ""}, fetch_rc=128)
    now, clock = _clock()
    cache = _cache(fake, clock)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    now[0] += 60
    cache.forget()
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert len(fake.fetches()) == 1


def test_prs_come_from_gh_for_github_repos_only(short_tmp):
    gh = (0, '[{"number": 3, "title": "Fix", "url": "https://github.com/o/r/pull/3", "isDraft": false}]')
    fake = Fake(answers={PORCELAIN: ""}, gh=gh)
    cache = _cache(fake, _clock()[1])
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    assert cache.peek(FOLDER, GITHUB)["prs"][0]["number"] == 3
    gitlab = {"is_repo": True, "host": "gitlab.com", "owner": "o", "repo": "r"}
    other = Fake(answers={PORCELAIN: ""}, gh=gh)
    cache2 = _cache(other, _clock()[1])
    cache2.peek("C:\\other", gitlab)
    cache2.wait()
    assert cache2.peek("C:\\other", gitlab)["prs"] is None
    assert not [c for c, _ in other.calls if c[0] == "gh"]


def test_a_stale_answer_is_shown_at_once_and_refreshed_in_the_background(short_tmp):
    fake = Fake(answers={PORCELAIN: " M a\n"})
    now, clock = _clock()
    cache = _cache(fake, clock, auto=False)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    fake.answers[PORCELAIN] = " M a\n M b\n"
    now[0] += STALE + 1
    assert cache.peek(FOLDER, GITHUB)["changes"] == 1  # the old answer, never a wait
    cache.wait()
    assert cache.peek(FOLDER, GITHUB)["changes"] == 2


def test_forget_starts_over_so_the_next_peek_is_pending(short_tmp):
    fake = Fake(answers={PORCELAIN: ""})
    cache = _cache(fake, _clock()[1], auto=False)
    cache.peek(FOLDER, GITHUB)
    cache.wait()
    cache.forget()
    assert cache.peek(FOLDER, GITHUB) == {"pending": True}
