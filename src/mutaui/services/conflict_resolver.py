"""Feature-gated manual single-file conflict resolution for local/local syncs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from mutaui.adapters.private_files import read_private_bytes
from mutaui.domain.models import SessionSnapshot
from mutaui.services.action_planner import (
    ActionPlan,
    ActionPlanner,
    ActionPlanningError,
    ActionRequest,
)
from mutaui.services.conflict_inspector import ConflictRecord, safe_local_conflict_path

Winner = Literal["alpha", "beta"]
MANUAL_RESOLUTION_ENABLED = sys.platform in {"linux", "win32"}
MANUAL_RESOLUTION_DISABLED_REASON = (
    "Manual conflict resolution is available only for two local endpoints "
    "on Windows or Linux. On macOS, conflicts are read-only."
)
MANUAL_RESOLUTION_NOTICE = (
    "MutaUI briefly pauses the exact session, replaces only the losing local copy, then resumes "
    "and asks Mutagen to converge it. "
    "Two-way-safe supports either winner; one-way-safe supports ALPHA only. "
    "Close other Mutagen clients that can change these paths. Temporary recovery data is "
    "removed after successful verification."
)
MAX_CONFLICT_BYTES = 16 * 1024 * 1024


class ConflictResolutionError(ValueError):
    """Raised when one-file resolution lacks exact scope or fresh evidence."""


@dataclass(frozen=True, slots=True)
class PendingManualRecovery:
    directory: Path
    session_identifier: str | None = None
    relative_path: str | None = None
    winner: Winner | None = None


@dataclass(frozen=True, slots=True)
class PendingManualRecoveryScan:
    directories: tuple[PendingManualRecovery, ...]
    incomplete: bool = False


def manual_resolution_winners(native_session: object) -> tuple[Winner, ...]:
    """Return winners supported by the session's persisted Mutagen sync mode."""
    if not isinstance(native_session, Mapping):
        return ()
    configuration = native_session.get("configuration")
    if not isinstance(configuration, Mapping):
        return ()
    mode = configuration.get("synchronizationMode")
    if isinstance(mode, bool):
        return ()
    if mode in (1, "1", "two-way-safe", "SynchronizationModeTwoWaySafe"):
        return ("alpha", "beta")
    if mode in (3, "3", "one-way-safe", "SynchronizationModeOneWaySafe"):
        return ("alpha",)
    return ()


def ensure_conflict_observer_isolation(
    sessions: Sequence[SessionSnapshot],
    selected_identifier: str,
    alpha_file: Path,
    beta_file: Path,
    backup_parent: Path,
    alpha_root: Path,
    beta_root: Path,
    *,
    allow_missing_files: bool = False,
) -> None:
    """Refuse other sessions that may observe the conflict or its backup."""
    identifiers = [session.identity.identifier for session in sessions]
    if len(set(identifiers)) != len(identifiers) or identifiers.count(selected_identifier) != 1:
        raise ConflictResolutionError("The complete exact session scope is unavailable.")
    try:
        first = alpha_file.resolve(strict=not allow_missing_files)
        second = beta_file.resolve(strict=not allow_missing_files)
        backups = backup_parent.resolve(strict=True)
        expected_roots = (
            alpha_root.expanduser().resolve(strict=True),
            beta_root.expanduser().resolve(strict=True),
        )
        if not backups.is_dir():
            raise ConflictResolutionError("Conflict files or backup directory are unavailable.")
        for path in (alpha_file, beta_file):
            try:
                info = path.lstat()
            except FileNotFoundError:
                if not allow_missing_files:
                    raise ConflictResolutionError(
                        "Conflict files or backup directory are unavailable."
                    ) from None
            else:
                if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise ConflictResolutionError(
                        "Conflict files or backup directory are unavailable."
                    )

        def contains(root: Path, candidate: Path) -> bool:
            try:
                common = os.path.commonpath((str(root), str(candidate)))
            except ValueError:
                return False
            return os.path.normcase(common) == os.path.normcase(str(root))

        if not contains(expected_roots[0], first) or not contains(expected_roots[1], second):
            raise ConflictResolutionError(
                "Conflict files are outside the selected session endpoints."
            )

        for session in sessions:
            if session.identity.kind != "sync" or session.stale_reason:
                raise ConflictResolutionError("A session has an unknown or stale scope.")
            if session.identity.identifier == selected_identifier:
                for endpoint, expected in zip(
                    (session.alpha_or_source, session.beta_or_destination),
                    expected_roots,
                    strict=True,
                ):
                    if endpoint is None or endpoint.kind != "local" or not endpoint.path:
                        raise ConflictResolutionError("The selected session has an unknown scope.")
                    actual = Path(endpoint.path).expanduser()
                    if not actual.is_absolute() or os.path.normcase(
                        str(actual.resolve(strict=True))
                    ) != os.path.normcase(str(expected)):
                        raise ConflictResolutionError("The selected session endpoint changed.")
                continue
            for endpoint in (session.alpha_or_source, session.beta_or_destination):
                if endpoint is None or endpoint.kind != "local" or not endpoint.path:
                    raise ConflictResolutionError("Another session has an unknown or remote scope.")
                lexical_root = Path(endpoint.path).expanduser()
                if not lexical_root.is_absolute():
                    raise ConflictResolutionError("Another session has a relative local root.")
                root = lexical_root.resolve(strict=True)
                if not root.is_dir() and not root.is_file():
                    raise ConflictResolutionError("Another session has an invalid local root.")
                if (
                    contains(root, first)
                    or contains(root, second)
                    or contains(root, backups)
                    or contains(backups, root)
                    or (first.exists() and os.path.samefile(root, first))
                    or (second.exists() and os.path.samefile(root, second))
                    or os.path.samefile(root, backups)
                ):
                    raise ConflictResolutionError("Conflict or backup overlaps another session.")
    except ConflictResolutionError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise ConflictResolutionError("Session path isolation could not be verified.") from exc


def temporary_recovery_parent(alpha_root: str | Path, beta_root: str | Path) -> Path:
    """Find a writable temporary directory outside both selected sync roots."""
    roots = tuple(
        Path(root).expanduser().resolve(strict=True) for root in (alpha_root, beta_root)
    )
    candidates = list(_temporary_recovery_roots())
    def contains(root: Path, candidate: Path) -> bool:
        try:
            common = os.path.commonpath((str(root), str(candidate)))
        except ValueError:
            return False
        return os.path.normcase(common) == os.path.normcase(str(root))

    seen: set[str] = set()
    for candidate in candidates:
        try:
            if candidate.is_symlink():
                continue
            resolved = candidate.resolve(strict=True)
            identity = os.path.normcase(str(resolved))
            if identity in seen or not resolved.is_dir() or not os.access(resolved, os.W_OK):
                continue
            seen.add(identity)
            if any(contains(root, resolved) for root in roots):
                continue
            _directory_identities(resolved)
            return resolved
        except (OSError, RuntimeError, ValueError, ConflictResolutionError):
            continue
    raise ConflictResolutionError(
        "No writable temporary folder is available outside both sync roots."
    )


def _temporary_recovery_roots() -> tuple[Path, ...]:
    candidates = [Path(tempfile.gettempdir())]
    if sys.platform == "win32":
        system_root = os.environ.get("SYSTEMROOT")
        if system_root:
            candidates.append(Path(system_root) / "Temp")
        program_data = os.environ.get("PROGRAMDATA")
        if program_data:
            candidates.append(Path(program_data) / "Temp")
    else:
        candidates.extend((Path("/tmp"), Path("/var/tmp")))
    return tuple(candidates)


def _manual_recovery_directory_identity(path: Path) -> tuple[int, int] | None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        return None
    return info.st_dev, info.st_ino


