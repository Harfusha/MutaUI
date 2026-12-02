"""Exact-ID non-project session replacement with preflight and restore checks."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from mutaui.adapters.mutagen_client import (
    _CREATED_SESSION_ID_RE,
    MutagenClient,
    MutagenCommandError,
    MutagenCommandTimeout,
    MutagenError,
    MutagenLaunchError,
    _endpoint_matches,
)
from mutaui.services.action_planner import ActionPlan
from mutaui.services.forward_configuration import (
    extract_forward_configuration,
    normalize_forward_configuration,
)
from mutaui.services.reconfiguration import (
    NativeCommandSnapshotValidation,
    _canonical_json,
    extract_sync_configuration,
    native_config_fingerprint,
)

if TYPE_CHECKING:
    from mutaui.services.replacement_journal import ReplacementJournal


class ReplacementBackend(Protocol):
    def current_fingerprint(self, session_identifier: str) -> str: ...

    def session_exists(self, session_identifier: str) -> bool: ...

    def terminate_exact(self, session_identifier: str) -> None: ...

    def create(self, arguments: Sequence[str]) -> str: ...

    def resume_exact(self, session_identifier: str) -> None: ...

    def verify(
        self, session_identifier: str, expected_configuration: Mapping[str, object]
    ) -> bool: ...


class ReplacementCreateError(RuntimeError):
    """Describe whether a failed native create left a known or unknown new session."""

    def __init__(
        self,
        message: str,
        *,
        created_identifier: str | None = None,
        outcome_uncertain: bool = False,
    ) -> None:
        super().__init__(message)
        self.created_identifier = created_identifier
        self.outcome_uncertain = outcome_uncertain


class MutagenReplacementBackend:
    """Production adapter for exact-ID replacement through the native CLI."""

    def __init__(self, client: MutagenClient, kind: str = "sync") -> None:
        self._client = client
        self._kind = kind

    def _session(self, session_identifier: str) -> dict[str, object] | None:
        matches = [
            item
            for item in self._client.list_sessions(self._kind)
            if item.get("identifier") == session_identifier
        ]
        if len(matches) > 1:
            raise ValueError("Native inventory contains duplicate exact identifiers.")
        return matches[0] if matches else None

    def current_fingerprint(self, session_identifier: str) -> str:
        session = self._session(session_identifier)
        return native_config_fingerprint(session) if session is not None else ""

    def session_exists(self, session_identifier: str) -> bool:
        return self._session(session_identifier) is not None

    def terminate_exact(self, session_identifier: str) -> None:
        if not session_identifier or session_identifier.startswith("-"):
            raise ValueError("A valid exact native session identifier is required.")
        session = self._session(session_identifier)
        if session is None:
            raise ValueError("Exact sync session no longer exists.")
        self._client.command([self._kind, "terminate", session_identifier], timeout=40)

    def create(self, arguments: Sequence[str]) -> str:
        _validate_create_arguments(arguments, label="Create command", kind=self._kind)
        existing_ids = {
            str(item.get("identifier") or "") for item in self._client.list_sessions(self._kind)
        }
        try:
            output = self._client.command(list(arguments), timeout=120)
        except MutagenLaunchError as exc:
            raise ReplacementCreateError(str(exc)) from exc
        except (MutagenCommandError, MutagenCommandTimeout) as exc:
            try:
                current_ids = {
                    str(item.get("identifier") or "")
                    for item in self._client.list_sessions(self._kind)
                }
            except Exception as inspect_exc:
                raise ReplacementCreateError(str(exc), outcome_uncertain=True) from inspect_exc
            # A name, endpoint pair, or inventory delta is not proof of ownership:
            # an external CLI may have created that session concurrently. Never
            # hand an inferred ID to the coordinator's destructive cleanup path.
            no_side_effect = isinstance(exc, MutagenCommandError) and current_ids <= existing_ids
            raise ReplacementCreateError(str(exc), outcome_uncertain=not no_side_effect) from exc
        except MutagenError as exc:
            raise ReplacementCreateError(str(exc), outcome_uncertain=True) from exc
        matches: list[str] = _CREATED_SESSION_ID_RE.findall(output or "")
        if len(set(matches)) != 1:
            raise ReplacementCreateError(
                "Mutagen did not return exactly one new exact session identifier; "
                "inspect native sessions before recovery.",
                outcome_uncertain=True,
            )
        identifier = matches[0]
        if identifier in existing_ids:
            raise ReplacementCreateError(
                "Mutagen returned an already existing session identifier.", outcome_uncertain=True
            )
        try:
            created = [
                item
                for item in self._client.list_sessions(self._kind)
                if item.get("identifier") == identifier
            ]
        except Exception as exc:
            raise ReplacementCreateError(
                "Created session could not be inspected.",
                created_identifier=identifier,
            ) from exc
        if len(created) != 1:
            raise ReplacementCreateError(
                "Native inventory did not contain exactly one returned session identifier.",
                created_identifier=identifier,
            )
        positional = [argument for argument in arguments[2:] if not argument.startswith("-")]
        requested_name = next(
            (
                argument.removeprefix("--name=")
                for argument in arguments
                if argument.startswith("--name=")
            ),
            None,
        )
        first = created[0].get("alpha" if self._kind == "sync" else "source")
        second = created[0].get("beta" if self._kind == "sync" else "destination")
        if (
            len(positional) != 2
            or not _endpoint_matches(first, positional[0], self._kind)
            or not _endpoint_matches(second, positional[1], self._kind)
            or requested_name is not None
            and created[0].get("name") != requested_name
            or "--paused" in arguments
            and created[0].get("paused") is not True
        ):
            raise ReplacementCreateError(
                "Created session endpoints or name do not match the reviewed command.",
                created_identifier=identifier,
            )
        return identifier

    def resume_exact(self, session_identifier: str) -> None:
        self._client.execute_many(self._kind, "resume", [session_identifier], operator_consent=True)

    def verify(self, session_identifier: str, expected_configuration: Mapping[str, object]) -> bool:
        session = self._session(session_identifier)
        if session is None:
            return False
        actual = (
            extract_sync_configuration(session)
            if self._kind == "sync"
            else extract_forward_configuration(session)
        )
        expected: object = expected_configuration.get("configuration", expected_configuration)
        if not isinstance(actual, Mapping) or not isinstance(expected, Mapping):
            return False
        if self._kind == "forward":
            actual = normalize_forward_configuration(actual)
            expected = normalize_forward_configuration(expected)
        try:
            return bool(_canonical_json(actual) == _canonical_json(expected))
        except (TypeError, ValueError, OverflowError):
            return False


@dataclass(frozen=True, slots=True)
class ReplacementRequest:
    plan: ActionPlan
    previous_session_identifier: str
    source_sha256: str
    old_create_arguments: tuple[str, ...]
    new_create_arguments: tuple[str, ...]
    old_configuration: Mapping[str, object]
    new_configuration: Mapping[str, object]
    snapshot_validation: NativeCommandSnapshotValidation
    project_owned: bool = False
    previous_paused: bool = False
    kind: str = "sync"


@dataclass(frozen=True, slots=True)
class ReplacementAuditEvent:
    plan_id: str
    session_identifier: str
    phase: str
    outcome: str
    argv_fingerprint: str
    note: str


def append_replacement_audit(path: str | Path, event: ReplacementAuditEvent) -> None:
    """Append a private, bounded audit event without command arguments."""
    from mutaui.services.audit_retention import safe_append_audit_record

    payload: dict[str, object] = asdict(event)
    payload["timestamp"] = datetime.now(UTC).isoformat(timespec="seconds")
    safe_append_audit_record(path, payload)


def migrate_replacement_preferences(
    settings: dict[str, Any],
    old_id: str,
    new_id: str,
    kind: str,
    *,
    replacement_verified: bool = True,
) -> dict[str, Any]:
    """Build an idempotent local-metadata candidate, preserving newer target edits."""
    if kind not in {"sync", "forward"} or not old_id or not new_id or old_id == new_id:
        raise ValueError("Distinct exact IDs and a supported session kind are required.")
    candidate = copy.deepcopy(settings)
    preferences = candidate.get("session_prefs", {})
    if not isinstance(preferences, dict):
        raise ValueError("Local session preferences are invalid.")
    previous = preferences.pop(old_id, None)
    if previous is not None:
        if not isinstance(previous, dict) or not isinstance(preferences.get(new_id, {}), dict):
            raise ValueError("Local session preferences are invalid.")
        if replacement_verified:
            previous.pop(
                "configuration_proposal" if kind == "sync" else "forward_configuration_proposal",
                None,
            )
        preferences[new_id] = {**previous, **preferences.get(new_id, {})}
        candidate["session_prefs"] = preferences
    favorites = candidate.get("favorites", {})
    if not isinstance(favorites, dict):
        raise ValueError("Local session favorites are invalid.")
    values = favorites.get(kind, [])
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("Local session favorites are invalid.")
    if old_id in values:
        favorites[kind] = sorted(({*values} - {old_id}) | {new_id})
        candidate["favorites"] = favorites
    return candidate


def load_replacement_metadata(path: str | Path) -> dict[str, Any]:
    """Read validated committed metadata without restoring backups or writing files."""
    from mutaui.adapters.private_files import read_private_bytes
    from mutaui.adapters.settings import validate_settings

    raw = read_private_bytes(Path(path))
    if raw is None:
        raise ValueError("Committed local settings are unavailable; refresh after recovery.")
    try:
        loaded = validate_settings(json.loads(raw))
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("Committed local settings are invalid; preserve them for review.") from exc
    if loaded.warnings:
        raise ValueError("Committed local settings need review: " + "; ".join(loaded.warnings))
    return {key: copy.deepcopy(loaded.values[key]) for key in ("session_prefs", "favorites")}


@dataclass(frozen=True, slots=True)
class ReplacementReceipt:
    previous_session_identifier: str
    new_session_identifier: str | None
    verified: bool
    restore_attempted: bool
    restored_session_identifier: str | None
    error: str
    recovery_uncertain: bool


def _argv_fingerprint(arguments: Sequence[str]) -> str:
    encoded = json.dumps(list(arguments), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validate_create_arguments(arguments: Sequence[str], *, label: str, kind: str = "sync") -> None:
    if (
        kind not in {"sync", "forward"}
        or len(arguments) < 4
        or tuple(arguments[0:2]) != (kind, "create")
    ):
        raise ValueError(f"{label} must be an exact {kind} create argument list.")
    if any(not isinstance(value, str) or not value or "\x00" in value for value in arguments):
        raise ValueError(f"{label} contains invalid command arguments.")
    if any(value.casefold() in {"--all", "--all=true"} for value in arguments):
        raise ValueError("Broad --all targeting is forbidden.")


def replace_non_project_session(
    request: ReplacementRequest,
    backend: ReplacementBackend,
    *,
    consent: bool,
    audit: Callable[[ReplacementAuditEvent], None],
    journal: ReplacementJournal | None = None,
) -> ReplacementReceipt:
    """Replace one session only after consent; restore best-effort on failure.

    The injected backend is the only command boundary. This function never
    discovers targets by name, invokes a shell, or operates on project sessions.
    """
    plan = request.plan
    session_id = request.previous_session_identifier
    old_argv = request.old_create_arguments
    new_argv = request.new_create_arguments
    if not consent or plan.state != "consented":
        raise ValueError("An explicitly consented ActionPlan is required.")
    if plan.action != f"{request.kind}_reconfigure" or plan.risk != "R2":
        raise ValueError(f"Replacement requires a consented R2 {request.kind}_reconfigure plan.")
    if plan.target_ids != (session_id,):
        raise ValueError("ActionPlan must lock exactly the previous session identifier.")
    if plan.argv != tuple(new_argv):
        raise ValueError("Replacement command differs from the consented ActionPlan preview.")
    if request.project_owned:
        raise ValueError("Project-owned sessions must use their native project workflow.")
    if not request.snapshot_validation.snapshot_inputs_complete:
        raise ValueError("Incomplete native command snapshot blocks replacement.")
    if request.snapshot_validation.exact_session_identifier != session_id:
        raise ValueError("Snapshot validation is bound to a different session identifier.")
    if request.snapshot_validation.source_sha256 != request.source_sha256:
        raise ValueError("Snapshot fingerprint changed; refresh the preview.")
    if plan.preflight_fingerprint != request.source_sha256:
        raise ValueError("ActionPlan fingerprint does not match the replacement snapshot.")
    _validate_create_arguments(old_argv, label="Restore command", kind=request.kind)
    _validate_create_arguments(new_argv, label="Replacement command", kind=request.kind)
    if old_argv != request.snapshot_validation.command_arguments:
        raise ValueError("Restore command differs from the validated command snapshot.")
    if backend.current_fingerprint(session_id) != request.source_sha256:
        raise ValueError("Native session changed after preview; no command was run.")
    if not backend.session_exists(session_id):
        raise ValueError("Exact native session is no longer present; no command was run.")

    audit(
        ReplacementAuditEvent(
            plan.plan_id,
            session_id,
            "preflight",
            "passed",
            _argv_fingerprint(new_argv),
            "Exact ID, preflight fingerprint, project ownership, and snapshot validation confirmed.",
        )
    )
    if journal is not None:
        journal.begin(request)

    new_identifier: str | None = None
    create_attempted = False
    terminate_returned = False
    cleanup_uncertain = False
    audit_error = ""

    def record(event: ReplacementAuditEvent) -> None:
        nonlocal audit_error
        try:
            audit(event)
        except Exception as exc:
            audit_error = f"Audit write failed after termination: {type(exc).__name__}."

    try:
        if journal is not None:
            journal.advance("terminating")
        backend.terminate_exact(session_id)
        terminate_returned = True
        if backend.session_exists(session_id):
            raise RuntimeError("Previous exact session still exists after termination.")
        if journal is not None:
            journal.advance("terminated")
        record(
            ReplacementAuditEvent(
                plan.plan_id,
                session_id,
                "terminate",
                "completed",
                _argv_fingerprint((request.kind, "terminate", session_id)),
                "Previous session terminated by exact identifier.",
            )
        )
        if journal is not None:
            journal.advance("creating")
        create_attempted = True
        new_identifier = backend.create(new_argv)
        if journal is not None:
            journal.advance("created", new_identifier=new_identifier)
        if not new_identifier or backend.session_exists(session_id):
            raise RuntimeError("Replacement creation did not clear the previous exact ID.")
        verified = backend.verify(new_identifier, request.new_configuration)
        if not verified:
            raise RuntimeError("Replacement session failed native configuration post-check.")
        if not request.previous_paused:
            backend.resume_exact(new_identifier)
        record(
            ReplacementAuditEvent(
                plan.plan_id,
                session_id,
                "postcheck",
                "verified",
                _argv_fingerprint(new_argv),
                f"Created and verified exact new session ID {new_identifier}.",
            )
        )
        if journal is not None:
            try:
                journal.advance(
                    "native-verified", new_identifier=new_identifier, outcome_uncertain=False
                )
                journal.finalize_metadata(new_identifier, tuple(new_argv))
                journal.advance("completed", new_identifier=new_identifier, outcome_uncertain=False)
            except (OSError, ValueError) as journal_exc:
                # The verified replacement is already in service. Keep it and
                # retain the pending receipt for explicit restart reconciliation.
                return ReplacementReceipt(
                    session_id,
                    new_identifier,
                    True,
                    False,
                    None,
                    f"Replacement verified; local metadata or recovery receipt completion failed: {journal_exc}",
                    True,
                )
        return ReplacementReceipt(session_id, new_identifier, True, False, None, audit_error, False)
    except Exception as exc:
        error = f"Replacement failed: {type(exc).__name__}: {exc}"
        if isinstance(exc, ReplacementCreateError):
            new_identifier = exc.created_identifier
            cleanup_uncertain = exc.outcome_uncertain
        else:
            cleanup_uncertain = create_attempted and new_identifier is None
        terminate_uncertain = not terminate_returned and isinstance(
            exc, (MutagenCommandTimeout, TimeoutError)
        )
        if journal is not None:
            try:
                journal.advance(
                    "failed",
                    new_identifier=new_identifier,
                    outcome_uncertain=cleanup_uncertain or terminate_uncertain,
                    error=error,
                )
            except OSError as journal_exc:
                cleanup_uncertain = True
                error += f" Recovery journal update failed: {journal_exc}"
        record(
            ReplacementAuditEvent(
                plan.plan_id,
                session_id,
                "replacement",
                "failed",
                _argv_fingerprint(new_argv),
                f"Replacement failed: {type(exc).__name__}.",
            )
        )

    if new_identifier:
        try:
            if backend.session_exists(new_identifier):
                if journal is not None:
                    journal.advance("cleaning", new_identifier=new_identifier)
                backend.terminate_exact(new_identifier)
                if backend.session_exists(new_identifier):
                    raise RuntimeError("Replacement exact ID remains after cleanup.")
                if journal is not None:
                    journal.advance("cleaned", new_identifier=new_identifier)
                record(
                    ReplacementAuditEvent(
                        plan.plan_id,
                        session_id,
                        "cleanup_replacement",
                        "completed",
                        _argv_fingerprint((request.kind, "terminate", new_identifier)),
                        "Unverified replacement session was terminated by its exact native ID.",
                    )
                )
        except Exception as cleanup_exc:
            cleanup_uncertain = True
            record(
                ReplacementAuditEvent(
                    plan.plan_id,
                    session_id,
                    "cleanup_replacement",
                    "failed",
                    _argv_fingerprint((request.kind, "terminate", new_identifier)),
                    f"Unverified replacement cleanup failed: {type(cleanup_exc).__name__}.",
                )
            )

    try:
        original_exists = backend.session_exists(session_id)
    except Exception as inspect_exc:
        return ReplacementReceipt(
            session_id,
            new_identifier,
            False,
            False,
            None,
            error + f" Original session status is unavailable: {inspect_exc}",
            True,
        )
    if original_exists or cleanup_uncertain:
        if (
            journal is not None
            and original_exists
            and not create_attempted
            and not terminate_uncertain
        ):
            try:
                journal.advance("aborted", error=error)
            except OSError:
                cleanup_uncertain = True
        return ReplacementReceipt(
            session_id,
            new_identifier,
            False,
            False,
            None,
            error,
            cleanup_uncertain or create_attempted or terminate_uncertain,
        )

    restored_identifier: str | None = None
    try:
        if journal is not None:
            journal.advance("restoring")
        restored_identifier = backend.create(old_argv)
        if journal is not None:
            journal.advance("restore-created", restored_identifier=restored_identifier)
        restored = bool(restored_identifier) and backend.verify(
            restored_identifier, request.old_configuration
        )
        if restored and not request.previous_paused:
            backend.resume_exact(restored_identifier)
        record(
            ReplacementAuditEvent(
                plan.plan_id,
                session_id,
                "restore",
                "verified" if restored else "unverified",
                _argv_fingerprint(old_argv),
                "Best-effort restore returned and post-check completed.",
            )
        )
        if journal is not None:
            if restored:
                try:
                    journal.advance(
                        "restore-native-verified", restored_identifier=restored_identifier
                    )
                    journal.finalize_metadata(restored_identifier, tuple(old_argv), restored=True)
                    journal.advance(
                        "restored", restored_identifier=restored_identifier, outcome_uncertain=False
                    )
                except (OSError, ValueError) as metadata_exc:
                    return ReplacementReceipt(
                        session_id,
                        None,
                        False,
                        True,
                        restored_identifier,
                        error
                        + f" Restore verified; local metadata completion failed: {metadata_exc}",
                        True,
                    )
            else:
                journal.advance(
                    "restore-unverified", restored_identifier=restored_identifier, error=error
                )
        return ReplacementReceipt(
            session_id,
            None,
            False,
            True,
            restored_identifier,
            error
            + (f" {audit_error}" if audit_error else "")
            + (" Restore did not pass its configuration check." if not restored else ""),
            not restored or cleanup_uncertain,
        )
    except Exception as restore_exc:
        if isinstance(restore_exc, ReplacementCreateError):
            restored_identifier = restore_exc.created_identifier or restored_identifier
        if journal is not None:
            with contextlib.suppress(OSError):
                journal.advance(
                    "restore-unverified",
                    restored_identifier=restored_identifier,
                    outcome_uncertain=True,
                    error=f"Restore failed: {restore_exc}",
                )
        record(
            ReplacementAuditEvent(
                plan.plan_id,
                session_id,
                "restore",
                "failed",
                _argv_fingerprint(old_argv),
                f"Best-effort restore failed: {type(restore_exc).__name__}.",
            )
        )
        return ReplacementReceipt(
            session_id,
            None,
            False,
            True,
            restored_identifier,
            error + f" Restore failed: {type(restore_exc).__name__}: {restore_exc}",
            True,
        )


def replace_non_project_mutagen_session(
    request: ReplacementRequest,
    client: MutagenClient,
    *,
    consent: bool,
    audit: Callable[[ReplacementAuditEvent], None],
    kind: str = "sync",
    journal_root: str | Path | None = None,
) -> ReplacementReceipt:
    """Run the reviewed coordinator with the real Mutagen CLI adapter."""
    from mutaui.adapters.settings import settings_path
    from mutaui.services.replacement_journal import ReplacementJournal

    if not consent or kind != request.kind:
        raise ValueError("An explicitly consented matching replacement kind is required.")
    planner = client.action_planner
    # Claim before creating any durable evidence. A failed replay must never
    # close the first invocation's lease or overwrite its recovery journal.
    execution = planner.claim_execution(request.plan)
    try:
        root = (
            Path(journal_root)
            if journal_root is not None
            else settings_path().with_name("replacement-journal")
        )
        with ReplacementJournal(root, request.previous_session_identifier) as journal:
            receipt = replace_non_project_session(
                request,
                MutagenReplacementBackend(client, kind),
                consent=consent,
                audit=audit,
                journal=journal,
            )
    except Exception:
        planner.finish_execution(
            execution,
            verified_target_ids=(),
            outcome="replacement execution failed; inspect exact-ID audit and refresh",
        )
        raise
    planner.finish_execution(
        execution,
        verified_target_ids=execution.plan.target_ids if receipt.verified else (),
        outcome=(
            f"replacement verified as {receipt.new_session_identifier}"
            if receipt.verified
            else "replacement did not verify; inspect restore status and exact-ID audit"
        ),
    )
    return receipt
