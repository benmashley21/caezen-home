"""Tests for the alert methods on the Caezen Home bridge (caezen_app_alerts, mixed into caezen_app.Api).

Fake background listings, a recording toast and a fake terminal spawner stand in for the real things.
"""
from caezen_app import Api
from caezen_data import Chat, Job, Snapshot
from caezen_term import TermManager
from caezen_usage import UsageMonitor
from test_caezen_term import FakeSpawner

NOW = 1_800_000_000_000


def listing(**states):
    """Background records keyed by chat id: state=(status, state)."""
    return {sid: Job(sid[:8], *pair) for sid, pair in states.items()}


class Live:
    def __init__(self, *listings):
        self.listings = list(listings)

    def __call__(self):
        jobs = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
        return {}, jobs, None


class Toasts(list):
    def __call__(self, title, body):
        self.append(title)


def make_api(tmp_path, *, live=None, chats=(), terms=None, usage=None):
    settings = tmp_path / "settings.json"
    api = Api(
        snapshot_loader=lambda: Snapshot(chats=list(chats), live={}, jobs={}, errors=[]),
        projects_loader=lambda: [],
        terms=terms,
        usage_monitor=usage,
        now_ms=lambda: NOW,
    )
    toasts = Toasts()
    api._start_alerts(toasts, load_live=live or Live(listing()), settings_path=settings, start=False)
    return api, toasts


def chat(cid, title):
    return Chat(cid, title, 0, 1, "")


def test_a_chat_that_needs_input_appears_on_the_needs_row_and_is_toasted_once(tmp_path):
    live = Live(listing(a=("busy", "working")), listing(a=("idle", "blocked")), listing(a=("idle", "blocked")))
    api, toasts = make_api(tmp_path, live=live, chats=[chat("a", "Fix the build")])

    for _ in range(3):
        api._alerts.tick()

    assert toasts == ["Caezen Home · Fix the build needs you"]
    assert api._needs() == [{"sid": "a", "kind": "needs_input", "title": "Fix the build", "at": api._now()}]


def test_dismissing_a_finished_chat_clears_it_from_the_row(tmp_path):
    live = Live(listing(a=("busy", "working")), listing(a=("", "done")))
    api, _ = make_api(tmp_path, live=live, chats=[chat("a", "Deploy")])
    api._alerts.tick()
    api._alerts.tick()

    assert api.dismiss_need("a")["ok"] is True
    assert api._needs() == []


def test_the_alert_settings_default_to_on_and_a_save_is_read_back(tmp_path):
    api, _ = make_api(tmp_path)

    assert api.alert_settings()["settings"] == {"needs_input": True, "finished": True, "usage": True, "git_fetch": True}
    saved = api.set_alert_settings({"needs_input": False})
    assert saved["ok"] is True
    assert api.alert_settings()["settings"] == {"needs_input": False, "finished": True, "usage": True, "git_fetch": True}


def test_a_settings_change_that_is_not_a_set_of_toggles_is_refused(tmp_path):
    api, _ = make_api(tmp_path)
    assert api.set_alert_settings(["usage"])["ok"] is False


def test_the_chat_in_the_focused_terminal_tab_is_not_toasted(tmp_path):
    terms = TermManager(spawner=FakeSpawner())
    session = terms.start("chat", "Fix", ["claude"], str(tmp_path), attached=True, ident="a")
    live = Live(listing(a=("busy", "working")), listing(a=("idle", "blocked")))
    api, toasts = make_api(tmp_path, live=live, chats=[chat("a", "Fix")], terms=terms)
    api.term_focus(session.id)

    api._alerts.tick()
    api._alerts.tick()

    assert toasts == []
    assert [r["sid"] for r in api._needs()] == ["a"]


def test_usage_reports_when_an_alert_last_fired(tmp_path):
    reading = {"five_hour": {"utilization": 10, "resets_at": "2026-11-17T18:00:00Z"}}
    monitor = UsageMonitor(read_token=lambda: "token", fetch=lambda token: (200, dict(reading)), now_ms=lambda: NOW)
    monitor.refresh()
    api, toasts = make_api(tmp_path, usage=monitor)
    api._alerts.tick()  # baseline for the usage bars

    reading["five_hour"]["utilization"] = 85
    monitor.refresh()
    api._alerts.tick()

    assert toasts == ["Caezen Home · Usage 80%"]
    assert api.usage()["alert_at"] == api._now()
