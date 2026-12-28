"""Worst confirmed Mutagen state represented by the desktop tray."""

from __future__ import annotations

from collections.abc import Iterable


def worst_tray_status(*, daemon_online: bool, sessions_stale: bool, states: Iterable[str]) -> str:
    if not daemon_online:
        return "offline"
    # Only current, admitted rows belong in states. Incomplete overall
    # coverage cannot disprove a confirmed problem in an observed row.
    confirmed = tuple(states)
    if any(state in {"error", "conflicted"} for state in confirmed):
        return "issue"
    if sessions_stale:
        return "unknown"
    if not confirmed:
        return "idle"
    if "paused" in confirmed:
        return "paused"
    if any(
        state in {"busy", "connecting", "scanning", "transitioning", "staging"}
        for state in confirmed
    ):
        return "busy"
    # A nonempty idle classification means a disconnected session, not an
    # empty list or a positively active session (native status 0/disconnected).
    if any(state in {"idle", "disconnected"} for state in confirmed):
        return "disconnected"
    if all(state in {"watching", "active", "healthy"} for state in confirmed):
        return "healthy"
    return "unknown"
