"""Real widget and worker boundaries for deferred results, review and cancellation."""

import sys
import threading
import time
from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtGui import QCloseEvent, QTextCursor
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from shiboken6 import isValid

from mutaui.adapters.log_stream import FileTail
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.async_recorder import AsyncRecorder
from mutaui.services.health_tracker import HealthPolicy
from mutaui.services.monitoring import HistoryStore
from mutaui.services.replacement_journal import ReplacementJournal
from mutaui.ui.controllers import (
    command_controller,
    diagnostics_controller,
    session_actions_controller,
)
from mutaui.ui.replacement_recovery_dialog import ReplacementRecoveryDialog
from tests import test_mainwindow_flows as window_fixtures
from tests.test_replacement import _case as replacement_case

qapp = window_fixtures.qapp
window = window_fixtures.window


@pytest.fixture(autouse=True)
def no_unexpected_modals(monkeypatch):
    def unexpected(*args):
        pytest.fail(f"Unexpected modal: {args[1:]}")

    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, unexpected)


def drain(window, qapp):
    assert window.pool.waitForDone(5000)
    qapp.processEvents()


@pytest.mark.parametrize(
    "pending,review", [(False, False), (False, True), (True, False), (True, True)]
)
def test_recovery_inventory_reads_real_receipt_and_opens_only_requested_review(
    window, qapp, tmp_path, monkeypatch, pending, review
):
    window.demo = False
    window.pool = QThreadPool()
    root = tmp_path / "replacement-journal"
    monkeypatch.setattr(diagnostics_controller, "settings_path", lambda: tmp_path / "settings.json")
    if pending:
        request, _backend = replacement_case()
        with ReplacementJournal(root, request.previous_session_identifier) as journal:
            journal.begin(request)
        original = journal.path.read_bytes()
    reviewed, recovered = [], []
    monkeypatch.setattr(window, "recover_interrupted_replacement", recovered.append)

    def decline(dialog):
        assert isinstance(dialog, ReplacementRecoveryDialog)
        reviewed.append(dialog.details.toPlainText())
        dialog.reject()
        return dialog.DialogCode.Rejected

    monkeypatch.setattr(ReplacementRecoveryDialog, "exec", decline)
    window.refresh_replacement_recovery(review=review)
    assert window._replacement_recovery_pending
    drain(window, qapp)

    assert not window._replacement_recovery_pending
    assert len(reviewed) == int(pending and review)
    assert not recovered
    if pending:
        assert (
            window.replacement_recovery_status.text() == "Interrupted replacements need review: 1"
        )
        assert journal.path.read_bytes() == original
        if reviewed:
            assert request.previous_session_identifier in reviewed[0]
            assert "C:/alpha" in reviewed[0]
    else:
        assert window.replacement_recovery_status.text() == "No interrupted replacements."


def test_recovery_inventory_startup_error_preserves_bytes_without_a_modal(
    window, qapp, tmp_path, monkeypatch
):
    window.demo = False
    window.pool = QThreadPool()
    root = tmp_path / "replacement-journal"
    request, _backend = replacement_case()
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
    journal.path.write_bytes(b'{"corrupt":')
    errors = []
    monkeypatch.setattr(diagnostics_controller, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(window, "report_error", errors.append)

    window.refresh_replacement_recovery()
    drain(window, qapp)

    assert not window._replacement_recovery_pending
    assert "could not be read" in window.replacement_recovery_status.text()
    assert str(root) in window.replacement_recovery_status.toolTip()
    assert journal.path.read_bytes() == b'{"corrupt":'
    assert not errors


def test_recovery_inventory_is_coalesced_and_demo_never_reads_it(window, qapp, monkeypatch):
    reads = []
    entered, release = threading.Event(), threading.Event()
    window.pool = QThreadPool()
    real_read = diagnostics_controller.pending_replacements

    def blocked(root):
        reads.append(root)
        entered.set()
        assert release.wait(5)
        return real_read(root)

    monkeypatch.setattr(diagnostics_controller, "pending_replacements", blocked)
    window.refresh_replacement_recovery(review=True)
    assert not reads
    window.demo = False
    try:
        window.refresh_replacement_recovery()
        assert entered.wait(3)
        window.refresh_replacement_recovery(review=True)
        assert len(reads) == 1
    finally:
        release.set()
        drain(window, qapp)
    assert not window._replacement_recovery_pending


def test_a_failed_old_log_read_does_not_stop_the_newly_selected_log(
    window, qapp, tmp_path, monkeypatch
):
    window.pool = QThreadPool()
    old = FileTail(tmp_path / "old.log")
    current_path = tmp_path / "current.log"
    current_path.write_text("current log record\n", encoding="utf-8")
    current = FileTail(current_path)
    entered, release = threading.Event(), threading.Event()

    def fail_old():
        entered.set()
        assert release.wait(5)
        raise OSError("old log unavailable")

    monkeypatch.setattr(old, "poll", fail_old)
    window.tail_file = old
    window.tail_info.setText("Monitoring current log")
    try:
        window.poll_tail()
        assert entered.wait(3)
        window.tail_file = current
        window.tail_timer.start(60000)
    finally:
        release.set()
        drain(window, qapp)

    assert window.tail_file is current
    assert window.tail_timer.isActive()
    assert window.tail_info.text() == "Monitoring current log"
    assert not window._tail_poll_pending
    window.poll_tail()
    drain(window, qapp)
    window._render_pending_tail()
    assert "current log record" in window.tail_view.toPlainText()
    assert "old log unavailable" not in window.tail_view.toPlainText()


@pytest.mark.parametrize("query", ["earlier", "absent", ""])
def test_event_search_wraps_or_preserves_the_reviewed_selection(window, query):
    view = window.log_view
    view.setPlainText("earlier diagnostic\ncurrent selected detail\n")
    cursor = view.textCursor()
    cursor.setPosition(19)
    cursor.setPosition(26, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)
    previous = (cursor.position(), cursor.anchor())
    window.event_search.setText(query)

    window.find_next_event()

    if query == "earlier":
        assert view.textCursor().selectedText() == "earlier"
    else:
        assert (view.textCursor().position(), view.textCursor().anchor()) == previous
        if query:
            assert window.statusBar().currentMessage() == "No matching event"


@pytest.mark.parametrize("method", ["export_safe_report", "export_session_log_snapshot"])
def test_cancelled_export_does_not_read_or_disclose_history(window, monkeypatch, method):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args: ("", "JSON"))
    monkeypatch.setattr(
        window.history, "events", lambda **_kwargs: pytest.fail("cancelled export read event text")
    )
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: pytest.fail("cancelled export asked for disclosure")
    )
    getattr(window, method)()


