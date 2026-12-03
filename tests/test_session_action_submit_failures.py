"""Worker-start failure recovery for session mutation submissions."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

import app as app_module
from mutaui.services.action_planner import ActionRequest
from mutaui.services.replacement_journal import ReplacementRecoveryRecord
from mutaui.ui.controllers import diagnostics_controller


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)
    instance = app_module.MainWindow(demo=True)
    yield instance
    instance.timer.stop()
    instance.metric_timer.stop()
    instance.tail_timer.stop()
    instance._allow_exit = True
    instance.close()
    instance.history.close()


class FailingPool:
    calls = 0

    def start(self, _work):
        self.calls += 1
        raise RuntimeError("pool start failed")


@pytest.mark.parametrize("route", ["sync replacement", "forward replacement", "bulk action"])
def test_mutation_submit_start_failure_resets_busy_state_and_cancels_plan(
    window, monkeypatch, route
):
    cancelled = []
    errors = []
    window.client.action_planner = SimpleNamespace(cancel=cancelled.append)
    window.pool = FailingPool()
    window.pending_action = True
    monkeypatch.setattr(window, "report_error", errors.append)
    plan_id = "replacement-plan" if route.endswith("replacement") else None

    window._submit_mutating_action(
        lambda: None,
        lambda _result: pytest.fail("worker result must not run"),
        lambda _error: pytest.fail("worker error callback must not run"),
        lambda: pytest.fail("worker done callback must not run"),
        plan_id=plan_id,
    )

    assert window.pending_action is False
    assert cancelled == ([plan_id] if plan_id else [])
    assert errors == ["pool start failed"]
    assert not window.workers
    assert not window._worker_callbacks


@pytest.mark.parametrize("during_shutdown", [False, True])
def test_plan_cancel_failure_still_clears_busy_state_and_reports_original_failure(
    window, monkeypatch, during_shutdown
):
    errors = []

    def fail_cancel(_plan_id):
        raise RuntimeError("plan cancellation failed")

    window.client.action_planner = SimpleNamespace(cancel=fail_cancel)
    pool = FailingPool()
    window.pool = pool
    window._shutdown_pending = during_shutdown
    window.pending_action = True
    monkeypatch.setattr(window, "report_error", errors.append)

    window._submit_mutating_action(
        lambda: None,
        lambda _result: pytest.fail("worker result must not run"),
        lambda _error: pytest.fail("worker error callback must not run"),
        lambda: pytest.fail("worker done callback must not run"),
        plan_id="stale-plan",
    )

    assert pool.calls == (0 if during_shutdown else 1)
    assert window.pending_action is False
    assert errors == [
        "plan cancellation failed",
        "Application is closing; action was not submitted."
        if during_shutdown
        else "pool start failed",
    ]
    assert not window.workers
    assert not window._worker_callbacks
    window._shutdown_pending = False


def test_bulk_action_does_not_prompt_or_submit_while_an_action_is_pending(window, monkeypatch):
    window.demo = False
    window.pending_action = True
    pool = FailingPool()
    window.pool = pool
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: pytest.fail("pending action must block a second confirmation"),
    )

    window.bulk_action("sync", "terminate")

    assert pool.calls == 0
    assert window.pending_action is True
    assert not window.workers
    assert not window._worker_callbacks
    window.pending_action = False


def test_shutdown_refuses_mutation_before_real_submit_and_cancels_consented_plan(
    window, monkeypatch
):
    planner = window.client.action_planner
    prepared = planner.prepare(
        ActionRequest(
            action="sync_pause",
            target_ids=("sync-shutdown-target",),
            argv=("sync", "pause", "sync-shutdown-target"),
            preflight_fingerprint="current-fingerprint",
            capabilities=("sync_pause",),
        )
    )
    planner.consent(
        prepared.plan_id,
        consent=True,
        current_preflight_fingerprint="current-fingerprint",
    )
    errors = []
    monkeypatch.setattr(window, "report_error", errors.append)
    pool = FailingPool()
    window.pool = pool
    window._shutdown_pending = True
    window.pending_action = True

    window._submit_mutating_action(
        lambda: pytest.fail("shutdown must not queue work"),
        lambda _result: pytest.fail("worker result must not run"),
        lambda _error: pytest.fail("worker error callback must not run"),
        lambda: pytest.fail("worker done callback must not run"),
        plan_id=prepared.plan_id,
    )

    assert pool.calls == 0
    assert planner.audit[-1].decision == "cancelled"
    assert planner.audit[-1].reason == "plan cancelled"
    assert window.pending_action is False
    assert not window.workers
    assert not window._worker_callbacks
    assert errors == ["Application is closing; action was not submitted."]
    window._shutdown_pending = False


def test_shutdown_refuses_replacement_help_before_real_submit(window, monkeypatch):
    errors = []
    pool = FailingPool()
    window.pool = pool
    window._shutdown_pending = True
    window.pending_action = False
    monkeypatch.setattr(window, "report_error", errors.append)

    window._request_replacement_help("sync", "sync-target")

    assert pool.calls == 0
    assert window.pending_action is False
    assert not window.workers
    assert not window._worker_callbacks
    assert errors == ["Application is closing; action was not submitted."]
    window._shutdown_pending = False


def test_replacement_help_pool_start_failure_resets_busy_state(window):
    window.pool = FailingPool()
    window.pending_action = False

    with pytest.raises(RuntimeError, match="pool start failed"):
        window._request_replacement_help("sync", "sync-target")

    assert window.pending_action is False
    assert not window.workers
    assert not window._worker_callbacks


def test_command_preflight_refuses_submission_during_shutdown(window, monkeypatch):
    errors = []
    pool = FailingPool()
    window.pool = pool
    window._shutdown_pending = True
    monkeypatch.setattr(window, "report_error", errors.append)

    window._prepare_command(
        "sync",
        "create",
        target="",
        options=[],
        register_before=False,
        backup_choice=None,
        client=window.client,
        context_current=lambda: True,
    )

    assert pool.calls == 0
    assert window.pending_action is False
    assert getattr(window, "_command_preparation_token", None) is None
    assert errors == ["Application is closing; action was not submitted."]
    window._shutdown_pending = False


def _recovery_record():
    return ReplacementRecoveryRecord(
        transaction_id="transaction-shutdown",
        session_identifier="sync-shutdown-target",
        kind="sync",
        phase="created",
        operation_phase="creating",
        source_sha256="a" * 64,
        old_create_arguments=("sync", "create", "/old-a", "/old-b"),
        new_create_arguments=("sync", "create", "/new-a", "/new-b"),
        old_configuration={},
        new_configuration={},
        previous_paused=False,
        new_identifier="sync-new-target",
    )


def test_recovery_rechecks_shutdown_after_confirmation(window, monkeypatch, tmp_path):
    errors = []
    pool = FailingPool()
    window.pool = pool
    window.demo = False
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        diagnostics_controller,
        "settings_path",
        lambda: tmp_path / "settings.json",
    )

    def confirm_then_begin_shutdown(*_args):
        window._shutdown_pending = True
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm_then_begin_shutdown)
    window.recover_interrupted_replacement(_recovery_record())

    assert pool.calls == 0
    assert window.pending_action is False
    assert not window.workers
    assert errors == ["Application is closing; action was not submitted."]
    window._shutdown_pending = False


def test_recovery_pool_start_failure_clears_busy_state(window, monkeypatch, tmp_path):
    errors = []
    window.pool = FailingPool()
    window.demo = False
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(
        diagnostics_controller,
        "settings_path",
        lambda: tmp_path / "settings.json",
    )

    window.recover_interrupted_replacement(_recovery_record())

    assert window.pending_action is False
    assert not window.workers
    assert not window._worker_callbacks
    assert errors == ["pool start failed"]


def test_recovery_inventory_shutdown_does_not_set_pending_flag(window):
    pool = FailingPool()
    window.pool = pool
    window.demo = False
    window._shutdown_pending = True
    window._replacement_recovery_pending = False

    window.refresh_replacement_recovery(review=True)

    assert pool.calls == 0
    assert window._replacement_recovery_pending is False
    assert not window.workers
    window._shutdown_pending = False