def scan_pending_manual_recovery() -> PendingManualRecoveryScan:
    """Find interrupted manual-resolution folders and retain observed scan failures."""
    results: list[PendingManualRecovery] = []
    incomplete = False
    seen: set[str] = set()
    for root in _temporary_recovery_roots():
        # A platform's optional temp root may simply not exist.
        try:
            root_identity = _manual_recovery_directory_identity(root)
        except FileNotFoundError:
            continue
        except (OSError, RuntimeError, ValueError):
            incomplete = True
            continue
        if root_identity is None:
            continue
        root_results: list[PendingManualRecovery] = []
        try:
            resolved_root = root.resolve(strict=True)
            identity = os.path.normcase(str(resolved_root))
            if identity in seen:
                continue
            if _manual_recovery_directory_identity(resolved_root) != root_identity:
                incomplete = True
                continue
            seen.add(identity)
            try:
                for entry in resolved_root.iterdir():
                    if not entry.name.startswith("mutaui-conflict-"):
                        continue
                    try:
                        directory_identity = _manual_recovery_directory_identity(entry)
                    except (OSError, RuntimeError, ValueError):
                        incomplete = True
                        continue
                    if directory_identity is None:
                        continue
                    session_identifier = relative_path = None
                    winner: Literal["alpha", "beta"] | None = None
                    manifest = entry / "manifest.json"
                    try:
                        raw = read_private_bytes(manifest, limit=4096)
                        if raw is not None:
                            payload = json.loads(raw.decode("utf-8"))
                            if isinstance(payload, dict):
                                session = payload.get("session_identifier")
                                path = payload.get("relative_path")
                                side = payload.get("winner")
                                session_identifier = session if isinstance(session, str) else None
                                relative_path = path if isinstance(path, str) else None
                                if side == "alpha":
                                    winner = "alpha"
                                elif side == "beta":
                                    winner = "beta"
                    except (OSError, UnicodeError, ValueError, RecursionError):
                        pass
                    try:
                        if _manual_recovery_directory_identity(entry) != directory_identity:
                            incomplete = True
                            continue
                    except (OSError, RuntimeError, ValueError):
                        incomplete = True
                        continue
                    root_results.append(
                        PendingManualRecovery(entry, session_identifier, relative_path, winner)
                    )
            except (OSError, RuntimeError, ValueError):
                incomplete = True
            # Keep partial rows from a readable root, not from an observed replacement.
            if _manual_recovery_directory_identity(resolved_root) != root_identity:
                incomplete = True
                continue
            results.extend(root_results)
        except (OSError, RuntimeError, ValueError):
            incomplete = True
            continue
    return PendingManualRecoveryScan(
        tuple(sorted(results, key=lambda item: str(item.directory).casefold())), incomplete
    )

def _windows_last_error() -> (
    OSError
):  # mutaui-native-body: win32.conflict_resolver.windows_last_error
    import ctypes

    return cast(OSError, vars(ctypes)["WinError"](vars(ctypes)["get_last_error"]()))


@dataclass(frozen=True, slots=True)
class FileEvidence:
    path: Path
    sha256: str
    size_bytes: int
    modified_ns: int
    mode: int
    device: int
    inode: int
    parent_device: int
    parent_inode: int
    parent_chain_identities: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class ManualResolutionPlan:
    planner: ActionPlanner
    action_plan: ActionPlan
    session_identifier: str
    relative_path: str
    alpha_root: str
    beta_root: str
    alpha: FileEvidence
    beta: FileEvidence
    winner: Winner
    backup_parent: Path
    backup_parent_chain: tuple[tuple[int, int], ...]
    native_digest: str
    typed_confirmation: str


@dataclass(frozen=True, slots=True)
class ManualFlushOutcome:
    accepted: bool
    convergence_verified: bool


@dataclass(frozen=True, slots=True)
class ManualResolutionReceipt:
    backup_directory: Path | None
    resolved_side: Path | None
    verified: bool
    rollback_attempted: bool
    recovery_uncertain: bool
    message: str
    audit_complete: bool = True
    local_update_applied: bool = False
    flush_accepted: bool | None = None

    @property
    def recovery_instructions(self) -> str:
        if not self.backup_directory:
            return "No temporary recovery data was created; original files were not changed."
        return (
            f"Temporary recovery folder (files may be incomplete): {self.backup_directory}\n"
            "Keep the affected sync paused. Compare current files with alpha.backup and "
            "beta.backup before restoring; choose which version to keep."
        )


def _open_posix_directory_chain(
    path: Path,
) -> tuple[
    list[int], tuple[tuple[int, int], ...]
]:  # mutaui-native-body: posix.conflict_resolver.open_posix_directory_chain
    nofollow = getattr(os, "O_NOFOLLOW", None)
    directory_flag = getattr(os, "O_DIRECTORY", None)
    if not path.is_absolute() or nofollow is None or directory_flag is None:
        raise ConflictResolutionError("Safe local file inspection is unsupported.")
    flags = os.O_RDONLY | directory_flag | nofollow
    descriptors: list[int] = []
    try:
        descriptors.append(os.open(path.anchor, flags))
        for component in path.parts[1:]:
            descriptors.append(os.open(component, flags, dir_fd=descriptors[-1]))
        identities = tuple((info.st_dev, info.st_ino) for info in map(os.fstat, descriptors))
        return descriptors, identities
    except BaseException:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
        raise


def _directory_identities(path: Path) -> tuple[tuple[int, int], ...]:
    if os.name == "nt":
        return _windows_directory_identities(path)
    descriptors, identities = _open_posix_directory_chain(path)
    try:
        return identities
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _file_evidence_posix(
    path: Path,
    *,
    capture: list[bytes] | None = None,
    max_bytes: int | None = None,
    expected: os.stat_result | None = None,
    write_chunk: Callable[[bytes], None] | None = None,
    finish: Callable[[], None] | None = None,
) -> FileEvidence:
    limit = MAX_CONFLICT_BYTES if max_bytes is None else max_bytes
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise ConflictResolutionError("Safe local file inspection is unsupported.")
    descriptors: list[int] = []
    file_descriptor = None
    try:
        descriptors, parent_chain = _open_posix_directory_chain(path.parent)
        file_descriptor = os.open(
            path.name,
            os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0),
            dir_fd=descriptors[-1],
        )
        info = os.fstat(file_descriptor)
        if stat.S_ISREG(info.st_mode) and info.st_size > limit and expected is not None:
            raise ConflictResolutionError("Conflict file exceeds the size limit.")
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ConflictResolutionError("Only bounded regular files can enter manual resolution.")

        def identity(item: os.stat_result) -> tuple[int, int, int, int, int]:
            return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)

        if expected is not None and identity(info) != identity(expected):
            raise ConflictResolutionError("Conflict file changed while it was inspected.")
        digest = hashlib.sha256()
        captured = bytearray() if capture is not None else None
        total = 0
        while chunk := os.read(
            file_descriptor, 65536 if max_bytes is None else min(65536, limit - total + 1)
        ):
            total += len(chunk)
            if total > limit:
                raise ConflictResolutionError("Conflict file exceeds the size limit.")
            digest.update(chunk)
            if captured is not None:
                captured.extend(chunk)
            if write_chunk is not None:
                write_chunk(chunk)
        if finish is not None:
            finish()
        after = os.fstat(file_descriptor)
        current = os.stat(path.name, dir_fd=descriptors[-1], follow_symlinks=False)
        if (
            (expected is not None and total != info.st_size)
            or identity(info) != identity(after)
            or identity(info) != identity(current)
        ):
            raise ConflictResolutionError("Conflict file changed while it was inspected.")
        verified_descriptors, verified_chain = _open_posix_directory_chain(path.parent)
        try:
            if verified_chain != parent_chain:
                raise ConflictResolutionError("Conflict directory changed while it was inspected.")
        finally:
            for descriptor in reversed(verified_descriptors):
                os.close(descriptor)
        if capture is not None and captured is not None:
            capture.append(bytes(captured))
        return FileEvidence(
            path,
            digest.hexdigest(),
            total,
            info.st_mtime_ns,
            info.st_mode,
            info.st_dev,
            info.st_ino,
            *parent_chain[-1],
            parent_chain,
        )
    except OSError as exc:
        raise ConflictResolutionError("Conflict path changed or became inaccessible.") from exc
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _open_windows_inspection_fd(
    path: Path,
) -> int:  # mutaui-native-body: win32.conflict_resolver.open_windows_inspection_fd
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    handle = create_file(str(path), 0x80000000 | 0x80, 0x1 | 0x4, None, 3, 0x200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise _windows_last_error()
    try:
        return cast(int, vars(msvcrt)["open_osfhandle"](handle, os.O_RDONLY | vars(os)["O_BINARY"]))
    except Exception:
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL
        close_handle(handle)
        raise


def _file_evidence(
    root: str,
    relative_path: str,
    *,
    capture: list[bytes] | None = None,
    max_bytes: int | None = None,
    expected: os.stat_result | None = None,
    write_chunk: Callable[[bytes], None] | None = None,
    finish: Callable[[], None] | None = None,
) -> FileEvidence:
    limit = MAX_CONFLICT_BYTES if max_bytes is None else max_bytes
    path = safe_local_conflict_path(root, relative_path)
    if path is None or path.is_symlink():
        raise ConflictResolutionError("Both conflict sides must be existing contained local files.")
    if os.name != "nt":
        return _file_evidence_posix(
            path, capture=capture, max_bytes=max_bytes, expected=expected,
            write_chunk=write_chunk, finish=finish,
        )
    directory_handles: list[int] = []
    try:
        directory_handles, parent_chain = _open_windows_directory_chain(path.parent)
        path = safe_local_conflict_path(root, relative_path)
        if path is None or path.is_symlink():
            raise ConflictResolutionError(
                "Conflict path changed or became a reparse point during inspection."
            )
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size > limit and expected is not None:
            raise ConflictResolutionError("Conflict file exceeds the size limit.")
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ConflictResolutionError("Only bounded regular files can enter manual resolution.")

        def identity(item: os.stat_result) -> tuple[int, int, int, int]:
            # Windows path-stat and fd-stat ctime can have different meanings.
            return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns)

        if expected is not None and identity(info) != identity(expected):
            raise ConflictResolutionError("Conflict file changed while it was inspected.")
        digest = hashlib.sha256()
        captured = bytearray() if capture is not None else None
        total = 0
        try:
            descriptor = _open_windows_inspection_fd(path)
        except OSError as exc:
            raise ConflictResolutionError("Conflict path changed or became inaccessible.") from exc
        try:
            opened = os.fstat(descriptor)
            if getattr(opened, "st_file_attributes", 0) & 0x400 or not stat.S_ISREG(opened.st_mode):
                raise ConflictResolutionError("Conflict path became a reparse point or non-file.")
            if (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino) or (
                expected is not None and identity(info) != identity(opened)
            ):
                raise ConflictResolutionError("Conflict file changed while it was inspected.")
            while chunk := os.read(
                descriptor, 65536 if max_bytes is None else min(65536, limit - total + 1)
            ):
                total += len(chunk)
                if total > limit:
                    raise ConflictResolutionError("Conflict file exceeds the size limit.")
                digest.update(chunk)
                if captured is not None:
                    captured.extend(chunk)
                if write_chunk is not None:
                    write_chunk(chunk)
            if finish is not None:
                finish()
            opened_after = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        after = path.lstat()
        if (after.st_size, after.st_mtime_ns, after.st_ino) != (
            info.st_size,
            info.st_mtime_ns,
            info.st_ino,
        ) or (opened_after.st_size, opened_after.st_mtime_ns, opened_after.st_ino) != (
            opened.st_size,
            opened.st_mtime_ns,
            opened.st_ino,
        ) or (
            expected is not None
            and (
                total != info.st_size
                or identity(after) != identity(info)
                or identity(opened_after) != identity(opened)
            )
        ):
            raise ConflictResolutionError("Conflict file changed while it was inspected.")
        parent_device, parent_inode = parent_chain[-1]
        if capture is not None and captured is not None:
            capture.append(bytes(captured))
        return FileEvidence(
            path,
            digest.hexdigest(),
            total,
            info.st_mtime_ns,
            info.st_mode,
            opened.st_dev,
            opened.st_ino,
            parent_device,
            parent_inode,
            parent_chain,
        )
    finally:
        if directory_handles:
            _close_windows_directory_handles(directory_handles)


