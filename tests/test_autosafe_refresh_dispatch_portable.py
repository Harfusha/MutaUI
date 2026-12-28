"""Execute exact read-owner/health callbacks without Qt or a native Mutagen process."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys
import time
from threading import Event
from types import SimpleNamespace
from typing import Any, Literal

import pytest

from mutaui.adapters.mutagen_client import Snapshot, classify
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services.health_tracker import HealthObservation, HealthPolicy, HealthTracker
from mutaui.services.session_doctor import FRESHNESS_SECONDS, SessionDoctorContext, diagnose_sessions
from mutaui.services.session_health_observer import observe_session_health


_CONTROLLERS = Path(__file__).resolve().parents[1] / "src/mutaui/ui/controllers"


def _method(path, class_name, name):
    tree = ast.parse((_CONTROLLERS / path).read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    return next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)


def _compile(node, namespace):
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future, node], type_ignores=[])),
              "<actual controller source>", "exec"), namespace)
    return namespace[node.name]


def _snapshot_application():
    # Keep the actual generation check, stale-row projection, diagnostics call,
    # recovery settlement (when present) and receipt return. Skip only unrelated
    # Qt painting/presentation between diagnostics and the end of the function.
    node = _method("snapshot_controller.py", "SnapshotLifecycleMixin", "apply_snapshot")
    boundary = next(i for i, statement in enumerate(node.body)
                    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
                    and isinstance(statement.value.func, ast.Attribute)
                    and statement.value.func.attr == "observe")
    tail = [statement for statement in node.body[boundary:]
            if isinstance(statement, ast.Return)
            or (isinstance(statement, ast.If) and isinstance(statement.test, ast.Name)
                and statement.test.id == "pending_autosafe")]
    node.body = node.body[:boundary] + tail
    return _compile(node, dict(globals()))


def _snapshot(*, binary="synthetic-a", status="watching", forward_status="fresh",
              stale=False, duplicate=False, missing=False, future=False):
    stamp = datetime.now(UTC) + (timedelta(minutes=2) if future else timedelta())
    row = {
        "identifier": "synthetic-session", "name": "Synthetic", "status": status,
        "alpha": {"protocol": "local", "path": "/synthetic/a", "connected": True},
        "beta": {"protocol": "local", "path": "/synthetic/b", "connected": True},
    }
    forward_rows = [{"identifier": "synthetic-session", "status": "forwarding"}] if duplicate else []
    return Snapshot(
        binary=binary, daemon=True, daemon_state="running",
        sync=[] if missing else [row], forward=forward_rows, sync_status="fresh",
        forward_status=forward_status, sessions_stale=stale,
        sync_observed_at=stamp, forward_observed_at=stamp if forward_status == "fresh" else None,
    )


def _reserve(*, start=None):
    tracker = HealthTracker(HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0))
    now = time.monotonic() if start is None else start
    for i in range(3):
        tracker.observe(HealthObservation("synthetic-session", str(i), datetime.now(UTC),
                                           "error", True), now=now-3+i)
    ticket = tracker.begin_recovery_attempt("synthetic-session", action="refresh_status", now=now)
    return tracker, ticket


def _attempts(tracker):
    state = tracker._states.get("synthetic-session")
    return [] if state is None else [succeeded for _, succeeded in state.attempts]


class _Host:
    refresh = _compile(_method("snapshot_controller.py", "SnapshotLifecycleMixin", "refresh"),
                       dict(globals(), MutagenClient=lambda binary, **_kw: SimpleNamespace(binary=binary)))
    apply_snapshot = _snapshot_application()
    update_diagnostics = _compile(
        _method("diagnostics_controller.py", "DiagnosticsMixin", "update_diagnostics"),
        dict(globals(), active_language=lambda: "en", translate_text=lambda text, *_: text),
    )

    def __init__(self):
        self.demo = False
        self.client = SimpleNamespace(binary="synthetic-a")
        self.snapshot = _snapshot()
        self.pending_poll = self.pending_action = False
        self._refresh_again = False
        self._snapshot_poll_owner = None
        self._refresh_generation = 0
        self._refresh_cancel_event = Event()
        self._shutdown_pending = False
        self._version_cache = ("", 0.0, "")
        self.poll_backoff = SimpleNamespace(can_retry=lambda force: True)
        self._last_snapshot_received_monotonic = None
        self._doctor_observation_key = None
        self._doctor_previous_issue_count = None
        self._doctor_current_issue_count = None
        self.diagnostics_view = object()
        self.pages = SimpleNamespace(currentIndex=lambda: 0)
        self.health_tracker, self.ticket = _reserve()
        self._pending_autosafe_sessions = (self.ticket,)
        self.callbacks = []
        self.errors = []

    def submit(self, work, on_result=None, on_error=None, on_done=None):
        self.callbacks.append((on_result, on_error, on_done))

    def report_refresh_error(self, message):
        self.errors.append(message)

    def _complete_pending_launch_requests(self):
        pass


def _deliver(host, snap):
    success, _, done = host.callbacks[-1]
    success(snap)
    done()


@pytest.mark.parametrize("status", ["watching", "scanning", "connecting-alpha"])
def test_same_owned_complete_active_or_busy_read_preserves_existing_success(status):
    host = _Host()
    host.refresh(force=True)
    _deliver(host, _snapshot(status=status))
    assert _attempts(host.health_tracker) == [True]
    assert len(host.callbacks) == 1


@pytest.mark.parametrize("kwargs", [
    {"forward_status": "unavailable", "stale": True},
    {"forward_status": "incomplete", "stale": True},
    {"stale": True},
    {"future": True},
    {"duplicate": True},
    {"status": "disconnected"},
    {"status": "halted-on-root-emptied"},
])
def test_partial_stale_future_ambiguous_or_nonqualifying_read_is_not_success(kwargs):
    host = _Host()
    host.refresh(force=True)
    _deliver(host, _snapshot(**kwargs))
    assert _attempts(host.health_tracker) == [False]
    assert len(host.callbacks) == 1


def test_replaced_refresh_generation_cannot_give_attempt_to_successor():
    host = _Host()
    host.refresh(force=True)
    old_success, _, old_done = host.callbacks[0]
    host.refresh(force=True)
    old_success(_snapshot())
    old_done()
    assert len(host.callbacks) == 2
    _deliver(host, _snapshot())
    assert _attempts(host.health_tracker) == [False]


def test_changed_cli_poll_cannot_inherit_attempt():
    host = _Host()
    host.refresh(force=True)
    old_success, _, old_done = host.callbacks[0]
    host.client = SimpleNamespace(binary="synthetic-b")
    old_success(_snapshot())
    old_done()
    assert len(host.callbacks) == 2
    _deliver(host, _snapshot(binary="synthetic-b"))
    assert _attempts(host.health_tracker) == [False]


def test_same_binary_replaced_client_cannot_adopt_old_attempt():
    host = _Host()
    host.refresh(force=True)
    host.client = SimpleNamespace(binary="synthetic-a")
    _deliver(host, _snapshot())
    assert _attempts(host.health_tracker) == [False]


def test_replacement_tracker_cannot_adopt_original_ticket():
    host = _Host()
    original = host.health_tracker
    host.refresh(force=True)
    host.health_tracker, _ = _reserve(start=host.ticket.started_at)
    _deliver(host, _snapshot())
    assert _attempts(original) == [False]
    assert _attempts(host.health_tracker) == [False]


def test_unsent_refresh_attempt_is_not_replayed_by_later_poll():
    host = _Host()
    host._shutdown_pending = True
    host.refresh(force=True)
    assert host.callbacks == []
    host._shutdown_pending = False
    host.refresh(force=True)
    _deliver(host, _snapshot())
    assert _attempts(host.health_tracker) == [False]
    assert len(host.callbacks) == 1


def test_error_then_duplicate_success_cannot_reclassify_attempt():
    host = _Host()
    host.refresh(force=True)
    success, error, done = host.callbacks[0]
    error("synthetic list failure")
    success(_snapshot())
    done()
    assert _attempts(host.health_tracker) == [False]
    assert host.errors == ["synthetic list failure"]


def test_unowned_snapshot_application_cannot_consume_staged_attempt():
    host = _Host()
    host.apply_snapshot(_snapshot())
    assert _attempts(host.health_tracker) == [False]
    host.refresh(force=True)
    _deliver(host, _snapshot())
    assert _attempts(host.health_tracker) == [True]
