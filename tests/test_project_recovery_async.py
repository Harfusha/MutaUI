"""Real Qt worker delivery and reviewed recovery UI, with a fixture CLI executor."""

import gc
import sys
import threading
import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton
from shiboken6 import isValid

import mutaui.ui.project_viewer as viewer_module
from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_actions import (
    plan_project_action,
    prepare_action_plan,
    project_target_id,
)
from mutaui.projects.project_execution import (
    ProjectExecutionLease,
    pending_project_executions,
    project_lock_path,
    read_project_identifier,
)
from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.project_viewer import NativeProjectActionDialog
from tests.test_project_actions import PROJECT_ID, PROJECT_TEXT, FakeExecutor


@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setattr(viewer_module, "active_language", lambda: "en")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pool(qapp, monkeypatch):
    actual = QThreadPool()
    monkeypatch.setattr(
        viewer_module, "QThreadPool", SimpleNamespace(globalInstance=lambda: actual)
    )
    yield actual
    assert actual.waitForDone(5000)
    qapp.processEvents()


def _drain(qapp, pool):
    assert pool.waitForDone(5000)
    qapp.processEvents()
    QTest.qWait(25)


def _project(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    return path


def _interrupted(path):
    with (
        pytest.raises(RuntimeError, match="lost reply"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
        raise RuntimeError("lost reply")


@pytest.mark.parametrize("failure_stage", [None, "recovery", "completion_audit"])
def test_async_recovery_runs_off_ui_thread_and_handles_each_commit_outcome(
    tmp_path, monkeypatch, qapp, pool, failure_stage
):
    path = _project(tmp_path)
    _interrupted(path)
    dialog = NativeProjectActionDialog(
        load_native_project(path), object(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentText("pause")
    dialog.show()
    entered, release = threading.Event(), threading.Event()
    thread_ids, info, errors, questions = [], [], [], []
    main_thread = threading.get_ident()
    recover = viewer_module.recover_project_execution
    append = viewer_module.safe_append_audit_record

    def delayed_recovery(source, *, consent):
        thread_ids.append(threading.get_ident())
        entered.set()
        assert release.wait(5), "test did not release the recovery worker"
        if failure_stage == "recovery":
            raise OSError("native project lock is busy")
        return recover(source, consent=consent)

    def audit(destination, event):
        if failure_stage == "completion_audit" and event["phase"] == "project-recovery-completed":
            raise OSError("audit volume full")
        append(destination, event)

    monkeypatch.setattr(viewer_module, "recover_project_execution", delayed_recovery)
    monkeypatch.setattr(viewer_module, "safe_append_audit_record", audit)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: questions.append(_args[-2]) or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *_args: info.append((threading.get_ident(), _args[-1])),
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args: errors.append((threading.get_ident(), _args[-1])),
    )

    dialog.recover_interrupted_action(async_execution=True)
    try:
        assert entered.wait(3)
        assert dialog._running
        assert not dialog.action.isEnabled()
        assert not dialog.recovery_button.isEnabled()
        assert not dialog.execute_button.isEnabled()
        # Both entry points must ignore repeated clicks while the worker owns
        # the reviewed operation. They cannot ask for a second consent.
        dialog.recover_interrupted_action(async_execution=True)
        dialog.execute(async_execution=True)
        assert len(questions) == 1
    finally:
        release.set()
        _drain(qapp, pool)

    assert thread_ids and all(thread_id != main_thread for thread_id in thread_ids)
    assert all(thread_id == main_thread for thread_id, _message in [*info, *errors])
    assert not dialog._running
    assert dialog._active_worker is None
    assert dialog.action.isEnabled()
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()
    assert read_project_identifier(path) == PROJECT_ID
    if failure_stage == "recovery":
        assert errors and "lock is busy" in errors[0][1]
        assert not info
        assert pending_project_executions(path)
        assert not dialog.recovery_button.isHidden()
        assert dialog.recovery_button.isEnabled()
    else:
        assert not pending_project_executions(path)
        assert dialog.recovery_button.isHidden()
        if failure_stage == "completion_audit":
            assert errors and "recovery completed; audit completion failed" in errors[0][1]
            assert not info
        else:
            assert info and "Project state recovered" in info[0][1]
            assert not errors
    dialog.close()


@pytest.mark.parametrize("fail_after_effect", [False, True])
def test_async_project_action_delivers_success_or_recovery_to_gui_thread(
    tmp_path, monkeypatch, qapp, pool, fail_after_effect
):
    path = _project(tmp_path)
    entered, release = threading.Event(), threading.Event()
    worker_threads, messages = [], []
    main_thread = threading.get_ident()

    class DelayedExecutor(FakeExecutor):
        def run(self, argv, **kwargs):
            worker_threads.append(threading.get_ident())
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                entered.set()
                assert release.wait(5)
                result = super().run(argv, **kwargs)
                if fail_after_effect:
                    raise OSError("native response lost after creation")
                return result
            return super().run(argv, **kwargs)

    executor = DelayedExecutor()
    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentText("start")
    dialog.consent.setChecked(True)
    dialog.show()
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *_args: messages.append(("success", threading.get_ident(), _args[-1])),
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args: messages.append(("error", threading.get_ident(), _args[-1])),
    )

    dialog.execute(async_execution=True)
    try:
        assert entered.wait(3)
        assert dialog._running
        assert not dialog.action.isEnabled()
        assert not dialog.consent.isEnabled()
        dialog.execute(async_execution=True)
    finally:
        release.set()
        _drain(qapp, pool)

    assert worker_threads and all(thread_id != main_thread for thread_id in worker_threads)
    assert len(messages) == 1
    assert messages[0][1] == main_thread
    assert messages[0][0] == ("error" if fail_after_effect else "success")
    assert not dialog._running
    assert dialog._active_worker is None
    assert read_project_identifier(path) == PROJECT_ID
    if fail_after_effect:
        assert "native response lost" in messages[0][2]
        assert dialog.action.isEnabled()
        assert dialog.consent.isEnabled()
        assert not dialog.recovery_button.isHidden()
        assert pending_project_executions(path)
    else:
        assert not pending_project_executions(path)
        assert dialog.result() == dialog.DialogCode.Accepted
    dialog.close()


@pytest.mark.parametrize("confirmed", [False, True])
@pytest.mark.parametrize("close_method", ["escape", "close", "cancel"])
def test_escape_during_action_requires_confirmation_before_hiding_dialog(
    tmp_path, monkeypatch, qapp, pool, confirmed, close_method
):
    path = _project(tmp_path)
    entered, release = threading.Event(), threading.Event()

    class BlockingExecutor(FakeExecutor):
        def run(self, argv, **kwargs):
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                entered.set()
                assert release.wait(5)
            return super().run(argv, **kwargs)

    dialog = NativeProjectActionDialog(
        load_native_project(path), BlockingExecutor(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentText("start")
    dialog.consent.setChecked(True)
    dialog.show()
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: (
            questions.append(_args[2])
            or (QMessageBox.StandardButton.Yes if confirmed else QMessageBox.StandardButton.No)
        ),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: None)

    dialog.execute(async_execution=True)
    try:
        assert entered.wait(3)
        if close_method == "escape":
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
        elif close_method == "close":
            dialog.close()
        else:
            cancel = next(
                button for button in dialog.findChildren(QPushButton) if button.text() == "Cancel"
            )
            QTest.mouseClick(cancel, Qt.MouseButton.LeftButton)
        assert len(questions) == 1
        assert dialog.isVisible() is not confirmed
        assert dialog._running
    finally:
        release.set()
        _drain(qapp, pool)
        dialog.close()
    assert read_project_identifier(path) == PROJECT_ID


@pytest.mark.parametrize("operation", ["action", "recovery"])
@pytest.mark.parametrize("fail_after_effect", [False, True])
@pytest.mark.parametrize("timing", ["before_start", "running", "result_queued"])
@pytest.mark.parametrize("delete_dialog", [False, True])
def test_closed_project_dialog_discards_late_ui_without_cancelling_approved_work(
    tmp_path, monkeypatch, qapp, pool, operation, fail_after_effect, timing, delete_dialog
):
    path = _project(tmp_path)
    entered, release = threading.Event(), threading.Event()
    messages, callback_errors = [], []
    planner = ActionPlanner(now=lambda: 1.0)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append(_args))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append(_args))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args: (f"APPLY {project_target_id(path)}", True)
    )
    monkeypatch.setattr(
        sys, "excepthook", lambda _type, error, _traceback: callback_errors.append(str(error))
    )

    class DelayedExecutor(FakeExecutor):
        def run(self, argv, **kwargs):
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                entered.set()
                assert release.wait(5), "test did not release the project worker"
                result = super().run(argv, **kwargs)
                if fail_after_effect:
                    raise OSError("native response lost after creation")
                return result
            return super().run(argv, **kwargs)

    executor = DelayedExecutor()
    if operation == "recovery":
        _interrupted(path)
        recover = viewer_module.recover_project_execution

        def delayed_recovery(source, *, consent):
            entered.set()
            assert release.wait(5), "test did not release the recovery worker"
            if fail_after_effect:
                raise OSError("native project lock is busy")
            return recover(source, consent=consent)

        monkeypatch.setattr(viewer_module, "recover_project_execution", delayed_recovery)

    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl", planner
    )
    dialog.show()
    try:
        if timing == "before_start":
            # Occupy the only pool thread. Closing must not clear Worker.func
            # or Worker.signals and silently skip the consented operation.
            pool.setMaxThreadCount(1)
            blocker_entered = threading.Event()

            def block_pool():
                blocker_entered.set()
                assert release.wait(5), "test did not release the pool blocker"

            pool.start(block_pool)
            assert blocker_entered.wait(3)

        if operation == "action":
            dialog.action.setCurrentText("start")
            dialog.consent.setChecked(True)
            dialog.execute(async_execution=True)
        else:
            dialog.action.setCurrentText("pause")
            dialog.recover_interrupted_action(async_execution=True)

        assert dialog._active_worker is not None
        worker_ref = weakref.ref(dialog._active_worker)
        signals_ref = weakref.ref(dialog._active_worker.signals)
        if timing == "before_start":
            assert not entered.is_set()
        else:
            assert entered.wait(3)
        if timing == "result_queued":
            release.set()
            assert pool.waitForDone(5000)
            # Deliberately do not pump the Qt queue before closing: disconnect
            # alone cannot cancel a MetaCall that has already been posted.

        assert dialog.close()
        assert dialog._closed
        assert not dialog.isVisible()
        assert dialog._active_worker is None
        assert not dialog._worker_connections
        assert dialog._worker_result_callback is None
        assert dialog._worker_error_callback is None
        if delete_dialog:
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
            assert not isValid(dialog)
        else:
            dialog.execute(async_execution=True)
            dialog.recover_interrupted_action(async_execution=True)
    finally:
        release.set()
        _drain(qapp, pool)
        if isValid(dialog):
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)

    gc.collect()
    assert entered.is_set(), "confirmed close cancelled the approved operation"
    assert not messages
    assert not callback_errors
    assert worker_ref() is None
    assert signals_ref() is None
    assert read_project_identifier(path) == PROJECT_ID
    assert bool(pending_project_executions(path)) is fail_after_effect
    if operation == "action":
        assert [event.decision for event in planner.audit] == [
            "planned",
            "consented",
            "executing",
            "stale" if fail_after_effect else "finished",
        ]
        assert (
            sum(
                argv[:2] == ("project", "start") and not readonly
                for argv, _, readonly in executor.calls
            )
            == 1
        )
    else:
        assert not planner.audit
        assert not executor.calls


