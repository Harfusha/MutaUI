"""Daemon and incident notifications belong to an observed CLI owner."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.ui import session_alerts


def _window():
    logs, notifications, tray_reads = [], [], []
    window = SimpleNamespace(
        client=SimpleNamespace(binary="synthetic-a"),
        previous_daemon=None,
        previous_states=None,
        conf={"alerts": True, "session_prefs": {}},
        tray=SimpleNamespace(
            isVisible=lambda: True, showMessage=lambda *args: notifications.append(args)
        ),
        session_notification_gate=SessionNotificationGate(debounce_seconds=0, throttle_seconds=60),
        add_log=logs.append,
        update_tray_status=lambda *args: tray_reads.append(args),
    )
    return window, logs, notifications, tray_reads


def _snapshot(window, state, *, daemon=None, sync=()):
    return SimpleNamespace(
        binary=window.client.binary,
        daemon=state == "running" if daemon is None else daemon,
        daemon_state=state,
        sync=list(sync),
        forward=[],
        sync_status="fresh" if state == "running" else "unavailable",
        forward_status="fresh" if state == "running" else "unavailable",
    )


def _observe(window, state, *, now=0, daemon=None, sync=()):
    with patch.object(session_alerts.time, "monotonic", return_value=now):
        session_alerts.check_alerts(
            window,
            _snapshot(window, state, daemon=daemon, sync=sync),
            classify_session=lambda session, _kind: (session["state"], None),
            quiet_hours=lambda *_args, **_kwargs: False,
        )


def _session(state):
    return {"identifier": "shared-id", "name": "Synthetic session", "state": state}


def test_unavailable_daemon_is_not_a_definite_down_or_recovered_edge():
    window, logs, notifications, _ = _window()
    _observe(window, "running")
    _observe(window, "unavailable", now=1)
    assert window.previous_daemon is True
    _observe(window, "checking", now=2)
    _observe(window, "running", now=3)
    assert window.previous_daemon is True
    assert logs == []
    assert notifications == []


def test_confirmed_stopped_and_running_keep_the_existing_log_edges():
    window, logs, _, _ = _window()
    _observe(window, "running")
    _observe(window, "stopped", now=1)
    assert window.previous_daemon is False
    _observe(window, "unavailable", now=2)
    assert window.previous_daemon is False
    _observe(window, "running", now=3)
    assert logs == ["WARNING: Daemon is not responding", "Daemon is responding again"]


def test_first_unverified_observation_does_not_invent_started_or_stopped_transition():
    for state in ("checking", "unavailable", "unconfigured"):
        for next_state in ("running", "stopped"):
            window, logs, _, _ = _window()
            _observe(window, state)
            assert window.previous_daemon is None
            _observe(window, next_state, now=1)
            assert logs == []
            assert window.previous_daemon is (next_state == "running")


def test_unknown_daemon_keeps_confirmed_incident_and_requires_fresh_recovery():
    window, logs, notifications, tray_reads = _window()
    _observe(window, "running", sync=[_session("error")])
    assert len(notifications) == 1
    _observe(window, "unavailable", now=1)
    assert window.previous_daemon is True
    assert window.previous_states[("sync", "shared-id")] == "error"
    assert tray_reads[-1][1] == {}
    assert len(notifications) == 1
    _observe(window, "running", now=2, sync=[_session("active")])
    assert len(notifications) == 2
    assert "recovered" in logs[-1]
    assert not any("Daemon is responding again" == entry for entry in logs)
    assert not any("Daemon is not responding" in entry for entry in logs)


def test_current_owner_change_drops_old_incident_without_cross_owner_recovery():
    window, logs, notifications, _ = _window()
    _observe(window, "running", sync=[_session("error")])
    assert len(notifications) == 1
    gate = window.session_notification_gate
    window.client = SimpleNamespace(binary="synthetic-b")
    _observe(window, "unavailable", now=1)
    assert window.previous_daemon is None
    assert window.previous_states is None
    assert not gate._notified and not gate._pending and not gate._last_notified
    assert window._last_notification_session_keys == ()
    assert window._last_notification_scope is None
    _observe(window, "running", now=2, sync=[_session("active")])
    assert len(notifications) == 1
    assert logs == []
    _observe(window, "running", now=3, sync=[_session("error")])
    assert len(notifications) == 2
    assert gate.debounce_seconds == 0 and gate.throttle_seconds == 60


def test_confirmed_new_owner_stopped_is_baseline_not_previous_owner_failure():
    window, logs, notifications, _ = _window()
    _observe(window, "running", sync=[_session("error")])
    window.client = SimpleNamespace(binary="synthetic-b")
    _observe(window, "stopped", now=1)
    assert window.previous_daemon is False
    assert logs == []
    _observe(window, "running", now=2, sync=[_session("active")])
    assert logs == ["Daemon is responding again"]
    assert len(notifications) == 1


def test_new_client_same_binary_and_aba_retires_old_scope():
    window, logs, notifications, _ = _window()
    owners = [window.client, SimpleNamespace(binary="synthetic-a"), SimpleNamespace(binary="synthetic-b"),
              SimpleNamespace(binary="synthetic-a")]
    for index, owner in enumerate(owners):
        window.client = owner
        _observe(window, "running", now=index, sync=[_session("error")])
    assert len(notifications) == len(owners)
    assert logs == []
    assert window._last_notification_scope[0] is owners[-1]


def test_mutated_binary_on_same_client_is_a_new_observation_scope():
    window, logs, notifications, _ = _window()
    _observe(window, "running", sync=[_session("error")])
    window.client.binary = "synthetic-b"
    _observe(window, "running", now=1, sync=[_session("active")])
    assert logs == []
    assert len(notifications) == 1


def test_explicit_unknown_state_cannot_promote_a_contradictory_boolean_or_rows():
    window, logs, notifications, tray_reads = _window()
    _observe(window, "running", sync=[_session("active")])
    _observe(window, "unavailable", now=1, daemon=True, sync=[_session("error")])
    assert window.previous_states[("sync", "shared-id")] == "active"
    assert tray_reads[-1][1] == {}
    assert notifications == []
    assert logs == []


def test_notification_reset_clears_incident_and_throttle_not_configuration():
    gate = SessionNotificationGate(debounce_seconds=2, throttle_seconds=40)
    errors = {("sync", "one"): "One"}
    assert gate.update(errors, now=0) == ()
    assert gate.update(errors, now=2)[0].kind == "issue"
    gate.reset()
    assert gate.debounce_seconds == 2 and gate.throttle_seconds == 40
    assert not gate._pending and not gate._notified and not gate._last_notified
    assert gate.update({}, now=3, healthy_keys={("sync", "one")}) == ()
    assert gate.update(errors, now=4) == ()
    assert gate.update(errors, now=6)[0].kind == "issue"
