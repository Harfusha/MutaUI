import pytest

from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.services.tray_status import worst_tray_status


def test_error_notification_waits_for_debounce_window():
    gate = SessionNotificationGate(debounce_seconds=10)
    errors = {("sync", "one"): "One"}

    assert gate.update(errors, now=100) == ()
    assert gate.update(errors, now=109.99) == ()
    (event,) = gate.update(errors, now=110)

    assert event.kind == "issue"
    assert event.session_keys == (("sync", "one"),)
    assert event.titles == ("One",)


def test_short_error_flap_is_cleared_without_notification():
    gate = SessionNotificationGate(debounce_seconds=10)

    assert gate.update({("sync", "one"): "One"}, now=1) == ()
    assert gate.update({}, now=5) == ()
    assert gate.update({}, now=20) == ()


def test_matured_errors_are_grouped_into_one_incident_notification():
    gate = SessionNotificationGate(debounce_seconds=10)
    errors = {("sync", "one"): "One", ("forward", "two"): "Two"}

    assert gate.update(errors, now=1) == ()
    (event,) = gate.update(errors, now=11)

    assert event.kind == "issue"
    assert event.session_keys == (("sync", "one"), ("forward", "two"))
    assert event.titles == ("One", "Two")


def test_recovery_is_reported_after_confirmed_incident():
    gate = SessionNotificationGate(debounce_seconds=10)
    errors = {("sync", "one"): "One"}

    assert gate.update(errors, now=1) == ()
    assert gate.update(errors, now=11)[0].kind == "issue"
    (event,) = gate.update({}, now=12)

    assert event.kind == "recovery"
    assert event.session_keys == (("sync", "one"),)


@pytest.mark.parametrize("excluded_field", ["terminated_keys", "paused_keys"])
def test_excluded_session_is_not_reported_as_recovered_even_if_observed_healthy(excluded_field):
    gate = SessionNotificationGate(debounce_seconds=0)
    key = ("sync", "one")
    assert gate.update({key: "One"}, now=1)[0].kind == "issue"

    assert gate.update({}, now=2, healthy_keys={key}, **{excluded_field: {key}}) == ()
    assert gate.update({}, now=3, healthy_keys={key}) == ()


@pytest.mark.parametrize("excluded_field", ["terminated_keys", "paused_keys"])
def test_stale_error_cannot_notify_for_excluded_session(excluded_field):
    gate = SessionNotificationGate(debounce_seconds=0)
    key = ("sync", "one")
    assert gate.update({key: "One"}, now=1, **{excluded_field: {key}}) == ()


def test_recovery_survives_a_scanning_transition():
    gate = SessionNotificationGate(debounce_seconds=0)
    key = ("sync", "one")

    assert gate.update({key: "One"}, now=1)[0].kind == "issue"
    assert gate.update({}, now=2, healthy_keys=set(), pending_keys={key}) == ()
    (event,) = gate.update({}, now=3, healthy_keys={key})

    assert event.kind == "recovery"
    assert event.session_keys == (key,)


def test_recovery_survives_disconnected_state_while_session_is_present():
    gate = SessionNotificationGate(debounce_seconds=0)
    key = ("sync", "one")

    assert gate.update({key: "One"}, now=1)[0].kind == "issue"
    assert gate.update({}, now=2, healthy_keys=set(), pending_keys={key}) == ()
    (event,) = gate.update({}, now=3, healthy_keys={key})

    assert event.kind == "recovery"
    assert event.session_keys == (key,)


def test_notification_throttle_is_per_session_and_retries_after_interval():
    gate = SessionNotificationGate(debounce_seconds=10, throttle_seconds=60)
    errors = {("sync", "one"): "One"}

    assert gate.update(errors, now=1) == ()
    assert gate.update(errors, now=11)[0].kind == "issue"
    assert gate.update({}, now=12)[0].kind == "recovery"
    assert gate.update(errors, now=20) == ()
    assert gate.update(errors, now=30) == ()
    (event,) = gate.update(errors, now=71)
    assert event.kind == "issue"


def test_quiet_period_keeps_matured_incident_pending_until_delivery_allowed():
    gate = SessionNotificationGate(debounce_seconds=10)
    errors = {("sync", "one"): "One"}

    assert gate.update(errors, now=1) == ()
    assert gate.update(errors, now=11, notifications_allowed=False) == ()
    (event,) = gate.update(errors, now=12, notifications_allowed=True)
    assert event.kind == "issue"


def test_tray_status_uses_worst_confirmed_session_state():
    assert (
        worst_tray_status(daemon_online=False, sessions_stale=False, states=["watching"])
        == "offline"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=True, states=["watching"]) == "unknown"
    )
    assert worst_tray_status(daemon_online=True, sessions_stale=False, states=[]) == "idle"
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["watching", "paused"])
        == "paused"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["paused", "error"])
        == "issue"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["watching", "scanning"])
        == "busy"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["watching", "busy"])
        == "busy"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["watching", "active"])
        == "healthy"
    )
    assert (
        worst_tray_status(daemon_online=True, sessions_stale=False, states=["future-state"])
        == "unknown"
    )


def test_recovery_waits_until_notifications_are_allowed():
    gate = SessionNotificationGate(debounce_seconds=0)
    errors = {("sync", "one"): "One"}

    assert gate.update(errors, now=1)[0].kind == "issue"
    assert gate.update({}, now=2, notifications_allowed=False) == ()
    (event,) = gate.update({}, now=3, notifications_allowed=True)
    assert event.kind == "recovery"


@pytest.mark.parametrize(
    "intervals",
    [
        {"debounce_seconds": -1, "throttle_seconds": 0},
        {"debounce_seconds": 0, "throttle_seconds": -1},
    ],
)
def test_notification_gate_rejects_negative_intervals(intervals):
    with pytest.raises(ValueError, match="must not be negative"):
        SessionNotificationGate(**intervals)


def test_recovery_uses_latest_title_for_a_continuing_incident():
    gate = SessionNotificationGate(debounce_seconds=0)
    key = ("sync", "one")

    assert gate.update({key: "Initial"}, now=1)[0].titles == ("Initial",)
    assert gate.update({key: "Updated"}, now=2) == ()
    (event,) = gate.update({}, now=3)
    assert event.kind == "recovery"
    assert event.titles == ("Updated",)


def test_last_notified_cache_evicts_only_old_vanished_sessions():
    gate = SessionNotificationGate(debounce_seconds=0, throttle_seconds=60)
    old, recent, live = ("sync", "old"), ("sync", "recent"), ("sync", "live")

    assert gate.update({old: "Old"}, now=0)[0].kind == "issue"
    assert gate.update({}, now=1)[0].kind == "recovery"
    assert gate.update({recent: "Recent"}, now=100)[0].kind == "issue"
    assert gate.update({}, now=101)[0].kind == "recovery"
    assert gate.update({live: "Live"}, now=399)[0].kind == "issue"

    gate.update({live: "Live"}, now=400)

    assert gate._last_notified == {recent: 100, live: 399}


def test_terminated_session_drops_incident_without_recovery_notification():
    gate = SessionNotificationGate(debounce_seconds=0)
    key, never_notified = ("sync", "terminated"), ("sync", "unseen")

    assert gate.update({key: "Terminated"}, now=1)[0].kind == "issue"
    assert gate.update({}, now=2, terminated_keys={key, never_notified}) == ()

    assert gate._notified == {}
    assert gate.update({}, now=3) == ()
