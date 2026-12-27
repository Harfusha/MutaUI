"""Offline regression for live diagnostics observation versus hidden presentation."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.services.health_tracker import HealthPolicy, HealthTracker
from mutaui.ui.controllers.diagnostics_controller import DiagnosticsMixin


class _Widget:
    def __init__(self) -> None:
        self.properties = {"mutauiResolvedTheme": "dark"}
        self.writes: list[tuple[str, object]] = []
        self.html = "previous document"
        self.scroll = 15

    def setProperty(self, key, value):
        self.properties[key] = value
        self.writes.append((key, value))

    def property(self, key):
        return self.properties.get(key)

    def setText(self, value):
        self.writes.append(("text", value))

    def setStyleSheet(self, value):
        self.writes.append(("style", value))

    def window(self):
        return self

    def setHtml(self, value):
        self.html = value
        self.writes.append(("html", value))

    def setMinimumHeight(self, value):
        self.writes.append(("min", value))

    def setMaximumHeight(self, value):
        self.writes.append(("max", value))

    def setVisible(self, value):
        self.writes.append(("visible", value))

    def verticalScrollBar(self):
        return self

    def value(self):
        return self.scroll

    def setValue(self, value):
        self.scroll = value
        self.writes.append(("scroll", value))


class _Troubleshooter:
    def __init__(self, visible=True):
        self.visible = visible
        self.reports = []

    def isVisible(self):
        return self.visible

    def update_diagnosis(self, sessions, report):
        self.reports.append((tuple(sessions), report))


class _Host:
    def __init__(self, *, auto_safe=False, visible=True):
        self.demo = False
        self.health_tracker = HealthTracker(
            HealthPolicy(
                mode="auto_safe" if auto_safe else "monitor_only",
                failure_elapsed_seconds=0,
            )
        )
        self._doctor_observation_key = None
        self._doctor_previous_issue_count = None
        self._doctor_current_issue_count = None
        self._active_troubleshooter = _Troubleshooter(visible)
        self.pending_poll = False
        self.pending_action = False
        self._pending_autosafe_sessions = ()
        self.refreshes = []
        self.diag_summary = _Widget()
        self.diagnostics_summary_view = _Widget()
        self.diagnostics_view = _Widget()
        self.diag_problem_count = _Widget()

    def refresh(self, *, force):
        self.refreshes.append(force)

    @property
    def widgets(self):
        return (
            self.diag_summary, self.diagnostics_summary_view,
            self.diagnostics_view, self.diag_problem_count,
        )


def _snapshot(observed_at, *, error=True, stale=False, count=1):
    return Snapshot(
        binary="synthetic-mutagen",
        daemon=True,
        sync=[{
            "identifier": f"synthetic-{index}",
            "name": f"Workspace <{index}>",
            "status": 6,
            **({"lastError": "synthetic failure"} if error else {}),
        } for index in range(count)],
        forward=[],
        sync_observed_at=observed_at,
        forward_observed_at=observed_at,
        sessions_stale=stale,
        sync_status="stale" if stale else "fresh",
        forward_status="fresh",
        version="0.18.1",
    )


def test_hidden_diagnostics_keeps_real_observation_and_autosafe_without_rendering():
    host = _Host(auto_safe=True)
    now = datetime.now(UTC)
    for seconds in (3, 2, 1):
        snap = _snapshot(now - timedelta(seconds=seconds))
        DiagnosticsMixin.update_diagnostics(host, snap, render=False)
    assert all(not widget.writes for widget in host.widgets)
    assert all(widget.html == "previous document" for widget in host.widgets)
    assert host._doctor_observation_key == (snap.sync_observed_at, snap.forward_observed_at)
    assert host._doctor_previous_issue_count == host._doctor_current_issue_count == 1
    assert host._safe_problem_codes == ("session_error",)
    assert len(host._active_troubleshooter.reports) == 3
    assert all(report.authoritative for _, report in host._active_troubleshooter.reports)
    assert host.refreshes == [True]
    assert len(host._pending_autosafe_sessions) == 1
    assert host._pending_autosafe_sessions[0].session_identifier == "synthetic-0"

    # Existing page-entry call renders the current observation immediately,
    # without consuming another attempt for the same observation.
    DiagnosticsMixin.update_diagnostics(host, snap)
    assert host.refreshes == [True]
    assert [key for key, _ in host.diagnostics_view.writes].count("html") == 1
    assert [key for key, _ in host.diagnostics_summary_view.writes].count("html") == 1
    assert "Workspace &lt;0&gt;" in host.diagnostics_summary_view.html
    assert host.diagnostics_view.scroll == 15


def test_hidden_stale_observation_does_not_restore_authority_or_render():
    host = _Host(visible=False)
    now = datetime.now(UTC)
    first = _snapshot(now - timedelta(seconds=2))
    DiagnosticsMixin.update_diagnostics(host, first)
    previous = tuple(widget.writes[:] for widget in host.widgets)
    previous_html = host.diagnostics_view.html
    stale = _snapshot(now - timedelta(seconds=1), stale=True)
    DiagnosticsMixin.update_diagnostics(host, stale, render=False)
    assert tuple(widget.writes for widget in host.widgets) == previous
    assert host.diagnostics_view.html == previous_html
    assert host._doctor_observation_key == (first.sync_observed_at, first.forward_observed_at)
    assert host._safe_problem_codes
    assert not host._active_troubleshooter.reports
    assert not host.refreshes
    # Current page opening must show the latest stale status, not the previous
    # verified report or a fabricated empty list.
    DiagnosticsMixin.update_diagnostics(host, stale)
    assert host.diagnostics_view.html != previous_html


def test_hidden_then_visible_fresh_recovery_uses_current_report_not_cached_html():
    host = _Host()
    now = datetime.now(UTC)
    first = _snapshot(now - timedelta(seconds=2))
    DiagnosticsMixin.update_diagnostics(host, first)
    assert "Workspace &lt;0&gt;" in host.diagnostics_summary_view.html
    recovered = _snapshot(now - timedelta(seconds=1), error=False, count=0)
    DiagnosticsMixin.update_diagnostics(host, recovered, render=False)
    assert host._doctor_previous_issue_count == 1
    assert host._doctor_current_issue_count == 0
    assert host._safe_problem_codes == ()
    assert "Workspace &lt;0&gt;" in host.diagnostics_summary_view.html
    assert host._active_troubleshooter.reports[-1][1].issue_count == 0
    DiagnosticsMixin.update_diagnostics(host, recovered)
    assert not host.diagnostics_summary_view.html
    assert "Workspace &lt;0&gt;" not in host.diagnostics_view.html
