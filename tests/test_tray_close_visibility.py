"""Close-to-tray must not hide a window behind an unavailable tray icon."""
from __future__ import annotations

from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from mutaui.ui.controllers import tray_controller as tray_module


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


class _Tray:
    def __init__(self, visible=False, *, can_show=True, fail=False):
        self.visible = visible
        self.can_show = can_show
        self.fail = fail
        self.shows = 0
        self.hides = 0

    def isVisible(self):
        return self.visible

    def show(self):
        self.shows += 1
        if self.fail:
            raise RuntimeError("synthetic tray error")
        self.visible = self.can_show

    def hide(self):
        self.hides += 1
        self.visible = False


def _window(monkeypatch, *, available=True, tray=None, demo=False, allow_exit=False, enabled=True):
    hidden, stopped, closed, notices, status = [], [], [], [], []
    monkeypatch.setattr(
        tray_module,
        "QSystemTrayIcon",
        SimpleNamespace(isSystemTrayAvailable=lambda: available),
    )
    monkeypatch.setattr(
        tray_module,
        "QApplication",
        SimpleNamespace(instance=lambda: None),
    )
    monkeypatch.setattr(
        tray_module,
        "QMessageBox",
        SimpleNamespace(information=lambda *_args: notices.append(True)),
    )
    window = SimpleNamespace(
        demo=demo,
        pending_action=False,
        conf={"tray": enabled},
        _allow_exit=allow_exit,
        tray=tray,
        hide=lambda: hidden.append(True),
        _refresh_cancel_event=Event(),
        tail_timer=SimpleNamespace(stop=lambda: stopped.append("tail")),
        metric_timer=SimpleNamespace(stop=lambda: stopped.append("metrics")),
        timer=SimpleNamespace(stop=lambda: stopped.append("refresh")),
        workers=set(),
        recorder=None,
        history=SimpleNamespace(close=lambda: closed.append(True)),
        statusBar=lambda: SimpleNamespace(showMessage=status.append),
    )
    event = SimpleNamespace(ignored=False, accepted=False)
    event.ignore = lambda: setattr(event, "ignored", True)
    event.accept = lambda: setattr(event, "accepted", True)
    return window, event, hidden, stopped, closed, notices, status


@pytest.mark.parametrize("already_visible", [False, True])
def test_close_to_available_tray_requires_visible_icon(monkeypatch, already_visible):
    tray = _Tray(already_visible)
    window, event, hidden, stopped, closed, _notices, _status = _window(
        monkeypatch, tray=tray
    )
    tray_module.TrayMixin.closeEvent(window, event)
    assert tray.isVisible()
    assert tray.shows == (0 if already_visible else 1)
    assert hidden == [True] and event.ignored and not event.accepted
    assert stopped == closed == []
    assert not window._refresh_cancel_event.is_set()


def test_native_close_event_late_tray_is_ignored_only_after_show(qapp, monkeypatch):
    tray = _Tray()
    window, _fake, hidden, _stopped, _closed, _notices, _status = _window(
        monkeypatch, tray=tray
    )
    event = QCloseEvent()
    tray_module.TrayMixin.closeEvent(window, event)
    assert hidden == [True] and tray.isVisible()
    assert not event.isAccepted()


@pytest.mark.parametrize(
    ("available", "tray", "expected_shows"),
    [
        (False, _Tray(), 0),
        (True, None, 0),
        (True, _Tray(can_show=False), 1),
        (True, _Tray(fail=True), 1),
    ],
)
def test_inaccessible_tray_never_hides_window(monkeypatch, available, tray, expected_shows):
    window, event, hidden, stopped, closed, _notices, _status = _window(
        monkeypatch, available=available, tray=tray
    )
    tray_module.TrayMixin.closeEvent(window, event)
    assert hidden == [] and event.accepted and not event.ignored
    assert stopped == ["tail", "metrics", "refresh"] and closed == [True]
    assert window._refresh_cancel_event.is_set()
    if tray is not None:
        assert tray.shows == expected_shows


@pytest.mark.parametrize(
    "kwargs",
    [{"demo": True}, {"allow_exit": True}, {"enabled": False}],
)
def test_demo_explicit_quit_and_disabled_tray_keep_exit_semantics(monkeypatch, kwargs):
    tray = _Tray(True)
    window, event, hidden, stopped, closed, _notices, _status = _window(
        monkeypatch, tray=tray, **kwargs
    )
    tray_module.TrayMixin.closeEvent(window, event)
    assert tray.shows == 0 and hidden == []
    assert event.accepted and not event.ignored and closed == [True]
    assert stopped == ["tail", "metrics", "refresh"]