def _resolution_fingerprint(native_digest: str, alpha: FileEvidence, beta: FileEvidence) -> str:
    values = [native_digest]
    for evidence in (alpha, beta):
        values.append(
            json.dumps(
                [
                    str(evidence.path),
                    evidence.sha256,
                    evidence.size_bytes,
                    evidence.modified_ns,
                    evidence.mode,
                    evidence.device,
                    evidence.inode,
                    evidence.parent_chain_identities,
                ],
                separators=(",", ":"),
                ensure_ascii=True,
            )
        )
    return hashlib.sha256("\0".join(values).encode()).hexdigest()


def manual_resolution_fingerprint(
    record: ConflictRecord, *, alpha_root: str, beta_root: str, native_digest: str
) -> str:
    if not native_digest or native_digest != record.native_digest:
        raise ConflictResolutionError("A current native conflict digest is required.")
    alpha = _file_evidence(alpha_root, record.relative_path)
    beta = _file_evidence(beta_root, record.relative_path)
    return _resolution_fingerprint(native_digest, alpha, beta)


def prepare_manual_resolution(
    planner: ActionPlanner,
    record: ConflictRecord,
    *,
    alpha_root: str,
    beta_root: str,
    winner: Winner,
    backup_parent: str | Path,
    native_digest: str,
    current_fingerprint: str,
    typed_confirmation: str | None = None,
    operator_consent: bool = False,
) -> ManualResolutionPlan:
    """Build and consent one exact R3 plan after choosing a winner and backup scope."""
    if not native_digest or native_digest != record.native_digest:
        raise ConflictResolutionError("A current native conflict digest is required.")
    if winner not in {"alpha", "beta"}:
        raise ConflictResolutionError("Choose exactly ALPHA or BETA as the winning copy.")
    if Path(alpha_root).is_symlink() or Path(beta_root).is_symlink():
        raise ConflictResolutionError("Sync roots cannot be symbolic links for manual resolution.")
    alpha = _file_evidence(alpha_root, record.relative_path)
    beta = _file_evidence(beta_root, record.relative_path)
    if alpha.path == beta.path:
        raise ConflictResolutionError("ALPHA and BETA must resolve to different local files.")
    if alpha.sha256 == beta.sha256:
        raise ConflictResolutionError(
            "Both sides already have identical contents; no conflict remains."
        )
    parent = Path(backup_parent).expanduser().absolute()
    if parent.is_symlink() or not parent.is_dir():
        raise ConflictResolutionError("Choose an existing regular backup directory.")
    resolved_parent = parent.resolve(strict=True)
    try:
        backup_parent_chain = _directory_identities(resolved_parent)
    except (OSError, ConflictResolutionError) as exc:
        raise ConflictResolutionError("Choose a safe backup directory.") from exc
    for endpoint_root in (alpha_root, beta_root):
        resolved_root = Path(endpoint_root).expanduser().resolve(strict=True)
        try:
            common_path = os.path.commonpath((str(resolved_root), str(resolved_parent)))
        except ValueError:
            continue
        if common_path == str(resolved_root):
            raise ConflictResolutionError("Conflict backups must stay outside both sync roots.")
    fingerprint = _resolution_fingerprint(native_digest, alpha, beta)
    if current_fingerprint != fingerprint:
        raise ConflictResolutionError("File fingerprint changed; refresh the preview.")
    path_token = hashlib.sha256(record.relative_path.encode("utf-8")).hexdigest()[:16]
    action = planner.prepare(
        ActionRequest(
            action="resolve_conflict",
            target_ids=(record.session_identifier,),
            argv=("conflict", "resolve", record.session_identifier, record.relative_path, winner),
            preflight_fingerprint=fingerprint,
            affected_paths=(f"conflict:{path_token}",),
            capabilities=("resolve_conflict",),
            backup_choice="backup-both-sides-outside-sync-roots",
        )
    )
    exact_phrase = action.typed_confirmation
    if not exact_phrase or (
        typed_confirmation is not None and typed_confirmation != exact_phrase
    ):
        planner.cancel(action.plan_id)
        raise ConflictResolutionError("Conflict confirmation no longer matches the preview.")
    if typed_confirmation is None and operator_consent is not True:
        planner.cancel(action.plan_id)
        raise ConflictResolutionError(
            "Explicit confirmation is required to resolve the conflict."
        )
    consented = planner.consent(
        action.plan_id,
        consent=True,
        current_preflight_fingerprint=fingerprint,
        typed_confirmation=exact_phrase,
        backup_choice=action.backup_choice,
    )
    if consented.state != "consented":
        raise ConflictResolutionError("Exact conflict plan did not reach consented state.")
    return ManualResolutionPlan(
        planner,
        consented,
        record.session_identifier,
        record.relative_path,
        alpha_root,
        beta_root,
        alpha,
        beta,
        winner,
        resolved_parent,
        backup_parent_chain,
        native_digest,
        exact_phrase,
    )