def test_corrupt_project_recovery_receipt_disables_mutating_preview(qapp, tmp_path):
    path = _project(tmp_path)
    receipt = path.with_name(".mutaui-project-action-" + "a" * 32 + ".json")
    corrupted = b'{"schema_version":'
    receipt.write_bytes(corrupted)
    dialog = NativeProjectActionDialog(
        load_native_project(path), object(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentText("start")
    assert dialog._preview_plan is None
    assert not dialog.execute_button.isEnabled()
    assert dialog.recovery_button.isHidden()
    assert "receipt is invalid" in dialog.preview.toPlainText()
    assert receipt.read_bytes() == corrupted


def test_native_identity_changed_after_ui_review_never_submits_or_requests_consent(
    qapp, tmp_path, monkeypatch
):
    path = _project(tmp_path)
    executor = FakeExecutor()
    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentText("start")
    dialog.consent.setChecked(True)
    project_lock_path(path).write_text(PROJECT_ID, encoding="ascii")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    dialog.execute(async_execution=True)
    assert executor.calls == []
    assert not dialog._running
    assert len(warnings) == 1 and "target changed after preview" in warnings[0]


def test_wrong_typed_confirmation_releases_project_planner_lease(qapp, tmp_path, monkeypatch):
    path = _project(tmp_path)
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    planner = ActionPlanner(now=lambda: 1.0)
    executor = FakeExecutor()
    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentText("start")
    dialog.consent.setChecked(True)
    dialog.shell_consent.setChecked(True)
    warnings = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("APPLY a different project", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    dialog.execute()
    assert executor.calls == []
    assert warnings
    assert not dialog._running
    plan = plan_project_action(load_native_project(path), "start")
    assert prepare_action_plan(plan, planner).state == "planned"