@pytest.mark.parametrize("action", ["resume", "reset"])
def test_reviewed_group_action_targets_only_eligible_exact_ids(window, monkeypatch, action):
    window.demo = False
    rows = [
        {
            "identifier": "sync-paused",
            "paused": True,
            "alpha": {"path": "/a"},
            "beta": {"protocol": 1, "host": "reviewed.example", "path": "/b"},
        },
        {
            "identifier": "sync-active",
            "paused": False,
            "status": 6,
            "alpha": {"path": "/a"},
            "beta": {"protocol": 1, "host": "reviewed.example", "path": "/b"},
        },
        {
            "identifier": "sync-other",
            "paused": True,
            "alpha": {"path": "/a"},
            "beta": {"protocol": 1, "host": "other.example", "path": "/b"},
        },
    ]
    window.client.binary = sys.executable
    window.snapshot.binary = sys.executable
    window.snapshot.sync = rows
    window.server_selector.addItem("Reviewed server", "ssh:reviewed.example:default")
    window.server_selector.setCurrentIndex(window.server_selector.count() - 1)
    prompts, calls, refreshed = [], [], []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: prompts.append(_args[2]) or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args: (prompts.append(args[2]) or "RESET", True)
    )
    monkeypatch.setattr(window, "refresh", lambda **_kwargs: refreshed.append(True))

    class Client:
        def __init__(self, binary, *, action_planner):
            self.binary = binary
            self.action_planner = action_planner

        def execute_many(self, kind, requested_action, identifiers, **kwargs):
            calls.append((kind, requested_action, identifiers, kwargs))
            return ""

    def submit(work, on_result, on_error, on_done):
        try:
            on_result(work())
        except Exception as exc:
            on_error(str(exc))
        finally:
            on_done()

    monkeypatch.setattr(session_actions_controller, "MutagenClient", Client)
    monkeypatch.setattr(window, "submit", submit)

    window.bulk_action("sync", action, scope="group")

    expected = ["sync-paused"] if action == "resume" else ["sync-paused", "sync-active"]
    assert calls[0][:3] == ("sync", action, expected)
    assert calls[0][3]["operator_consent"] is True
    assert "sync-other" not in prompts[0]
    assert "Table filters do not change this scope." not in prompts[0]
    assert refreshed == [True]
    assert not window.pending_action


