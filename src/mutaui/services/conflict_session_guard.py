"""Exact-session pause guard for a manually confirmed conflict operation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class PausedConflictError(RuntimeError):
    """The selected session or its paused state could not be verified."""


def with_paused_conflict_session[Result](
    client: Any,
    identifier: str,
    typed_confirmation: str,
    consent: bool,
    ensure_scope: Callable[[Any], None],
    operation: Callable[[Callable[[], None]], Result],
    *,
    expected_fingerprint: str,
) -> Result:
    """Pause one exact session and leave it paused until explicitly reviewed."""
    if (
        consent is not True
        or not identifier
        or identifier.startswith("-")
        or any(char.isspace() for char in identifier)
        or typed_confirmation != f"APPLY {identifier}"
        or not expected_fingerprint
    ):
        raise PausedConflictError("Exact session consent is required.")

    def selected() -> tuple[Any, dict[str, Any]]:
        listing = client.list_sessions_checked("sync")
        if listing.incomplete:
            raise PausedConflictError("The complete sync session list is unavailable.")
        identities = [row.get("identifier") for row in listing.sessions]
        if any(not isinstance(value, str) or not value for value in identities) or len(
            set(identities)
        ) != len(identities):
            raise PausedConflictError("Sync session identifiers are invalid or duplicated.")
        rows = [row for row in listing.sessions if row.get("identifier") == identifier]
        if len(rows) != 1:
            raise PausedConflictError("The exact sync session is missing or ambiguous.")
        try:
            ensure_scope(listing)
        except Exception as exc:
            raise PausedConflictError("The session scope cannot be safely isolated.") from exc
        return listing, rows[0]

    _, initial = selected()
    initially_paused = initial.get("paused")
    if initially_paused is not True and initially_paused is not False:
        raise PausedConflictError("The session paused state is unknown.")
    initial_fingerprint = client.session_preflight_fingerprint([initial])
    if initial_fingerprint != expected_fingerprint:
        raise PausedConflictError("The session changed after preview; no command ran.")
    if initially_paused is False:
        try:
            client.execute(
                "sync",
                "pause",
                identifier,
                operator_consent=True,
                expected_preflight_fingerprint=initial_fingerprint,
            )
        except Exception as exc:
            raise PausedConflictError(
                "Pause failed or is unverified; inspect the session."
            ) from exc

    def require_same_paused_session() -> None:
        _, current = selected()
        comparable = {**current, "paused": initially_paused}
        if (
            current.get("paused") is not True
            or client.session_preflight_fingerprint([comparable]) != initial_fingerprint
        ):
            raise PausedConflictError("The exact session or its pause changed; inspect it.")

    require_same_paused_session()
    result = operation(require_same_paused_session)
    require_same_paused_session()
    return result
