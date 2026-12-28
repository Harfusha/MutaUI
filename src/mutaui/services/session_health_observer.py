"""Apply fresh session snapshots to the in-memory health tracker."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from mutaui.domain.models import SessionSnapshot
from mutaui.services.health_tracker import HealthObservation, HealthTracker, SessionHealth
from mutaui.services.session_doctor import FRESHNESS_SECONDS


def observe_session_health(
    tracker: HealthTracker,
    sessions: Sequence[SessionSnapshot],
    *,
    failed_sessions: set[str],
    sync_observed_at: datetime | None,
    forward_observed_at: datetime | None,
    command_durations: Mapping[str, float | None],
    now: float,
    prune_missing: bool = True,
    uncertain_sessions: set[str] | None = None,
) -> list[SessionHealth]:
    tracker.invalidate_current_confirmations()
    if prune_missing:
        tracker.prune({session.identity.identifier for session in sessions})
    results = []
    observed_now: datetime | None = None
    observation_keys: dict[str, str | None] = {}
    for session in sessions:
        if session.stale_reason is not None:
            continue
        session_kind = session.identity.kind
        if session_kind not in observation_keys:
            source_timestamp = sync_observed_at if session_kind == "sync" else forward_observed_at
            if source_timestamp is None:
                observation_keys[session_kind] = None
            else:
                # A session list is one source receipt. Evaluate both kinds
                # against one wall-clock observation, not once per row.
                if observed_now is None:
                    observed_now = datetime.now().astimezone()
                timestamp_age = (observed_now - source_timestamp).total_seconds()
                observation_keys[session_kind] = (
                    f"{session_kind}:{source_timestamp.isoformat()}"
                    if 0 <= timestamp_age <= FRESHNESS_SECONDS
                    else None
                )
        observation_key = observation_keys[session_kind]
        if observation_key is None:
            continue
        raw_status = session.native_config.get("status")
        status = str(raw_status).casefold()
        connecting_codes = ("4", "5") if session_kind == "sync" else ("1", "2")
        connecting = session.state in ("busy", "error") and (
            status == "connecting" or status.startswith("connecting-") or status in connecting_codes
        )
        results.append(
            tracker.observe(
                HealthObservation(
                    session_identifier=session.identity.identifier,
                    observation_key=observation_key,
                    observed_at=session.measured_at,
                    state="connecting" if connecting else session.state,
                    confirmed_failure=session.identity.identifier in failed_sessions,
                    intentional_pause=session.native_config.get("paused") is True,
                    scan_in_progress=raw_status in (7, "7") or "scan" in session.state.casefold(),
                    command_duration_seconds=command_durations.get(f"{session_kind} list"),
                    healthy_evidence_available=(
                        uncertain_sessions is None
                        or session.identity.identifier not in uncertain_sessions
                    ),
                ),
                now=now,
            )
        )
    return results
