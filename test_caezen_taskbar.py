"""Tests for caezen_taskbar: the badge state machine, with a fake window finder and a fake overlay (no real COM)."""
import logging

import pytest

import caezen_taskbar
from caezen_taskbar import Badge, describe


class Overlay(list):
    def __call__(self, hwnd, icon, description):
        self.append((hwnd, icon and str(icon), description))


@pytest.fixture
def icon(tmp_path):
    path = tmp_path / "caezen-badge.ico"
    path.write_bytes(b"x")
    return path


def test_the_description_counts_the_chats():
    assert describe(1) == "1 chat needs you"
    assert describe(3) == "3 chats need you"


def test_a_count_shows_the_badge_with_its_description(icon):
    calls = Overlay()
    badge = Badge(lambda: 42, calls, icon)

    assert badge.set(3) is True
    assert calls == [(42, str(icon), "3 chats need you")]


def test_nothing_is_sent_while_the_badge_is_off_and_stays_off(icon):
    calls = Overlay()
    badge = Badge(lambda: 42, calls, icon)

    for count in (0, 0, 0):
        badge.set(count)
    badge.set(2)
    badge.set(0)
    badge.set(0)

    assert [c[2] for c in calls] == ["2 chats need you", ""]


def test_a_showing_badge_is_re_applied_every_call_so_a_lost_overlay_comes_back(icon):
    calls = Overlay()
    badge = Badge(lambda: 42, calls, icon)

    for _ in range(3):
        badge.set(2)

    assert len(calls) == 3


def test_a_new_window_handle_gets_the_overlay(icon):
    calls = Overlay()
    hwnd = [1]
    badge = Badge(lambda: hwnd[0], calls, icon)
    badge.set(1)
    hwnd[0] = 2  # the taskbar button was recreated

    badge.set(1)

    assert [c[0] for c in calls] == [1, 2]


def test_two_threads_setting_the_badge_end_on_the_newest_state(icon):
    import threading
    entered, release, calls = threading.Event(), threading.Event(), []

    def slow(hwnd, icon_path, description):
        if not calls:
            entered.set()
            release.wait(5)  # the first call is mid-COM while the second thread arrives
        calls.append(description)

    badge = Badge(lambda: 42, slow, icon)
    first = threading.Thread(target=badge.set, args=(1,))
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=badge.set, args=(0,))
    second.start()
    release.set()
    first.join(5)
    second.join(5)

    assert calls == ["1 chat needs you", ""] and badge._shown == 0


def test_zero_clears_the_badge_with_no_icon(icon):
    calls = Overlay()
    badge = Badge(lambda: 42, calls, icon)
    badge.set(1)

    assert badge.set(0) is True
    assert calls[-1] == (42, None, "")


def test_no_window_yet_means_false_and_a_retry_next_time(icon):
    calls = Overlay()
    hwnd = [None]
    badge = Badge(lambda: hwnd[0], calls, icon)

    assert badge.set(1) is False and calls == []
    hwnd[0] = 7
    assert badge.set(1) is True and len(calls) == 1


def test_a_failing_overlay_never_raises_logs_once_and_retries(icon, caplog):
    attempts = []

    def boom(hwnd, icon_path, description):
        attempts.append(1)
        raise OSError("com is unhappy")

    badge = Badge(lambda: 42, boom, icon)
    with caplog.at_level(logging.ERROR, logger="caezen_app"):
        assert badge.set(1) is False
        assert badge.set(1) is False

    assert len(attempts) == 2  # the state was not recorded, so it tried again
    assert len([r for r in caplog.records if "taskbar badge" in r.getMessage()]) == 1


def test_a_window_finder_that_raises_is_contained(icon):
    def boom():
        raise RuntimeError("no user32")

    assert Badge(boom, Overlay(), icon).set(1) is False


def test_a_missing_icon_file_is_a_failure_not_an_exception(tmp_path):
    calls = Overlay()

    assert Badge(lambda: 1, calls, tmp_path / "nope.ico").set(1) is False
    assert calls == []


def test_a_junk_count_is_contained_and_a_negative_count_clears(icon):
    calls = Overlay()
    badge = Badge(lambda: 1, calls, icon)

    assert badge.set("many") is False
    assert badge.set(-3) is True and calls == []


def test_set_badge_with_injected_fakes_uses_them(icon, monkeypatch):
    monkeypatch.setattr(caezen_taskbar, "BADGE_PATH", icon)
    monkeypatch.setattr(caezen_taskbar.sys, "platform", "win32")
    calls = Overlay()

    assert caezen_taskbar.set_badge(1, hwnd_finder=lambda: 9, overlay=calls) is True
    assert calls[0][0] == 9
