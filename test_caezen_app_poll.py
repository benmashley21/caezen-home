"""The page's background poll (Api.poll_data): a chat started after the last load shows up without Refresh or a restart.

get_data answers from the last load (test_get_data_is_cached_and_refresh_reloads), so before poll_data the only ways to
see a new chat were F5 or reopening the app."""
import json
import threading

import caezen_data
from caezen_app import Api
from caezen_data import Chat, Snapshot, load_chats
from test_caezen_app import Harness, NOW, chat_by_id


def test_poll_data_rescans_so_a_chat_started_since_the_last_load_appears(tmp_path):
    h = Harness(tmp_path)
    h.api.get_data()
    h.chats.append(Chat("new1", "Tidy the docs", NOW, 1, str(tmp_path / "Apps" / "AlphaApp")))

    assert "new1" not in [c["id"] for c in h.api.get_data()["chats"]]  # the cache is by design

    polled = h.api.poll_data()
    assert chat_by_id(polled, "new1")["project"] == "alphaapp"
    assert h.snapshot_calls == 2
    assert chat_by_id(h.api.get_data(), "new1")  # later get_data calls (and the alerts' titles) see it too
    assert h.snapshot_calls == 2


def test_poll_data_leaves_the_git_and_health_caches_alone(tmp_path):
    h = Harness(tmp_path)
    h.api.get_data()
    forgotten = []
    h.api._health.forget = lambda: forgotten.append("health")
    h.api._git.forget = lambda: forgotten.append("git")
    h.api.poll_data()
    assert forgotten == []


def test_poll_data_never_raises_into_the_page(tmp_path):
    h = Harness(tmp_path)

    def explode():
        raise RuntimeError("disk on fire")

    h.api._snapshot_loader = explode
    data = h.api.poll_data()
    assert data["ok"] is False and "disk on fire" in data["message"]


def _transcript(folder, sid, *lines):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sid}.jsonl").write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in lines) + "\n", encoding="utf-8")


def test_a_new_transcript_in_an_existing_or_brand_new_folder_is_found_on_the_next_poll(tmp_path, monkeypatch):
    """Through the real list_chats helper: a transcript with no prompt yet is not listed; once it has one it lists under
    the project its cwd is in, whether Claude's folder for it existed before or not."""
    claude = tmp_path / "claude-projects"
    monkeypatch.setattr(caezen_data, "CLAUDE_PROJECTS", claude)
    monkeypatch.setattr(caezen_data, "CHAT_CACHE", tmp_path / "cache.json")
    h = Harness(tmp_path, chats=[])
    h.api._snapshot_loader = lambda: Snapshot(chats=load_chats(jobs={})[0], live={}, errors=[])
    cwd = str(tmp_path / "Apps" / "AlphaApp")
    assert h.api.poll_data()["chats"] == []

    # claude --name=Tidy: the transcript starts with the title entry only
    _transcript(claude / "folder-a", "s1", {"type": "custom-title", "customTitle": "Tidy"})
    assert h.api.poll_data()["chats"] == []

    prompt = {"type": "user", "cwd": cwd, "timestamp": "2026-11-16T14:00:00Z", "message": {"content": "hello"}}
    _transcript(claude / "folder-a", "s1", {"type": "custom-title", "customTitle": "Tidy"}, prompt)
    _transcript(claude / "folder-b-never-seen", "s2", {**prompt, "message": {"content": "second"}})
    rows = {c["id"]: c for c in h.api.poll_data()["chats"]}
    assert rows["s1"]["title"] == "Tidy" and rows["s1"]["project"] == "alphaapp"
    assert rows["s2"]["project"] == "alphaapp"


# ----- the rescan runs outside the lock -----


def _blocking_loader(h):
    """A snapshot loader whose next call parks until released. Returns (entered, release, first_call_flag)."""
    entered, release, state = threading.Event(), threading.Event(), {"hold": False}

    def load():
        h.snapshot_calls += 1
        seen = list(h.chats)  # the scan sees the world as it was when it started
        if state["hold"]:
            state["hold"] = False
            entered.set()
            assert release.wait(10)
        return Snapshot(chats=seen, live={}, errors=[])

    h.api._snapshot_loader = load
    return entered, release, state


def test_other_bridge_calls_do_not_wait_on_a_poll_and_a_second_poll_is_skipped(tmp_path):
    h = Harness(tmp_path, chats=[])
    entered, release, state = _blocking_loader(h)
    h.api.get_data()
    h.chats.append(Chat("n1", "Started meanwhile", NOW, 1, str(tmp_path / "Apps" / "AlphaApp")))
    state["hold"] = True
    result = {}
    t = threading.Thread(target=lambda: result.update(h.api.poll_data()))
    t.start()
    assert entered.wait(5)

    done = {}
    other = threading.Thread(target=lambda: done.update(data=h.api.get_data(), again=h.api.poll_data()))
    other.start()
    other.join(2)
    assert not other.is_alive(), "get_data or a second poll waited for the running scan"
    assert done["data"]["chats"] == [] and done["again"]["chats"] == []  # the cache, until the scan lands
    assert h.snapshot_calls == 2  # the first load and the running scan: the second poll did not start another

    release.set()
    t.join(5)
    assert [c["id"] for c in result["chats"]] == ["n1"]
    assert [c["id"] for c in h.api.get_data()["chats"]] == ["n1"]


def test_a_scan_that_began_before_a_reload_is_dropped_so_it_cannot_undo_it(tmp_path):
    h = Harness(tmp_path, chats=[])
    entered, release, state = _blocking_loader(h)
    h.api.get_data()
    state["hold"] = True
    t = threading.Thread(target=h.api.poll_data)
    t.start()
    assert entered.wait(5)
    h.chats.append(Chat("n2", "Moved meanwhile", NOW, 1, str(tmp_path / "Apps" / "AlphaApp")))
    h.api.refresh()  # an F5 (or a chat action) loads while the scan is still reading the old state
    release.set()
    t.join(5)
    assert [c["id"] for c in h.api.get_data()["chats"]] == ["n2"]


def test_a_failed_poll_releases_the_gate(tmp_path):
    h = Harness(tmp_path)
    good = h.api._snapshot_loader

    def explode():
        raise RuntimeError("boom")

    h.api._snapshot_loader = explode
    assert h.api.poll_data()["ok"] is False
    h.api._snapshot_loader = good
    assert h.api.poll_data().get("ok", True) is not False
