"""Offline recovery status checks require the latest confirmed native observation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.services.health_tracker import HealthObservation, HealthPolicy, HealthTracker
from mutaui.ui.controllers import diagnostics_controller as diagnostics


class _View:
    def __init__(self):
        self.html = ""

    def window(self):
        return self

    def property(self, _key):
        return "dark"

    def verticalScrollBar(self):
        return self

    def value(self):
        return 0

    def setValue(self, _value):
        pass

    def setMinimumHeight(self, _height):
        pass

    def setMaximumHeight(self, _height):
        pass

    def setVisible(self, _visible):
        pass

    def setHtml(self, html):
        self.html = html


class _Harness:
    def __init__(self, mode="auto_safe"):
        self.health_tracker = HealthTracker(
            HealthPolicy(mode=mode, failure_elapsed_seconds=0)
        )
        self.demo = False
        self.diag_summary = _View()
        self.diagnostics_view = _View()
        self.diagnostics_summary_view = _View()
        self._doctor_observation_key = None
        self._doctor_previous_issue_count = None
        self._doctor_current_issue_count = None
        self.pending_poll = True
        self.pending_action = False
        self._pending_autosafe_sessions = ()
        self.refreshes = []

    def refresh(self, *, force):
        self.refreshes.append(force)


def _row(*, state="failure"):
    row = {
        "identifier": "synthetic-session", "name": "Synthetic",
        "status": "watching", "alpha": {"protocol": "ssh", "connected": True},
        "beta": {"connected": True},
    }
    if state == "failure":
        row["lastError"] = "synthetic failure"
    elif state == "suspected-active":
        row["alpha"]["connected"] = False
    elif state == "connecting":
        row["status"] = "connecting-alpha"
    elif state == "paused":
        row["paused"] = True
    return row


class CurrentHealthAuthorityTests(TestCase):
    def setUp(self):
        self.base = datetime.now(UTC) - timedelta(seconds=30)

    def update(self, harness, elapsed, *, state="failure", source=None, forward=None,
               stale=False):
        stamp = self.base + timedelta(seconds=elapsed)
        snap = Snapshot(
            binary="synthetic-cli", daemon=True, sync=[_row(state=state)],
            sync_observed_at=stamp if source is None else source,
            forward_observed_at=stamp if forward is None else forward,
            sessions_stale=stale,
        )
        with patch.multiple(
            diagnostics,
            time=SimpleNamespace(monotonic=lambda: float(elapsed)),
            active_language=lambda: "en",
            translate_text=lambda text, _language: text,
            set_localized_text=lambda *_args, **_kwargs: None,
            theme_color=lambda color, _theme: color,
        ):
            diagnostics.DiagnosticsMixin.update_diagnostics(harness, snap)

    def seed_failures(self, harness):
        self.update(harness, 0, state="healthy")
        for elapsed in (1, 2, 3):
            self.update(harness, elapsed)
        self.assertEqual(harness.refreshes, [])
        self.assertEqual(harness._pending_autosafe_sessions, ())
        harness.pending_poll = False

    def gate(self, harness, elapsed):
        return harness.health_tracker.recovery_gate(
            "synthetic-session", action="refresh_status", now=elapsed,
            preconditions_stable=True,
        )

    def test_cached_stale_row_cannot_spend_attempt_or_poll(self):
        harness = _Harness()
        self.seed_failures(harness)
        old = self.base - timedelta(seconds=90)
        self.update(harness, 4, source=old, forward=old, stale=True)
        self.assertEqual(harness.refreshes, [])
        self.assertEqual(harness._pending_autosafe_sessions, ())
        self.assertFalse(self.gate(harness, 4).allowed)
        self.assertEqual(self.gate(harness, 4).attempts_in_window, 0)

    def test_same_native_key_loses_authority_when_other_list_is_stale(self):
        harness = _Harness()
        self.seed_failures(harness)
        self.update(harness, 4, source=self.base + timedelta(seconds=3),
                    forward=self.base - timedelta(seconds=90))
        self.assertEqual(harness.refreshes, [])
        self.assertEqual(harness._pending_autosafe_sessions, ())
        gate = self.gate(harness, 4)
        self.assertFalse(gate.allowed)
        self.assertEqual(gate.attempts_in_window, 0)

    def test_fresh_failure_uses_existing_poll_and_attempt_budget(self):
        harness = _Harness()
        self.seed_failures(harness)
        harness.pending_action = True
        self.update(harness, 4)
        self.assertEqual(harness.refreshes, [])
        harness.pending_action = False
        self.update(harness, 5)
        self.assertEqual(harness.refreshes, [True])
        self.assertEqual(len(harness._pending_autosafe_sessions), 1)
        self.assertEqual(harness._pending_autosafe_sessions[0].session_identifier,
                         "synthetic-session")
        self.update(harness, 6)
        self.assertEqual(harness.refreshes, [True])
        self.assertEqual(self.gate(harness, 6).attempts_in_window, 1)

    def test_suspected_active_endpoint_error_cannot_stamp_recovery(self):
        harness = _Harness()
        self.seed_failures(harness)
        self.update(harness, 4, state="suspected-active",
                    forward=self.base - timedelta(seconds=90))
        self.assertEqual(harness.refreshes, [])
        self.assertIn("reconnects=0; last healthy observation age=4s",
                      harness.diagnostics_view.html)
        self.update(harness, 5, state="healthy")
        self.assertIn("reconnects=1; last healthy observation age=0s",
                      harness.diagnostics_view.html)
        self.assertEqual(harness.refreshes, [])

    def test_uncertain_assisted_duplicate_no_longer_recommends(self):
        harness = _Harness("assisted")
        self.seed_failures(harness)
        self.assertIn("Assisted recommendation is ready", harness.diagnostics_view.html)
        self.update(harness, 4, source=self.base + timedelta(seconds=3),
                    forward=self.base - timedelta(seconds=90))
        self.assertNotIn("Assisted recommendation is ready", harness.diagnostics_view.html)
        self.assertIn("confirmed error streak=3", harness.diagnostics_view.html)
        self.assertEqual(harness.refreshes, [])

    def test_future_native_timestamp_cannot_spend_attempt(self):
        harness = _Harness()
        self.seed_failures(harness)
        future = datetime.now(UTC) + timedelta(seconds=60)
        self.update(harness, 4, source=future, forward=future)
        self.assertEqual(harness.refreshes, [])
        self.assertEqual(harness._pending_autosafe_sessions, ())
        self.assertFalse(self.gate(harness, 4).allowed)
        self.assertEqual(self.gate(harness, 4).attempts_in_window, 0)

    def test_connecting_and_pause_preserve_deliberate_no_retry(self):
        for state in ("connecting", "paused"):
            with self.subTest(state=state):
                harness = _Harness()
                self.seed_failures(harness)
                self.update(harness, 4, state=state)
                self.assertEqual(harness.refreshes, [])
                self.assertEqual(harness._pending_autosafe_sessions, ())

    def test_tracker_same_key_certainty_is_current_but_count_is_idempotent(self):
        tracker = HealthTracker(HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0))
        observation = HealthObservation(
            "synthetic-session", "first", self.base, "error", True
        )
        for elapsed in (1, 2, 3):
            observation = replace(observation, observation_key=str(elapsed))
            result = tracker.observe(observation, now=elapsed)
        self.assertEqual(result.error_streak, 3)
        uncertain = tracker.observe(replace(observation, confirmed_failure=False), now=4)
        self.assertEqual(uncertain.error_streak, 3)
        self.assertIsNone(uncertain.last_success_at)
        self.assertFalse(tracker.recovery_gate(
            "synthetic-session", action="refresh_status", now=4, preconditions_stable=True
        ).allowed)
        confirmed = tracker.observe(observation, now=5)
        self.assertEqual(confirmed.error_streak, 3)
        self.assertTrue(tracker.recovery_gate(
            "synthetic-session", action="refresh_status", now=5, preconditions_stable=True
        ).allowed)
