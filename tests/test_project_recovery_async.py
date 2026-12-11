"""Real Qt worker delivery and reviewed recovery UI, with a fixture CLI executor."""

import gc
import sys
import threading
import time
import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox, QPushButton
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


def _wait_preview(qapp, dialog):
    deadline = time.monotonic() + 5
    while (
        dialog._preview_pending or dialog._preview_workers or dialog._preview_request
    ) and time.monotonic() < deadline:
        qapp.processEvents()
        QTest.qWait(5)
    assert not dialog._preview_pending
    assert not dialog._preview_workers
    assert dialog._preview_request is None
    qapp.processEvents()


def _wait_action(qapp, dialog):
    deadline = time.monotonic() + 5
    while dialog._running and time.monotonic() < deadline:
        qapp.processEvents()
        QTest.qWait(5)
    assert not dialog._running
    qapp.processEvents()


def test_preview_selection_changes_coalesce_behind_single_worker(tmp_path, monkeypatch, qapp, pool):
    path = _project(tmp_path)
    original = viewer_module.plan_project_action
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)
    entered, release = threading.Event(), threading.Event()
    calls = []
    active = maximum_active = 0
    active_lock = threading.Lock()

    def delayed(snapshot, action, command_name=None):
        nonlocal active, maximum_active
        calls.append(action)
        with active_lock:
            active += 1
            maximum_active = max(maximum_active, active)
        try:
            if action == "start":
                entered.set()
                assert release.wait(5)
            return original(snapshot, action, command_name)
        finally:
            with active_lock:
                active -= 1

    monkeypatch.setattr(viewer_module, "plan_project_action", delayed)
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    assert entered.wait(3)
    dialog.action.setCurrentIndex(dialog.action.findData("pause"))
    dialog.action.setCurrentIndex(dialog.action.findData("reset"))
    latest_generation = dialog._preview_generation
    assert len(dialog._preview_workers) == 1
    assert next(iter(dialog._preview_workers)) != latest_generation
    assert dialog._preview_request[2] == "reset"
    release.set()
    _wait_preview(qapp, dialog)
    assert calls == ["start", "reset"]
    assert maximum_active == 1
    assert dialog._preview_plan.action == "reset"
    assert not dialog._preview_workers
    dialog.close()


def test_consent_checkboxes_stay_disabled_until_exact_preview_renders(tmp_path, monkeypatch, qapp):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\nbeforeCreate:\n  - echo reviewed\n", encoding="utf-8")
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)
    dialog.show()
    entered, release = threading.Event(), threading.Event()
    original = viewer_module.plan_project_action

    def delayed(snapshot, action, command_name=None):
        if action == "start":
            entered.set()
            assert release.wait(5)
        return original(snapshot, action, command_name)

    monkeypatch.setattr(viewer_module, "plan_project_action", delayed)
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    assert entered.wait(3)
    assert not dialog.consent.isEnabled()
    assert not dialog.shell_consent.isEnabled()
    QTest.mouseClick(dialog.consent, Qt.MouseButton.LeftButton)
    QTest.mouseClick(dialog.shell_consent, Qt.MouseButton.LeftButton)
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()
    assert not dialog.execute_button.isEnabled()

    release.set()
    _wait_preview(qapp, dialog)
    assert dialog.consent.isEnabled()
    assert dialog.shell_consent.isEnabled()
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()
    dialog.consent.setChecked(True)
    assert dialog.consent.isChecked()
    assert not dialog.execute_button.isEnabled()
    dialog.close()


def test_unexpected_preview_worker_error_clears_owned_worker_and_disables_consent(
    tmp_path, monkeypatch, qapp
):
    dialog = NativeProjectActionDialog(
        load_native_project(_project(tmp_path)), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)

    class ErrorPool:
        def start(self, worker):
            worker.signals.error.emit("unexpected preview worker failure")

    monkeypatch.setattr(
        viewer_module,
        "QThreadPool",
        SimpleNamespace(globalInstance=lambda: ErrorPool()),
    )
    dialog.refresh_preview()
    assert not dialog._preview_pending
    assert not dialog._preview_workers
    assert "unexpected preview worker failure" in dialog.preview.toPlainText()
    assert not dialog.consent.isEnabled()
    assert not dialog.shell_consent.isEnabled()
    assert not dialog.execute_button.isEnabled()
    dialog.close()


def test_stale_preview_worker_error_starts_latest_queued_selection(
    tmp_path, monkeypatch, qapp, pool
):
    path = _project(tmp_path)
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)
    base_worker = viewer_module.Worker
    entered, release = threading.Event(), threading.Event()
    started = 0

    class FailFirstWorker(base_worker):
        def __init__(self, work):
            nonlocal started
            started += 1
            if started == 1:

                def fail():
                    entered.set()
                    assert release.wait(5)
                    raise RuntimeError("stale preview failed")

                super().__init__(fail)
            else:
                super().__init__(work)

    monkeypatch.setattr(viewer_module, "Worker", FailFirstWorker)
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    assert entered.wait(3)
    dialog.action.setCurrentIndex(dialog.action.findData("pause"))
    dialog.action.setCurrentIndex(dialog.action.findData("reset"))
    assert dialog._preview_request[2] == "reset"
    release.set()
    _wait_preview(qapp, dialog)
    assert started == 2
    assert dialog._preview_plan.action == "reset"
    assert "stale preview failed" not in dialog.preview.toPlainText()
    assert not dialog._preview_workers
    dialog.close()