def _open_windows_directory_chain(
    path: Path,
    *,
    expected_identities: tuple[tuple[int, int], ...] = (),
    add_file: bool = False,
) -> tuple[
    list[int], tuple[tuple[int, int], ...]
]:  # mutaui-native-body: win32.conflict_resolver.open_windows_directory_chain
    """Open and pin every non-reparse directory in an absolute path."""
    import ctypes
    from ctypes import wintypes

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class _ByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("attributes", wintypes.DWORD),
            ("creation_time", _FileTime),
            ("access_time", _FileTime),
            ("write_time", _FileTime),
            ("volume_serial", wintypes.DWORD),
            ("size_high", wintypes.DWORD),
            ("size_low", wintypes.DWORD),
            ("links", wintypes.DWORD),
            ("file_index_high", wintypes.DWORD),
            ("file_index_low", wintypes.DWORD),
        ]

    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    get_info = kernel32.GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ByHandleFileInformation)]
    get_info.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    invalid = ctypes.c_void_p(-1).value
    identities: list[tuple[int, int]] = []
    handles: list[int] = []
    if not path.is_absolute() or not path.anchor:
        raise ConflictResolutionError("Windows conflict path must be absolute.")
    current = Path(path.anchor)
    components = [current]
    for part in path.parts[1:]:
        current /= part
        components.append(current)
    if expected_identities and len(expected_identities) != len(components):
        raise ConflictResolutionError("Windows directory identity snapshot is incomplete.")
    try:
        for index, component in enumerate(components):
            handle = create_file(
                str(component),
                0x0001
                | 0x0080
                | 0x00100000
                | (0x0002 if add_file and index == len(components) - 1 else 0),
                0x0001 | 0x0002,
                None,
                3,
                0x02000000 | 0x00200000,
                None,
            )
            if handle == invalid:
                raise ConflictResolutionError(
                    f"Could not pin Windows directory {component} ({vars(ctypes)['get_last_error']()})."
                )
            handles.append(handle)
            info = _ByHandleFileInformation()
            if not get_info(handle, ctypes.byref(info)):
                raise _windows_last_error()
            if not info.attributes & 0x10 or info.attributes & 0x400:
                raise ConflictResolutionError(
                    "Windows path contains a non-directory or reparse point."
                )
            identity = (info.volume_serial, (info.file_index_high << 32) | info.file_index_low)
            if expected_identities and identity != expected_identities[index]:
                raise ConflictResolutionError(
                    "Target directory changed after preview; write refused."
                )
            identities.append(identity)
    except Exception:
        for handle in reversed(handles):
            close_handle(handle)
        raise
    return handles, tuple(identities)


def _close_windows_directory_handles(
    handles: list[int],
) -> None:  # mutaui-native-body: win32.conflict_resolver.close_windows_directory_handles
    import ctypes
    from ctypes import wintypes

    close_handle = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True).CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    for handle in reversed(handles):
        close_handle(handle)


def _windows_directory_identities(path: Path) -> tuple[tuple[int, int], ...]:
    handles, identities = _open_windows_directory_chain(path)
    _close_windows_directory_handles(handles)
    return identities


def _windows_flush_file(
    flush_file: Callable[..., int], handle: int
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_flush_file
    if not flush_file(handle):
        raise _windows_last_error()


def _windows_rename_file(
    set_info: Callable[..., int], handle: int, target: Path, *, replace_existing: bool = False
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_rename_file
    import ctypes
    from ctypes import wintypes

    class _FileRenameInfoEx(ctypes.Structure):
        _fields_ = [
            ("flags", wintypes.DWORD),
            ("root_directory", wintypes.HANDLE),
            ("file_name_length", wintypes.DWORD),
            ("file_name", wintypes.WCHAR * 1),
        ]

    filename = str(target).encode("utf-16-le") + b"\0\0"
    size = _FileRenameInfoEx.file_name.offset + len(filename)
    buffer = ctypes.create_string_buffer(size)
    info = ctypes.cast(buffer, ctypes.POINTER(_FileRenameInfoEx)).contents
    info.flags = (0x1 | 0x2) if replace_existing else 0
    info.root_directory = None
    info.file_name_length = len(filename) - 2
    ctypes.memmove(
        ctypes.addressof(buffer) + _FileRenameInfoEx.file_name.offset, filename, len(filename)
    )
    if not set_info(handle, 22, buffer, size):
        raise _windows_last_error()


def _windows_link_open_file(
    handle: int, target: Path
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_link_open_file
    """Link a synchronously opened file to a vacant local path.

    The caller must pin directories and deny concurrent writes and deletion.
    """
    import ctypes
    from ctypes import wintypes

    class _FileLinkInformation(ctypes.Structure):
        _fields_ = [
            ("replace_existing", wintypes.BOOLEAN),
            ("root_directory", wintypes.HANDLE),
            ("file_name_length", wintypes.DWORD),
            ("file_name", wintypes.WCHAR * 1),
        ]

    class _IoStatusBlock(ctypes.Structure):
        _fields_ = [("status", ctypes.c_void_p), ("information", ctypes.c_size_t)]

    if (
        not target.is_absolute()
        or len(target.drive) != 2
        or not target.drive[0].isalpha()
        or target.drive[1] != ":"
        or len(target.parts) < 2
        or any(part in {".", ".."} or ":" in part or "\0" in part for part in target.parts[1:])
    ):
        raise ConflictResolutionError("Recovery requires a safe absolute local-drive target.")
    native_name = ("\\??\\" + str(target)).encode("utf-16-le")
    size = _FileLinkInformation.file_name.offset + len(native_name)
    buffer = ctypes.create_string_buffer(size)
    info = ctypes.cast(buffer, ctypes.POINTER(_FileLinkInformation)).contents
    info.replace_existing = False
    info.root_directory = None
    info.file_name_length = len(native_name)
    ctypes.memmove(
        ctypes.addressof(buffer) + _FileLinkInformation.file_name.offset,
        native_name,
        len(native_name),
    )
    native = vars(ctypes)["WinDLL"]("ntdll", use_last_error=True)
    set_info = native.NtSetInformationFile
    set_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_IoStatusBlock),
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    set_info.restype = ctypes.c_int32
    status_block = _IoStatusBlock()
    status = set_info(handle, ctypes.byref(status_block), buffer, size, 11)
    if status != 0:
        translate = native.RtlNtStatusToDosError
        translate.argtypes = [wintypes.DWORD]
        translate.restype = wintypes.DWORD
        raise cast(OSError, vars(ctypes)["WinError"](translate(status & 0xFFFFFFFF)))


def _windows_security_descriptor(
    handle: int,
) -> bytes:  # mutaui-native-body: win32.conflict_resolver.windows_security_descriptor
    import ctypes
    from ctypes import wintypes

    advapi = vars(ctypes)["WinDLL"]("advapi32", use_last_error=True)
    kernel = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
    get_security = advapi.GetSecurityInfo
    get_security.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    get_security.restype = wintypes.DWORD
    get_length = advapi.GetSecurityDescriptorLength
    get_length.argtypes = [wintypes.LPVOID]
    get_length.restype = wintypes.DWORD
    local_free = kernel.LocalFree
    local_free.argtypes = [wintypes.HANDLE]
    local_free.restype = wintypes.HANDLE
    descriptor = ctypes.c_void_p()
    error = get_security(handle, 1, 0x7, None, None, None, None, ctypes.byref(descriptor))
    if error:
        raise cast(OSError, vars(ctypes)["WinError"](error))
    try:
        length = get_length(descriptor)
        if not length or length > MAX_CONFLICT_BYTES:
            raise ConflictResolutionError("Invalid Windows security descriptor.")
        return ctypes.string_at(descriptor, length)
    finally:
        local_free(descriptor)


def _windows_require_default_stream_only(
    handle: int,
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_require_default_stream_only
    import ctypes
    import struct
    from ctypes import wintypes

    get_info = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True).GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    get_info.restype = wintypes.BOOL
    size = 65536
    while size <= MAX_CONFLICT_BYTES:
        buffer = ctypes.create_string_buffer(size)
        if get_info(handle, 7, buffer, size):
            data = buffer.raw
            next_offset, name_length = struct.unpack_from("<II", data)
            if name_length % 2 or name_length > size - 24:
                raise ConflictResolutionError("Invalid Windows stream information.")
            try:
                name = data[24 : 24 + name_length].decode("utf-16-le")
            except UnicodeDecodeError as exc:
                raise ConflictResolutionError("Invalid Windows stream information.") from exc
            if next_offset or name.upper() != "::$DATA":
                raise ConflictResolutionError("Windows alternate stream would not be preserved.")
            return
        error = vars(ctypes)["get_last_error"]()
        if error not in (122, 234):
            raise cast(OSError, vars(ctypes)["WinError"](error))
        size *= 2
    raise ConflictResolutionError("Windows stream information exceeds the safe limit.")


def _windows_set_security_descriptor(
    handle: int, descriptor: bytes
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_set_security_descriptor
    """Restore a descriptor captured from a held file, with exact readback.

    NtSetSecurityObject accepts the complete self-relative descriptor without
    re-inheriting the staging directory's DACL. The handle must already grant
    WRITE_OWNER, WRITE_DAC and READ_CONTROL; no privilege is enabled here.
    """
    import ctypes
    from ctypes import wintypes

    if len(descriptor) < 20 or len(descriptor) > MAX_CONFLICT_BYTES:
        raise ConflictResolutionError("Invalid Windows security descriptor.")
    native = vars(ctypes)["WinDLL"]("ntdll", use_last_error=True)
    security = vars(ctypes)["WinDLL"]("advapi32", use_last_error=True)
    get_control = security.GetSecurityDescriptorControl
    get_control.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    get_control.restype = wintypes.BOOL
    set_control = security.SetSecurityDescriptorControl
    set_control.argtypes = [wintypes.LPVOID, wintypes.WORD, wintypes.WORD]
    set_control.restype = wintypes.BOOL
    set_security = native.NtSetSecurityObject
    set_security.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID]
    set_security.restype = ctypes.c_int32
    buffer = ctypes.create_string_buffer(descriptor)
    control, revision = wintypes.WORD(), wintypes.DWORD()
    if not get_control(buffer, ctypes.byref(control), ctypes.byref(revision)):
        raise cast(OSError, vars(ctypes)["WinError"]())
    # The set-only AUTO_INHERIT_REQ bit preserves an existing AUTO_INHERITED
    # flag during a native descriptor write. Change only the input copy; the
    # original snapshot remains the exact required readback, including ACEs.
    if control.value & 0x400 and not set_control(buffer, 0x100, 0x100):
        raise cast(OSError, vars(ctypes)["WinError"]())
    # OWNER_SECURITY_INFORMATION | GROUP_SECURITY_INFORMATION |
    # DACL_SECURITY_INFORMATION; the descriptor also preserves DACL control.
    status = set_security(handle, 0x7, buffer)
    if status != 0:
        translate = native.RtlNtStatusToDosError
        translate.argtypes = [wintypes.DWORD]
        translate.restype = wintypes.DWORD
        raise cast(OSError, vars(ctypes)["WinError"](translate(status & 0xFFFFFFFF)))
    if _windows_security_descriptor(handle) != descriptor:
        raise ConflictResolutionError("Windows security descriptor was not preserved exactly.")


def _windows_quarantine_install(
    set_info: Callable[..., int],
    original_handle: int,
    replacement_handle: int,
    target: Path,
    quarantine: Path,
    *,
    persist_movement: Callable[[], None] | None = None,
) -> None:  # mutaui-native-body: win32.conflict_resolver.windows_quarantine_install
    """Move an exclusively held original and install only into an empty name.

    The caller must persist recovery information and pause all observers first.
    """
    import ctypes
    from ctypes import wintypes

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class _FileInformation(ctypes.Structure):
        _fields_ = [
            ("attributes", wintypes.DWORD),
            ("creation_time", _FileTime),
            ("access_time", _FileTime),
            ("write_time", _FileTime),
            ("volume_serial", wintypes.DWORD),
            ("size_high", wintypes.DWORD),
            ("size_low", wintypes.DWORD),
            ("links", wintypes.DWORD),
            ("file_index_high", wintypes.DWORD),
            ("file_index_low", wintypes.DWORD),
        ]

    if target == quarantine:
        raise ConflictResolutionError("The recovery path must differ from the target.")
    get_info = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True).GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInformation)]
    get_info.restype = wintypes.BOOL
    original_info, replacement_info = _FileInformation(), _FileInformation()
    if not get_info(original_handle, ctypes.byref(original_info)) or not get_info(
        replacement_handle, ctypes.byref(replacement_info)
    ):
        raise ConflictResolutionError("Cannot verify handles before moving original.")
    if (
        original_info.attributes & (0x10 | 0x400)
        or replacement_info.attributes & (0x10 | 0x400)
        or original_info.links != 1
        or replacement_info.links != 1
        or (
            original_info.volume_serial,
            original_info.file_index_high,
            original_info.file_index_low,
        )
        == (
            replacement_info.volume_serial,
            replacement_info.file_index_high,
            replacement_info.file_index_low,
        )
    ):
        raise ConflictResolutionError("Unsafe file identity or type before moving original.")
    try:
        if _windows_security_descriptor(original_handle) != _windows_security_descriptor(
            replacement_handle
        ):
            raise ConflictResolutionError(
                "Windows security descriptors differ before moving original."
            )
    except OSError as exc:
        raise ConflictResolutionError(
            "Cannot verify Windows security before moving original."
        ) from exc
    try:
        _windows_require_default_stream_only(original_handle)
        _windows_require_default_stream_only(replacement_handle)
    except OSError as exc:
        raise ConflictResolutionError(
            "Cannot verify Windows streams before moving original."
        ) from exc
    _windows_rename_file(set_info, original_handle, quarantine)
    try:
        if persist_movement is not None:
            persist_movement()
        _windows_rename_file(set_info, replacement_handle, target)
        if persist_movement is not None:
            persist_movement()
    except OSError as exc:
        raise ConflictResolutionError(
            f"Original retained at {quarantine}; replacement and any new target were not overwritten."
        ) from exc


