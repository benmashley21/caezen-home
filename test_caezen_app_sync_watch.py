"""The app side of live sync: the timer, the bridge calls and the data reload after an import."""
import threading

from caezen_app import Api


class FakeSync:
    def __init__(self):
        self.checks = 0
        self.on_import = None
        self.resolved = []
        self.conflict = None

    def check(self):
        self.checks += 1
        return "same"

    def export(self):
        return False

    def status(self):
        return {"conflict": self.conflict, "notice": None}

    def resolve(self, choice):
        self.resolved.append(choice)
        return "imported"


def make(sync):
    return Api(snapshot_loader=lambda: None, projects_loader=lambda: [], sync=sync)


def test_the_watch_is_off_unless_started_and_does_nothing_without_a_sync():
    sync = FakeSync()
    make(sync)
    assert sync.checks == 0
    api = make(None)
    api._start_sync_watch(interval=0.01)
    assert api._sync_stop is None
    assert api.sync_status() == {"conflict": None, "notice": None}


def test_the_timer_checks_repeatedly_and_stops():
    sync = FakeSync()
    api = make(sync)
    ticks = threading.Semaphore(0)
    real = sync.check

    def counted():
        real()
        ticks.release()
        return "same"

    sync.check = counted
    api._start_sync_watch(interval=0.01)
    assert ticks.acquire(timeout=5) and ticks.acquire(timeout=5)
    api._shutdown()
    threading.Event().wait(0.1)  # a check already under way may finish
    seen = sync.checks
    threading.Event().wait(0.1)
    assert sync.checks == seen


def test_a_check_that_raises_does_not_stop_the_timer():
    sync = FakeSync()
    api = make(sync)
    hit = threading.Event()

    def boom():
        sync.checks += 1
        if sync.checks >= 2:
            hit.set()
        raise RuntimeError("disk gone")

    sync.check = boom
    api._start_sync_watch(interval=0.01)
    assert hit.wait(5)
    api._shutdown()


def test_an_import_reloads_the_data():
    sync = FakeSync()
    loads = []
    api = make(sync)
    api._start_sync_watch(start=False)
    api._load_raw = lambda: loads.append("raw") or ([], None)
    api._kept = lambda loaded: loaded
    sync.on_import("LAPTOP-A")
    assert loads == ["raw"]


def test_resolve_goes_to_the_sync_and_rejects_nonsense():
    sync = FakeSync()
    api = make(sync)
    assert api.sync_resolve("theirs")["ok"] is True
    assert sync.resolved == ["theirs"]
    assert api.sync_resolve("x")["ok"] is False
    assert sync.resolved == ["theirs"]
    assert make(None).sync_resolve("mine")["ok"] is False
