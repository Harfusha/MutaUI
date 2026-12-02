"""Operational audit file rotation, retention and safety rules."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from mutaui.adapters.private_files import flush_directory, profile_lock

MAX_AUDIT_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB per audit file
MAX_AUDIT_BACKUPS = 3  # Keep up to 3 rotated copies (.1, .2, .3)
MAX_AUDIT_RECORD_BYTES = 64 * 1024


class AuditRetentionError(OSError):
    """Raised when writing to an audit file violates safety or retention rules."""


def _regular_metadata(path: Path) -> os.stat_result | None:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or getattr(metadata, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise AuditRetentionError(
            "Audit paths must be regular files without links or reparse points."
        )
    return metadata


def safe_append_audit_record(
    path: Path | str,
    record: dict[str, object],
    *,
    max_bytes: int = MAX_AUDIT_FILE_BYTES,
    max_backups: int = MAX_AUDIT_BACKUPS,
) -> None:
    """Serialize cooperating writers and append one bounded, durable JSONL record."""
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("Audit byte limit must be a positive integer.")
    if type(max_backups) is not int or not 1 <= max_backups <= 32:
        raise ValueError("Audit backup count must be between 1 and 32.")
    payload = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(payload) > MAX_AUDIT_RECORD_BYTES:
        raise AuditRetentionError("Audit record exceeds the size limit.")
    audit_path = Path(path).expanduser().absolute()
    with profile_lock(audit_path.parent):
        _append_locked(audit_path, payload, max_bytes=max_bytes, max_backups=max_backups)


def _append_locked(audit_path: Path, payload: bytes, *, max_bytes: int, max_backups: int) -> None:
    metadata = _regular_metadata(audit_path)
    expected_identity: tuple[int, int] | None = None
    expected_generation: tuple[int, int, int] | None = None
    if metadata is not None:
        read_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        read_descriptor = os.open(audit_path, read_flags)
        with os.fdopen(read_descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
                raise AuditRetentionError("Audit path must be a regular file.")
            if (metadata.st_dev, metadata.st_ino) != (opened.st_dev, opened.st_ino):
                raise AuditRetentionError("Audit file changed before inspection.")
            expected_identity = (opened.st_dev, opened.st_ino)
            expected_generation = (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
            stream.seek(0, os.SEEK_END)
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    raise AuditRetentionError("Audit file ends with an incomplete record.")

    if metadata is not None and metadata.st_size >= max_bytes:
        rotate_audit_file(audit_path, max_backups=max_backups)
        if audit_path.exists():
            raise AuditRetentionError("Audit rotation did not remove the original path.")
        expected_identity = None
        expected_generation = None

    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_APPEND
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    if expected_identity is None:
        flags |= os.O_EXCL
    descriptor = os.open(audit_path, flags, 0o600)
    try:
        opened = os.fstat(descriptor)
        current = _regular_metadata(audit_path)
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or getattr(opened, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise AuditRetentionError("Audit path must be a regular file.")
        if current is None or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise AuditRetentionError("Audit file changed before append.")
        if expected_identity is not None and (opened.st_dev, opened.st_ino) != expected_identity:
            raise AuditRetentionError("Audit file changed before append.")
        if expected_generation is not None and expected_generation != (
            opened.st_size,
            opened.st_mtime_ns,
            opened.st_ctime_ns,
        ):
            raise AuditRetentionError("Audit file changed before append.")
        if os.write(descriptor, payload) != len(payload):
            raise AuditRetentionError("Audit record write was incomplete.")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if expected_identity is None:
        flush_directory(audit_path.parent)


def rotate_audit_file(path: Path, *, max_backups: int = MAX_AUDIT_BACKUPS) -> None:
    """Rotate path to path.1, path.1 to path.2, etc., safely removing the oldest."""
    if type(max_backups) is not int or not 1 <= max_backups <= 32:
        raise ValueError("Audit backup count must be between 1 and 32.")
    with profile_lock(path.parent):
        _rotate_locked(path, max_backups=max_backups)


def _rotate_locked(path: Path, *, max_backups: int) -> None:
    # Validate all participating names before changing any of them.
    for index in range(max_backups + 1):
        _regular_metadata(path if index == 0 else path.with_name(f"{path.name}.{index}"))
    for i in range(max_backups, 0, -1):
        src = path.with_name(f"{path.name}.{i - 1}" if i > 1 else path.name)
        dst = path.with_name(f"{path.name}.{i}")
        if i == max_backups and dst.exists():
            dst.unlink(missing_ok=True)
        if src.exists():
            os.replace(src, dst)
    flush_directory(path.parent)


def audit_file_status(path: Path | str) -> dict[str, Any]:
    """Inspect size, record count, and retention state of an operational audit file."""
    audit_path = Path(path).expanduser().absolute()
    if not audit_path.exists() or not audit_path.is_file():
        return {"exists": False, "bytes": 0, "records": 0, "backups": 0}
    size = audit_path.stat().st_size
    records = 0
    remaining = MAX_AUDIT_FILE_BYTES + MAX_AUDIT_RECORD_BYTES
    try:
        with audit_path.open("rb") as stream:
            while remaining:
                chunk = stream.read(min(remaining, 64 * 1024))
                if not chunk:
                    break
                records += chunk.count(b"\n")
                remaining -= len(chunk)
    except OSError:
        pass
    backups = sum(
        1 for i in range(1, 10) if audit_path.with_name(f"{audit_path.name}.{i}").exists()
    )
    return {
        "exists": True,
        "bytes": size,
        "records": records,
        "records_truncated": size > MAX_AUDIT_FILE_BYTES + MAX_AUDIT_RECORD_BYTES,
        "backups": backups,
        "max_bytes": MAX_AUDIT_FILE_BYTES,
        "max_backups": MAX_AUDIT_BACKUPS,
    }
