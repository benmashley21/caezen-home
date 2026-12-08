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

    assert api.alert_settings()["settings"] == {"needs_input": True, "taskbar_badge": True, "finished": True, "usage_alerts": "80-95", "git_fetch_every": "15", "reopen_mode": "auto", "reopen_limit": "8", "ask_chat_name": True, "chat_mode": "claude", "chat_model": "claude", "chat_effort": "claude", "theme": "system", "rail_chats": False, "projects_folder": "", "sync_projects": True, "usage_fetch": True, "auto_update": True, "local_ai_mode": "off", "local_ai_engine": "ollama", "local_ai_url": "", "local_ai_model_summarise": "", "local_ai_model_extract": "", "local_ai_model_classify": "", "local_ai_model_draft": "", "local_ai_model_search": "", "local_ai_share": False}
    saved = api.set_alert_settings({"needs_input": False})
    assert saved["ok"] is True
    assert api.alert_settings()["settings"] == {"needs_input": False, "taskbar_badge": True, "finished": True, "usage_alerts": "80-95", "git_fetch_every": "15", "reopen_mode": "auto", "reopen_limit": "8", "ask_chat_name": True, "chat_mode": "claude", "chat_model": "claude", "chat_effort": "claude", "theme": "system", "rail_chats": False, "projects_folder": "", "sync_projects": True, "usage_fetch": True, "auto_update": True, "local_ai_mode": "off", "local_ai_engine": "ollama", "local_ai_url": "", "local_ai_model_summarise": "", "local_ai_model_extract": "", "local_ai_model_classify": "", "local_ai_model_draft": "", "local_ai_model_search": "", "local_ai_share": False}


def test_a_settings_change_that_is_not_a_set_of_toggles_is_refused(tmp_path):
    api, _ = make_api(tmp_path)
    assert api.set_alert_settings(["usage_alerts"])["ok"] is False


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


# ----- a background chat with no chat row: Open and the Needs label come from its job record -----

SID = "56939c3a-5a21-4984-a5ae-9dbacdfb24f2"


def job_only_api(tmp_path, job, spawned, live=None):
    """An Api whose only record of the chat is its background job: no chat row, and the job is in the listing."""
    from caezen_data import Live as LiveRow
    snap = Snapshot(chats=[], live={SID: LiveRow(job.short_id, job.status)} if job.running else {},
                    jobs={SID: job}, errors=[])
    api = Api(
        snapshot_loader=lambda: snap,
        projects_loader=lambda: [],
        spawn=lambda argv, cwd=None: spawned.append((argv, cwd)),
        now_ms=lambda: NOW,
    )
    api._start_alerts(Toasts(), load_live=live or (lambda: ({}, {SID: job}, None)), settings_path=tmp_path / "s.json",
                      start=False)
    return api


def test_open_attaches_a_live_background_chat_with_no_chat_row_by_its_short_id_in_its_folder(tmp_path):
    folder = tmp_path / "Misc"
    folder.mkdir()
    spawned = []
    job = Job("56939c3a", "idle", "blocked", name="folder-moves-projects-json", cwd=str(folder))
    api = job_only_api(tmp_path, job, spawned)

    result = api.open_chat(SID)

    assert result["ok"], result
    argv, cwd = spawned[0]
    assert argv[-1] == "claude attach 56939c3a"
    assert cwd == str(folder)


def test_open_falls_back_to_home_when_the_job_folder_is_gone(tmp_path):
    from pathlib import Path
    spawned = []
    job = Job("56939c3a", "busy", "working", name="gone folder", cwd=str(tmp_path / "deleted"))
    api = job_only_api(tmp_path, job, spawned)

    assert api.open_chat(SID)["ok"]
    assert spawned[0][1] == str(Path.home())


def test_open_still_refuses_a_chat_with_no_row_and_no_running_job(tmp_path):
    spawned = []
    job = Job("56939c3a", "", "done", name="finished job", cwd=str(tmp_path))
    api = job_only_api(tmp_path, job, spawned)

    result = api.open_chat(SID)

    assert result["ok"] is False and "Couldn't find that chat" in result["message"]
    assert spawned == []


def listings_in_order(*rows):
    """A job listing for each tick, in order; the last one repeats."""
    queue = list(rows)

    def load():
        return ({}, queue.pop(0) if len(queue) > 1 else queue[0], None)
    return load


def test_the_needs_row_names_a_job_by_its_job_name_never_as_bare_chat(tmp_path):
    working = Job("56939c3a", "busy", "working", name="folder-moves-projects-json", cwd="")
    blocked = Job("56939c3a", "idle", "blocked", name="folder-moves-projects-json", cwd="")
    api, toasts = make_api(tmp_path, live=listings_in_order({SID: working}, {SID: blocked}))

    api._alerts.tick()  # baseline
    api._alerts.tick()

    assert [r["title"] for r in api._needs()] == ["folder-moves-projects-json"]
    assert toasts == ["Caezen Home · folder-moves-projects-json needs you"]


def test_a_nameless_job_with_no_chat_row_is_labelled_with_its_short_id(tmp_path):
    working = Job("ab12cd34", "busy", "working", name="", cwd="")
    blocked = Job("ab12cd34", "idle", "blocked", name="", cwd="")
    api, toasts = make_api(tmp_path, live=listings_in_order({"x": working}, {"x": blocked}))

    api._alerts.tick()
    api._alerts.tick()

    assert [r["title"] for r in api._needs()] == ["Background chat ab12cd34"]
    assert toasts == ["Caezen Home · Background chat ab12cd34 needs you"]
