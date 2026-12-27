"""Healthy observations require positive evidence, not merely absent confirmed errors."""

from datetime import UTC, datetime, timedelta
from unittest import TestCase

from mutaui.domain.models import SessionIdentity, SessionSnapshot
from mutaui.services.health_tracker import HealthObservation, HealthPolicy, HealthTracker
from mutaui.services.session_doctor import SessionDoctorContext, diagnose_sessions
from mutaui.services.session_health_observer import observe_session_health


def observation(key: int, state: str, *, failed=False, paused=False, scanning=False):
    return HealthObservation(
        session_identifier="synthetic-session",
        observation_key=f"synthetic-{key}",
        observed_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=key),
        state=state,
        confirmed_failure=failed,
        intentional_pause=paused,
        scan_in_progress=scanning,
    )


def fresh_snapshot(state, *, kind="sync", status="watching", conflicts=(), observed_at=None):
    return SessionSnapshot(
        identity=SessionIdentity(kind=kind, identifier="synthetic-session", name="Synthetic"),
        native_config={"status": status},
        alpha_or_source=None,
        beta_or_destination=None,
        state=state,
        conflicts=conflicts,
        problems=(),
        counters={},
        measured_at=observed_at or datetime.now().astimezone(),
    )


def observe_doctor(tracker, session, elapsed):
    stamp = session.measured_at
    report = diagnose_sessions(
        SessionDoctorContext(
            cli_available=True,
            daemon_running=True,
            sync_observed_at=stamp,
            forward_observed_at=stamp,
            sessions=(session,),
        )
    )
    failed = {
        issue.session_identifier
        for issue in report.issues
        if issue.session_identifier and issue.severity == "error" and issue.certainty == "confirmed"
    }
    result = observe_session_health(
        tracker,
        [session],
        failed_sessions=failed,
        sync_observed_at=stamp,
        forward_observed_at=stamp,
        command_durations={},
        now=elapsed,
        prune_missing=report.authoritative,
    )[0]
    return report, result


class HealthObservationTruthfulnessTests(TestCase):
    def test_initial_unverified_states_are_not_healthy(self):
        for state in ("idle", "disconnected", "busy", "error", "unknown", "connecting"):
            with self.subTest(state=state):
                result = HealthTracker().observe(observation(1, state), now=1)
                self.assertIsNone(result.last_success_at)
                self.assertEqual(result.reconnect_count, 0)
                self.assertEqual(result.error_streak, 0)

    def test_unverified_states_end_streak_without_false_reconnect(self):
        for state in ("idle", "disconnected", "busy", "error", "unknown"):
            with self.subTest(state=state):
                tracker = HealthTracker(HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0))
                tracker.observe(observation(1, "active"), now=1)
                for now in (10, 11, 12):
                    tracker.observe(observation(now, "error", failed=True), now=now)
                uncertain = tracker.observe(observation(20, state), now=20)
                self.assertEqual(uncertain.last_success_at, 1)
                self.assertEqual(uncertain.reconnect_count, 0)
                self.assertEqual(uncertain.error_streak, 0)
                self.assertFalse(tracker.recovery_gate(
                    "synthetic-session", action="refresh_status", now=20,
                    preconditions_stable=True,
                ).allowed)
                # A subsequent error starts a new consecutive-failure streak.
                again = tracker.observe(observation(21, "error", failed=True), now=21)
                self.assertEqual(again.error_streak, 1)
                self.assertFalse(tracker.recovery_gate(
                    "synthetic-session", action="refresh_status", now=21,
                    preconditions_stable=True,
                ).allowed)
                recovered = tracker.observe(observation(30, "active"), now=30)
                self.assertEqual(recovered.last_success_at, 30)
                self.assertEqual(recovered.reconnect_count, 1)
                self.assertEqual(recovered.error_streak, 0)
                duplicate = tracker.observe(observation(30, "active"), now=40)
                self.assertEqual(duplicate.reconnect_count, 1)
                self.assertEqual(duplicate.last_success_at, 30)

    def test_genuine_active_recovers_after_unverified_observation(self):
        tracker = HealthTracker()
        tracker.observe(observation(1, "watching"), now=1)
        tracker.observe(observation(2, "error", failed=True), now=2)
        tracker.observe(observation(3, "idle"), now=3)
        recovered = tracker.observe(observation(4, "forwarding"), now=4)
        self.assertEqual(recovered.reconnect_count, 1)
        self.assertEqual(recovered.last_success_at, 4)

    def test_intentional_pause_scan_and_environment_do_not_create_reconnects(self):
        for interruption in ("pause", "scan", "environment"):
            with self.subTest(interruption=interruption):
                tracker = HealthTracker(HealthPolicy(environment_grace_seconds=5))
                tracker.observe(observation(1, "active"), now=1)
                tracker.observe(observation(2, "error", failed=True), now=2)
                tracker.observe(observation(3, "idle"), now=3)
                if interruption == "pause":
                    tracker.observe(observation(4, "paused", paused=True), now=4)
                elif interruption == "scan":
                    tracker.observe(observation(4, "busy", scanning=True), now=4)
                else:
                    tracker.note_environment_event("wake", now=4)
                health = tracker.observe(observation(10, "active"), now=10)
                self.assertEqual(health.reconnect_count, 0)
                self.assertEqual(health.last_success_at, 10)

    def test_connecting_keeps_existing_failure_gate_and_positive_recovery(self):
        tracker = HealthTracker(HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0))
        for now in (1, 2, 3):
            tracker.observe(observation(now, "error", failed=True), now=now)
        connecting = tracker.observe(observation(4, "connecting"), now=4)
        self.assertEqual(connecting.error_streak, 3)
        self.assertIsNone(connecting.last_success_at)
        self.assertFalse(tracker.recovery_gate(
            "synthetic-session", action="refresh_status", now=4, preconditions_stable=True,
        ).allowed)
        recovered = tracker.observe(observation(5, "active"), now=5)
        self.assertEqual(recovered.reconnect_count, 1)
        self.assertEqual(recovered.last_success_at, 5)

    def test_real_doctor_conflict_warning_does_not_confirm_health(self):
        tracker = HealthTracker()
        tracker.observe(observation(1, "active"), now=1)
        tracker.observe(observation(2, "error", failed=True), now=2)
        moment = datetime.now().astimezone() - timedelta(seconds=1)
        report, result = observe_doctor(
            tracker, fresh_snapshot(
                "error", conflicts=({"synthetic": "conflict"},), observed_at=moment
            ), 3
        )
        self.assertTrue(report.authoritative)
        self.assertTrue(any(issue.code == "conflicts" and issue.severity == "warning"
                            for issue in report.issues))
        self.assertFalse(any(issue.severity == "error" and issue.certainty == "confirmed"
                             for issue in report.issues))
        self.assertEqual(result.last_success_at, 1)
        self.assertEqual(result.reconnect_count, 0)
        self.assertEqual(result.error_streak, 0)
        _, recovered = observe_doctor(
            tracker, fresh_snapshot("active", observed_at=moment + timedelta(milliseconds=100)), 4
        )
        self.assertEqual(recovered.reconnect_count, 1)
        self.assertEqual(recovered.last_success_at, 4)

    def test_real_doctor_idle_forward_without_error_is_not_healthy(self):
        tracker = HealthTracker()
        report, result = observe_doctor(
            tracker, fresh_snapshot("idle", kind="forward", status="disconnected"), 1
        )
        self.assertFalse(any(issue.severity == "error" and issue.certainty == "confirmed"
                             for issue in report.issues))
        self.assertIsNone(result.last_success_at)
        self.assertEqual(result.reconnect_count, 0)
