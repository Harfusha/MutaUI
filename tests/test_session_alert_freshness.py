from __future__ import annotations

from types import SimpleNamespace

import pytest

from mutaui.adapters.mutagen_client import classify
from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.ui import session_alerts


class Tray:
    def __init__(self) -> None:
        self.messages: list[tuple[object, ...]] = []

    def isVisible(self) -> bool:
        return True

    def showMessage(self, *args: object) -> None:
        self.messages.append(args)


def _snapshot(
    *,
    sync: list[dict[str, str]],
    forward: list[dict[str, str]] | None = None,
    daemon: bool = True,
    sync_status: str = "fresh",
    forward_status: str = "fresh",
) -> SimpleNamespace:
    return SimpleNamespace(
        daemon=daemon,
        sync=sync,
        forward=forward or [],
        sync_status=sync_status,
        forward_status=forward_status,
        sessions_stale=sync_status != "fresh" or forward_status != "fresh",
    )


def _window() -> SimpleNamespace:
    return SimpleNamespace(
        previous_daemon=True,
        previous_states=None,
        conf={"alerts": True, "session_prefs": {}},
        tray=Tray(),
        session_notification_gate=SessionNotificationGate(),
        add_log=lambda _message: None,
        update_tray_status=lambda *_args: None,
    )


def _check(window: SimpleNamespace, snapshot: SimpleNamespace) -> None:
    session_alerts.check_alerts(
        window,
        snapshot,
        classify_session=lambda session, _kind: (session["state"], "test"),
        quiet_hours=lambda *_args, **_kwargs: False,
    )


def test_stale_interval_does_not_mature_an_unconfirmed_issue(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]

    _check(window, _snapshot(sync=error))
    now[0] = 20
    _check(window, _snapshot(sync=error, sync_status="stale"))
    assert window.tray.messages == []

    now[0] = 21
    _check(window, _snapshot(sync=error))
    now[0] = 30
    _check(window, _snapshot(sync=error))
    assert window.tray.messages == []
    now[0] = 31
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1
    assert "Sync one" in window.tray.messages[0][1]


