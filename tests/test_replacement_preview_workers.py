"""Native capability discovery must not block the UI or authorize a stale preview."""

import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QThreadPool, QTimer
from PySide6.QtWidgets import QApplication

from mutaui.ui.controllers import session_actions_controller as controller
from mutaui.ui.controllers.session_actions_controller import SessionActionsMixin
from mutaui.ui.worker import cleanup_worker_dispatcher, submit_background_task


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def make_host(kind, monkeypatch):
    tasks, errors, warnings, calls = [], [], [], []
    identifier = f"{kind}-exact"
    now = datetime.now(UTC)
    proposal_key = "configuration_proposal" if kind == "sync" else "forward_configuration_proposal"
    host = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False,
            sync_observed_at=now,
            forward_observed_at=now,
            sync=[{"identifier": identifier, "labels": {}}],
            forward=[{"identifier": identifier, "labels": {}}],
        ),
        session_provenance=SimpleNamespace(
            get=lambda _identifier: SimpleNamespace(create_arguments=(kind, "create", "a", "b"))
        ),
        conf={"session_prefs": {identifier: {proposal_key: {"mode": "proposal"}}}},
        client=SimpleNamespace(
            command=lambda *args, **kwargs: calls.append((args, kwargs)) or "capability help"
        ),
        report_error=errors.append,
        submit=lambda *task: tasks.append(task),
    )
    monkeypatch.setattr(
        controller, f"extract_{kind}_configuration", lambda _session: {"mode": "native"}
    )
    monkeypatch.setattr(
        controller.QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )
    return host, identifier, tasks, errors, warnings, calls


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_capability_loading_defers_cli_and_rechecks_changed_snapshot(qapp, monkeypatch, kind):
    host, identifier, tasks, errors, warnings, calls = make_host(kind, monkeypatch)
    review = getattr(SessionActionsMixin, f"review_{kind}_replacement")
    review(host, identifier)
    assert host.pending_action
    assert calls == []
    assert len(tasks) == 1

    work, success, _error, done = tasks[0]
    help_text = work()
    host.snapshot.sessions_stale = True
    success(help_text)
    done()
    assert calls == [(([kind, "create", "--help"],), {"timeout": 12, "readonly": True})]
    assert warnings == ["Refresh current native sessions first."]
    assert errors == []
    assert not host.pending_action
    assert len(tasks) == 1


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_changed_native_client_discards_loaded_capabilities(qapp, monkeypatch, kind):
    host, identifier, tasks, errors, warnings, _calls = make_host(kind, monkeypatch)
    getattr(SessionActionsMixin, f"review_{kind}_replacement")(host, identifier)
    work, success, _error, done = tasks[0]
    text = work()
    host.client = SimpleNamespace()
    success(text)
    done()
    assert errors == ["Mutagen executable changed while preparing replacement. Review it again."]
    assert warnings == []
    assert not host.pending_action


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_help_failure_releases_busy_state_and_can_be_retried(qapp, monkeypatch, kind):
    host, identifier, tasks, errors, warnings, _calls = make_host(kind, monkeypatch)
    review = getattr(SessionActionsMixin, f"review_{kind}_replacement")
    review(host, identifier)
    _work, _success, error, done = tasks[0]
    error("Mutagen help timed out")
    done()
    assert errors == ["Mutagen help timed out"]
    assert warnings == []
    assert not host.pending_action
    review(host, identifier)
    assert len(tasks) == 2


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_worker_submission_failure_does_not_leave_actions_busy(qapp, monkeypatch, kind):
    host, identifier, _tasks, errors, _warnings, calls = make_host(kind, monkeypatch)

    def fail_to_submit(*_args):
        raise RuntimeError("worker pool unavailable")

    host.submit = fail_to_submit
    getattr(SessionActionsMixin, f"review_{kind}_replacement")(host, identifier)
    assert not host.pending_action
    assert calls == []
    assert errors == ["worker pool unavailable"]


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_help_completion_does_not_clear_replacement_worker_busy_state(qapp, monkeypatch, kind):
    host, identifier, tasks, _errors, _warnings, _calls = make_host(kind, monkeypatch)
    getattr(SessionActionsMixin, f"review_{kind}_replacement")(host, identifier)
    handed_off = []

    def start_replacement(current, exact_id, *, help_text):
        assert not current.pending_action
        current.pending_action = True
        handed_off.append((exact_id, help_text))

    monkeypatch.setattr(SessionActionsMixin, f"_review_{kind}_replacement", start_replacement)
    work, success, _error, done = tasks[0]
    success(work())
    done()
    assert handed_off == [(identifier, "capability help")]
    assert host.pending_action


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_qt_processes_events_while_native_help_is_running(qapp, monkeypatch, kind):
    host, identifier, _tasks, errors, warnings, _calls = make_host(kind, monkeypatch)
    entered, release = threading.Event(), threading.Event()
    gui_thread = threading.get_ident()
    native_threads, gui_events = [], []

    def slow_help(*_args, **_kwargs):
        native_threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3), "test did not release the worker"
        return "capability help"

    host.client.command = slow_help
    host.workers = set()
    host._shutdown_pending = False
    host.pool = QThreadPool()
    host.submit = lambda *args: submit_background_task(host, *args)
    try:
        getattr(SessionActionsMixin, f"review_{kind}_replacement")(host, identifier)
        assert entered.wait(1)
        QTimer.singleShot(0, lambda: gui_events.append(threading.get_ident()))
        qapp.processEvents()
        assert gui_events == [gui_thread]
        assert native_threads and native_threads[0] != gui_thread
        assert host.pending_action

        # The UI can receive a new daemon snapshot during the native query.
        host.snapshot.sessions_stale = True
        release.set()
        assert host.pool.waitForDone(2000)
        qapp.processEvents()
        assert not host.pending_action
        assert host.workers == set()
        assert warnings == ["Refresh current native sessions first."]
        assert errors == []
    finally:
        release.set()
        host.pool.waitForDone(4000)
        qapp.processEvents()
        cleanup_worker_dispatcher(host)