def test_refreshing_after_project_change_clears_previous_action_and_shell_consent(tmp_path, qapp):
    path = _project(tmp_path)
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_preview(qapp, dialog)
    dialog.consent.setChecked(True)
    dialog.shell_consent.setChecked(True)
    path.write_text("sync: {}\nbeforeCreate:\n  - echo changed\n", encoding="utf-8")
    dialog.refresh_preview()
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()
    _wait_preview(qapp, dialog)
    assert dialog._preview_plan.shell_consent_required
    assert dialog._preview_plan.project_sha256 == load_native_project(path).sha256
    assert not dialog.execute_button.isEnabled()
    dialog.close()


def test_read_only_action_is_enabled_after_async_preview(qapp, tmp_path):
    dialog = NativeProjectActionDialog(
        load_native_project(_project(tmp_path)), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)
    assert dialog.current_plan().read_only
    assert dialog.execute_button.isEnabled()
    dialog.close()


def test_preview_reload_reconciles_changed_command_selection_before_render(qapp, tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\ncommands:\n  logs: echo logs\n", encoding="utf-8")
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("run"))
    dialog.command.setCurrentText("logs")
    _wait_preview(qapp, dialog)
    dialog.consent.setChecked(True)
    path.write_text("sync: {}\ncommands:\n  status: echo status\n", encoding="utf-8")
    dialog.refresh_preview()
    _wait_preview(qapp, dialog)
    assert dialog.command.currentText() == "status"
    assert dialog._preview_plan.command_name == "status"
    assert not dialog.consent.isChecked()
    dialog.close()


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


def _approved_dialog_planner(path, monkeypatch):
    planner = ActionPlanner(now=lambda: 1.0)
    _accept_project_confirmation(monkeypatch, f"APPLY {project_target_id(path)}")
    return planner


def _accept_project_confirmation(monkeypatch, text):
    def accept_prompt(prompt):
        prompt.setTextValue(text)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QInputDialog, "exec", accept_prompt)


