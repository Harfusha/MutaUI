"""Private, local-only creation provenance for exact Mutagen session IDs."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from mutaui.adapters.private_files import (
    exclusive_private_write,
    flush_directory,
    profile_lock,
    read_private_bytes,
)

SCHEMA_VERSION = 1
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_RECORDS = 10_000
MAX_ARGUMENTS = 256
MAX_ARGUMENT_LENGTH = 16_384
_SECRET_SHAPED = re.compile(r"(?i)(?:password|token|secret|credential)\s*=")
_SECRET_FLAGS = {
    "--password",
    "--token",
    "--secret",
    "--credential",
    "--configuration-file",
}


class ProvenanceStoreError(ValueError):
    """Raised when saved creation provenance is unsafe or malformed."""


@dataclass(frozen=True, slots=True)
class SessionProvenance:
    session_identifier: str
    create_arguments: tuple[str, ...]
    created_at: str


@dataclass(frozen=True, slots=True)
class ProvenanceCapacity:
    record_count: int
    max_records: int
    file_bytes: int
    max_store_bytes: int
    is_near_limit: bool
    is_full: bool


class SessionProvenanceStore:
    """Atomic, non-portable store keyed only by native session identifier."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def capacity(self) -> ProvenanceCapacity:
        with profile_lock(self.path.parent):
            raw, records = self._read_snapshot()
            record_count = len(records)
            file_bytes = len(raw) if raw is not None else 0
        is_near_limit = record_count >= int(0.9 * MAX_RECORDS) or file_bytes >= int(
            0.9 * MAX_STORE_BYTES
        )
        is_full = record_count >= MAX_RECORDS or file_bytes >= MAX_STORE_BYTES
        return ProvenanceCapacity(
            record_count=record_count,
            max_records=MAX_RECORDS,
            file_bytes=file_bytes,
            max_store_bytes=MAX_STORE_BYTES,
            is_near_limit=is_near_limit,
            is_full=is_full,
        )

    def archive_inactive_records(
        self,
        active_session_ids: set[str] | list[str] | tuple[str, ...],
        *,
        archive_path: Path | None = None,
    ) -> tuple[int, int]:
        """Archive provenance records of sessions not in active_session_ids.

        Returns (archived_count, remaining_count).
        Active sessions are guaranteed to retain their provenance.
        """
        try:
            with profile_lock(self.path.parent):
                return self._archive_inactive_records(active_session_ids, archive_path=archive_path)
        except OSError as exc:
            raise ProvenanceStoreError(f"Could not archive creation provenance: {exc}") from exc

    def _archive_inactive_records(
        self,
        active_session_ids: set[str] | list[str] | tuple[str, ...],
        *,
        archive_path: Path | None,
    ) -> tuple[int, int]:
        active_set = {_validate_identifier(value) for value in active_session_ids}
        original, records = self._read_snapshot()
        inactive_records = {k: v for k, v in records.items() if k not in active_set}
        retained_records = {k: v for k, v in records.items() if k in active_set}
        if not inactive_records:
            return 0, len(retained_records)
        # An archive operation always preserves the removed records, including
        # callers that do not choose a destination explicitly.
        if archive_path is None:
            archive_path = self.path.with_name(f"{self.path.name}.archive.{uuid4().hex}.json")
        archive_path = Path(archive_path)
        if archive_path.absolute() == self.path.absolute():
            raise ProvenanceStoreError("The provenance archive must be a different file.")
        # Do not publish an archive after detecting drift. The final store
        # replacement independently compares the very same parsed raw snapshot.
        if read_private_bytes(self.path, limit=MAX_STORE_BYTES) != original:
            raise ProvenanceStoreError("Creation provenance changed during archival; reload.")
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        exclusive_private_write(archive_path, self._serialize(inactive_records))
        self._write(retained_records, expected=original, conflict_operation="archival")
        return len(inactive_records), len(retained_records)

    def get(self, session_identifier: str) -> SessionProvenance | None:
        records = self._read()
        raw = records.get(session_identifier)
        if raw is None:
            return None
        return self._decode_record(session_identifier, raw)

    def record(self, session_identifier: str, arguments: tuple[str, ...] | list[str]) -> None:
        try:
            with profile_lock(self.path.parent):
                self._record_locked(session_identifier, arguments)
        except OSError as exc:
            raise ProvenanceStoreError(f"Could not save creation provenance: {exc}") from exc

    def _record_locked(
        self, session_identifier: str, arguments: tuple[str, ...] | list[str]
    ) -> None:
        identifier = _validate_identifier(session_identifier)
        argv = _validate_create_arguments(arguments)
        original, records = self._read_snapshot()
        existing = records.get(identifier)
        if existing is not None:
            decoded = self._decode_record(identifier, existing)
            if decoded.create_arguments != argv:
                raise ProvenanceStoreError("Creation provenance for this exact ID already exists.")
            return
        if len(records) >= MAX_RECORDS:
            raise ProvenanceStoreError(
                "Creation provenance store is full (10,000 records). Archive inactive records to continue."
            )
        created_at = datetime.now(UTC).isoformat(timespec="seconds")
        records[identifier] = {
            "create_arguments": list(argv),
            "created_at": created_at,
            "integrity_sha256": _record_digest(identifier, argv, created_at),
        }
        self._write(records, expected=original)

    def _read(self) -> dict[str, Any]:
        return self._read_snapshot()[1]

    def _read_snapshot(self) -> tuple[bytes | None, dict[str, Any]]:
        """Read and validate exactly the bytes used for a later optimistic CAS."""
        if self.path.is_symlink():
            raise ProvenanceStoreError("Creation provenance file cannot be a symbolic link.")
        try:
            raw = read_private_bytes(self.path, limit=MAX_STORE_BYTES)
            if raw is None:
                return None, {}
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ProvenanceStoreError(
                f"Creation provenance file is unreadable or malformed: {exc}"
            ) from exc
        if not isinstance(payload, dict) or set(payload) != {"schema_version", "records"}:
            raise ProvenanceStoreError("Creation provenance file has an invalid schema.")
        if payload.get("schema_version") != SCHEMA_VERSION:
            raise ProvenanceStoreError("Creation provenance schema is unsupported.")
        records = payload.get("records")
        if not isinstance(records, dict) or len(records) > MAX_RECORDS:
            raise ProvenanceStoreError(
                "Creation provenance records are invalid or exceed the limit."
            )
        for identifier, record in records.items():
            _validate_identifier(identifier)
            self._decode_record(identifier, record)
        return raw, records

    def _decode_record(self, identifier: str, raw: Any) -> SessionProvenance:
        if not isinstance(raw, dict) or set(raw) != {
            "create_arguments",
            "created_at",
            "integrity_sha256",
        }:
            raise ProvenanceStoreError("Creation provenance record has an invalid shape.")
        argv = _validate_create_arguments(raw["create_arguments"])
        created_at = raw["created_at"]
        digest = raw["integrity_sha256"]
        if not isinstance(created_at, str) or len(created_at) > 64:
            raise ProvenanceStoreError("Creation provenance timestamp is invalid.")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ProvenanceStoreError("Creation provenance integrity digest is invalid.")
        if not hmac.compare_digest(digest, _record_digest(identifier, argv, created_at)):
            raise ProvenanceStoreError("Creation provenance integrity check failed.")
        return SessionProvenance(identifier, argv, created_at)

    @staticmethod
    def _serialize(records: dict[str, Any]) -> bytes:
        payload = json.dumps(
            {"schema_version": SCHEMA_VERSION, "records": records},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(payload) > MAX_STORE_BYTES:
            raise ProvenanceStoreError(
                "Creation provenance exceeds the size limit; archive inactive records."
            )
        return payload

    def _write(
        self, records: dict[str, Any], *, expected: bytes | None, conflict_operation: str = "save"
    ) -> None:
        payload = self._serialize(records)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise ProvenanceStoreError("Creation provenance file cannot be a symbolic link.")
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self.path.parent,
                prefix=".session-provenance-",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                if os.name != "nt":
                    os.chmod(temp_path, stat.S_IRUSR | stat.S_IWUSR)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if read_private_bytes(self.path, limit=MAX_STORE_BYTES) != expected:
                raise ProvenanceStoreError(f"Creation provenance changed during {conflict_operation}; reload.")
            os.replace(temp_path, self.path)
            flush_directory(self.path.parent)
        except OSError as exc:
            raise ProvenanceStoreError(f"Could not save creation provenance: {exc}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def _validate_identifier(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 2048
        or any(character.isspace() or ord(character) < 32 for character in value)
        or value.startswith("-")
    ):
        raise ProvenanceStoreError("A valid exact native session identifier is required.")
    return value


def _validate_create_arguments(arguments: object) -> tuple[str, ...]:
    if not isinstance(arguments, (list, tuple)) or not 4 <= len(arguments) <= MAX_ARGUMENTS:
        raise ProvenanceStoreError("Creation provenance needs a bounded create argument list.")
    argv = tuple(arguments)
    if argv[0] not in {"sync", "forward"} or argv[1] != "create":
        raise ProvenanceStoreError("Only exact native session create arguments can be recorded.")
    if any(
        not isinstance(argument, str)
        or not argument
        or len(argument) > MAX_ARGUMENT_LENGTH
        or "\x00" in argument
        or _SECRET_SHAPED.search(argument)
        for argument in argv
    ):
        raise ProvenanceStoreError(
            "Creation provenance contains invalid or secret-shaped arguments."
        )
    if any(
        argument.casefold() in {"--all", "--all=true"}
        or argument.split("=", 1)[0].casefold() in _SECRET_FLAGS
        for argument in argv
    ):
        raise ProvenanceStoreError("Broad or sensitive create options cannot be recorded.")
    return argv


def _record_digest(identifier: str, argv: tuple[str, ...], created_at: str) -> str:
    canonical = json.dumps(
        {
            "session_identifier": identifier,
            "create_arguments": list(argv),
            "created_at": created_at,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
