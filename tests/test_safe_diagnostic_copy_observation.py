"""Copied safe diagnostics distinguish observations from inferred defaults."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.ui.controllers import diagnostics_controller as diagnostics

_NOW = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
_CLI = "PRIVATE_BINARY_MARKER"
_SECRET = "PRIVATE_DIAGNOSTIC_MARKER"


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return _NOW.astimezone(tz) if tz is not None else _NOW.replace(tzinfo=None)


def _row(kind):
    endpoint = {"path": _SECRET, "host": _SECRET, "connected": True}
    row = {"identifier": _SECRET, "name": _SECRET, "lastError": _SECRET}
    if kind == "sync":
        row.update(alpha=endpoint, beta=endpoint, status="watching")
    else:
        row.update(source=endpoint, destination=endpoint, status="forwarding")
    return row


def _running(**kwargs):
    values = {
        "binary": _CLI,
        "daemon": True,
        "daemon_state": "running",
        "sync_status": "fresh",
        "forward_status": "fresh",
        "sync_observed_at": _NOW,
        "forward_observed_at": _NOW,
        "command_durations": {"sync list": 0.1, "forward list": 0.1},
    }
    values.update(kwargs)
    return Snapshot(**values)


def _stopped(**kwargs):
    values = {
        "binary": _CLI,
        "daemon": False,
        "daemon_state": "stopped",
        "sync_status": "unavailable",
        "forward_status": "unavailable",
        "error": _SECRET,
        "command_durations": {"sync list": 0.1, "forward list": 0.1},
    }
    values.update(kwargs)
    return Snapshot(**values)


def _copy(monkeypatch, snap, *, received=1000.0, binary=_CLI, language="en", demo=False):
    copied = []
    messages = []
    holder = SimpleNamespace(
        snapshot=snap,
        client=SimpleNamespace(binary=binary),
        demo=demo,
        _last_snapshot_received_monotonic=received,
        application_version="1.2.3",
        add_log=messages.append,
    )
    monkeypatch.setattr(diagnostics, "datetime", _Clock)
    monkeypatch.setattr(diagnostics, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    monkeypatch.setattr(diagnostics, "active_language", lambda: language)
    monkeypatch.setattr(
        diagnostics, "QApplication",
        SimpleNamespace(clipboard=lambda: SimpleNamespace(setText=copied.append)),
    )
    diagnostics.DiagnosticsMixin.copy_diagnostics(holder)
    assert len(copied) == 1
    assert len(messages) == 1
    assert _SECRET not in copied[0] and _CLI not in copied[0]
    return copied[0]


@pytest.mark.parametrize(
    ("snapshot", "received", "binary", "expected_daemon"),
    [
        (Snapshot(), None, "", "Daemon status: CLI not configured"),
        (Snapshot(binary=_CLI), None, _CLI, "Daemon status: unverified"),
        (_stopped(), 1000.0, _CLI, "Daemon status: offline"),
        (_stopped(command_durations={}), 1000.0, _CLI, "Daemon status: unverified"),
        (
            Snapshot(binary=_CLI, daemon_state="unavailable", error=_SECRET),
            1000.0, _CLI, "Daemon status: unverified",
        ),
    ],
)
def test_safe_copy_never_reports_missing_counts_as_current_zero(
    monkeypatch, snapshot, received, binary, expected_daemon
):
    text = _copy(monkeypatch, snapshot, received=received, binary=binary)
    assert expected_daemon in text
    assert "Sync: unknown · Forwarding: unknown" in text
    assert "data state: current" not in text


def test_safe_copy_confirmed_empty_and_partial_kind(monkeypatch):
    empty = _copy(monkeypatch, _running())
    assert "Daemon status: online" in empty
    assert "Sync: 0 (current) · Forwarding: 0 (current)" in empty
    partial = _copy(
        monkeypatch,
        _running(
            sync=[_row("sync")],
            forward=[_row("forward")],
            forward_status="unavailable",
            forward_observed_at=None,
            sessions_stale=True,
        ),
    )
    assert "Sync: 1 (current) · Forwarding: unknown" in partial


def test_safe_copy_last_known_and_incomplete_never_claim_total(monkeypatch):
    text = _copy(
        monkeypatch,
        _running(
            sync_status="stale",
            sync_observed_at=_NOW - timedelta(seconds=61),
            forward_status="incomplete",
            forward=[_row("forward"), _row("forward")],
            forward_incomplete_count=1,
            sessions_stale=True,
        ),
    )
    assert "Sync: 0 (last known)" in text
    assert "Forwarding: 2 known (incomplete; not total)" in text
    stale_partial = _copy(
        monkeypatch,
        _running(
            forward_status="incomplete",
            forward_observed_at=_NOW - timedelta(seconds=61),
        ),
    )
    assert "Forwarding: 0 last known (incomplete; not total)" in stale_partial


def test_safe_copy_rechecks_clock_boundary_and_wrong_cli(monkeypatch):
    boundary = _copy(
        monkeypatch,
        _running(sync_observed_at=_NOW - timedelta(seconds=60)),
        received=940.0,
    )
    assert "Daemon status: online" in boundary
    assert "Sync: 0 (current)" in boundary
    old = _copy(
        monkeypatch,
        _running(sync_observed_at=_NOW - timedelta(seconds=60, microseconds=1)),
        received=939.99,
    )
    assert "Daemon status: last observed online; current status unverified" in old
    assert "Sync: 0 (last known)" in old
    foreign = _copy(monkeypatch, _running(sync=[_row("sync")]), binary="other-fixture-cli")
    assert "Daemon status: unverified" in foreign
    assert "Sync: unknown · Forwarding: unknown" in foreign
    future = _copy(
        monkeypatch,
        _running(sync_observed_at=_NOW + timedelta(seconds=1)),
        received=1001.0,
    )
    assert "Daemon status: unverified" in future
    assert "Sync: unknown" in future
    unprobed = _copy(monkeypatch, _running(command_durations={}))
    assert "Daemon status: unverified" in unprobed
    assert "Sync: 0 (last known) · Forwarding: 0 (last known)" in unprobed


def test_safe_copy_marks_demo_and_localizes_czech(monkeypatch):
    demo = _copy(monkeypatch, _running(), demo=True, binary="", received=None)
    assert "Daemon status: demo (simulated; no live daemon)" in demo
    cs = _copy(monkeypatch, _stopped(), language="cs")
    assert "Stav služby: offline" in cs
    assert "Synchronizace: neznámý · Přesměrování: neznámý" in cs


def test_full_copy_delegation_unchanged():
    called = []
    diagnostics.DiagnosticsMixin.copy_diagnostics(
        SimpleNamespace(copy_full_diagnostics=lambda: called.append("full")), safe=False
    )
    assert called == ["full"]