def test_pending_command_and_workers_keep_existing_safeguards(monkeypatch):
    tray = _Tray(True)
    window, event, hidden, stopped, closed, notices, _status = _window(
        monkeypatch, tray=tray, allow_exit=True
    )
    window.pending_action = True
    tray_module.TrayMixin.closeEvent(window, event)
    assert event.ignored and not event.accepted and notices == [True]
    assert hidden == stopped == closed == []
    assert not window._refresh_cancel_event.is_set()

    window, event, hidden, stopped, closed, _notices, status = _window(
        monkeypatch, tray=_Tray(can_show=False)
    )
    window.workers.add(object())
    tray_module.TrayMixin.closeEvent(window, event)
    assert hidden == [] and event.ignored and not event.accepted
    assert window._shutdown_pending and status
    assert stopped == ["tail", "metrics", "refresh"] and closed == []


def _close_event():
    event = SimpleNamespace(ignored=False, accepted=False)
    event.ignore = lambda: setattr(event, "ignored", True)
    event.accept = lambda: setattr(event, "accepted", True)
    return event


def test_quit_keeps_tray_when_worker_defers_exit(monkeypatch):
    tray = _Tray(True)
    window, waiting, hidden, _stopped, closed, _notices, status = _window(
        monkeypatch, tray=tray
    )
    window.workers.add(object())
    window.close = lambda: tray_module.TrayMixin.closeEvent(window, waiting)
    tray_module.TrayMixin.quit_app(window)
    assert window._allow_exit and waiting.ignored and not waiting.accepted
    assert tray.isVisible() and tray.hides == 0 and hidden == []
    assert status and closed == []

    window.workers.clear()
    done = _close_event()
    tray_module.TrayMixin.closeEvent(window, done)
    assert done.accepted and not done.ignored
    assert tray.hides == 1 and not tray.isVisible()
    assert closed == [True]


def test_quit_keeps_tray_when_recorder_defers_exit(monkeypatch):
    tray = _Tray(True)
    window, waiting, _hidden, _stopped, closed, _notices, _status = _window(
        monkeypatch, tray=tray
    )
    calls, timers = [], []
    window.recorder = SimpleNamespace(
        finished=False,
        request_close=lambda: calls.append("request"),
        close=lambda timeout: calls.append(timeout) or True,
    )
    monkeypatch.setattr(tray_module, "time", SimpleNamespace(monotonic=lambda: 10.0))
    monkeypatch.setattr(
        tray_module, "QTimer", SimpleNamespace(singleShot=lambda *args: timers.append(args)),
    )
    window.close = lambda: tray_module.TrayMixin.closeEvent(window, waiting)
    tray_module.TrayMixin.quit_app(window)
    assert waiting.ignored and not waiting.accepted
    assert tray.isVisible() and tray.hides == 0
    assert calls == ["request"] and len(timers) == 1 and closed == []

    window.recorder.finished = True
    done = _close_event()
    tray_module.TrayMixin.closeEvent(window, done)
    assert done.accepted and tray.hides == 1 and not tray.isVisible()
    assert calls == ["request", 0] and closed == [True]


def test_quit_keeps_tray_when_project_watcher_defers_exit(monkeypatch):
    from mutaui.ui import project_watch_process

    tray = _Tray(True)
    window, waiting, _hidden, _stopped, closed, _notices, status = _window(
        monkeypatch, tray=tray
    )
    callbacks, pending, quits = [], [], []
    watcher = SimpleNamespace(finished=SimpleNamespace(connect=callbacks.append))
    pending.append(watcher)
    app = SimpleNamespace(quit=lambda: quits.append(True))
    monkeypatch.setattr(tray_module, "QApplication", SimpleNamespace(instance=lambda: app))
    monkeypatch.setattr(project_watch_process, "close_project_watchers", lambda _app: pending)
    window.close = lambda: tray_module.TrayMixin.closeEvent(window, waiting)
    tray_module.TrayMixin.quit_app(window)
    assert waiting.ignored and not waiting.accepted
    assert tray.isVisible() and tray.hides == 0
    assert len(callbacks) == 1 and status and not closed and not quits

    pending.clear()
    done = _close_event()
    tray_module.TrayMixin.closeEvent(window, done)
    assert done.accepted and tray.hides == 1 and not tray.isVisible()
    assert closed == [True] and quits == [True]


def test_quit_during_pending_command_never_hides_or_starts_exit(monkeypatch):
    tray = _Tray(True)
    window, _event, hidden, stopped, closed, notices, _status = _window(
        monkeypatch, tray=tray
    )
    opened, closes = [], []
    window.pending_action = True
    window.show_window = lambda: opened.append(True)
    window.close = lambda: closes.append(True)
    tray_module.TrayMixin.quit_app(window)
    assert notices == opened == [True]
    assert not window._allow_exit
    assert tray.isVisible() and tray.hides == 0
    assert hidden == stopped == closed == closes == []
