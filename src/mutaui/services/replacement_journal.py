"""Durable exact-ID replacement receipts and consented restart reconciliation.

A journal is written before the first destructive command. Recovery never infers
ownership from a session name, endpoint pair, or an inventory delta. A create
whose returned ID was lost remains uncertain instead of creating a duplicate.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mutaui.adapters.private_files import (
    atomic_private_write,
    flush_directory,
    profile_lock,
    read_private_bytes,
)

if TYPE_CHECKING:
    from mutaui.services.replacement import (
        ReplacementAuditEvent,
        ReplacementBackend,
        ReplacementReceipt,
        ReplacementRequest,
    )

MAX_RECORD_BYTES = 512 * 1024
MAX_RECORDS = 1000
COMPLETED_RETENTION = 32
_TERMINAL_PHASES = frozenset({"completed", "restored", "aborted"})
_PHASES = _TERMINAL_PHASES | {
    "prepared",
    "terminating",
    "terminated",
    "creating",
    "created",
    "native-verified",
    "restore-native-verified",
    "failed",
    "cleaning",
    "cleaned",
    "restoring",
    "restore-created",
    "restore-unverified",
}
_OPERATIONS = frozenset({"", "terminating", "creating", "cleaning", "restoring"})


class ReplacementJournalError(OSError):
    """Recovery evidence is missing, invalid, stale, or cannot be persisted."""


@dataclass(frozen=True, slots=True)
class ReplacementRecoveryRecord:
    transaction_id: str
    session_identifier: str
    kind: str
    phase: str
    operation_phase: str
    source_sha256: str
    old_create_arguments: tuple[str, ...]
    new_create_arguments: tuple[str, ...]
    old_configuration: dict[str, object]
    new_configuration: dict[str, object]
    previous_paused: bool
    new_identifier: str | None = None
    restored_identifier: str | None = None
    outcome_uncertain: bool = False
    error: str = ""

    @property
    def pending(self) -> bool:
        return self.phase not in _TERMINAL_PHASES


def _record_name(identifier: str) -> str:
    return hashlib.sha256(identifier.encode("utf-8")).hexdigest() + ".json"


def _identifier(value: object, *, optional: bool = False) -> bool:
    return (optional and value is None) or (
        isinstance(value, str)
        and not value.startswith("-")
        and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value))
    )


def _decode(payload: bytes) -> ReplacementRecoveryRecord:
    try:
        raw: Any = json.loads(payload)
        if not isinstance(raw, dict) or set(raw) != {"schema_version", "record"}:
            raise ValueError("Invalid envelope")
        if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
            raise ValueError("Unsupported schema")
        fields = raw["record"]
        if not isinstance(fields, dict) or set(fields) != set(
            ReplacementRecoveryRecord.__dataclass_fields__
        ):
            raise ValueError("Invalid record fields")
        if not _identifier(fields["transaction_id"]) or not _identifier(
            fields["session_identifier"]
        ):
            raise ValueError("Invalid transaction or session identifier")
        if fields["kind"] not in {"sync", "forward"} or fields["phase"] not in _PHASES:
            raise ValueError("Invalid kind or phase")
        if fields["operation_phase"] not in _OPERATIONS:
            raise ValueError("Invalid operation phase")
        if not isinstance(fields["source_sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", fields["source_sha256"]
        ):
            raise ValueError("Invalid source digest")
        for name in ("old_create_arguments", "new_create_arguments"):
            arguments = fields[name]
            if (
                not isinstance(arguments, list)
                or not 4 <= len(arguments) <= 256
                or arguments[:2] != [fields["kind"], "create"]
                or any(
                    not isinstance(arg, str) or not arg or len(arg) > 16384 or "\0" in arg
                    for arg in arguments
                )
                or any(arg.casefold() in {"--all", "--all=true"} for arg in arguments)
            ):
                raise ValueError("Invalid creation command")
            fields[name] = tuple(arguments)
        if not all(
            isinstance(fields[name], dict) for name in ("old_configuration", "new_configuration")
        ):
            raise ValueError("Invalid native configuration")
        if (
            type(fields["previous_paused"]) is not bool
            or type(fields["outcome_uncertain"]) is not bool
        ):
            raise ValueError("Invalid state flag")
        if not all(
            _identifier(fields[name], optional=True)
            for name in ("new_identifier", "restored_identifier")
        ):
            raise ValueError("Invalid returned identifier")
        if not isinstance(fields["error"], str) or len(fields["error"]) > 8192:
            raise ValueError("Invalid error description")
        # Reject nonfinite or otherwise nonportable configuration values too.
        json.dumps(fields, allow_nan=False)
        return ReplacementRecoveryRecord(**fields)
    except (ValueError, TypeError, RecursionError, UnicodeError) as exc:
        raise ReplacementJournalError(
            "Replacement recovery journal is invalid; preserve it for review."
        ) from exc


def _records(root: Path) -> tuple[tuple[Path, ReplacementRecoveryRecord], ...]:
    if root.is_symlink():
        raise ReplacementJournalError("Replacement journal directory cannot be a symbolic link.")
    if not root.exists():
        return ()
    result: list[tuple[Path, ReplacementRecoveryRecord]] = []
    for path in root.iterdir():
        if path.name.startswith("."):
            # Atomic-write scratch files are never promoted to recovery evidence.
            continue
        if not re.fullmatch(r"[0-9a-f]{64}\.json", path.name) or len(result) >= MAX_RECORDS:
            raise ReplacementJournalError(
                "Replacement journal contains an unexpected entry or exceeds its limit."
            )
        payload = read_private_bytes(path, limit=MAX_RECORD_BYTES)
        if payload is None:
            continue
        record = _decode(payload)
        if path.name != _record_name(record.session_identifier):
            raise ReplacementJournalError(
                "Replacement journal filename does not match its exact session."
            )
        result.append((path, record))
    return tuple(result)


def pending_replacements(root: str | Path) -> tuple[ReplacementRecoveryRecord, ...]:
    """Read pending records without issuing native commands or changing data."""
    return tuple(record for _path, record in _records(Path(root)) if record.pending)


class ReplacementJournal:
    """One profile-serialized, durable transaction for a previous exact ID."""

    def __init__(self, root: Path, session_identifier: str) -> None:
        if not _identifier(session_identifier):
            raise ReplacementJournalError("Invalid exact session identifier for recovery journal.")
        self.root = root
        self.path = root / _record_name(session_identifier)
        self.session_identifier = session_identifier
        self.record: ReplacementRecoveryRecord | None = None
        self._lock: AbstractContextManager[None] | None = None
        self._source: bytes | None = None

    def __enter__(self) -> ReplacementJournal:
        if self.root.is_symlink():
            raise ReplacementJournalError(
                "Replacement journal directory cannot be a symbolic link."
            )
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lock = profile_lock(self.root)
        self._lock.__enter__()
        try:
            self._source = read_private_bytes(self.path, limit=MAX_RECORD_BYTES)
            self.record = _decode(self._source) if self._source is not None else None
            return self
        except BaseException:
            self._lock.__exit__(None, None, None)
            self._lock = None
            raise

    def __exit__(self, *_args: object) -> None:
        if self._lock is not None:
            self._lock.__exit__(None, None, None)
            self._lock = None

    def begin(self, request: ReplacementRequest) -> None:
        if self.record is not None and self.record.pending:
            raise ReplacementJournalError(
                "An interrupted replacement needs review before another replacement of this session."
            )
        records = _records(self.root)
        if len(records) >= MAX_RECORDS and self.record is None:
            raise ReplacementJournalError(
                "Replacement journal is full; review pending recovery records."
            )
        self._save(
            ReplacementRecoveryRecord(
                transaction_id=request.plan.plan_id,
                session_identifier=request.previous_session_identifier,
                kind=request.kind,
                phase="prepared",
                operation_phase="",
                source_sha256=request.source_sha256,
                old_create_arguments=request.old_create_arguments,
                new_create_arguments=request.new_create_arguments,
                old_configuration=dict(request.old_configuration),
                new_configuration=dict(request.new_configuration),
                previous_paused=request.previous_paused,
            )
        )

    def advance(
        self,
        phase: str,
        *,
        new_identifier: str | None = None,
        restored_identifier: str | None = None,
        outcome_uncertain: bool | None = None,
        error: str | None = None,
    ) -> None:
        if self.record is None or phase not in _PHASES:
            raise ReplacementJournalError(
                "Recovery transaction is not prepared or phase is invalid."
            )
        self._save(
            replace(
                self.record,
                phase=phase,
                operation_phase=phase if phase in _OPERATIONS else self.record.operation_phase,
                new_identifier=new_identifier or self.record.new_identifier,
                restored_identifier=restored_identifier or self.record.restored_identifier,
                outcome_uncertain=(
                    outcome_uncertain
                    if outcome_uncertain is not None
                    else True
                    if phase in {"creating", "restoring"}
                    else self.record.outcome_uncertain
                ),
                error=error[:8192] if error is not None else self.record.error,
            )
        )
        if phase in _TERMINAL_PHASES:
            completed = [
                (path, record)
                for path, record in _records(self.root)
                if not record.pending and path != self.path
            ]
            completed.sort(key=lambda item: item[0].stat().st_mtime_ns, reverse=True)
            for path, _record in completed[COMPLETED_RETENTION - 1 :]:
                path.unlink()
            flush_directory(self.root)

    def finalize_metadata(
        self,
        identifier: str,
        arguments: tuple[str, ...],
        *,
        restored: bool = False,
    ) -> None:
        """Persist verified creation provenance and fresh local preferences before completion."""
        from mutaui.adapters.settings import validate_settings, write_settings
        from mutaui.services.replacement import migrate_replacement_preferences
        from mutaui.services.session_provenance import SessionProvenanceStore

        if self.record is None:
            raise ReplacementJournalError("No replacement is prepared for metadata completion.")
        expected_id = self.record.restored_identifier if restored else self.record.new_identifier
        expected_args = (
            self.record.old_create_arguments if restored else self.record.new_create_arguments
        )
        if identifier != expected_id or arguments != expected_args:
            raise ReplacementJournalError(
                "Local metadata differs from the verified exact-ID transaction."
            )
        profile = self.root.parent
        with profile_lock(profile):
            SessionProvenanceStore(profile / "session-provenance.json").record(
                identifier, arguments
            )
            settings_file = profile / "settings.json"
            original = read_private_bytes(settings_file)
            if original is None:
                return
            try:
                loaded = validate_settings(json.loads(original))
            except (ValueError, TypeError, RecursionError) as exc:
                raise ReplacementJournalError(
                    "Local settings are invalid; preserve them before recovery."
                ) from exc
            if loaded.warnings:
                raise ReplacementJournalError(
                    "Local settings need review before metadata recovery: "
                    + "; ".join(loaded.warnings)
                )
            candidate = migrate_replacement_preferences(
                loaded.values,
                self.session_identifier,
                identifier,
                self.record.kind,
                replacement_verified=not restored,
            )
            if candidate != loaded.values:
                if read_private_bytes(settings_file) != original:
                    raise ReplacementJournalError(
                        "Local settings changed during metadata recovery."
                    )
                write_settings(settings_file, candidate)

    def _save(self, record: ReplacementRecoveryRecord) -> None:
        if self._lock is None:
            raise ReplacementJournalError("Recovery journal must be locked before writing.")
        if record.session_identifier != self.session_identifier:
            raise ReplacementJournalError("Recovery journal is bound to another exact session.")
        payload = json.dumps(
            {"schema_version": 1, "record": asdict(record)},
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(payload) > MAX_RECORD_BYTES:
            raise ReplacementJournalError("Replacement recovery record exceeds the size limit.")
        _decode(payload)
        if read_private_bytes(self.path, limit=MAX_RECORD_BYTES) != self._source:
            raise ReplacementJournalError("Replacement journal changed outside this transaction.")
        atomic_private_write(self.path, payload)
        self._source = payload
        self.record = record


def recover_replacement(
    root: str | Path,
    session_identifier: str,
    backend: ReplacementBackend,
    *,
    consent: bool,
    reviewed_record: ReplacementRecoveryRecord,
    audit: Callable[[ReplacementAuditEvent], None],
) -> ReplacementReceipt:
    """Reconcile a restart with fresh consent; never guess a lost created ID."""
    from mutaui.services.replacement import (
        ReplacementAuditEvent,
        ReplacementCreateError,
        ReplacementReceipt,
        _argv_fingerprint,
    )

    if not consent:
        raise ValueError("Explicit consent is required to recover a replacement.")
    with ReplacementJournal(Path(root), session_identifier) as journal:
        record = journal.record
        if record is None or not record.pending:
            raise ReplacementJournalError("No pending replacement exists for this exact session.")
        if record != reviewed_record:
            raise ReplacementJournalError(
                "Replacement recovery record changed after review; open a new preview."
            )
        audit(
            ReplacementAuditEvent(
                record.transaction_id,
                session_identifier,
                "restart-recovery",
                "prepared",
                _argv_fingerprint(record.old_create_arguments),
                "Consented recovery of a durable exact-ID transaction.",
            )
        )
        try:
            old_exists = backend.session_exists(session_identifier)
            new_exists = bool(
                record.new_identifier and backend.session_exists(record.new_identifier)
            )
            restored_exists = bool(
                record.restored_identifier and backend.session_exists(record.restored_identifier)
            )
            if old_exists:
                if (
                    # A durable terminating phase precedes dispatch; a restart
                    # cannot establish whether the unacknowledged command will
                    # still complete, even when the legacy flag is false.
                    record.phase == "terminating"
                    or (
                        record.operation_phase == "terminating"
                        and record.outcome_uncertain
                    )
                    or new_exists
                    or restored_exists
                    or backend.current_fingerprint(session_identifier) != record.source_sha256
                ):
                    raise ReplacementJournalError(
                        "Native sessions changed; inspect the exact IDs before recovery."
                    )
                journal.advance("aborted", outcome_uncertain=False)
                return ReplacementReceipt(
                    session_identifier,
                    None,
                    False,
                    False,
                    None,
                    "Original session still exists; no recovery command was needed.",
                    False,
                )
            if new_exists and restored_exists:
                raise ReplacementJournalError(
                    "Both the recorded replacement and restore are present; "
                    "inspect their exact IDs before recovery."
                )
            if new_exists:
                # The cleanup command may still complete after a timeout or
                # interruption. A still-present ID is not a verified survivor.
                # This phase is durable before dispatch; the uncertainty flag
                # need not have been updated after a failed cleanup.
                if record.phase == "cleaning":
                    raise ReplacementJournalError(
                        "Replacement cleanup is still uncertain; "
                        "inspect the exact ID before recovery."
                    )
                assert record.new_identifier is not None
                if not backend.verify(record.new_identifier, record.new_configuration):
                    raise ReplacementJournalError(
                        "Known replacement does not match the reviewed configuration."
                    )
                if not record.previous_paused and record.phase != "native-verified":
                    backend.resume_exact(record.new_identifier)
                journal.advance("native-verified", outcome_uncertain=False)
                journal.finalize_metadata(record.new_identifier, record.new_create_arguments)
                journal.advance("completed", outcome_uncertain=False)
                return ReplacementReceipt(
                    session_identifier, record.new_identifier, True, False, None, "", False
                )
            if restored_exists:
                assert record.restored_identifier is not None
                if not backend.verify(record.restored_identifier, record.old_configuration):
                    raise ReplacementJournalError(
                        "Known restore does not match the original configuration."
                    )
                if not record.previous_paused and record.phase != "restore-native-verified":
                    backend.resume_exact(record.restored_identifier)
                journal.advance("restore-native-verified", outcome_uncertain=False)
                journal.finalize_metadata(
                    record.restored_identifier, record.old_create_arguments, restored=True
                )
                journal.advance("restored", outcome_uncertain=False)
                return ReplacementReceipt(
                    session_identifier, None, False, True, record.restored_identifier, "", False
                )
            if record.operation_phase not in {"terminating", "cleaning"} and not (
                record.phase == "failed"
                and record.operation_phase == "creating"
                and not record.outcome_uncertain
            ):
                raise ReplacementJournalError(
                    "A create outcome is unknown; inspect native sessions. Recovery will not create a duplicate."
                )
            journal.advance("restoring")
            restored_identifier = backend.create(record.old_create_arguments)
            journal.advance("restore-created", restored_identifier=restored_identifier)
            if not backend.verify(restored_identifier, record.old_configuration):
                raise ReplacementJournalError(
                    "Restored session did not pass the configuration check."
                )
            if not record.previous_paused:
                backend.resume_exact(restored_identifier)
            journal.advance("restore-native-verified", outcome_uncertain=False)
            journal.finalize_metadata(
                restored_identifier, record.old_create_arguments, restored=True
            )
            journal.advance("restored", outcome_uncertain=False)
            return ReplacementReceipt(
                session_identifier, None, False, True, restored_identifier, "", False
            )
        except Exception as exc:
            current = journal.record or record
            created_identifier = (
                exc.created_identifier
                if isinstance(exc, ReplacementCreateError)
                and current.operation_phase == "restoring"
                else None
            )
            error = f"Restart recovery remains uncertain: {exc}"
            if created_identifier:
                try:
                    journal.advance(
                        "restore-unverified",
                        restored_identifier=created_identifier,
                        outcome_uncertain=True,
                        error=error,
                    )
                except OSError as journal_exc:
                    error += f" Recovery journal update failed: {journal_exc}"
                current = journal.record or current
            return ReplacementReceipt(
                session_identifier,
                current.new_identifier,
                False,
                current.operation_phase == "restoring",
                current.restored_identifier or created_identifier,
                error,
                True,
            )