def _atomic_replace_windows(
    target: Path,
    payload: bytes,
    *,
    mode: int,
    expected_existing_sha256: str,
    expected_parent_identity: tuple[int, int],
    expected_parent_chain: tuple[tuple[int, int], ...],
) -> None:  # mutaui-native-body: win32.conflict_resolver.atomic_replace_windows
    """Atomically replace a file while its full directory chain stays pinned."""
    import ctypes
    from ctypes import wintypes

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class _ByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("attributes", wintypes.DWORD),
            ("creation_time", _FileTime),
            ("access_time", _FileTime),
            ("write_time", _FileTime),
            ("volume_serial", wintypes.DWORD),
            ("size_high", wintypes.DWORD),
            ("size_low", wintypes.DWORD),
            ("links", wintypes.DWORD),
            ("file_index_high", wintypes.DWORD),
            ("file_index_low", wintypes.DWORD),
        ]

    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    get_info = kernel32.GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ByHandleFileInformation)]
    get_info.restype = wintypes.BOOL
    read_file = kernel32.ReadFile
    read_file.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    read_file.restype = wintypes.BOOL
    write_file = kernel32.WriteFile
    write_file.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    write_file.restype = wintypes.BOOL
    flush_file = kernel32.FlushFileBuffers
    flush_file.argtypes = [wintypes.HANDLE]
    flush_file.restype = wintypes.BOOL
    set_info = kernel32.SetFileInformationByHandle
    set_info.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    set_info.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    invalid = ctypes.c_void_p(-1).value
    directory_handles: list[int] = []
    target_handle = None
    temporary = None
    temporary_handle = None
    phase = "pinning target directory"

    def fail(message: str) -> ConflictResolutionError:
        return ConflictResolutionError(message)

    try:
        directory_handles, identities = _open_windows_directory_chain(
            target.parent, expected_identities=expected_parent_chain, add_file=True
        )
        if not identities or identities[-1] != expected_parent_identity:
            raise fail("Target directory changed after preview; write refused.")

        phase = "creating temporary replacement"
        temporary = target.with_name(f".mutaui-conflict-{uuid4().hex}")
        temporary_handle = create_file(
            str(temporary),
            0x40000000 | 0x00010000,
            0x0001,
            None,
            1,
            0x00000100 | 0x00200000,
            None,
        )
        if temporary_handle == invalid:
            temporary_handle = None
            raise _windows_last_error()
        phase = "writing temporary replacement"
        offset = 0
        while offset < len(payload):
            chunk = payload[offset : offset + 65536]
            buffer = ctypes.create_string_buffer(chunk)
            count = wintypes.DWORD()
            if not write_file(temporary_handle, buffer, len(chunk), ctypes.byref(count), None):
                raise _windows_last_error()
            if not count.value:
                raise OSError("Windows wrote zero bytes to the temporary conflict file.")
            offset += count.value
        phase = "flushing temporary replacement"
        _windows_flush_file(flush_file, temporary_handle)
        phase = "setting temporary file permissions"
        os.chmod(temporary, stat.S_IMODE(mode))
        phase = "opening current target"
        target_handle = create_file(
            str(target),
            0x80000000 | 0x0080 | 0x00010000,
            0x0001 | 0x0004,
            None,
            3,
            0x00200000,
            None,
        )
        if target_handle == invalid:
            target_handle = None
            raise _windows_last_error()
        target_info = _ByHandleFileInformation()
        if not get_info(target_handle, ctypes.byref(target_info)):
            raise _windows_last_error()
        if target_info.attributes & (0x10 | 0x400):
            raise fail("Target changed type or became a reparse point; write refused.")
        phase = "verifying current target"
        digest = hashlib.sha256()
        total = 0
        while True:
            buffer = ctypes.create_string_buffer(65536)
            count = wintypes.DWORD()
            if not read_file(target_handle, buffer, len(buffer), ctypes.byref(count), None):
                raise _windows_last_error()
            if not count.value:
                break
            total += count.value
            if total > MAX_CONFLICT_BYTES:
                raise fail("Target exceeds the manual conflict size limit.")
            digest.update(buffer.raw[: count.value])
        if digest.hexdigest() != expected_existing_sha256:
            raise fail("Target changed immediately before replacement.")
        # Hold a delete-capable handle without write sharing through the rename.
        phase = "renaming open temporary handle to target"
        _windows_rename_file(set_info, temporary_handle, target, replace_existing=True)
    except OSError as exc:
        raise fail(f"Windows failed while {phase} ({exc}).") from exc
    finally:
        if target_handle is not None:
            close_handle(target_handle)
        if temporary_handle is not None:
            if temporary is not None and temporary.exists():
                with suppress(OSError):
                    set_info(
                        temporary_handle,
                        4,
                        ctypes.byref(wintypes.BOOLEAN(True)),
                        ctypes.sizeof(wintypes.BOOLEAN),
                    )
            close_handle(temporary_handle)
        for handle in reversed(directory_handles):
            close_handle(handle)


