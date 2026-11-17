"""Tests for caezen_notify: the Windows toast wrapper. winotify is replaced by a fake module, so no toast shows."""
import sys
import types

from caezen_notify import ToastNotifier


def fake_winotify(monkeypatch, *, fail=False):
    shown = []

    class Notification:
        def __init__(self, app_id, title, msg="", icon="", **kwargs):
            self.args = (app_id, title, msg, icon)

        def show(self):
            if fail:
                raise OSError("no notification area")
            shown.append(self.args)

    module = types.ModuleType("winotify")
    module.Notification = Notification
    monkeypatch.setitem(sys.modules, "winotify", module)
    return shown


def test_a_toast_carries_the_app_name_title_body_and_icon(monkeypatch, tmp_path):
    shown = fake_winotify(monkeypatch)
    icon = tmp_path / "caezen.ico"

    assert ToastNotifier(icon=icon).show("Caezen Home · Fix the build needs you", "") is True

    assert shown == [("Caezen Home", "Caezen Home · Fix the build needs you", "", str(icon))]


def test_a_toast_that_cannot_show_returns_false_and_does_not_raise(monkeypatch):
    fake_winotify(monkeypatch, fail=True)
    assert ToastNotifier().show("title", "body") is False
