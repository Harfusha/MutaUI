from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtWidgets import QSystemTrayIcon

from mutaui.services.session_notification_gate import SessionKey, SessionNotificationGate
from mutaui.ui.preferences import active_language, translate_text


def check_alerts(
    window: Any,
    snapshot: Any,
    *,
    classify_session: Callable[[Any, str], tuple[str, Any]],
    quiet_hours: Callable[..., bool],
) -> None:
    from mutaui.services import insights

    owner = (getattr(window, "client", None), getattr(snapshot, "binary", None))
    previous_owner = getattr(window, "_session_alert_observation_owner", None)
    if previous_owner is not None and (
        previous_owner[0] is not owner[0] or previous_owner[1] != owner[1]
    ):
        # A newly selected CLI cannot recover or fail an incident observed
        # under an earlier client, even when session identifiers are identical.
        window.previous_daemon = None
        window.previous_states = None
        gate = getattr(window, "session_notification_gate", None)
        if gate is not None:
            gate.reset()
        window._last_notification_session_keys = ()
        window._last_notification_scope = None
    window._session_alert_observation_owner = owner

    daemon_state = getattr(snapshot, "daemon_state", "running" if snapshot.daemon else "stopped")
    observed_daemon = (
        True if daemon_state == "running" and snapshot.daemon is True
        else False if daemon_state == "stopped" and snapshot.daemon is False
        else None
    )
    if observed_daemon is not None:
        if window.previous_daemon is not None and window.previous_daemon != observed_daemon:
            window.add_log(
                "Daemon is responding again" if observed_daemon else "WARNING: Daemon is not responding"
            )
        window.previous_daemon = observed_daemon
    # Failed/unobserved daemon reads preserve the last confirmed state and
    # suspend incident maturation; they are not fresh negative evidence.
    if observed_daemon is not True:
        gate = getattr(window, "session_notification_gate", None)
        if gate is not None:
            gate.update(
                {},
                now=time.monotonic(),
                pending_keys=set(window.previous_states or ()),
                notifications_allowed=False,
            )
        updater = getattr(window, "update_tray_status", None)
        if updater is not None:
            updater(snapshot, {})
        return

    groups = (("sync", snapshot.sync), ("forward", snapshot.forward))
    statuses = {
        kind: getattr(snapshot, f"{kind}_status", "fresh" if snapshot.daemon else "unknown")
        for kind, _group in groups
    }
    confirmed_kinds = {
        kind for kind, status in statuses.items() if status in ("fresh", "incomplete")
    }
    complete_kinds = {kind for kind, status in statuses.items() if status == "fresh"}
    observed_states: dict[SessionKey, str] = {
        (kind, str(sess["identifier"])): classify_session(sess, kind)[0]
        for kind, group in groups
        if kind in confirmed_kinds
        for sess in group
        if sess.get("identifier") is not None
    }
    new_states: dict[SessionKey, str] = dict(window.previous_states or {})
    for key in tuple(new_states):
        if key[0] in complete_kinds:
            del new_states[key]
    new_states.update(observed_states)
    updater = getattr(window, "update_tray_status", None)
    if updater is not None:
        # History is retained for incident continuity below, not for current
        # tray evidence. Only rows admitted by this observation may be red.
        updater(snapshot, observed_states)
    if window.previous_states is not None:
        transitions = insights.state_transitions(window.previous_states, new_states)
        remaining_by_kind: dict[str, set[str]] = {}
        for kind, identifier, _previous, _state in transitions:
            remaining_by_kind.setdefault(kind, set()).add(identifier)
        transition_rows: dict[SessionKey, Any] = {}
        for kind, remaining in remaining_by_kind.items():
            group = snapshot.sync if kind == "sync" else snapshot.forward
            for row in group:
                row_identifier = row.get("identifier")
                if isinstance(row_identifier, str) and row_identifier in remaining:
                    # Keep the first exact row, as the individual lookup did.
                    transition_rows[(kind, row_identifier)] = row
                    remaining.remove(row_identifier)
                    if not remaining:
                        break
        for kind, identifier, previous, transition_state in transitions:
            sess: Any = transition_rows.get((kind, identifier), {})
            title = sess.get("name") or str(identifier)[:14]
            if transition_state == "error":
                message = f"WARNING: Session {title} needs attention"
            elif transition_state == "paused":
                message = f"Session {title} was paused"
            elif previous == "paused":
                message = f"Session {title} resumed"
            elif previous == "error" and transition_state == "active":
                message = f"Session {title} recovered"
            elif previous == "error" and transition_state == "busy":
                message = f"Session {title} recovery in progress"
            elif previous == "error":
                message = f"Session {title} status changed; verify it is healthy"
            else:
                message = f"Session {title}: {previous} → {transition_state}"
            window.add_log(message)

    eligible_errors: dict[SessionKey, str] = {}
    healthy_keys: set[SessionKey] = set()
    paused_keys: set[SessionKey] = set()
    pending_keys: set[SessionKey] = set()
    terminated_keys: set[SessionKey] = set()
    for kind, group in groups:
        if kind not in confirmed_kinds:
            pending_keys.update(key for key in new_states if key[0] == kind)
            pending_keys.update(
                (kind, str(sess.get("identifier")))
                for sess in group
                if sess.get("identifier") is not None
            )
            continue
        observed_keys = {
            (kind, str(sess.get("identifier")))
            for sess in group
            if sess.get("identifier") is not None
        }
        if statuses[kind] == "incomplete":
            pending_keys.update(
                key
                for key in window.previous_states or ()
                if key[0] == kind and key not in observed_keys
            )
        for sess in group:
            session_identifier = sess.get("identifier")
            if session_identifier is None:
                continue
            key = (kind, str(session_identifier))
            state = new_states.get(key)
            session_notifications = (
                window.conf.get("session_prefs", {})
                .get(str(session_identifier), {})
                .get("notifications", True)
            )
            if state == "error" and session_notifications:
                eligible_errors[key] = sess.get("name") or str(session_identifier)[:14]
            elif state == "paused":
                paused_keys.add(key)
            elif state == "active" and session_notifications:
                healthy_keys.add(key)
            elif session_notifications:
                raw_status = sess.get("status")
                # The native classifier admits both enum 0 and case-insensitive
                # text as disconnected. A missing status is merely unknown idle.
                disconnected = state == "idle" and (
                    (type(raw_status) is int and raw_status == 0)
                    or (isinstance(raw_status, str) and raw_status.casefold() == "disconnected")
                )
                if state == "busy" or disconnected:
                    pending_keys.add(key)

    explicit_terminated: set[tuple[str, str]] = getattr(window, "_terminated_session_keys", set())
    for k in explicit_terminated:
        terminated_keys.add(k)

    notifications_allowed = bool(window.conf.get("alerts", True)) and window.tray.isVisible()
    if notifications_allowed:
        notifications_allowed = not quiet_hours(
            datetime.now(),
            enabled=bool(window.conf.get("quiet_hours_enabled", False)),
            start=str(window.conf.get("quiet_hours_start", "22:00")),
            end=str(window.conf.get("quiet_hours_end", "07:00")),
        )
    gate = getattr(window, "session_notification_gate", None)
    if gate is None:
        gate = SessionNotificationGate()
        window.session_notification_gate = gate
    desktop_messages = []
    desktop_keys: list[tuple[str, str]] = []
    has_issue = False
    for notification in gate.update(
        eligible_errors,
        now=time.monotonic(),
        healthy_keys=healthy_keys,
        terminated_keys=terminated_keys,
        paused_keys=paused_keys,
        pending_keys=pending_keys,
        notifications_allowed=notifications_allowed,
    ):
        eligible = [
            (key, title)
            for key, title in zip(notification.session_keys, notification.titles, strict=True)
            if (window.conf.get("session_prefs", {}).get(key[1], {}).get("notifications", True))
        ]
        if not eligible:
            continue
        desktop_keys.extend(key for key, _title in eligible)
        titles = tuple(title for _key, title in eligible)
        if notification.kind == "issue":
            has_issue = True
            if len(titles) == 1:
                message = translate_text(
                    "Session needs attention: {title}", active_language()
                ).format(title=titles[0])
            else:
                message = translate_text(
                    "Number of sessions needing attention: {count}", active_language()
                ).format(count=len(titles))
        else:
            if len(titles) == 1:
                message = translate_text("Session recovered: {title}", active_language()).format(
                    title=titles[0]
                )
            else:
                message = translate_text(
                    "Number of recovered sessions: {count}", active_language()
                ).format(count=len(titles))
        desktop_messages.append(message)
    if desktop_messages:
        window._last_notification_session_keys = tuple(dict.fromkeys(desktop_keys))
        window._last_notification_scope = (
            getattr(window, "client", None), getattr(snapshot, "binary", None),
        )
        window.tray.showMessage(
            translate_text(
                "Mutagen Control — Issue" if has_issue else "Mutagen Control — Recovered",
                active_language(),
            ),
            "\n".join(desktop_messages),
            QSystemTrayIcon.MessageIcon.Warning
            if has_issue
            else QSystemTrayIcon.MessageIcon.Information,
            7000,
        )
    window.previous_states = new_states