def test_old_preparation_error_cannot_release_another_action_owner(
    window, qapp, tmp_path, monkeypatch
):
    window.demo = False
    window.pool = QThreadPool()
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client, window.action_planner = client, planner
    entered, release = threading.Event(), threading.Event()
    errors = []
    monkeypatch.setattr(command_controller, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(window, "report_error", errors.append)

    def help_failed(_arguments, **_kwargs):
        entered.set()
        assert release.wait(5)
        raise MutagenError("obsolete help failure")

    monkeypatch.setattr(client, "command", help_failed)
    owner = object()
    try:
        window.run_command(
            "forward", "create", options=["--socket-owner-source=1000", "unix:a", "unix:b"]
        )
        assert entered.wait(3)
        window._command_preparation_token = owner
    finally:
        release.set()
        drain(window, qapp)
    assert window._command_preparation_token is owner
    assert window.pending_action
    assert not errors
    assert not planner.audit
    window._command_preparation_token = None
    window.pending_action = False


def test_config_change_after_preflight_acceptance_releases_the_new_plan_before_prompt(
    window, qapp, tmp_path, monkeypatch
):
    window.demo = False
    window.pool = QThreadPool()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    configuration = tmp_path / ".mutagen.yml"
    configuration.write_text("sync:\n  defaults:\n    mode: two-way-safe\n", encoding="utf-8")
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client, window.action_planner = client, planner
    monkeypatch.setattr(command_controller, "MutagenClient", lambda *_args, **_kwargs: client)
    real_prepare = planner.prepare

    def prepare_then_change(request):
        plan = real_prepare(request)
        configuration.write_text("sync:\n  defaults:\n    mode: one-way-safe\n", encoding="utf-8")
        return plan

    warnings = []
    monkeypatch.setattr(planner, "prepare", prepare_then_change)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[2]))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: pytest.fail("stale config reached consent")
    )
    monkeypatch.setattr(
        client, "command", lambda *_args, **_kwargs: pytest.fail("stale config reached CLI")
    )

    window.run_command("sync", "create", options=[str(tmp_path / "a"), str(tmp_path / "b")])
    drain(window, qapp)

    assert warnings and "modified after preflight" in warnings[0]
    assert planner.audit[-1].decision == "cancelled"
    assert not window.pending_action


def test_reopening_a_deleted_cached_wizard_uses_new_widgets(window, qapp):
    window.open_onboarding()
    old = window.onboarding_wizard
    old.deleteLater()
    QCoreApplication.sendPostedEvents(old, QEvent.Type.DeferredDelete)
    assert not isValid(old)
    window.open_onboarding()
    assert window.onboarding_wizard is not old
    assert isValid(window.onboarding_wizard)
    window.onboarding_wizard.reject()


def test_onboarding_daemon_requires_selected_cli_without_background_work(window, monkeypatch):
    window.open_onboarding()
    window._onboarding_pending_client = MutagenClient("")
    window._onboarding_pending_client.binary = ""
    monkeypatch.setattr(
        window, "submit", lambda *_args, **_kwargs: pytest.fail("missing CLI started worker")
    )
    window.start_onboarding_daemon()
    assert "Select or install" in window.onboarding_test_status.text()
    window.onboarding_wizard.reject()


def test_auto_safe_refresh_waits_for_pending_user_action(window, monkeypatch):
    window.health_tracker.policy = HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0)
    snapshot = window_fixtures._app_example_snapshot()
    snapshot.binary, snapshot.daemon = "fixture-mutagen", True
    snapshot.sync = [
        {
            "identifier": "sync-review",
            "status": 1,
            "lastError": "Halted: empty root",
            "alpha": {"path": "/a", "connected": True},
            "beta": {"path": "/b", "connected": True},
        }
    ]
    window.pending_action = True
    refreshed = []
    monkeypatch.setattr(window, "refresh", lambda **_kwargs: refreshed.append(True))
    now = datetime.now().astimezone()
    for second in (0, 1, 2):
        snapshot.sync_observed_at = snapshot.forward_observed_at = now - timedelta(
            seconds=2 - second
        )
        window.update_diagnostics(snapshot)
    assert "Status refresh deferred: user action pending" in window.diagnostics_view.toPlainText()
    assert not refreshed
    assert not getattr(window, "_pending_autosafe_sessions", ())
    window.pending_action = False


@pytest.mark.parametrize("timed_out", [False, True])
def test_close_retries_pending_recorder_and_reports_a_bounded_timeout(
    window, qapp, tmp_path, monkeypatch, capsys, timed_out
):
    entered, release = threading.Event(), threading.Event()

    class DelayedRecorder(AsyncRecorder):
        def _run(self):
            entered.set()
            assert release.wait(5)
            super()._run()

    recorder = DelayedRecorder(tmp_path / "shutdown-history.sqlite")
    window.recorder = recorder
    window._allow_exit = True
    window.pending_action = False
    quit_calls = []
    monkeypatch.setattr(qapp, "quit", lambda: quit_calls.append(True))
    assert recorder.add_event("reviewed operation receipt")
    try:
        assert entered.wait(3)
        for _ in range(2):
            event = QCloseEvent()
            window.closeEvent(event)
            assert not event.isAccepted()
            assert window._shutdown_pending
            assert not quit_calls
        if timed_out:
            window._recorder_shutdown_started = time.monotonic() - 9
            event = QCloseEvent()
            window.closeEvent(event)
            assert event.isAccepted()
            assert "pending items not flushed" in capsys.readouterr().err
            assert recorder.failed_events == 1
    finally:
        release.set()
        assert recorder.close(timeout=10)
    if not timed_out:
        event = QCloseEvent()
        window.closeEvent(event)
        assert event.isAccepted()
        history = HistoryStore(tmp_path / "shutdown-history.sqlite")
        try:
            assert history.events()[0][2] == "reviewed operation receipt"
        finally:
            history.close()
    assert quit_calls == [True]
    window.recorder = None
