from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from mutaui.ui.project_watch_process import ProjectWatchProcess


@pytest.fixture(scope="module")
def qt_app() -> QCoreApplication:
    return QApplication.instance() or QApplication([])


def test_late_process_signals_after_qt_destruction_release_state_once(qt_app, monkeypatch):
    from PySide6.QtCore import QProcess
    from shiboken6 import delete

    manager = ProjectWatchProcess()
    monkeypatch.setattr(QProcess, "start", lambda *_args: None)
    failures = []
    manager.failed.connect(failures.append)
    manager._start(0, Path.cwd() / "mutagen.yml")
    (process,) = manager._processes
    delete(process)
    manager._error(process, QProcess.ProcessError.Crashed)
    manager._process_finished(process)
    manager.close()
    assert not manager._processes
    assert failures == [0]


def wait_signal(signal, qt_app: QCoreApplication, timeout_ms: int = 5000) -> object:
    loop = QEventLoop()
    values: list[object] = []
    signal.connect(lambda *args: (values.append(args), loop.quit()))
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    try:
        loop.exec()
    finally:
        timeout.stop()
    assert values, f"signal deadline expired: {getattr(signal, 'signal', signal)}"
    return values[0]


def wait_until(predicate, qt_app: QCoreApplication, timeout_ms: int = 8000) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: loop.quit() if predicate() else None)
    timer.start(5)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    try:
        loop.exec()
    finally:
        timer.stop()
        timeout.stop()
    assert predicate(), "condition deadline expired"


