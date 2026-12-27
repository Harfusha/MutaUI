"""Execute approved project bytes without changing native project identity.

Mutagen derives its working directory and lock filename from --project-file.
An approved sibling YAML preserves relative-path and hook working-directory
semantics. A lease holds the original native lock while Mutagen operates on a
private lock copy; native state is published back before the lease is released.
An interrupted operation leaves a durable receipt and both reviewed files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from mutaui.adapters.private_files import (
    atomic_private_write,
    exclusive_private_write,
    flush_directory,
    read_private_bytes,
)

_IDENTIFIER = re.compile(r"proj_[A-Za-z0-9]{43}")
_MUTEXES: dict[str, threading.Lock] = {}
_MUTEX_GUARD = threading.Lock()


class ProjectExecutionError(OSError):
    """The reviewed project cannot be executed or reconciled safely."""


class ProjectRecoveryChanged(ProjectExecutionError):
    """The reviewed recovery receipt set changed before reconciliation."""


def _identifier(payload: bytes | None) -> str | None:
    if not payload:
        return None
    try:
        value = payload.decode("ascii")
    except UnicodeError as exc:
        raise ProjectExecutionError("Native project lock contains an invalid identifier.") from exc
    if not _IDENTIFIER.fullmatch(value):
        raise ProjectExecutionError("Native project lock contains an invalid identifier.")
    return value


def project_lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _path_mutex(path: Path) -> threading.Lock:
    key = os.path.normcase(os.path.realpath(path))
    with _MUTEX_GUARD:
        return _MUTEXES.setdefault(key, threading.Lock())


def read_project_identifier(path: Path) -> str | None:
    lock_path = project_lock_path(path)
    mutex = _path_mutex(lock_path)
    if not mutex.acquire(blocking=False):
        raise ProjectExecutionError("A native project action is already running.")
    try:
        # POSIX record locks belong to the process: closing *any* descriptor
        # for this inode releases its locks. UI reads must not open/close the
        # lock file while another thread holds the native execution lease.
        return _identifier(read_private_bytes(lock_path, limit=128))
    finally:
        mutex.release()


@contextmanager
def _native_lock(path: Path, *, create: bool = True) -> Iterator[int]:
    """Use Mutagen's lock range: POSIX fcntl, Windows byte zero LockFile."""
    mutex = _path_mutex(path)
    if not mutex.acquire(blocking=False):
        raise ProjectExecutionError("A native project action is already running.")
    descriptor: int | None = None
    try:
        if path.is_symlink():
            raise ProjectExecutionError("Native project lock cannot be a symbolic link.")
        descriptor = os.open(
            path, os.O_RDWR | (os.O_CREAT if create else 0) | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or getattr(metadata, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise ProjectExecutionError("Native project lock must be a regular, unlinked file.")
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.lockf(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield descriptor
    finally:
        if descriptor is not None:
            os.close(descriptor)
        mutex.release()


def _read_locked(descriptor: int) -> str | None:
    os.lseek(descriptor, 0, os.SEEK_SET)
    return _identifier(os.read(descriptor, 129))


def _same_lock(path: Path, descriptor: int) -> bool:
    opened, current = os.fstat(descriptor), path.lstat()
    return stat.S_ISREG(current.st_mode) and (opened.st_dev, opened.st_ino) == (
        current.st_dev,
        current.st_ino,
    )


def pending_project_receipts(path: Path) -> tuple[tuple[Path, bytes], ...]:
    """Return bounded source-bound receipt bytes, refusing corrupt evidence."""
    receipts: list[tuple[Path, bytes]] = []
    candidates = path.parent.glob(".mutaui-project-action-*.json")
    for index, candidate in enumerate(candidates):
        if index >= 1000:
            raise ProjectExecutionError(
                "Too many interrupted project receipts; inspect the directory."
            )
        raw = read_private_bytes(candidate, limit=8192)
        if raw is None:
            continue
        try:
            value = json.loads(raw)
            if (
                not isinstance(value, dict)
                or type(value.get("schema_version")) is not int
                or value["schema_version"] != 1
            ):
                raise ValueError("Invalid receipt schema")
            source = value.get("source_path")
            if not isinstance(source, str):
                raise ValueError("Missing source path")
            if source == str(path.absolute()):
                receipts.append((candidate, raw))
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            raise ProjectExecutionError(
                "Interrupted project receipt is invalid; preserve it for review."
            ) from exc
    return tuple(receipts)


def pending_project_executions(path: Path) -> tuple[Path, ...]:
    """Return source-bound interruption receipt paths."""
    return tuple(receipt for receipt, _ in pending_project_receipts(path))


class ProjectExecutionLease:
    def __init__(
        self, path: Path, raw_bytes: bytes, expected_identifier: str | None, action: str
    ) -> None:
        self.path = path.absolute()
        self.raw_bytes = raw_bytes
        self.expected_identifier = expected_identifier
        self.action = action
        self.identifier = expected_identifier
        token = uuid4().hex
        self.snapshot = self.path.with_name(f".mutaui-approved-{token}.yml")
        self.receipt = self.path.with_name(f".mutaui-project-action-{token}.json")
        self.lock_path = project_lock_path(self.path)
        self._lock_context = _native_lock(self.lock_path)
        self._descriptor: int | None = None
        self._started = False
        self._metadata: dict[str, object] = {}

    def __enter__(self) -> ProjectExecutionLease:
        self._descriptor = self._lock_context.__enter__()
        try:
            if pending_project_executions(self.path):
                raise ProjectExecutionError(
                    "An interrupted project action needs recovery before another mutation."
                )
            if (
                not _same_lock(self.lock_path, self._descriptor)
                or _read_locked(self._descriptor) != self.expected_identifier
            ):
                raise ProjectExecutionError(
                    "Native project identity changed after preview; review again."
                )
            if read_private_bytes(self.path) != self.raw_bytes:
                raise ProjectExecutionError("Native project changed after preview; review again.")
            exclusive_private_write(self.snapshot, self.raw_bytes)
            exclusive_private_write(
                project_lock_path(self.snapshot), (self.expected_identifier or "").encode("ascii")
            )
            os.chmod(self.snapshot, 0o400)
            metadata = os.fstat(self._descriptor)
            self._metadata = {
                "schema_version": 1,
                "source_path": str(self.path),
                "snapshot_name": self.snapshot.name,
                "initial_identifier": self.expected_identifier,
                "lock_identity": [metadata.st_dev, metadata.st_ino],
                "action": self.action,
                "phase": "prepared",
            }
            self._save_receipt()
            return self
        except BaseException:
            try:
                _cleanup(self.snapshot, self.receipt)
            finally:
                self._lock_context.__exit__(None, None, None)
                self._descriptor = None
            raise

    def command(self, argv: tuple[str, ...]) -> tuple[str, ...]:
        if self._descriptor is None or argv[-2:] != ("--project-file", str(self.path)):
            raise ProjectExecutionError("Project command is not bound to the reviewed source.")
        self._started = True
        self._metadata["phase"] = "executing"
        self._save_receipt()
        return (*argv[:-1], str(self.snapshot))

    def _save_receipt(self) -> None:
        atomic_private_write(
            self.receipt,
            json.dumps(self._metadata, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )

    def publish(self) -> None:
        if self._descriptor is None:
            raise ProjectExecutionError("Native project lease is not held.")
        snapshot_lock = project_lock_path(self.snapshot)
        with _native_lock(snapshot_lock) as snapshot_descriptor:
            identifier = _read_locked(snapshot_descriptor)
            if not _same_lock(snapshot_lock, snapshot_descriptor) or not _same_lock(
                self.lock_path, self._descriptor
            ):
                raise ProjectExecutionError("Native project lock changed during execution.")
            if _read_locked(self._descriptor) not in {self.expected_identifier, self.identifier}:
                raise ProjectExecutionError("Native project identity changed during execution.")
            _write_locked(self._descriptor, identifier)
            self.identifier = identifier
            self._metadata["published_identifier"] = identifier
            self._metadata["phase"] = "published"
            self._save_receipt()

    def __exit__(self, exc_type: object, _exc: object, _tb: object) -> None:
        try:
            if self._started:
                self.publish()
            # A successful CLI exit cannot prove that an unidentified start
            # had no native effect. Retain its evidence and block duplicate
            # starts just as we do after a lost or failed command response.
            unidentified_start = self.action == "start" and self.identifier is None
            if not self._started or exc_type is None and not unidentified_start:
                _cleanup(self.snapshot, self.receipt)
            else:
                self._metadata["phase"] = "interrupted"
                self._save_receipt()
        finally:
            self._lock_context.__exit__(None, None, None)
            self._descriptor = None


def _write_locked(descriptor: int, identifier: str | None) -> None:
    payload = (identifier or "").encode("ascii")
    os.lseek(descriptor, 0, os.SEEK_SET)
    if payload and os.write(descriptor, payload) != len(payload):
        raise ProjectExecutionError("Native project identity write was incomplete.")
    os.ftruncate(descriptor, len(payload))
    os.fsync(descriptor)


def _cleanup(snapshot: Path, receipt: Path) -> None:
    if snapshot.is_symlink() or project_lock_path(snapshot).is_symlink() or receipt.is_symlink():
        raise ProjectExecutionError(
            "Private project execution artifacts were replaced by symbolic links."
        )
    if snapshot.exists():
        os.chmod(snapshot, 0o600)
        snapshot.unlink()
    project_lock_path(snapshot).unlink(missing_ok=True)
    receipt.unlink(missing_ok=True)
    flush_directory(receipt.parent)


def recover_project_execution(
    path: Path, *, consent: bool, expected_receipts: tuple[tuple[str, str], ...] | None = None
) -> int:
    """Reconcile a stopped native process with its original lock; run no hooks."""
    if not consent:
        raise ValueError("Explicit consent is required to recover a project action.")
    source = path.absolute()
    # The reviewed MCP path must not create a replacement lock if the original
    # disappeared. Existing direct callers keep their previous lock-open behavior.
    with _native_lock(project_lock_path(source), create=expected_receipts is None) as descriptor:
        # The authoritative enumeration and byte comparison happen under the same
        # native lease as reconciliation, never at the earlier consent boundary.
        receipts = pending_project_receipts(source)
        if expected_receipts is not None and tuple(
            (str(receipt), hashlib.sha256(payload).hexdigest()) for receipt, payload in receipts
        ) != expected_receipts:
            raise ProjectRecoveryChanged("Project recovery records changed after approval; review again.")
        for receipt, payload in receipts:
            value = json.loads(payload)
            snapshot_name = value.get("snapshot_name")
            token = receipt.name.removeprefix(".mutaui-project-action-").removesuffix(".json")
            if (
                not re.fullmatch(r"[0-9a-f]{32}", token)
                or snapshot_name != f".mutaui-approved-{token}.yml"
            ):
                raise ProjectExecutionError(
                    "Interrupted project receipt has an invalid snapshot path."
                )
            metadata = os.fstat(descriptor)
            if value.get("lock_identity") != [metadata.st_dev, metadata.st_ino] or not _same_lock(
                project_lock_path(source), descriptor
            ):
                raise ProjectExecutionError(
                    "Original native project lock was replaced; automatic reconciliation is blocked."
                )
            snapshot = source.with_name(snapshot_name)
            with _native_lock(project_lock_path(snapshot)) as snapshot_descriptor:
                identifier = _read_locked(snapshot_descriptor)
                if (
                    value.get("action") == "start"
                    and identifier is None
                    and value.get("phase") != "prepared"
                ):
                    raise ProjectExecutionError(
                        "Project start outcome is unknown; inspect native sessions before clearing recovery evidence."
                    )
                original_identifier = _read_locked(descriptor)
                if original_identifier not in {value.get("initial_identifier"), identifier}:
                    raise ProjectExecutionError(
                        "Native project was changed after interruption; inspect exact IDs first."
                    )
                if read_private_bytes(receipt, limit=8192) != payload:
                    raise ProjectExecutionError("Interrupted project receipt changed during recovery.")
                _write_locked(descriptor, identifier)
            if read_private_bytes(receipt, limit=8192) != payload:
                raise ProjectExecutionError("Interrupted project receipt changed; preserve it for review.")
            _cleanup(snapshot, receipt)
    return len(receipts)
