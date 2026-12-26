"""Copy conflict inputs safely and launch a user-selected diff executable."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from mutaui.services.conflict_inspector import safe_local_conflict_path


class DiffIntegrationError(ValueError):
    """Raised when a local diff copy or executable is outside the safe contract."""


@dataclass(frozen=True, slots=True)
class DiffCopy:
    path: Path
    size_bytes: int
    sha256: str


def external_diff_arguments(
    executable: str | Path,
    left_copy: str | Path,
    right_copy: str | Path,
) -> tuple[str, ...]:
    """Validate all three paths and return a shell-free exact argv tuple."""
    binary = Path(executable).expanduser().absolute()
    if binary.is_symlink() or not binary.is_file():
        raise DiffIntegrationError("Select an existing regular diff-tool executable.")
    copies = (Path(left_copy), Path(right_copy))
    if any(source.is_symlink() or not source.is_file() for source in copies):
        raise DiffIntegrationError("Diff inputs must be existing regular local copies.")
    return (str(binary), *(str(source.absolute()) for source in copies))


def _same_source_state(before: os.stat_result, observed: os.stat_result) -> bool:
    """Compare the exact regular-file identity and observed state, not just its name."""
    return (
        stat.S_ISREG(observed.st_mode)
        and before.st_ino > 0
        and observed.st_dev == before.st_dev
        and observed.st_ino == before.st_ino
        and observed.st_size == before.st_size
        and observed.st_mtime_ns == before.st_mtime_ns
        and observed.st_ctime_ns == before.st_ctime_ns
    )


def copy_local_conflict_for_diff(
    endpoint_root: str,
    relative_path: str,
    *,
    destination_directory: str | Path,
    max_bytes: int = 16 * 1024 * 1024,
    expected_source: Path | None = None,
) -> DiffCopy:
    """Make a stable, bounded, non-symlink local copy beside the remote artifact."""
    source = safe_local_conflict_path(endpoint_root, relative_path)
    if (
        source is None
        or source.is_symlink()
        or (expected_source is not None and source != expected_source)
    ):
        raise DiffIntegrationError("Local conflict path is missing or outside its endpoint root.")
    before = source.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > max_bytes:
        raise DiffIntegrationError("Local conflict must be a regular file within the size limit.")
    if before.st_ino <= 0:
        raise DiffIntegrationError("Local conflict file identity could not be established.")
    destination_root = Path(destination_directory).resolve(strict=True)
    if not destination_root.is_dir():
        raise DiffIntegrationError("Diff copies require an existing private temporary directory.")
    target = destination_root / "local-conflict-copy"
    digest = hashlib.sha256()
    total = 0
    created_target = False
    try:
        # A concurrent local sync can replace a pathname between observation and
        # open. Verify the opened descriptor before copying any bytes, and reject
        # final symlinks/nonblocking special files on platforms supporting flags.
        flags = (
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        descriptor = os.open(source, flags)
        try:
            opened_stream = os.fdopen(descriptor, "rb")
        except BaseException:
            os.close(descriptor)
            raise
        with opened_stream as source_stream:
            opened = os.fstat(source_stream.fileno())
            if opened.st_size > max_bytes:
                raise DiffIntegrationError("Local conflict changed or exceeded the size limit.")
            if (
                not _same_source_state(before, opened)
                or safe_local_conflict_path(endpoint_root, relative_path) != source
                or not _same_source_state(before, source.lstat())
            ):
                raise DiffIntegrationError("Local conflict changed while its diff copy was made.")
            output = target.open("xb")
            created_target = True
            with output:
                while True:
                    chunk = source_stream.read(min(65536, max_bytes - total + 1))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise DiffIntegrationError(
                            "Local conflict changed or exceeded the size limit."
                        )
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if not _same_source_state(before, os.fstat(source_stream.fileno())):
                raise DiffIntegrationError("Local conflict changed while its diff copy was made.")
        if (
            total != before.st_size
            or safe_local_conflict_path(endpoint_root, relative_path) != source
            or not _same_source_state(before, source.lstat())
        ):
            raise DiffIntegrationError("Local conflict changed while its diff copy was made.")
        target.chmod(stat.S_IREAD)
        return DiffCopy(target, total, digest.hexdigest())
    except Exception:
        if created_target:
            target.unlink(missing_ok=True)
        raise