def test_stale_sync_does_not_block_fresh_forward_issue(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    sync_error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    forward_error = [{"identifier": "forward-1", "name": "Forward one", "state": "error"}]

    _check(window, _snapshot(sync=sync_error))
    now[0] = 1
    _check(window, _snapshot(sync=sync_error, sync_status="stale", forward=forward_error))
    now[0] = 11
    _check(window, _snapshot(sync=sync_error, sync_status="stale", forward=forward_error))

    assert len(window.tray.messages) == 1
    assert "Forward one" in window.tray.messages[0][1]
    assert "Sync one" not in window.tray.messages[0][1]


def test_stale_cached_state_does_not_emit_transition(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    logs: list[str] = []
    window = _window()
    window.add_log = logs.append
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    healthy = [{"identifier": "sync-1", "name": "Sync one", "state": "active"}]

    _check(window, _snapshot(sync=error))
    previous_states = dict(window.previous_states)
    now[0] = 1
    _check(window, _snapshot(sync=healthy, sync_status="stale"))

    assert window.previous_states == previous_states
    assert not any("recovered" in message for message in logs)

    now[0] = 2
    _check(window, _snapshot(sync=healthy))
    assert any("recovered" in message for message in logs)


def test_notified_incident_is_retained_and_recovers_only_after_fresh_health(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    healthy = [{"identifier": "sync-1", "name": "Sync one", "state": "active"}]

    _check(window, _snapshot(sync=error))
    now[0] = 10
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1

    now[0] = 20
    _check(window, _snapshot(sync=healthy, sync_status="stale"))
    now[0] = 21
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1

    now[0] = 22
    _check(window, _snapshot(sync=healthy, sync_status="stale"))
    assert len(window.tray.messages) == 1
    now[0] = 23
    _check(window, _snapshot(sync=healthy))
    assert len(window.tray.messages) == 2
    assert "recovered" in window.tray.messages[-1][1]


def test_terminated_session_does_not_emit_recovery_from_overlapping_snapshot(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    healthy = [{"identifier": "sync-1", "name": "Sync one", "state": "active"}]
    _check(window, _snapshot(sync=error))
    now[0] = 10
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1

    window._terminated_session_keys = {("sync", "sync-1")}
    now[0] = 11
    _check(window, _snapshot(sync=healthy))

    assert len(window.tray.messages) == 1


def test_incomplete_sync_keeps_unseen_incident_pending_while_forward_stays_fresh(
    monkeypatch,
) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    sync_error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    forward_error = [{"identifier": "forward-1", "name": "Forward one", "state": "error"}]

    _check(window, _snapshot(sync=sync_error))
    now[0] = 1
    _check(window, _snapshot(sync=[], sync_status="incomplete", forward=forward_error))
    now[0] = 11
    _check(window, _snapshot(sync=[], sync_status="incomplete", forward=forward_error))

    assert len(window.tray.messages) == 1
    assert "Forward one" in window.tray.messages[0][1]
    assert "Sync one" not in window.tray.messages[0][1]
    assert window.previous_states[("sync", "sync-1")] == "error"


def test_daemon_outage_does_not_count_toward_issue_confirmation(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]

    _check(window, _snapshot(sync=error))
    now[0] = 20
    _check(window, _snapshot(sync=error, daemon=False))
    now[0] = 21
    _check(window, _snapshot(sync=error))
    now[0] = 30
    _check(window, _snapshot(sync=error))
    assert window.tray.messages == []
    now[0] = 31
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1


def test_daemon_outage_retains_notified_issue_until_fresh_recovery(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    error = [{"identifier": "sync-1", "name": "Sync one", "state": "error"}]
    healthy = [{"identifier": "sync-1", "name": "Sync one", "state": "active"}]

    _check(window, _snapshot(sync=error))
    now[0] = 10
    _check(window, _snapshot(sync=error))
    assert len(window.tray.messages) == 1

    now[0] = 20
    _check(window, _snapshot(sync=error, daemon=False))
    now[0] = 21
    _check(window, _snapshot(sync=healthy))
    assert len(window.tray.messages) == 2
    assert "recovered" in window.tray.messages[-1][1]


@pytest.mark.parametrize(
    ("language", "issue_title", "recovery_title"),
    [
        ("en", "Mutagen Control — Issue", "Mutagen Control — Recovered"),
        ("cs", "Mutagen Control — problém", "Mutagen Control — obnoveno"),
    ],
)
def test_tray_notification_title_matches_verified_outcome(
    monkeypatch, language, issue_title, recovery_title
) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(session_alerts, "active_language", lambda: language)
    window = _window()
    error_a = {"identifier": "a", "name": "Fixture A", "state": "error"}
    error_b = {"identifier": "b", "name": "Fixture B", "state": "error"}
    healthy_a = {**error_a, "state": "active"}
    healthy_b = {**error_b, "state": "active"}
    warning = session_alerts.QSystemTrayIcon.MessageIcon.Warning
    information = session_alerts.QSystemTrayIcon.MessageIcon.Information

    _check(window, _snapshot(sync=[error_a]))
    now[0] = 10
    _check(window, _snapshot(sync=[error_a]))
    assert len(window.tray.messages) == 1
    assert window.tray.messages[-1][0] == issue_title
    assert window.tray.messages[-1][2] == warning
    assert "Fixture A" in window.tray.messages[-1][1]

    now[0] = 11
    _check(window, _snapshot(sync=[error_a], forward=[error_b]))
    now[0] = 21
    _check(window, _snapshot(sync=[healthy_a], forward=[error_b]))
    assert len(window.tray.messages) == 2
    assert window.tray.messages[-1][0] == issue_title
    assert window.tray.messages[-1][2] == warning
    assert "Fixture A" in window.tray.messages[-1][1]
    assert "Fixture B" in window.tray.messages[-1][1]

    now[0] = 22
    _check(window, _snapshot(sync=[healthy_a], forward=[healthy_b]))
    assert len(window.tray.messages) == 3
    assert window.tray.messages[-1][0] == recovery_title
    assert window.tray.messages[-1][2] == information
    assert "Fixture B" in window.tray.messages[-1][1]
    assert window._last_notification_session_keys == (("forward", "b"),)


@pytest.mark.parametrize("kind", ["sync", "forward"])
@pytest.mark.parametrize("disconnected_status", [0, "disconnected", "Disconnected", "DISCONNECTED"])
def test_native_disconnected_status_preserves_notified_incident(
    monkeypatch, kind, disconnected_status
) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    base = {"identifier": "native-one", "name": "Native one"}
    healthy_status = "watching" if kind == "sync" else "forwarding"

    def observe(row):
        groups = {"sync": [], "forward": []}
        if row is not None:
            groups[kind] = [row]
        session_alerts.check_alerts(
            window,
            _snapshot(**groups),
            classify_session=classify,
            quiet_hours=lambda *_args, **_kwargs: False,
        )

    observe({**base, "status": healthy_status, "lastError": "synthetic issue"})
    now[0] = 10
    observe({**base, "status": healthy_status, "lastError": "synthetic issue"})
    assert len(window.tray.messages) == 1

    now[0] = 11
    observe({**base, "status": disconnected_status})
    assert len(window.tray.messages) == 1
    assert (kind, "native-one") in window.session_notification_gate._notified

    now[0] = 12
    observe({**base, "status": healthy_status})
    assert len(window.tray.messages) == 2
    assert "recovered" in window.tray.messages[-1][1]
    now[0] = 13
    observe({**base, "status": healthy_status})
    assert len(window.tray.messages) == 2


@pytest.mark.parametrize("kind", ["sync", "forward"])
@pytest.mark.parametrize("excluded", ["missing-status", "paused", "vanished", "notifications-disabled"])
def test_non_disconnected_observations_do_not_retain_incident(monkeypatch, kind, excluded) -> None:
    now = [0.0]
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: now[0])
    window = _window()
    base = {"identifier": "native-one", "name": "Native one"}
    healthy_status = "watching" if kind == "sync" else "forwarding"

    def observe(row):
        groups = {"sync": [], "forward": []}
        if row is not None:
            groups[kind] = [row]
        session_alerts.check_alerts(
            window,
            _snapshot(**groups),
            classify_session=classify,
            quiet_hours=lambda *_args, **_kwargs: False,
        )

    error = {**base, "status": healthy_status, "lastError": "synthetic issue"}
    observe(error)
    now[0] = 10
    observe(error)
    assert len(window.tray.messages) == 1

    now[0] = 11
    if excluded == "missing-status":
        observe(base)
    elif excluded == "paused":
        observe({**base, "paused": True, "status": 0})
    elif excluded == "vanished":
        observe(None)
    else:
        window.conf["session_prefs"]["native-one"] = {"notifications": False}
        observe({**base, "status": 0})
        window.conf["session_prefs"]["native-one"] = {"notifications": True}
    assert (kind, "native-one") not in window.session_notification_gate._notified
    assert len(window.tray.messages) == 1

    now[0] = 12
    observe({**base, "status": healthy_status})
    assert len(window.tray.messages) == 1