def _validate_rename_components(*names: str) -> None:
    for name in names:
        if not name or name in {".", ".."} or "\0" in name or os.path.basename(name) != name:
            raise ConflictResolutionError("Rename requires a single safe path component.")


def _posix_rename_no_replace(
    source_directory: int, source_name: str, target_directory: int, target_name: str
) -> None:  # mutaui-native-body: posix.conflict_resolver.posix_rename_no_replace
    """Rename relative to held directories, refusing an occupied destination."""
    import ctypes
    import errno

    _validate_rename_components(source_name, target_name)
    platform = sys.platform
    if platform.startswith("linux"):
        symbol, flags = "renameat2", 1  # RENAME_NOREPLACE
    elif platform == "darwin":
        symbol, flags = "renameatx_np", 4  # RENAME_EXCL
    else:
        raise OSError(errno.ENOTSUP, "Exclusive rename is unsupported on this platform.")
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = getattr(libc, symbol)
    except AttributeError as exc:
        raise OSError(errno.ENOTSUP, "Exclusive rename is unavailable.") from exc
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(
        source_directory,
        os.fsencode(source_name),
        target_directory,
        os.fsencode(target_name),
        flags,
    ):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _linux_link_open_file(
    descriptor: int, directory: int, name: str
) -> None:  # mutaui-native-body: linux.conflict_resolver.linux_link_open_file
    import ctypes
    import errno

    _validate_rename_components(name)
    if not sys.platform.startswith("linux"):
        raise OSError(errno.ENOTSUP, "Descriptor-bound recovery is unavailable.")
    try:
        linkat = ctypes.CDLL(None, use_errno=True).linkat
    except AttributeError as exc:
        raise OSError(errno.ENOTSUP, "Descriptor-bound recovery is unavailable.") from exc
    linkat.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    linkat.restype = ctypes.c_int
    descriptor_path = os.fsencode(f"/proc/self/fd/{descriptor}")
    if linkat(-100, descriptor_path, directory, os.fsencode(name), 0x400):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _linux_restore_quarantined(
    quarantine_directory: int,
    quarantine_name: str,
    original_fd: int,
    target_directory: int,
    target_name: str,
) -> None:  # mutaui-native-body: linux.conflict_resolver.linux_restore_quarantined
    """Link an inspected original into a vacant target while retaining quarantine.

    The caller must validate recovery authority and isolate sync observers.
    """
    _validate_rename_components(quarantine_name, target_name)
    try:
        original = os.fstat(original_fd)
        quarantined = os.stat(quarantine_name, dir_fd=quarantine_directory, follow_symlinks=False)
        if (
            not stat.S_ISREG(original.st_mode)
            or not stat.S_ISREG(quarantined.st_mode)
            or (original.st_dev, original.st_ino) != (quarantined.st_dev, quarantined.st_ino)
        ):
            raise ConflictResolutionError("Quarantine changed; inspect it for recovery.")
        _linux_link_open_file(original_fd, target_directory, target_name)
        restored = os.stat(target_name, dir_fd=target_directory, follow_symlinks=False)
        if not stat.S_ISREG(restored.st_mode) or (restored.st_dev, restored.st_ino) != (
            original.st_dev,
            original.st_ino,
        ):
            raise ConflictResolutionError("Recovery target changed; inspect retained files.")
    except OSError as exc:
        raise ConflictResolutionError("Recovery stopped; inspect the retained files.") from exc


def _posix_extended_attributes(descriptor: int) -> dict[bytes, bytes]:
    limit = MAX_CONFLICT_BYTES
    if sys.platform.startswith("linux"):
        if "listxattr" not in vars(os) or "getxattr" not in vars(os):
            raise ConflictResolutionError("Extended attribute inspection is unavailable.")
        list_xattr = cast(Callable[[int], list[str]], vars(os)["listxattr"])
        get_xattr = cast(Callable[[int, str], bytes], vars(os)["getxattr"])
        result: dict[bytes, bytes] = {}
        total = 0
        for name in list_xattr(descriptor):
            value = get_xattr(descriptor, name)
            total += len(os.fsencode(name)) + len(value)
            if total > limit:
                raise ConflictResolutionError("Extended attributes exceed the size limit.")
            result[os.fsencode(name)] = value
        return result
    if sys.platform != "darwin":
        raise ConflictResolutionError("Extended attribute inspection is unavailable.")

    import ctypes
    import errno

    libc = ctypes.CDLL(None, use_errno=True)
    try:
        list_xattr_native = libc.flistxattr
        get_xattr_native = libc.fgetxattr
    except AttributeError as exc:
        raise OSError(errno.ENOTSUP, "Extended attribute inspection is unavailable.") from exc
    list_xattr_native.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    list_xattr_native.restype = ctypes.c_ssize_t
    get_xattr_native.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.c_int,
    ]
    get_xattr_native.restype = ctypes.c_ssize_t

    def read_native(function: object, *prefix: object) -> bytes:
        native = cast(Callable[..., int], function)
        suffix = (0,) if function is list_xattr_native else (0, 0)
        size = native(descriptor, *prefix, None, 0, *suffix)
        if size < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        if size > limit:
            raise ConflictResolutionError("Extended attributes exceed the size limit.")
        if not size:
            return b""
        buffer = ctypes.create_string_buffer(size)
        actual = native(descriptor, *prefix, buffer, size, *suffix)
        if actual < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        if actual != size:
            raise ConflictResolutionError("Extended attributes changed during inspection.")
        return buffer.raw[:actual]

    names = read_native(list_xattr_native)
    if names and not names.endswith(b"\0"):
        raise ConflictResolutionError("Extended attribute names are invalid.")
    decoded_names = names[:-1].split(b"\0") if names else []
    if any(not name for name in decoded_names) or len(set(decoded_names)) != len(decoded_names):
        raise ConflictResolutionError("Extended attribute names are invalid.")
    attributes = {name: read_native(get_xattr_native, name) for name in decoded_names}
    if len(names) + sum(len(value) for value in attributes.values()) > limit:
        raise ConflictResolutionError("Extended attributes exceed the size limit.")
    if read_native(list_xattr_native) != names:
        raise ConflictResolutionError("Extended attributes changed during inspection.")
    return attributes


def _posix_file_digest(descriptor: int) -> str:
    pread = vars(os).get("pread")
    if not callable(pread):
        raise ConflictResolutionError("Bounded file inspection is unavailable.")
    digest = hashlib.sha256()
    offset = 0
    while chunk := pread(descriptor, 65536, offset):
        offset += len(chunk)
        if offset > MAX_CONFLICT_BYTES:
            raise ConflictResolutionError("Conflict file exceeds the size limit.")
        digest.update(chunk)
    return digest.hexdigest()