def pump_for(qt_app: QCoreApplication, delay_ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(delay_ms, loop.quit)
    loop.exec()


def drain_deferred(qt_app: QCoreApplication) -> None:
    qt_app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()


@pytest.fixture
def simulator(tmp_path: Path) -> Path:
    script = tmp_path / "watch child.py"
    script.write_text(
        textwrap.dedent(
            """
            import json, os, sys, time
            flag = sys.argv.pop()
            assert flag == '--watcher-supervisor=v1'
            mode = sys.argv[1]
            data = sys.stdin.buffer.readline(4097)
            if mode == 'oversize-input':
                print(json.dumps({'v': 1, 'event': 'error', 'generation': 1}), flush=True)
            else:
                if len(data) > 4096:
                    print(json.dumps({'v': 1, 'event': 'error', 'generation': 1}), flush=True)
                    sys.exit()
                request = json.loads(data)
                assert set(request) == {'v', 'generation', 'file', 'directory'}
                assert request['v'] == 1
                assert os.path.isabs(request['file']) and os.path.isabs(request['directory'])
                if mode == 'delay': time.sleep(.25)
                if mode == 'stall': time.sleep(5)
                if mode == 'oversize-output':
                    sys.stdout.write('x' * 9000 + '\\n'); sys.stdout.flush(); time.sleep(5)
                elif mode == 'error':
                    print(json.dumps({'v': 1, 'event': 'error', 'generation': request['generation']}), flush=True)
                    time.sleep(5)
                elif mode == 'stale':
                    print(json.dumps({'v': 1, 'event': 'ready', 'generation': request['generation'] - 1}), flush=True)
                    time.sleep(5)
                else:
                    print(json.dumps({'v': 1, 'event': 'ready', 'generation': request['generation']}), flush=True)
                    if mode == 'change':
                        print(json.dumps({'v': 1, 'event': 'changed', 'generation': request['generation']}), flush=True)
                    if mode == 'late-error':
                        print(json.dumps({'v': 1, 'event': 'error', 'generation': request['generation']}), flush=True)
                    if mode == 'exit': sys.exit(0)
                    time.sleep(5)
            """
        ),
        encoding="utf-8",
    )
    return script


def manager(simulator: Path, mode: str, *, timeout: int = 3000) -> ProjectWatchProcess:
    return ProjectWatchProcess(
        launch_prefix=[sys.executable, str(simulator), mode],
        startup_timeout_ms=timeout,
        terminate_timeout_ms=100,
    )


def test_default_launch_prefix_handles_source_and_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    source = ProjectWatchProcess._default_prefix()
    assert source[1:] == ["-m", "mutaui.ui.project_watch_child"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert ProjectWatchProcess._default_prefix() == [sys.executable]


def test_default_source_watcher_starts_without_pythonpath(
    qt_app: QCoreApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PYTHONPATH", raising=False)
    project = tmp_path / "project.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    watch = ProjectWatchProcess(qt_app)
    generation = watch.set_path(project)
    assert wait_signal(watch.ready, qt_app) == (generation,)
    project.write_text("sync:\n  app: ./changed\n", encoding="utf-8")
    assert wait_signal(watch.changed, qt_app) == (generation,)
    watch.close()
    wait_signal(watch.finished, qt_app)


def test_ready_change_and_event_loop_heartbeat(
    simulator: Path, qt_app: QCoreApplication, tmp_path: Path
) -> None:
    watch = manager(simulator, "change")
    ready: list[tuple] = []
    changed: list[tuple] = []
    beats: list[bool] = []
    watch.ready.connect(lambda *args: ready.append(args))
    watch.changed.connect(lambda *args: changed.append(args))
    beat = QTimer()
    beat.timeout.connect(lambda: beats.append(True))
    beat.start(10)
    generation = watch.set_path(tmp_path / "project file &.yaml")
    wait_until(lambda: bool(ready), qt_app)
    wait_until(lambda: bool(changed), qt_app)
    beat.stop()
    assert ready == [(generation,)]
    assert changed == [(generation,)]
    assert beats
    watch.close()
    wait_signal(watch.finished, qt_app)
    drain_deferred(qt_app)


def test_new_path_wins_while_old_child_registers(
    simulator: Path, qt_app: QCoreApplication, tmp_path: Path
) -> None:
    watch = manager(simulator, "delay")
    got_ready: list[tuple] = []
    watch.ready.connect(lambda *args: got_ready.append(args))
    first = watch.set_path(tmp_path / "first.yaml")
    pump_for(qt_app, 100)
    second = watch.set_path(tmp_path / "second.yaml")
    assert second > first
    wait_until(lambda: bool(got_ready), qt_app)
    assert got_ready == [(second,)]
    assert len(watch._processes) == 1
    watch.close()
    wait_signal(watch.finished, qt_app)
    drain_deferred(qt_app)


@pytest.mark.parametrize("mode", ["error", "stale", "oversize-output", "late-error", "exit"])
def test_failure_falls_back_without_retry(
    mode: str, simulator: Path, qt_app: QCoreApplication, tmp_path: Path
) -> None:
    watch = manager(simulator, mode)
    failures: list[tuple] = []
    watch.failed.connect(lambda *args: failures.append(args))
    generation = watch.set_path(tmp_path / "project.yaml")
    wait_until(lambda: bool(failures), qt_app)
    assert failures == [(generation,)]
    closed: list[bool] = []
    watch.finished.connect(lambda: closed.append(True))
    watch.close()
    if not closed:
        wait_until(lambda: bool(closed), qt_app)
    drain_deferred(qt_app)


def test_startup_timeout_and_close_kill_stuck_child(
    simulator: Path, qt_app: QCoreApplication, tmp_path: Path
) -> None:
    watch = manager(simulator, "stall", timeout=2000)
    generation = watch.set_path(tmp_path / "project.yaml")
    assert wait_signal(watch.failed, qt_app) == (generation,)
    closed: list[bool] = []
    watch.finished.connect(lambda: closed.append(True))
    watch.close()
    if not closed:
        wait_until(lambda: bool(closed), qt_app)
    drain_deferred(qt_app)


def test_close_with_live_process_is_async(
    simulator: Path, qt_app: QCoreApplication, tmp_path: Path
) -> None:
    watch = manager(simulator, "ready")
    generation = watch.set_path(tmp_path / "project.yaml")
    assert wait_signal(watch.ready, qt_app) == (generation,)
    closed: list[bool] = []
    watch.finished.connect(lambda: closed.append(True))
    watch.close()
    assert not closed
    wait_signal(watch.finished, qt_app)
    assert closed == [True]
    drain_deferred(qt_app)


def test_tray_close_waits_for_registered_project_watcher(
    simulator: Path, qt_app: QCoreApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mutaui.ui.controllers.tray_controller as tray_controller
    from mutaui.ui.controllers.tray_controller import TrayMixin

    app = qt_app
    monkeypatch.setattr(
        tray_controller,
        "QApplication",
        type("Application", (), {"instance": staticmethod(lambda: app)}),
    )
    watch = ProjectWatchProcess(
        app,
        launch_prefix=[sys.executable, str(simulator), "ready"],
        terminate_timeout_ms=100,
    )
    generation = watch.set_path(tmp_path / "project.yml")
    assert wait_signal(watch.ready, qt_app) == (generation,)
    registry = getattr(app, "_project_watch_processes", set())
    registered_before = set(registry)
    assert watch in registered_before
    loop = QEventLoop()

    class StatusBar:
        def showMessage(self, _message: str) -> None:
            return

    class MainWindowLifecycle(TrayMixin):
        demo = False
        pending_action = False
        _allow_exit = True
        _shutdown_pending = False
        conf = {"tray": False}
        workers = ()
        recorder = None
        tail_timer = QTimer()
        tray = type("Tray", (), {"hide": lambda _self: None})()
        history = type("History", (), {"close": lambda _self: None})()

        def __init__(self) -> None:
            self.events: list[bool] = []

        def statusBar(self) -> StatusBar:
            return StatusBar()

        def close(self) -> None:
            event = QCloseEvent()
            self.closeEvent(event)
            self.events.append(event.isAccepted())
            if event.isAccepted():
                loop.quit()

    window = MainWindowLifecycle()
    window.close()
    assert window.events == [False]
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(5000)
    try:
        loop.exec()
    finally:
        timeout.stop()
    assert window.events[-1] is True
    assert all(not accepted for accepted in window.events[:-1])
    assert sum(window.events) == 1
    assert not (registered_before & getattr(app, "_project_watch_processes", set()))
    assert not getattr(app, "_project_watch_processes", set())
