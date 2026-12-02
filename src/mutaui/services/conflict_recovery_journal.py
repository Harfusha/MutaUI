"""Durable Linux recovery records; callers must still validate recovery authority."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import cast
from uuid import uuid4


class RecoveryJournalError(RuntimeError):
    """The journal cannot safely be used or contains an incomplete record."""


_RECORD_NAME = re.compile(r"[0-9a-f]{32}\.json\Z")
_PENDING_NAME = re.compile(r"[0-9a-f]{32}\.pending\Z")
_MAX_RECORD_BYTES = 65536
_REQUIRED_FIELDS = {
    "session",
    "target",
    "quarantine",
    "proposal",
    "backup",
    "original_device",
    "original_inode",
    "proposal_device",
    "proposal_inode",
    "proposal_sha256",
    "target_directory_device",
    "target_directory_inode",
    "quarantine_directory_device",
    "quarantine_directory_inode",
    "original_sha256",
    "native_digest",
}


@dataclass(frozen=True)
class RecoveryJournalIssue:
    """An entry that is visible for review but cannot authorize a recovery."""

    name: str
    message: str


@dataclass(frozen=True)
class RecoveryJournalInspection:
    """Read-only inventory; valid records survive corruption of another entry."""

    records: dict[str, dict[str, str]]
    issues: tuple[RecoveryJournalIssue, ...] = ()
    pending: tuple[str, ...] = ()


def _valid_record(record: object) -> bool:
    if not isinstance(record, dict) or set(record) != _REQUIRED_FIELDS:
        return False
    if not all(isinstance(value, str) and value and "\0" not in value for value in record.values()):
        return False
    paths = [record[key] for key in ("target", "quarantine", "proposal", "backup")]
    if sys.platform == "win32":
        for value in paths:
            path = Path(value)
            for component in path.parts[1:]:
                if (
                    ":" in component
                    or component.endswith((".", " "))
                    or PureWindowsPath(component).is_reserved()
                ):
                    return False
    return (
        all(os.path.isabs(path) and os.path.normpath(path) == path for path in paths)
        and len({os.path.normcase(path) for path in paths}) == len(paths)
        and all(
            record[key].isascii() and record[key].isdigit()
            for key in (
                "original_device",
                "original_inode",
                "proposal_device",
                "proposal_inode",
                "target_directory_device",
                "target_directory_inode",
                "quarantine_directory_device",
                "quarantine_directory_inode",
            )
        )
        and all(
            re.fullmatch(r"[0-9a-f]{64}", record[key]) is not None
            for key in ("original_sha256", "proposal_sha256")
        )
    )


@contextmanager
def _journal_directory(
    root: Path, *, create: bool
) -> Iterator[int]:  # mutaui-native-body: linux.conflict_recovery_journal.journal_directory
    from mutaui.services.conflict_resolver import _open_posix_directory_chain

    if sys.platform != "linux" or not root.is_absolute() or not root.name:
        raise RecoveryJournalError("A safe Linux journal directory is required.")
    descriptors: list[int] = []
    journal = -1
    try:
        descriptors, parent_identities = _open_posix_directory_chain(root.parent)
        parent = descriptors[-1]
        if create:
            try:
                os.mkdir(root.name, 0o700, dir_fd=parent)
                os.fsync(parent)
            except FileExistsError:
                pass
        journal = os.open(root.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        info = os.fstat(journal)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise RecoveryJournalError("Journal directory is not private and owned by this user.")
        yield journal
        after = os.fstat(journal)
        if (info.st_uid, info.st_gid, info.st_mode) != (after.st_uid, after.st_gid, after.st_mode):
            raise RecoveryJournalError("Journal directory security changed during access.")
        current, identities = _open_posix_directory_chain(root)
        try:
            if identities != (*parent_identities, (info.st_dev, info.st_ino)):
                raise RecoveryJournalError("Journal directory changed during access.")
        finally:
            for descriptor in reversed(current):
                os.close(descriptor)
    except OSError as exc:
        raise RecoveryJournalError("Cannot safely access the recovery journal.") from exc
    finally:
        if journal >= 0:
            os.close(journal)
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _read_posix_entry(directory: int, name: str, *, pending: bool) -> dict[str, str] | None:
    if sys.platform != "linux":
        raise RecoveryJournalError("Recovery journal is unsupported on this platform.")
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.geteuid()
            or stat.S_IMODE(before.st_mode) & 0o077
            or before.st_nlink != 1
            or before.st_size > _MAX_RECORD_BYTES
        ):
            raise RecoveryJournalError("Unsafe recovery journal entry.")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            payload = stream.read(_MAX_RECORD_BYTES + 1)

        def identity(info: os.stat_result) -> tuple[int, ...]:
            return (
                info.st_dev,
                info.st_ino,
                info.st_uid,
                info.st_mode,
                info.st_nlink,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        if (
            identity(before) != identity(os.fstat(descriptor))
            or identity(before) != identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
            or len(payload) > _MAX_RECORD_BYTES
        ):
            raise RecoveryJournalError("Recovery journal entry changed during reading.")
        # A pending record has never authorized a namespace change. Its payload
        # may be incomplete after a crash, but it must still be a private file.
        if pending:
            return None
        try:
            record = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise RecoveryJournalError("Incomplete recovery journal entry.") from exc
        if not _valid_record(record):
            raise RecoveryJournalError("Invalid recovery journal entry.")
        return cast(dict[str, str], record)
    finally:
        os.close(descriptor)


def _inspect_posix_records(directory: int) -> RecoveryJournalInspection:
    if sys.platform != "linux":
        raise RecoveryJournalError("Recovery journal is unsupported on this platform.")
    records: dict[str, dict[str, str]] = {}
    issues: list[RecoveryJournalIssue] = []
    pending: list[str] = []
    for name in sorted(os.listdir(directory)):
        try:
            is_pending = _PENDING_NAME.fullmatch(name) is not None
            if not is_pending and not _RECORD_NAME.fullmatch(name):
                raise RecoveryJournalError("Unexpected recovery journal entry.")
            record = _read_posix_entry(directory, name, pending=is_pending)
            if record is None:
                pending.append(name)
            else:
                records[name] = record
        except (OSError, RecoveryJournalError) as exc:
            issues.append(RecoveryJournalIssue(name, str(exc)))
    return RecoveryJournalInspection(records, tuple(issues), tuple(pending))


def _read_records(directory: int) -> dict[str, dict[str, str]]:
    inspection = _inspect_posix_records(directory)
    if inspection.issues:
        issue = inspection.issues[0]
        raise RecoveryJournalError(f"{issue.name}: {issue.message}")
    return inspection.records


def inspect_recovery_journal(root: Path) -> RecoveryJournalInspection:
    """Inspect independently readable records without granting write authority."""
    if sys.platform == "win32":
        from mutaui.services.conflict_recovery_windows import inspect_windows_recovery_journal

        return inspect_windows_recovery_journal(root)
    with _journal_directory(root, create=False) as directory:
        return _inspect_posix_records(directory)


def list_recovery_records(root: Path) -> dict[str, dict[str, str]]:
    if sys.platform == "win32":
        from mutaui.services.conflict_recovery_windows import list_windows_recovery_records

        return list_windows_recovery_records(root)
    with _journal_directory(root, create=False) as directory:
        return _read_records(directory)


def create_recovery_record(root: Path, record: dict[str, str]) -> str:
    if sys.platform == "win32":
        from mutaui.services.conflict_recovery_windows import create_windows_recovery_record

        return create_windows_recovery_record(root, record)
    if sys.platform != "linux":
        raise RecoveryJournalError("Recovery journal is unsupported on this platform.")
    if not _valid_record(record):
        raise RecoveryJournalError("Invalid recovery record.")
    payload = json.dumps(record, sort_keys=True, ensure_ascii=True).encode("utf-8")
    if len(payload) > _MAX_RECORD_BYTES:
        raise RecoveryJournalError("Recovery record is too large.")
    with _journal_directory(root, create=True) as directory:
        _read_records(directory)
        name = f"{uuid4().hex}.json"
        pending = name.removesuffix(".json") + ".pending"
        descriptor = os.open(
            pending,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            _publish_posix_record(directory, pending, name)
            os.fsync(directory)
        finally:
            os.close(descriptor)
    return name


def _publish_posix_record(directory: int, pending: str, name: str) -> None:
    from mutaui.services.conflict_resolver import _posix_rename_no_replace

    _posix_rename_no_replace(directory, pending, directory, name)


def journaled_posix_quarantine_install(
    root: Path,
    record: dict[str, str],
    target_directory: int,
    original_fd: int,
    quarantine_directory: int,
    replacement_fd: int,
) -> str:
    """Record the exact operation before the first move; caller isolates sync observers."""
    from mutaui.services.conflict_resolver import (
        _open_posix_directory_chain,
        _posix_file_digest,
        _posix_quarantine_install,
    )

    if sys.platform != "linux" or not _valid_record(record):
        raise RecoveryJournalError("Invalid Linux recovery operation.")
    target, quarantine, proposal = (
        Path(record[key]) for key in ("target", "quarantine", "proposal")
    )
    for path in (target, quarantine, proposal):
        if str(path) != os.path.normpath(str(path)) or not path.name:
            raise RecoveryJournalError("Recovery paths must be normalized file paths.")

    def check_directory(path: Path, descriptor: int) -> None:
        descriptors, _ = _open_posix_directory_chain(path)
        try:
            expected, actual = os.fstat(descriptors[-1]), os.fstat(descriptor)
            if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
                raise RecoveryJournalError("Recovery directory changed.")
        finally:
            for item in reversed(descriptors):
                os.close(item)

    def check_authority() -> None:
        check_directory(target.parent, target_directory)
        check_directory(proposal.parent, target_directory)
        check_directory(quarantine.parent, quarantine_directory)
        for descriptor, prefix in (
            (target_directory, "target_directory"),
            (quarantine_directory, "quarantine_directory"),
        ):
            info = os.fstat(descriptor)
            if (str(info.st_dev), str(info.st_ino)) != (
                record[f"{prefix}_device"],
                record[f"{prefix}_inode"],
            ):
                raise RecoveryJournalError("Recovery directory differs from the record.")
        original = os.fstat(original_fd)
        if (
            str(original.st_dev) != record["original_device"]
            or str(original.st_ino) != record["original_inode"]
            or _posix_file_digest(original_fd) != record["original_sha256"]
        ):
            raise RecoveryJournalError("Original file no longer matches the recovery record.")
        replacement = os.fstat(replacement_fd)
        if (
            str(replacement.st_dev) != record["proposal_device"]
            or str(replacement.st_ino) != record["proposal_inode"]
            or _posix_file_digest(replacement_fd) != record["proposal_sha256"]
        ):
            raise RecoveryJournalError("Proposed file no longer matches the recovery record.")

    try:
        check_authority()
        name = create_recovery_record(root, record)
        check_authority()
        os.fsync(original_fd)
        os.fsync(replacement_fd)

        def persist_movement() -> None:
            os.fsync(target_directory)
            target_info, quarantine_info = (
                os.fstat(target_directory),
                os.fstat(quarantine_directory),
            )
            if (target_info.st_dev, target_info.st_ino) != (
                quarantine_info.st_dev,
                quarantine_info.st_ino,
            ):
                os.fsync(quarantine_directory)

        _posix_quarantine_install(
            target_directory,
            target.name,
            original_fd,
            quarantine_directory,
            quarantine.name,
            proposal.name,
            replacement_fd,
            persist_movement=persist_movement,
        )
    except OSError as exc:
        raise RecoveryJournalError("Cannot verify the recovery operation.") from exc
    return name


def restore_journaled_original(root: Path, name: str) -> None:
    """Restore only to a vacant name; caller must obtain consent and isolate observers."""
    if sys.platform == "win32":
        from mutaui.services.conflict_recovery_windows import restore_windows_journaled_original

        restore_windows_journaled_original(root, name)
        return
    from mutaui.services.conflict_resolver import (
        ConflictResolutionError,
        _linux_restore_quarantined,
        _open_posix_directory_chain,
        _posix_file_digest,
    )

    if sys.platform != "linux" or not _RECORD_NAME.fullmatch(name):
        raise RecoveryJournalError("Invalid recovery record name.")
    descriptors: list[int] = []
    original_fd = -1
    with _journal_directory(root, create=False) as journal_directory:
        records = _read_records(journal_directory)
        if name not in records:
            raise RecoveryJournalError("Recovery record is unavailable.")
        record = records[name]
        if record["proposal_device"] == "0" or record["proposal_inode"] == "0":
            raise RecoveryJournalError("A preparation record cannot restore files.")
        target, quarantine = Path(record["target"]), Path(record["quarantine"])
        try:
            target_chain, _ = _open_posix_directory_chain(target.parent)
            descriptors.extend(target_chain)
            quarantine_chain, _ = _open_posix_directory_chain(quarantine.parent)
            descriptors.extend(quarantine_chain)
            for descriptor, prefix in (
                (target_chain[-1], "target_directory"),
                (quarantine_chain[-1], "quarantine_directory"),
            ):
                info = os.fstat(descriptor)
                if (str(info.st_dev), str(info.st_ino)) != (
                    record[f"{prefix}_device"],
                    record[f"{prefix}_inode"],
                ):
                    raise RecoveryJournalError("Recovery directory differs from the record.")
            original_fd = os.open(
                quarantine.name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=quarantine_chain[-1],
            )
            original = os.fstat(original_fd)
            if (
                not stat.S_ISREG(original.st_mode)
                or str(original.st_dev) != record["original_device"]
                or str(original.st_ino) != record["original_inode"]
                or _posix_file_digest(original_fd) != record["original_sha256"]
            ):
                raise RecoveryJournalError("Quarantined file differs from the recovery record.")
            _linux_restore_quarantined(
                quarantine_chain[-1], quarantine.name, original_fd, target_chain[-1], target.name
            )
            os.fsync(target_chain[-1])
            if _posix_file_digest(original_fd) != record["original_sha256"]:
                raise RecoveryJournalError(
                    "Quarantined file changed during recovery; inspect both names."
                )
            for path, descriptor in (
                (target.parent, target_chain[-1]),
                (quarantine.parent, quarantine_chain[-1]),
            ):
                current, _ = _open_posix_directory_chain(path)
                try:
                    expected, actual = os.fstat(descriptor), os.fstat(current[-1])
                    if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
                        raise RecoveryJournalError(
                            "Recovery directory changed; inspect retained files."
                        )
                finally:
                    for item in reversed(current):
                        os.close(item)
        except (OSError, ConflictResolutionError) as exc:
            raise RecoveryJournalError("Recovery stopped; inspect retained files.") from exc
        finally:
            if original_fd >= 0:
                os.close(original_fd)
            for descriptor in reversed(descriptors):
                os.close(descriptor)