def _posix_quarantine_install(
    target_directory: int,
    target_name: str,
    original_fd: int,
    quarantine_directory: int,
    quarantine_name: str,
    replacement_name: str,
    replacement_fd: int,
    *,
    persist_movement: Callable[[], None] | None = None,
) -> None:
    """Move checked entries without overwriting; retain them for recovery.

    The caller must persist recovery information and pause all observers first.
    """
    _validate_rename_components(target_name, quarantine_name, replacement_name)

    def matches(directory: int, name: str, descriptor: int) -> bool:
        entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
        opened = os.fstat(descriptor)
        return stat.S_ISREG(entry.st_mode) and (entry.st_dev, entry.st_ino) == (
            opened.st_dev,
            opened.st_ino,
        )

    def file_state(info: os.stat_result) -> tuple[int, ...]:
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_uid,
            info.st_gid,
            info.st_nlink,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    try:
        target_directory_info = os.fstat(target_directory)
        quarantine_directory_info = os.fstat(quarantine_directory)
        original_info = os.fstat(original_fd)
        replacement_info = os.fstat(replacement_fd)
        if (
            not stat.S_ISDIR(target_directory_info.st_mode)
            or not stat.S_ISDIR(quarantine_directory_info.st_mode)
            or not stat.S_ISREG(original_info.st_mode)
            or not stat.S_ISREG(replacement_info.st_mode)
            or original_info.st_nlink != 1
            or replacement_info.st_nlink != 1
            or stat.S_IMODE(original_info.st_mode) != stat.S_IMODE(replacement_info.st_mode)
            or (original_info.st_uid, original_info.st_gid)
            != (replacement_info.st_uid, replacement_info.st_gid)
            or (original_info.st_dev, original_info.st_ino)
            == (replacement_info.st_dev, replacement_info.st_ino)
            or not matches(target_directory, target_name, original_fd)
            or not matches(target_directory, replacement_name, replacement_fd)
        ):
            raise ConflictResolutionError("Invalid file or directory before moving original.")
        original_attributes = _posix_extended_attributes(original_fd)
        replacement_attributes = _posix_extended_attributes(replacement_fd)
        if original_attributes != replacement_attributes:
            raise ConflictResolutionError("Extended attributes differ before moving original.")
        if file_state(original_info) != file_state(os.fstat(original_fd)) or file_state(
            replacement_info
        ) != file_state(os.fstat(replacement_fd)):
            raise ConflictResolutionError("File metadata changed before moving original.")
        if (
            _posix_extended_attributes(original_fd) != original_attributes
            or _posix_extended_attributes(replacement_fd) != replacement_attributes
        ):
            raise ConflictResolutionError("Extended attributes changed before moving original.")
        original_digest = _posix_file_digest(original_fd)
        replacement_digest = _posix_file_digest(replacement_fd)
        if file_state(original_info) != file_state(os.fstat(original_fd)) or file_state(
            replacement_info
        ) != file_state(os.fstat(replacement_fd)):
            raise ConflictResolutionError("File changed before moving original.")
    except OSError as exc:
        raise ConflictResolutionError("Cannot verify files before moving original.") from exc

    _posix_rename_no_replace(target_directory, target_name, quarantine_directory, quarantine_name)
    try:
        if persist_movement is not None:
            persist_movement()
        if not matches(quarantine_directory, quarantine_name, original_fd):
            raise ConflictResolutionError("Moved entry changed; inspect quarantine for recovery.")
        if (
            file_state(original_info)[:-1] != file_state(os.fstat(original_fd))[:-1]
            or _posix_extended_attributes(original_fd) != original_attributes
            or _posix_file_digest(original_fd) != original_digest
        ):
            raise ConflictResolutionError("Moved file changed; inspect quarantine for recovery.")
        _posix_rename_no_replace(target_directory, replacement_name, target_directory, target_name)
        if persist_movement is not None:
            persist_movement()
        if not matches(target_directory, target_name, replacement_fd):
            raise ConflictResolutionError("Installed entry changed; inspect files for recovery.")
        if (
            file_state(replacement_info)[:-1] != file_state(os.fstat(replacement_fd))[:-1]
            or _posix_extended_attributes(replacement_fd) != replacement_attributes
            or _posix_file_digest(replacement_fd) != replacement_digest
        ):
            raise ConflictResolutionError("Installed file changed; inspect files for recovery.")
    except OSError as exc:
        raise ConflictResolutionError(
            "Installation stopped; inspect retained files for recovery."
        ) from exc


