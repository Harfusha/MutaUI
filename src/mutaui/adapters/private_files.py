"""Private durable files and an advisory lock for one application profile.

The lock serializes cooperating MutaUI writers. Content checks still reject changes
from external editors; an ordinary rename is not an operating-system compare/swap.
"""

from __future__ import annotations

import os
import stat
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_HELD = threading.local()


class FileSizeLimitError(OSError):
    """A data file is too large to read safely."""


def flush_directory(directory: Path) -> None:
    if os.name == "nt":
        # Windows replacement durability is bounded by the filesystem and OS;
        # directory fsync is unavailable through the standard library.
        return
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def read_private_bytes(path: Path, *, limit: int = 16 * 1024 * 1024) -> bytes | None:
    if path.is_symlink():
        raise OSError(f"Refusing a symbolic link data file: {path.name}")
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
    except FileNotFoundError:
        return None
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or (
            getattr(before, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise OSError(f"Data file is not a regular, non-reparse file: {path.name}")
        if before.st_size > limit:
            raise FileSizeLimitError(f"Data file exceeds the size limit: {path.name}")
    except BaseException:
        os.close(descriptor)
        raise
    with os.fdopen(descriptor, "rb") as stream:
        payload = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if len(payload) > limit:
        raise FileSizeLimitError(f"Data file exceeds the size limit: {path.name}")
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    ):
        raise OSError(f"Data file changed while being read: {path.name}")
    current = path.lstat()
    if (
        path.is_symlink()
        or getattr(current, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        or (current.st_dev, current.st_ino) != (after.st_dev, after.st_ino)
    ):
        raise OSError(f"Data file changed while being read: {path.name}")
    return payload


def atomic_private_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise OSError(f"Refusing to replace a symbolic link data file: {path.name}")
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        flush_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def exclusive_private_write(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        flush_directory(path.parent)
    except BaseException:
        # Preserve a partial backup as evidence, never present it as successful.
        raise


def publish_private_file(path: Path, payload: bytes) -> None:
    """Publish a complete new record atomically without replacing an existing one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
        flush_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def profile_lock(directory: Path) -> Iterator[None]:
    """Take a reentrant, nonblocking cross-process lock for application writers."""
    directory.mkdir(parents=True, exist_ok=True)
    key = str(directory.resolve())
    with _LOCKS_GUARD:
        mutex = _LOCKS.setdefault(key, threading.RLock())
    if not mutex.acquire(blocking=False):
        raise OSError("The application profile is being changed; retry after it finishes.")
    held: set[str] = getattr(_HELD, "directories", set())
    _HELD.directories = held
    descriptor: int | None = None
    try:
        if key in held:
            yield
            return
        path = directory / ".mutaui-profile.lock"
        if path.is_symlink():
            raise OSError("The application profile lock cannot be a symbolic link.")
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError("The application profile lock is not a private regular file.")
        # Lock primitives must match the running OS API.
        if os.name == "nt":
            msvcrt = import_module("msvcrt")

            if metadata.st_size == 0:
                os.write(descriptor, b"\0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            fcntl = import_module("fcntl")

            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held.add(key)
        try:
            yield
        finally:
            held.remove(key)
    finally:
        try:
            if descriptor is not None:
                os.close(descriptor)
        finally:
            # A native close failure must not strand the process-local lock.
            # Do not retry closing the descriptor or assume the OS lock is gone.
            # A later writer must acquire the OS lock in the usual way.
            mutex.release()