@pytest.mark.parametrize("failure_stage", [None, "recovery", "completion_audit"])
def test_async_recovery_runs_off_ui_thread_and_handles_each_commit_outcome(
    tmp_path, monkeypatch, qapp, pool, failure_stage
):
    path = _project(tmp_path)
    _interrupted(path)
    dialog = NativeProjectActionDialog(
        load_native_project(path), object(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("pause"))
    _wait_preview(qapp, dialog)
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
        assert entered.wait(10)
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
    _wait_preview(qapp, dialog)

    assert thread_ids and all(thread_id != main_thread for thread_id in thread_ids)
    assert all(thread_id == main_thread for thread_id, _message in [*info, *errors])
    assert not dialog._running
    assert dialog._active_worker is None
    assert dialog.action.isEnabled()
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()
    assert not dialog._preview_pending
    assert not dialog._preview_workers
    assert dialog._preview_request is None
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


@pytest.mark.parametrize("reload_failure", ["raises", "invalid_snapshot"])
def test_recovery_reports_completed_when_followup_project_reload_fails(
    tmp_path, monkeypatch, qapp, pool, reload_failure
):
    from dataclasses import replace

    path = _project(tmp_path)
    _interrupted(path)
    dialog = NativeProjectActionDialog(
        load_native_project(path), FakeExecutor(), tmp_path / "audit.jsonl"
    )
    _wait_preview(qapp, dialog)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    warnings, infos = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: infos.append(_args[-1]))
    original_load = viewer_module.load_native_project
    loads = 0

    def fail_followup_load(source):
        nonlocal loads
        loads += 1
        if loads == 1:
            if reload_failure == "raises":
                raise OSError("project disk read failed")
            return replace(original_load(source), valid=False, error="project YAML is invalid")
        return original_load(source)

    monkeypatch.setattr(viewer_module, "load_native_project", fail_followup_load)
    dialog.recover_interrupted_action(async_execution=True)
    _drain(qapp, pool)
    _wait_preview(qapp, dialog)

    assert not pending_project_executions(path)
    assert warnings and "recovery completed, but reloading the project failed" in warnings[0], (
        warnings,
        infos,
        loads,
        dialog._running,
        dialog.snapshot.valid,
    )
    expected_error = (
        "project disk read failed" if reload_failure == "raises" else "project YAML is invalid"
    )
    assert expected_error in warnings[0]
    assert not infos
    assert dialog.snapshot.valid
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
    planner = _approved_dialog_planner(path, monkeypatch)
    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_preview(qapp, dialog)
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
        assert entered.wait(10)
        assert dialog._running
        assert not dialog.action.isEnabled()
        assert not dialog.consent.isEnabled()
        dialog.execute(async_execution=True)
    finally:
        release.set()
        _drain(qapp, pool)
    _wait_preview(qapp, dialog)

    assert worker_threads and all(thread_id != main_thread for thread_id in worker_threads)
    assert len(messages) == 1
    assert messages[0][1] == main_thread
    assert messages[0][0] == ("error" if fail_after_effect else "success")
    assert [event.decision for event in planner.audit] == [
        "planned",
        "consented",
        "executing",
        "stale" if fail_after_effect else "finished",
    ]
    assert not dialog._running
    assert dialog._active_worker is None
    assert read_project_identifier(path) == PROJECT_ID
    if fail_after_effect:
        assert "native response lost" in messages[0][2]
        assert dialog.action.isEnabled()
        assert not dialog.consent.isEnabled()
        assert not dialog.shell_consent.isEnabled()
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

    planner = _approved_dialog_planner(path, monkeypatch)
    dialog = NativeProjectActionDialog(
        load_native_project(path), BlockingExecutor(), tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_preview(qapp, dialog)
    dialog.consent.setChecked(True)
    dialog.show()
    questions = []
    warnings = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: (
            questions.append(_args[2])
            or (QMessageBox.StandardButton.Yes if confirmed else QMessageBox.StandardButton.No)
        ),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

    dialog.execute(async_execution=True)
    try:
        assert entered.wait(5), (
            f"action worker did not reach executor; warnings={warnings!r}, "
            f"preview_pending={dialog._preview_pending}, "
            f"plan={dialog._preview_plan!r}"
        )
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
    _accept_project_confirmation(monkeypatch, f"APPLY {project_target_id(path)}")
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
    if operation == "action":
        dialog.action.setCurrentIndex(dialog.action.findData("start"))
        _wait_preview(qapp, dialog)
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
            dialog.consent.setChecked(True)
            dialog.execute(async_execution=True)
        else:
            dialog.action.setCurrentIndex(dialog.action.findData("pause"))
            dialog.recover_interrupted_action(async_execution=True)

        assert dialog._active_worker is not None
        worker_ref = weakref.ref(dialog._active_worker)
        signals_ref = weakref.ref(dialog._active_worker.signals)
        if timing == "before_start":
            assert not entered.is_set()
        else:
            assert entered.wait(10)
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


@pytest.mark.parametrize("action", ["list", "start"])
def test_corrupt_project_recovery_receipt_disables_preview_without_false_recovery(
    qapp, tmp_path, action
):
    path = _project(tmp_path)
    receipt = path.with_name(".mutaui-project-action-" + "a" * 32 + ".json")
    corrupted = b'{"schema_version":'
    receipt.write_bytes(corrupted)
    dialog = NativeProjectActionDialog(
        load_native_project(path), object(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData(action))
    _wait_preview(qapp, dialog)
    assert dialog._preview_plan is None
    assert not dialog.execute_button.isEnabled()
    assert dialog.recovery_button.isHidden()
    assert not dialog.consent.isEnabled()
    assert not dialog.shell_consent.isEnabled()
    assert "receipt is invalid" in dialog.preview.toPlainText()
    assert receipt.read_bytes() == corrupted


def test_native_identity_changed_after_ui_review_is_rejected_by_service_before_mutation(
    qapp, tmp_path, monkeypatch, pool
):
    path = _project(tmp_path)
    executor = FakeExecutor()
    dialog = NativeProjectActionDialog(
        load_native_project(path),
        executor,
        tmp_path / "audit.jsonl",
        ActionPlanner(now=lambda: 1.0),
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_preview(qapp, dialog)
    dialog.consent.setChecked(True)
    project_lock_path(path).write_text(PROJECT_ID, encoding="ascii")
    warnings = []
    _accept_project_confirmation(monkeypatch, f"APPLY {project_target_id(path)}")
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    dialog.execute(async_execution=True)
    _wait_action(qapp, dialog)
    assert not [call for call in executor.calls if not call[2]]
    assert not dialog._running
    assert len(warnings) == 1 and "no longer matches the reviewed native source" in warnings[0]
    dialog.reject()


def test_wrong_typed_confirmation_releases_project_planner_lease(qapp, tmp_path, monkeypatch):
    path = _project(tmp_path)
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    planner = ActionPlanner(now=lambda: 1.0)
    executor = FakeExecutor()
    dialog = NativeProjectActionDialog(
        load_native_project(path), executor, tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_preview(qapp, dialog)
    dialog.consent.setChecked(True)
    dialog.shell_consent.setChecked(True)
    warnings = []
    _accept_project_confirmation(monkeypatch, "APPLY a different project")
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    dialog.execute()
    assert executor.calls == []
    assert warnings
    assert not dialog._running
    plan = plan_project_action(load_native_project(path), "start")
    assert prepare_action_plan(plan, planner).state == "planned"