def _atomic_replace(
    target: Path,
    payload: bytes,
    *,
    mode: int,
    expected_existing_sha256: str,
    expected_parent_identity: tuple[int, int] | None = None,
    expected_parent_chain: tuple[tuple[int, int], ...] = (),
) -> None:
    if os.name == "nt" and expected_parent_identity is not None:
        if not expected_parent_chain:
            raise ConflictResolutionError("Windows directory identity snapshot is required.")
        _atomic_replace_windows(
            target,
            payload,
            mode=mode,
            expected_existing_sha256=expected_existing_sha256,
            expected_parent_identity=expected_parent_identity,
            expected_parent_chain=expected_parent_chain,
        )
        return
    if os.name != "nt" and expected_parent_identity is not None:
        try:
            parent_descriptors, parent_chain = _open_posix_directory_chain(target.parent)
        except OSError as exc:
            raise ConflictResolutionError("Target directory changed; write refused.") from exc
        parent_fd = parent_descriptors[-1]
        temporary_name = f".mutaui-conflict-{uuid4().hex}"
        try:
            parent_stat = os.fstat(parent_fd)
            if (parent_stat.st_dev, parent_stat.st_ino) != expected_parent_identity or (
                expected_parent_chain and parent_chain != expected_parent_chain
            ):
                raise ConflictResolutionError(
                    "Target directory changed after preview; write refused."
                )
            try:
                existing_fd = os.open(
                    target.name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=parent_fd
                )
            except OSError as exc:
                raise ConflictResolutionError(
                    "Target changed type or became a symlink; write refused."
                ) from exc
            with os.fdopen(existing_fd, "rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected_existing_sha256:
                    raise ConflictResolutionError("Target changed immediately before replacement.")
            temporary_fd = os.open(
                temporary_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                stat.S_IMODE(mode),
                dir_fd=parent_fd,
            )
            with os.fdopen(temporary_fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                vars(os)["fchmod"](stream.fileno(), stat.S_IMODE(mode))
                os.fsync(stream.fileno())
            try:
                verified_descriptors, verified_chain = _open_posix_directory_chain(target.parent)
            except OSError as exc:
                raise ConflictResolutionError("Target directory changed; write refused.") from exc
            try:
                if verified_chain != parent_chain:
                    raise ConflictResolutionError("Target directory changed; write refused.")
            finally:
                for descriptor in reversed(verified_descriptors):
                    os.close(descriptor)
            os.replace(temporary_name, target.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            return
        finally:
            with suppress(OSError):
                os.unlink(temporary_name, dir_fd=parent_fd)
            for descriptor in reversed(parent_descriptors):
                os.close(descriptor)
    if target.is_symlink() or not target.is_file():
        raise ConflictResolutionError("Target changed type or became a symlink; write refused.")
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected_existing_sha256:
        raise ConflictResolutionError("Target changed immediately before replacement.")
    fd, temp_name = tempfile.mkstemp(prefix=".mutaui-conflict-", dir=target.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(mode))
        if target.is_symlink():
            raise ConflictResolutionError("Target became a symlink; write refused.")
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected_existing_sha256:
            raise ConflictResolutionError("Target changed during replacement preflight.")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _apply_manual_resolution(
    plan: ManualResolutionPlan,
    *,
    consent: bool,
    typed_confirmation: str,
    current_native_digest: Callable[[str, str], str | None],
    pause_session: Callable[[str], bool],
    pause_for_restore: Callable[[str], bool],
    flush_and_verify: Callable[[str], ManualFlushOutcome],
) -> ManualResolutionReceipt:
    """Back up both local copies, recheck freshness, replace one file, verify or restore."""
    if not MANUAL_RESOLUTION_ENABLED:
        raise ConflictResolutionError(MANUAL_RESOLUTION_DISABLED_REASON)
    if not consent or plan.action_plan.state != "consented":
        raise ConflictResolutionError("A consented R3 ActionPlan is required.")
    if typed_confirmation != plan.typed_confirmation:
        raise ConflictResolutionError("Typed confirmation does not match the exact target.")
    try:
        backup_parent_chain = _directory_identities(plan.backup_parent)
    except (OSError, ConflictResolutionError) as exc:
        raise ConflictResolutionError("Backup directory changed after preview.") from exc
    if backup_parent_chain != plan.backup_parent_chain:
        raise ConflictResolutionError("Backup directory changed after preview.")
    backup_directory = plan.backup_parent / f"mutaui-conflict-{uuid4().hex}"
    relative_path_sha256 = hashlib.sha256(plan.relative_path.encode()).hexdigest()
    if current_native_digest(plan.session_identifier, plan.relative_path) != plan.native_digest:
        raise ConflictResolutionError(
            "Native conflict changed after preview; nothing was modified."
        )
    alpha_now = _file_evidence(plan.alpha_root, plan.relative_path)
    if alpha_now != plan.alpha:
        raise ConflictResolutionError("ALPHA file changed after preview; nothing was modified.")
    beta_now = _file_evidence(plan.beta_root, plan.relative_path)
    if beta_now != plan.beta:
        raise ConflictResolutionError("BETA file changed after preview; nothing was modified.")
    try:
        backup_directory.mkdir(mode=0o700)
        manifest = {
            "session_identifier": plan.session_identifier,
            "relative_path": plan.relative_path,
            "winner": plan.winner,
            "relative_path_sha256": relative_path_sha256,
            "alpha_sha256": plan.alpha.sha256,
            "beta_sha256": plan.beta.sha256,
            "native_digest": plan.native_digest,
        }
        with (backup_directory / "manifest.json").open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(manifest, sort_keys=True))
            stream.flush()
            os.fsync(stream.fileno())
        (backup_directory / "manifest.json").chmod(stat.S_IREAD)
        alpha_capture: list[bytes] = []
        beta_capture: list[bytes] = []
        if _file_evidence(plan.alpha_root, plan.relative_path, capture=alpha_capture) != plan.alpha:
            return ManualResolutionReceipt(
                backup_directory, None, False, False, False, "File changed during backup."
            )
        if _file_evidence(plan.beta_root, plan.relative_path, capture=beta_capture) != plan.beta:
            return ManualResolutionReceipt(
                backup_directory, None, False, False, False, "File changed during backup."
            )
        alpha_bytes, beta_bytes = alpha_capture[0], beta_capture[0]
        for name, payload in (("alpha.backup", alpha_bytes), ("beta.backup", beta_bytes)):
            with (backup_directory / name).open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        (backup_directory / "alpha.backup").chmod(stat.S_IREAD)
        (backup_directory / "beta.backup").chmod(stat.S_IREAD)
    except ConflictResolutionError:
        return ManualResolutionReceipt(
            backup_directory, None, False, False, False, "File changed during backup."
        )
    except OSError as exc:
        return ManualResolutionReceipt(
            backup_directory,
            None,
            False,
            False,
            False,
            f"Backup preparation failed ({type(exc).__name__}); source files were not modified.",
            False,
        )
    if current_native_digest(plan.session_identifier, plan.relative_path) != plan.native_digest:
        return ManualResolutionReceipt(
            backup_directory, None, False, False, False, "Conflict changed; backups retained."
        )

    try:
        paused = pause_session(plan.session_identifier)
    except Exception as exc:
        return ManualResolutionReceipt(
            backup_directory,
            None,
            False,
            False,
            False,
            f"Could not pause the exact sync session ({type(exc).__name__}); no endpoint file changed.",
        )
    if not paused:
        return ManualResolutionReceipt(
            backup_directory,
            None,
            False,
            False,
            False,
            "Could not verify the exact sync session paused; no endpoint file changed.",
        )
    # Mutagen omits live state from paused sessions; recheck exact files while the daemon is idle.
    if (
        _file_evidence(plan.alpha_root, plan.relative_path) != plan.alpha
        or _file_evidence(plan.beta_root, plan.relative_path) != plan.beta
    ):
        return ManualResolutionReceipt(
            backup_directory,
            None,
            False,
            False,
            False,
            "Conflict files changed while pausing; no endpoint file was modified.",
        )

    target, target_evidence = (
        (plan.beta.path, plan.beta) if plan.winner == "alpha" else (plan.alpha.path, plan.alpha)
    )
    winner_bytes = alpha_bytes if plan.winner == "alpha" else beta_bytes
    replacement_applied = False
    flush_accepted: bool | None = None
    try:
        current_target = target.read_bytes()
        if hashlib.sha256(current_target).hexdigest() != target_evidence.sha256:
            raise ConflictResolutionError("Losing side changed after backup; no write performed.")
        _atomic_replace(
            target,
            winner_bytes,
            mode=target_evidence.mode,
            expected_existing_sha256=target_evidence.sha256,
            expected_parent_identity=(target_evidence.parent_device, target_evidence.parent_inode),
            expected_parent_chain=target_evidence.parent_chain_identities,
        )
        replacement_applied = True
        expected_hash = plan.alpha.sha256 if plan.winner == "alpha" else plan.beta.sha256
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected_hash:
            raise ConflictResolutionError("File convergence check failed.")
        flush_outcome = flush_and_verify(plan.session_identifier)
        if not isinstance(flush_outcome, ManualFlushOutcome):
            raise ConflictResolutionError("Native flush outcome was not verified explicitly.")
        flush_accepted = flush_outcome.accepted
        if not flush_accepted:
            raise ConflictResolutionError("Native flush was not accepted.")
        if not flush_outcome.convergence_verified:
            raise ConflictResolutionError(
                "Native flush was accepted, but healthy convergence was not verified."
            )
        if any(
            _file_evidence(root, plan.relative_path).sha256 != expected_hash
            for root in (plan.alpha_root, plan.beta_root)
        ):
            raise ConflictResolutionError("Local endpoint files did not converge to the winner.")
    except Exception as exc:
        if not replacement_applied:
            return ManualResolutionReceipt(
                backup_directory,
                None,
                False,
                False,
                False,
                f"Resolution stopped before replacement ({type(exc).__name__}); both backups retained.",
            )
        try:
            if not pause_for_restore(plan.session_identifier):
                raise ConflictResolutionError(
                    "Session could not be paused after failed convergence; automatic restore refused."
                )
            current_target = target.read_bytes()
            expected_winner = plan.alpha.sha256 if plan.winner == "alpha" else plan.beta.sha256
            if hashlib.sha256(current_target).hexdigest() != expected_winner:
                raise ConflictResolutionError(
                    "Target changed after replacement; automatic restore refused."
                )
            original = beta_bytes if plan.winner == "alpha" else alpha_bytes
            _atomic_replace(
                target,
                original,
                mode=target_evidence.mode,
                expected_existing_sha256=expected_winner,
                expected_parent_identity=(
                    target_evidence.parent_device,
                    target_evidence.parent_inode,
                ),
                expected_parent_chain=target_evidence.parent_chain_identities,
            )
            restored = hashlib.sha256(target.read_bytes()).hexdigest() == target_evidence.sha256
            return ManualResolutionReceipt(
                backup_directory,
                None,
                False,
                True,
                True,
                f"Resolution failed ({type(exc).__name__}); original file restore {'verified' if restored else 'uncertain'}.",
                local_update_applied=True,
                flush_accepted=flush_accepted,
            )
        except Exception as restore_exc:
            return ManualResolutionReceipt(
                backup_directory,
                None,
                False,
                True,
                True,
                f"Resolution failed ({type(exc).__name__}); restore uncertain ({type(restore_exc).__name__}).",
                local_update_applied=True,
                flush_accepted=flush_accepted,
            )
    return ManualResolutionReceipt(
        backup_directory,
        target,
        True,
        False,
        False,
        "One conflict file was resolved and verified.",
        local_update_applied=True,
        flush_accepted=True,
    )


def apply_manual_resolution(
    plan: ManualResolutionPlan,
    *,
    consent: bool,
    typed_confirmation: str,
    current_native_digest: Callable[[str, str], str | None],
    pause_session: Callable[[str], bool],
    pause_for_restore: Callable[[str], bool],
    flush_and_verify: Callable[[str], ManualFlushOutcome],
) -> ManualResolutionReceipt:
    """Run the gated resolver and close the exact-target ActionPlan lease."""
    try:
        receipt = _apply_manual_resolution(
            plan,
            consent=consent,
            typed_confirmation=typed_confirmation,
            current_native_digest=current_native_digest,
            pause_session=pause_session,
            pause_for_restore=pause_for_restore,
            flush_and_verify=flush_and_verify,
        )
    except Exception:
        if plan.action_plan.state == "consented":
            with suppress(ActionPlanningError):
                plan.planner.cancel(plan.action_plan.plan_id)
        raise
    if receipt.verified:
        plan.planner.finish(
            plan.action_plan.plan_id,
            verified_target_ids=(plan.session_identifier,),
            outcome=receipt.message,
        )
    elif plan.action_plan.state == "consented":
        with suppress(ActionPlanningError):
            plan.planner.cancel(plan.action_plan.plan_id)
    return receipt
