"""Tests for filtering current snapshots before health observation."""

from datetime import datetime, timedelta

import pytest

from mutaui.domain.models import SessionIdentity, SessionSnapshot
from mutaui.services.health_tracker import HealthObservation, HealthPolicy, HealthTracker
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.services.session_health_observer import observe_session_health


def make_session(
    identifier: str,
    observed_at: datetime,
    *,
    kind: str = "sync",
    stale_reason: str | None = None,
    native_config: dict[str, object] | None = None,
    state: str = "watching",
) -> SessionSnapshot:
    return SessionSnapshot(
        identity=SessionIdentity(kind=kind, identifier=identifier, name=identifier),
        native_config=native_config or {},
        alpha_or_source=None,
        beta_or_destination=None,
        state=state,
        conflicts=(),
        problems=(),
        counters={},
        measured_at=observed_at,
        stale_reason=stale_reason,
    )


def test_only_fresh_sessions_are_observed():
    now = datetime.now().astimezone()
    sessions = [
        make_session("fresh", now),
        make_session("stale", now, stale_reason="stale snapshot"),
        make_session(
            "old-forward",
            now - timedelta(seconds=FRESHNESS_SECONDS + 1),
            kind="forward",
        ),
    ]

    results = observe_session_health(
        HealthTracker(),
        sessions,
        failed_sessions=set(),
        sync_observed_at=now,
        forward_observed_at=now - timedelta(seconds=FRESHNESS_SECONDS + 1),
        command_durations={"sync list": 0.25},
        now=10.0,
    )

    assert [result.session_identifier for result in results] == ["fresh"]
    assert results[0].last_command_duration_seconds == 0.25


def test_missing_and_future_timestamps_are_not_observed():
    now = datetime.now().astimezone()
    session = make_session("forward", now, kind="forward")

    assert (
        observe_session_health(
            HealthTracker(),
            [session],
            failed_sessions=set(),
            sync_observed_at=None,
            forward_observed_at=None,
            command_durations={},
            now=10.0,
        )
        == []
    )
    assert (
        observe_session_health(
            HealthTracker(),
            [session],
            failed_sessions=set(),
            sync_observed_at=None,
            forward_observed_at=now + timedelta(seconds=1),
            command_durations={},
            now=10.0,
        )
        == []
    )


def test_health_observation_preserves_failure_pause_and_scan_signals():
    class RecordingTracker(HealthTracker):
        def __init__(self):
            super().__init__()
            self.observations: list[tuple[HealthObservation, float]] = []

        def observe(self, observation: HealthObservation, *, now: float):
            self.observations.append((observation, now))
            return super().observe(observation, now=now)

    observed_at = datetime.now().astimezone()
    tracker = RecordingTracker()
    session = make_session(
        "sync",
        observed_at,
        native_config={"paused": True, "status": 7},
        state="scanning",
    )

    observe_session_health(
        tracker,
        [session],
        failed_sessions={"sync"},
        sync_observed_at=observed_at,
        forward_observed_at=None,
        command_durations={},
        now=123.0,
    )

    observation, monotonic_now = tracker.observations[0]
    assert observation.confirmed_failure is True
    assert observation.intentional_pause is True
    assert observation.scan_in_progress is True
    assert monotonic_now == 123.0


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("sync", "connecting-beta"),
        ("sync", 4),
        ("forward", "connecting-destination"),
        ("forward", 1),
    ],
)
def test_connecting_observation_does_not_confirm_health_or_reconnect(kind, status):
    tracker = HealthTracker(HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0))
    now = datetime.now().astimezone()

    def observe(native_status, state, elapsed, failed=False):
        at = now - timedelta(seconds=40 - elapsed)
        session = make_session(
            "remote", at, kind=kind, native_config={"status": native_status}, state=state
        )
        return observe_session_health(
            tracker,
            [session],
            failed_sessions={"remote"} if failed else set(),
            sync_observed_at=at,
            forward_observed_at=at,
            command_durations={},
            now=elapsed,
        )[0]

    assert observe(status, "busy", 0).last_success_at is None
    assert (
        observe("watching" if kind == "sync" else "forwarding", "active", 10).last_success_at == 10
    )
    for elapsed in (20, 21, 22):
        failed = observe("disconnected", "error", elapsed, failed=True)
    assert failed.error_streak == 3
    assert tracker.recovery_gate(
        "remote", action="refresh_status", now=22, preconditions_stable=True
    ).allowed

    connecting = observe(status, "busy", 30)
    assert connecting.state == "connecting"
    assert connecting.last_success_at == 10
    assert connecting.reconnect_count == 0
    assert connecting.error_streak == 3
    assert not tracker.recovery_gate(
        "remote", action="refresh_status", now=30, preconditions_stable=True
    ).allowed

    confirmed_retry = observe(status, "error", 35, failed=True)
    assert confirmed_retry.state == "connecting"
    assert confirmed_retry.error_streak == 4
    assert confirmed_retry.last_success_at == 10
    assert not tracker.recovery_gate(
        "remote", action="refresh_status", now=35, preconditions_stable=True
    ).allowed

    recovered = observe("watching" if kind == "sync" else "forwarding", "active", 40)
    assert recovered.last_success_at == 40
    assert recovered.reconnect_count == 1
    assert recovered.error_streak == 0


def test_one_receipt_cannot_cross_the_freshness_boundary_between_rows(monkeypatch):
    from datetime import UTC
    from mutaui.services import session_health_observer as observer

    source = datetime(2026, 12, 27, tzinfo=UTC)
    calls = []

    class Clock:
        @staticmethod
        def now():
            instant = source + timedelta(seconds=FRESHNESS_SECONDS + len(calls))
            calls.append(instant)
            return instant

    monkeypatch.setattr(observer, "datetime", Clock)
    sessions = [
        make_session("one", source),
        make_session("two", source),
        make_session("old-forward", source, kind="forward"),
        make_session("stale", source, stale_reason="stale snapshot"),
    ]
    results = observe_session_health(
        HealthTracker(),
        sessions,
        failed_sessions=set(),
        sync_observed_at=source,
        forward_observed_at=source - timedelta(seconds=1),
        command_durations={},
        now=10.0,
    )
    assert [result.session_identifier for result in results] == ["one", "two"]
    assert len(calls) == 1


def test_wall_clock_is_read_once_for_many_rows_and_not_for_absent_receipts(monkeypatch):
    from datetime import UTC
    from mutaui.services import session_health_observer as observer

    source = datetime(2026, 12, 27, tzinfo=UTC)
    calls = []

    class Clock:
        @staticmethod
        def now():
            calls.append(None)
            return source + timedelta(seconds=10)

    monkeypatch.setattr(observer, "datetime", Clock)
    sessions = [
        make_session(f"{kind}-{index}", source, kind=kind)
        for kind in ("sync", "forward")
        for index in range(128)
    ]
    results = observe_session_health(
        HealthTracker(),
        sessions,
        failed_sessions=set(),
        sync_observed_at=source,
        forward_observed_at=source,
        command_durations={},
        now=42.0,
    )
    assert len(results) == 256
    assert len(calls) == 1
    calls.clear()
    assert observe_session_health(
        HealthTracker(),
        sessions,
        failed_sessions=set(),
        sync_observed_at=None,
        forward_observed_at=None,
        command_durations={},
        now=43.0,
    ) == []
    assert calls == []
