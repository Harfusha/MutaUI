"""Feature-gated manual single-file conflict resolution for local/local syncs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from mutaui.services.action_planner import (
    ActionPlan,
    ActionPlanner,
    ActionPlanningError,
    ActionRequest,
)
from mutaui.services.conflict_inspector import ConflictRecord, safe_local_conflict_path

Winner = Literal["alpha", "beta"]
# No supported platform has a proven identity-conditional atomic replacement here.
MANUAL_RESOLUTION_ENABLED = False
MANUAL_RESOLUTION_DISABLED_REASON = (
    "Manual file writes are disabled: supported filesystem APIs cannot safely replace a path "
    "only if it still names the inspected file."
)
MAX_CONFLICT_BYTES = 16 * 1024 * 1024


class ConflictResolutionError(ValueError):
    """Raised when one-file resolution lacks exact scope or fresh evidence."""


def _windows_last_error() -> OSError:
    import ctypes

    return cast(OSError, vars(ctypes)["WinError"](vars(ctypes)["get_last_error"]()))


@dataclass(frozen=True, slots=True)
class FileEvidence:
    path: Path
    sha256: str
    size_bytes: int
    modified_ns: int
    mode: int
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
    native_digest: str
    typed_confirmation: str


@dataclass(frozen=True, slots=True)
class ManualResolutionReceipt:
    backup_directory: Path | None
    resolved_side: Path | None
    verified: bool
    rollback_attempted: bool
    recovery_uncertain: bool
    message: str
    audit_complete: bool = True

    @property
    def recovery_instructions(self) -> str:
        if not self.backup_directory:
            return "No backups were created; original files remained unmodified."
        alpha_bak = self.backup_directory / "alpha.backup"
        beta_bak = self.backup_directory / "beta.backup"
        manifest = self.backup_directory / "manifest.json"
        return (
            f"Backups are stored in: {self.backup_directory}\n"
            "To restore manually:\n"
            f"1. Copy '{alpha_bak}' back to alpha file.\n"
            f"2. Copy '{beta_bak}' back to beta file.\n"
            f"Refer to {manifest} for integrity hashes."
        )


def _file_evidence(root: str, relative_path: str) -> FileEvidence:
    path = safe_local_conflict_path(root, relative_path)
    if path is None or path.is_symlink():
        raise ConflictResolutionError("Both conflict sides must be existing contained local files.")
    directory_handles: list[int] = []
    try:
        if os.name == "nt":
            directory_handles, parent_chain = _open_windows_directory_chain(path.parent)
            path = safe_local_conflict_path(root, relative_path)
            if path is None or path.is_symlink():
                raise ConflictResolutionError(
                    "Conflict path changed or became a reparse point during inspection."
                )
        else:
            parent_chain = ()
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CONFLICT_BYTES:
            raise ConflictResolutionError("Only bounded regular files can enter manual resolution.")
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as stream:
            while chunk := stream.read(65536):
                total += len(chunk)
                if total > MAX_CONFLICT_BYTES:
                    raise ConflictResolutionError("Conflict file exceeds the size limit.")
                digest.update(chunk)
        after = path.lstat()
        if (after.st_size, after.st_mtime_ns, after.st_ino) != (
            info.st_size,
            info.st_mtime_ns,
            info.st_ino,
        ):
            raise ConflictResolutionError("Conflict file changed while it was inspected.")
        if os.name == "nt":
            parent_device, parent_inode = parent_chain[-1]
        else:
            parent = path.parent.stat()
            parent_device, parent_inode = parent.st_dev, parent.st_ino
        return FileEvidence(
            path,
            digest.hexdigest(),
            total,
            info.st_mtime_ns,
            info.st_mode,
            parent_device,
            parent_inode,
            parent_chain,
        )
    finally:
        if directory_handles:
            _close_windows_directory_handles(directory_handles)


def manual_resolution_fingerprint(
    record: ConflictRecord, *, alpha_root: str, beta_root: str, native_digest: str
) -> str:
    if not native_digest or native_digest != record.native_digest:
        raise ConflictResolutionError("A current native conflict digest is required.")
    alpha = _file_evidence(alpha_root, record.relative_path)
    beta = _file_evidence(beta_root, record.relative_path)
    return hashlib.sha256(f"{native_digest}\0{alpha.sha256}\0{beta.sha256}".encode()).hexdigest()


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
    typed_confirmation: str,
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
    for endpoint_root in (alpha_root, beta_root):
        resolved_root = Path(endpoint_root).expanduser().resolve(strict=True)
        try:
            common_path = os.path.commonpath((str(resolved_root), str(resolved_parent)))
        except ValueError:
            continue
        if common_path == str(resolved_root):
            raise ConflictResolutionError("Conflict backups must stay outside both sync roots.")
    fingerprint = hashlib.sha256(
        f"{native_digest}\0{alpha.sha256}\0{beta.sha256}".encode()
    ).hexdigest()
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
    if not exact_phrase or typed_confirmation != exact_phrase:
        planner.cancel(action.plan_id)
        raise ConflictResolutionError("Type the exact session-ID confirmation from the preview.")
    consented = planner.consent(
        action.plan_id,
        consent=True,
        current_preflight_fingerprint=fingerprint,
        typed_confirmation=typed_confirmation,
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
        native_digest,
        exact_phrase,
    )


from mutaui.services.audit_retention import safe_append_audit_record


def _append_audit(path: Path, record: dict[str, object]) -> None:
    safe_append_audit_record(path, record)


def _open_windows_directory_chain(
    path: Path,
    *,
    expected_identities: tuple[tuple[int, int], ...] = (),
    add_file: bool = False,
) -> tuple[list[int], tuple[tuple[int, int], ...]]:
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


def _close_windows_directory_handles(handles: list[int]) -> None:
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


def _windows_flush_file(flush_file: Callable[..., int], handle: int) -> None:
    if not flush_file(handle):
        raise _windows_last_error()


def _windows_rename_file(set_info: Callable[..., int], handle: int, target: Path) -> None:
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
    info.flags = 0x1 | 0x2  # Replace the locked target while its old handle remains valid.
    info.root_directory = None
    info.file_name_length = len(filename) - 2
    ctypes.memmove(
        ctypes.addressof(buffer) + _FileRenameInfoEx.file_name.offset, filename, len(filename)
    )
    if not set_info(handle, 22, buffer, size):
        raise _windows_last_error()


def _atomic_replace_windows(
    target: Path,
    payload: bytes,
    *,
    mode: int,
    expected_existing_sha256: str,
    expected_parent_identity: tuple[int, int],
    expected_parent_chain: tuple[tuple[int, int], ...],
) -> None:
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
        _windows_rename_file(set_info, temporary_handle, target)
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
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            parent_fd = os.open(target.parent, flags)
        except OSError as exc:
            raise ConflictResolutionError("Target directory changed; write refused.") from exc
        temporary_name = f".mutaui-conflict-{uuid4().hex}"
        try:
            parent_stat = os.fstat(parent_fd)
            if (parent_stat.st_dev, parent_stat.st_ino) != expected_parent_identity:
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
            os.replace(temporary_name, target.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            return
        finally:
            with suppress(OSError):
                os.unlink(temporary_name, dir_fd=parent_fd)
            os.close(parent_fd)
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
    audit_path: str | Path,
    current_native_digest: Callable[[str, str], str | None],
    flush_and_verify: Callable[[str], bool],
) -> ManualResolutionReceipt:
    """Back up both local copies, recheck freshness, replace one file, verify or restore."""
    if not MANUAL_RESOLUTION_ENABLED:
        raise ConflictResolutionError(MANUAL_RESOLUTION_DISABLED_REASON)
    if not consent or plan.action_plan.state != "consented":
        raise ConflictResolutionError("A consented R3 ActionPlan is required.")
    if typed_confirmation != plan.typed_confirmation:
        raise ConflictResolutionError("Typed confirmation does not match the exact target.")
    audit_target = Path(audit_path).expanduser().absolute()
    if audit_target.is_symlink() or not audit_target.parent.is_dir():
        raise ConflictResolutionError("A safe local audit destination is required.")
    backup_directory = plan.backup_parent / f"mutaui-conflict-{uuid4().hex}"
    event_id = uuid4().hex
    record: dict[str, object] = {
        "event_id": event_id,
        "session_identifier": plan.session_identifier,
        "relative_path_sha256": hashlib.sha256(plan.relative_path.encode()).hexdigest(),
        "alpha_sha256": plan.alpha.sha256,
        "beta_sha256": plan.beta.sha256,
        "winner": plan.winner,
        "phase": "prepared",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    try:
        _append_audit(audit_target, record)
    except OSError as exc:
        raise ConflictResolutionError("Local resolution audit could not be persisted.") from exc
    if current_native_digest(plan.session_identifier, plan.relative_path) != plan.native_digest:
        raise ConflictResolutionError(
            "Native conflict changed after preview; nothing was modified."
        )
    alpha_now = _file_evidence(plan.alpha_root, plan.relative_path)
    if (
        alpha_now.sha256 != plan.alpha.sha256
        or alpha_now.parent_chain_identities != plan.alpha.parent_chain_identities
    ):
        raise ConflictResolutionError("ALPHA file changed after preview; nothing was modified.")
    beta_now = _file_evidence(plan.beta_root, plan.relative_path)
    if (
        beta_now.sha256 != plan.beta.sha256
        or beta_now.parent_chain_identities != plan.beta.parent_chain_identities
    ):
        raise ConflictResolutionError("BETA file changed after preview; nothing was modified.")
    try:
        backup_directory.mkdir()
        alpha_bytes = plan.alpha.path.read_bytes()
        beta_bytes = plan.beta.path.read_bytes()
        if (
            hashlib.sha256(alpha_bytes).hexdigest() != plan.alpha.sha256
            or hashlib.sha256(beta_bytes).hexdigest() != plan.beta.sha256
        ):
            return ManualResolutionReceipt(
                backup_directory, None, False, False, False, "File changed during backup."
            )
        for name, payload in (("alpha.backup", alpha_bytes), ("beta.backup", beta_bytes)):
            with (backup_directory / name).open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        (backup_directory / "alpha.backup").chmod(stat.S_IREAD)
        (backup_directory / "beta.backup").chmod(stat.S_IREAD)
        manifest = {
            "session_identifier": plan.session_identifier,
            "relative_path_sha256": record["relative_path_sha256"],
            "alpha_sha256": plan.alpha.sha256,
            "beta_sha256": plan.beta.sha256,
            "native_digest": plan.native_digest,
        }
        with (backup_directory / "manifest.json").open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(manifest, sort_keys=True))
            stream.flush()
            os.fsync(stream.fileno())
        (backup_directory / "manifest.json").chmod(stat.S_IREAD)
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

    target, target_evidence = (
        (plan.beta.path, plan.beta) if plan.winner == "alpha" else (plan.alpha.path, plan.alpha)
    )
    winner_bytes = alpha_bytes if plan.winner == "alpha" else beta_bytes
    replacement_applied = False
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
        if not flush_and_verify(plan.session_identifier):
            raise ConflictResolutionError(
                "Native flush was accepted, but healthy convergence was not verified."
            )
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
            _append_audit(
                audit_target,
                {**record, "phase": "restored" if restored else "restore-unverified"},
            )
            return ManualResolutionReceipt(
                backup_directory,
                None,
                False,
                True,
                True,
                f"Resolution failed ({type(exc).__name__}); original file restore {'verified' if restored else 'uncertain'}.",
            )
        except Exception as restore_exc:
            return ManualResolutionReceipt(
                backup_directory,
                None,
                False,
                True,
                True,
                f"Resolution failed ({type(exc).__name__}); restore uncertain ({type(restore_exc).__name__}).",
            )
    try:
        _append_audit(
            audit_target,
            {**record, "phase": "verified", "backup_directory": str(backup_directory)},
        )
    except OSError:
        return ManualResolutionReceipt(
            backup_directory,
            target,
            True,
            False,
            False,
            "One conflict file was resolved and verified; audit completion could not be recorded.",
            False,
        )
    return ManualResolutionReceipt(
        backup_directory,
        target,
        True,
        False,
        False,
        "One conflict file was resolved and verified.",
    )


def apply_manual_resolution(
    plan: ManualResolutionPlan,
    *,
    consent: bool,
    typed_confirmation: str,
    audit_path: str | Path,
    current_native_digest: Callable[[str, str], str | None],
    flush_and_verify: Callable[[str], bool],
) -> ManualResolutionReceipt:
    """Run the gated resolver and close the exact-target ActionPlan lease."""
    try:
        receipt = _apply_manual_resolution(
            plan,
            consent=consent,
            typed_confirmation=typed_confirmation,
            audit_path=audit_path,
            current_native_digest=current_native_digest,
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
