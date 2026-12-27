"""Copy conflict inputs safely and launch a user-selected diff executable."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from mutaui.services.conflict_inspector import safe_local_conflict_path
from mutaui.services.conflict_resolver import ConflictResolutionError, _file_evidence


class DiffIntegrationError(ValueError):
    """Raised when a local diff copy or executable is outside the safe contract."""


class _DiffOutputError(Exception):
    """Distinguish a destination I/O failure from the inspected source."""

    def __init__(self, error: OSError) -> None:
        self.error = error
        super().__init__(str(error))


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
    if (
        type(max_bytes) is not int
        or max_bytes < 0
        or not stat.S_ISREG(before.st_mode)
        or getattr(before, "st_file_attributes", 0) & 0x400
        or before.st_size > max_bytes
    ):
        raise DiffIntegrationError("Local conflict must be a regular file within the size limit.")
    if before.st_ino <= 0:
        raise DiffIntegrationError("Local conflict file identity could not be established.")
    destination_root = Path(destination_directory).resolve(strict=True)
    if not destination_root.is_dir():
        raise DiffIntegrationError("Diff copies require an existing private temporary directory.")
    target = destination_root / "local-conflict-copy"
    created_target = False
    try:
        output = target.open("xb")
        created_target = True
        with output:
            def write_chunk(chunk: bytes) -> None:
                try:
                    if output.write(chunk) != len(chunk):
                        raise OSError("Diff copy write was incomplete.")
                except OSError as exc:
                    raise _DiffOutputError(exc) from exc

            def finish() -> None:
                try:
                    output.flush()
                    os.fsync(output.fileno())
                except OSError as exc:
                    raise _DiffOutputError(exc) from exc

            try:
                evidence = _file_evidence(
                    endpoint_root, relative_path, max_bytes=max_bytes, expected=before,
                    write_chunk=write_chunk, finish=finish,
                )
            except _DiffOutputError as exc:
                raise exc.error from exc
            except ConflictResolutionError as exc:
                if "exceeds the size limit" in str(exc):
                    raise DiffIntegrationError("Local conflict changed or exceeded the size limit.") from exc
                raise DiffIntegrationError("Local conflict changed while its diff copy was made.") from exc
            if evidence.path != source:
                raise DiffIntegrationError("Local conflict changed while its diff copy was made.")
        target.chmod(stat.S_IREAD)
        return DiffCopy(target, evidence.size_bytes, evidence.sha256)
    except Exception:
        if created_target:
            target.unlink(missing_ok=True)
        raise
