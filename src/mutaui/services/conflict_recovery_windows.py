"""Windows access checks for a private conflict-recovery journal."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, cast
from uuid import uuid4

from mutaui.services.conflict_recovery_journal import (
    _MAX_RECORD_BYTES,
    _PENDING_NAME,
    _RECORD_NAME,
    RecoveryJournalError,
    RecoveryJournalInspection,
    RecoveryJournalIssue,
    _valid_record,
)

if TYPE_CHECKING:
    from mutaui.services.conflict_resolver import FileEvidence


@contextmanager
def _private_windows_security_attributes(
    *, directory: bool
) -> Iterator[
    int
]:  # mutaui-native-body: win32.conflict_recovery_windows.private_windows_security_attributes
    """Assign TokenUser ownership at creation, including for elevated processes.

    An elevated token can default to Administrators as the owner. Inheriting a
    private DACL or using mkdir(0700) does not change that default owner, so both
    directory and record creation supply their complete security descriptor.
    Existing objects are never repaired or granted trust by this helper.
    """
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal security is unavailable.")
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("descriptor", wintypes.LPVOID),
            ("inherit", wintypes.BOOL),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    get_process = kernel.GetCurrentProcess
    get_process.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    local_free = kernel.LocalFree
    local_free.argtypes = [wintypes.HLOCAL]
    local_free.restype = wintypes.HLOCAL
    open_token = security.OpenProcessToken
    open_token.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    open_token.restype = wintypes.BOOL
    token_info = security.GetTokenInformation
    token_info.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    token_info.restype = wintypes.BOOL
    sid_string = security.ConvertSidToStringSidW
    sid_string.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    sid_string.restype = wintypes.BOOL
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    convert.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    descriptor = wintypes.LPVOID()
    user_text = wintypes.LPWSTR()
    try:
        if not open_token(get_process(), 0x8, ctypes.byref(token)):
            raise RecoveryJournalError("Cannot verify the current user for journal creation.")
        needed = wintypes.DWORD()
        token_info(token, 1, None, 0, ctypes.byref(needed))
        if not needed.value or needed.value > 65536:
            raise RecoveryJournalError("Cannot read the current user for journal creation.")
        user = ctypes.create_string_buffer(needed.value)
        if not token_info(token, 1, user, needed, ctypes.byref(needed)):
            raise RecoveryJournalError("Cannot read the current user for journal creation.")
        user_sid = ctypes.cast(user, ctypes.POINTER(wintypes.LPVOID))[0]
        if not user_sid or not sid_string(user_sid, ctypes.byref(user_text)) or not user_text.value:
            raise RecoveryJournalError("Cannot encode the journal owner's identity.")
        flags = "OICI" if directory else ""
        sddl = f"O:{user_text.value}D:P" + "".join(
            f"(A;{flags};FA;;;{principal})" for principal in ("OW", "SY", "BA")
        )
        if not convert(sddl, 1, ctypes.byref(descriptor), None):
            raise RecoveryJournalError("Cannot create private journal permissions.")
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        yield ctypes.addressof(attributes)
    finally:
        if descriptor:
            local_free(descriptor)
        if user_text:
            local_free(ctypes.cast(user_text, wintypes.HLOCAL))
        if token:
            close(token)


def _create_private_journal_directory(
    path: Path,
) -> bool:  # mutaui-native-body: win32.conflict_recovery_windows.create_private_journal_directory
    """Create with a private owner/DACL from the first instant, or leave unchanged."""
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal security is unavailable.")
    import ctypes
    from ctypes import wintypes

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateDirectoryW
    create.argtypes = [wintypes.LPCWSTR, wintypes.LPVOID]
    create.restype = wintypes.BOOL
    with _private_windows_security_attributes(directory=True) as attributes:
        if create(str(path), attributes):
            return True
        error = ctypes.get_last_error()
        if error == 183:  # ERROR_ALREADY_EXISTS: the caller must validate it.
            return False
        raise RecoveryJournalError("Cannot create a private Windows journal directory.")


@contextmanager
def _require_private_journal_object(
    path: Path, *, is_file: bool
) -> Iterator[
    bytes
]:  # mutaui-native-body: win32.conflict_recovery_windows.require_private_journal_object
    """Pin and validate the object, yielding its verified security descriptor."""
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal security is unavailable.")
    import ctypes
    from ctypes import wintypes

    from mutaui.services.conflict_resolver import (
        ConflictResolutionError,
        _close_windows_directory_handles,
        _open_windows_directory_chain,
        _windows_security_descriptor,
    )

    class AclSize(ctypes.Structure):
        _fields_ = [("count", wintypes.DWORD), ("used", wintypes.DWORD), ("free", wintypes.DWORD)]

    class AceHeader(ctypes.Structure):
        _fields_ = [("kind", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("size", wintypes.WORD)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    local_free = kernel.LocalFree
    local_free.argtypes = [wintypes.HLOCAL]
    local_free.restype = wintypes.HLOCAL
    get_process = kernel.GetCurrentProcess
    get_process.restype = wintypes.HANDLE
    open_token = security.OpenProcessToken
    open_token.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    open_token.restype = wintypes.BOOL
    token_info = security.GetTokenInformation
    token_info.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    token_info.restype = wintypes.BOOL
    get_owner = security.GetSecurityDescriptorOwner
    get_owner.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.BOOL),
    ]
    get_owner.restype = wintypes.BOOL
    get_dacl = security.GetSecurityDescriptorDacl
    get_dacl.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.BOOL),
    ]
    get_dacl.restype = wintypes.BOOL
    get_control = security.GetSecurityDescriptorControl
    get_control.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    get_control.restype = wintypes.BOOL
    equal_sid = security.EqualSid
    equal_sid.argtypes = [wintypes.LPVOID, wintypes.LPVOID]
    equal_sid.restype = wintypes.BOOL
    acl_info = security.GetAclInformation
    acl_info.argtypes = [wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD]
    acl_info.restype = wintypes.BOOL
    get_ace = security.GetAce
    get_ace.argtypes = [wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID)]
    get_ace.restype = wintypes.BOOL
    sid_string = security.ConvertSidToStringSidW
    sid_string.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    sid_string.restype = wintypes.BOOL
    valid_sid = security.IsValidSid
    valid_sid.argtypes = [wintypes.LPVOID]
    valid_sid.restype = wintypes.BOOL
    sid_length = security.GetLengthSid
    sid_length.argtypes = [wintypes.LPVOID]
    sid_length.restype = wintypes.DWORD

    handles: list[int] = []
    handle = None
    token = wintypes.HANDLE()
    try:
        handles, _ = _open_windows_directory_chain(path.parent if is_file else path)
        handle = create(str(path), 0x20000 | 0x80, 0x3, None, 3, 0x02000000 | 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise RecoveryJournalError("Cannot open the journal security descriptor.")
        original_security = _windows_security_descriptor(handle)
        descriptor = ctypes.create_string_buffer(original_security)
        owner, dacl = wintypes.LPVOID(), wintypes.LPVOID()
        defaulted, present = wintypes.BOOL(), wintypes.BOOL()
        control, revision = wintypes.WORD(), wintypes.DWORD()
        if not get_owner(descriptor, ctypes.byref(owner), ctypes.byref(defaulted)) or not owner:
            raise RecoveryJournalError("Journal owner is unavailable.")
        if (
            not get_dacl(
                descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            )
            or not present.value
            or not dacl
        ):
            raise RecoveryJournalError("Journal permissions are unavailable.")
        if not get_control(descriptor, ctypes.byref(control), ctypes.byref(revision)) or (
            not is_file and not control.value & 0x1000
        ):
            raise RecoveryJournalError("Journal permissions inherit from an unverified parent.")
        if not open_token(get_process(), 0x8, ctypes.byref(token)):
            raise RecoveryJournalError("Cannot verify the current user.")
        needed = wintypes.DWORD()
        token_info(token, 1, None, 0, ctypes.byref(needed))
        if not needed.value or needed.value > 65536:
            raise RecoveryJournalError("Cannot read the current user.")
        user = ctypes.create_string_buffer(needed.value)
        if not token_info(token, 1, user, needed, ctypes.byref(needed)):
            raise RecoveryJournalError("Cannot read the current user.")
        user_sid = ctypes.cast(user, ctypes.POINTER(wintypes.LPVOID))[0]
        if not user_sid or not equal_sid(owner, user_sid):
            raise RecoveryJournalError("Journal belongs to a different user.")
        info = AclSize()
        if not acl_info(dacl, ctypes.byref(info), ctypes.sizeof(info), 2) or not info.count:
            raise RecoveryJournalError("Journal permissions cannot be verified.")
        allowed = {"S-1-3-4", "S-1-5-18", "S-1-5-32-544"}
        seen_owner = False
        for index in range(info.count):
            ace = wintypes.LPVOID()
            if not get_ace(dacl, index, ctypes.byref(ace)) or not ace:
                raise RecoveryJournalError("Journal permission entry cannot be read.")
            address = ace.value
            if address is None:
                raise RecoveryJournalError("Journal permission entry cannot be read.")
            header = ctypes.cast(ace, ctypes.POINTER(AceHeader)).contents
            if header.kind != 0 or header.size < 16:
                raise RecoveryJournalError("Journal has unsupported permission entries.")
            sid = wintypes.LPVOID(address + 8)
            if not valid_sid(sid) or sid_length(sid) > header.size - 8:
                raise RecoveryJournalError("Journal has an invalid permission entry.")
            text = wintypes.LPWSTR()
            if not sid_string(sid, ctypes.byref(text)):
                raise RecoveryJournalError("Journal permission identity cannot be read.")
            try:
                value = text.value
            finally:
                local_free(ctypes.cast(text, wintypes.HLOCAL))
            if value not in allowed:
                raise RecoveryJournalError("Journal allows an untrusted principal.")
            if value == "S-1-3-4" and not header.flags & 0x08:
                seen_owner = True
        if not seen_owner:
            raise RecoveryJournalError("Journal owner permissions are unavailable.")
        yield original_security
        if _windows_security_descriptor(handle) != original_security:
            raise RecoveryJournalError("Journal security changed during access.")
    except (OSError, ConflictResolutionError) as exc:
        raise RecoveryJournalError("Cannot verify journal directory security.") from exc
    finally:
        if token:
            close(token)
        if handle is not None and handle != ctypes.c_void_p(-1).value:
            close(handle)
        _close_windows_directory_handles(handles)


@contextmanager
def require_private_journal_directory(path: Path) -> Iterator[None]:
    with _require_private_journal_object(path, is_file=False):
        yield


def _require_fixed_ntfs(
    path: Path,
) -> None:  # mutaui-native-body: win32.conflict_recovery_windows.require_fixed_ntfs
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal is unavailable.")
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    volume_path = kernel.GetVolumePathNameW
    volume_path.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    volume_path.restype = wintypes.BOOL
    drive_type = kernel.GetDriveTypeW
    drive_type.argtypes = [wintypes.LPCWSTR]
    drive_type.restype = wintypes.UINT
    volume_info = kernel.GetVolumeInformationW
    volume_info.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    volume_info.restype = wintypes.BOOL
    volume, filesystem, flags = (
        ctypes.create_unicode_buffer(32768),
        ctypes.create_unicode_buffer(256),
        wintypes.DWORD(),
    )
    if (
        not volume_path(str(path), volume, len(volume))
        or drive_type(volume.value) != 3
        or not volume_info(
            volume.value, None, 0, None, None, ctypes.byref(flags), filesystem, len(filesystem)
        )
        or filesystem.value.upper() != "NTFS"
        or not flags.value & 0x8
    ):
        raise RecoveryJournalError("The Windows journal requires a fixed NTFS volume with ACLs.")


def _flush_windows_directory(
    path: Path,
) -> None:  # mutaui-native-body: win32.conflict_recovery_windows.flush_windows_directory
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal is unavailable.")
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    flush = kernel.FlushFileBuffers
    flush.argtypes = [wintypes.HANDLE]
    flush.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handle = create(str(path), 0x40000000, 0x3, None, 3, 0x02000000 | 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise RecoveryJournalError("Cannot open the journal directory for flushing.")
    try:
        if not flush(handle):
            raise RecoveryJournalError("Cannot flush the journal directory.")
    finally:
        close(handle)


def _open_windows_record(
    path: Path, *, write: bool, renamable: bool = False
) -> int:  # mutaui-native-body: win32.conflict_recovery_windows.open_windows_record
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal is unavailable.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    with (
        _private_windows_security_attributes(directory=False)
        if write
        else nullcontext(None) as attributes
    ):
        handle = create(
            str(path),
            (0x40000000 | (0x10000 if renamable else 0)) if write else 0x80000000,
            0 if write else 1,
            attributes,
            1 if write else 3,
            0x00200000 | (0x80000000 if write else 0),
            None,
        )
    if handle == ctypes.c_void_p(-1).value:
        raise RecoveryJournalError("Cannot safely open a Windows journal record.")
    try:
        return msvcrt.open_osfhandle(handle, (os.O_WRONLY if write else os.O_RDONLY) | os.O_BINARY)
    except Exception:
        close(handle)
        raise


@contextmanager
def hold_windows_conflict_source(evidence: FileEvidence) -> Iterator[bytes]:
    """Keep the inspected winner open without write or delete sharing."""
    if sys.platform != "win32" or not evidence.parent_chain_identities:
        raise RecoveryJournalError("A Windows source identity snapshot is required.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    from mutaui.services.conflict_resolver import (
        MAX_CONFLICT_BYTES,
        ConflictResolutionError,
        _close_windows_directory_handles,
        _open_windows_directory_chain,
    )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    directories: list[int] = []
    fd = -1
    try:
        _require_fixed_ntfs(evidence.path.parent)
        directories, _ = _open_windows_directory_chain(
            evidence.path.parent, expected_identities=evidence.parent_chain_identities
        )
        handle = create(str(evidence.path), 0x80000000, 1, None, 3, 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise RecoveryJournalError("Cannot exclusively hold the selected source.")
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except Exception:
            close(handle)
            raise

        def verify_identity() -> None:
            opened, entry = os.fstat(fd), evidence.path.lstat()
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_nlink != 1
                or getattr(opened, "st_file_attributes", 0) & 0x400
                or (opened.st_dev, opened.st_ino) != (entry.st_dev, entry.st_ino)
                or (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
                != (evidence.device, evidence.inode, evidence.size_bytes, evidence.modified_ns)
            ):
                raise RecoveryJournalError("The selected source changed after preview.")

        verify_identity()
        chunks: list[bytes] = []
        total = 0
        while chunk := os.read(fd, 65536):
            total += len(chunk)
            if total > MAX_CONFLICT_BYTES:
                raise RecoveryJournalError("The selected source exceeds the safe size limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
        if hashlib.sha256(content).hexdigest() != evidence.sha256:
            raise RecoveryJournalError("The selected source changed after preview.")
        verify_identity()
        yield content
        verify_identity()
    except (OSError, ConflictResolutionError) as exc:
        raise RecoveryJournalError("Cannot safely hold the selected source.") from exc
    finally:
        if fd >= 0:
            os.close(fd)
        _close_windows_directory_handles(directories)


def _read_windows_record(path: Path) -> dict[str, str]:
    with _require_private_journal_object(path, is_file=True):
        return _read_windows_record_content(path)


@contextmanager
def _pinned_windows_record(root: Path, name: str) -> Iterator[dict[str, str]]:
    path = root / name
    with _require_private_journal_object(path, is_file=True):
        fd = _open_windows_record(path, write=False)
        try:
            yield _read_windows_record_content(path)
        finally:
            os.close(fd)


def _read_windows_record_content(path: Path) -> dict[str, str]:
    fd = _open_windows_record(path, write=False)
    try:
        before = os.fstat(fd)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or getattr(before, "st_file_attributes", 0) & 0x400
            or before.st_size > _MAX_RECORD_BYTES
        ):
            raise RecoveryJournalError("Unsafe recovery journal entry.")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            payload = stream.read(_MAX_RECORD_BYTES + 1)
        after = os.fstat(fd)
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise RecoveryJournalError("Recovery journal entry changed during reading.")
        try:
            record = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise RecoveryJournalError("Incomplete recovery journal entry.") from exc
        if len(payload) > _MAX_RECORD_BYTES or not _valid_record(record):
            raise RecoveryJournalError("Invalid recovery journal entry.")
        return cast(dict[str, str], record)
    finally:
        os.close(fd)


def _inspect_windows_records(root: Path) -> RecoveryJournalInspection:
    records: dict[str, dict[str, str]] = {}
    issues: list[RecoveryJournalIssue] = []
    pending: list[str] = []
    for path in sorted(root.iterdir()):
        try:
            if _PENDING_NAME.fullmatch(path.name):
                with _require_private_journal_object(path, is_file=True):
                    info = path.lstat()
                    if (
                        not stat.S_ISREG(info.st_mode)
                        or info.st_nlink != 1
                        or getattr(info, "st_file_attributes", 0) & 0x400
                        or info.st_size > _MAX_RECORD_BYTES
                    ):
                        raise RecoveryJournalError("Unsafe pending recovery journal entry.")
                pending.append(path.name)
                continue
            if not _RECORD_NAME.fullmatch(path.name):
                raise RecoveryJournalError("Unexpected recovery journal entry.")
            records[path.name] = _read_windows_record(path)
        except (OSError, RecoveryJournalError) as exc:
            issues.append(RecoveryJournalIssue(path.name, str(exc)))
    return RecoveryJournalInspection(records, tuple(issues), tuple(pending))


def _read_windows_records(root: Path) -> dict[str, dict[str, str]]:
    inspection = _inspect_windows_records(root)
    if inspection.issues:
        issue = inspection.issues[0]
        raise RecoveryJournalError(f"{issue.name}: {issue.message}")
    return inspection.records


def inspect_windows_recovery_journal(root: Path) -> RecoveryJournalInspection:
    _require_fixed_ntfs(root)
    with require_private_journal_directory(root):
        inspection = _inspect_windows_records(root)
    return RecoveryJournalInspection(
        _deduplicate_preparation_records(inspection.records), inspection.issues, inspection.pending
    )


def _deduplicate_preparation_records(
    records: dict[str, dict[str, str]],
) -> dict[str, dict[str, str]]:

    def operation(record: dict[str, str]) -> tuple[tuple[str, str], ...]:
        return tuple(
            sorted(
                (key, value)
                for key, value in record.items()
                if key not in {"proposal_device", "proposal_inode"}
            )
        )

    installed = {
        operation(record)
        for record in records.values()
        if record["proposal_device"] != "0" and record["proposal_inode"] != "0"
    }
    return {
        name: record
        for name, record in records.items()
        if (record["proposal_device"] != "0" and record["proposal_inode"] != "0")
        or operation(record) not in installed
    }


def list_windows_recovery_records(root: Path) -> dict[str, dict[str, str]]:
    inspection = inspect_windows_recovery_journal(root)
    if inspection.issues:
        issue = inspection.issues[0]
        raise RecoveryJournalError(f"{issue.name}: {issue.message}")
    return inspection.records


def _publish_windows_record(
    fd: int, target: Path
) -> None:  # mutaui-native-body: win32.conflict_recovery_windows.publish_windows_record
    if sys.platform != "win32":
        raise RecoveryJournalError("Windows journal is unavailable.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    from mutaui.services.conflict_resolver import _windows_rename_file

    set_info = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    set_info.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    set_info.restype = wintypes.BOOL
    _windows_rename_file(set_info, msvcrt.get_osfhandle(fd), target)


def create_windows_recovery_record(root: Path, record: dict[str, str]) -> str:
    from mutaui.services.conflict_resolver import (
        _close_windows_directory_handles,
        _open_windows_directory_chain,
    )

    if not root.is_absolute() or not _valid_record(record):
        raise RecoveryJournalError("Invalid Windows recovery record.")
    payload = json.dumps(record, sort_keys=True, ensure_ascii=True).encode("utf-8")
    if len(payload) > _MAX_RECORD_BYTES:
        raise RecoveryJournalError("Recovery record is too large.")
    _require_fixed_ntfs(root.parent)
    handles, _ = _open_windows_directory_chain(root.parent)
    try:
        if _create_private_journal_directory(root):
            _flush_windows_directory(root.parent)
        with require_private_journal_directory(root):
            _read_windows_records(root)
            name = f"{uuid4().hex}.json"
            pending = root / (name.removesuffix(".json") + ".pending")
            fd = _open_windows_record(pending, write=True, renamable=True)
            try:
                with os.fdopen(fd, "wb", closefd=False) as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(fd)
                _publish_windows_record(fd, root / name)
            finally:
                os.close(fd)
            _read_windows_record(root / name)
            _flush_windows_directory(root)
            return name
    except OSError as exc:
        raise RecoveryJournalError("Cannot persist the Windows recovery journal.") from exc
    finally:
        _close_windows_directory_handles(handles)


@contextmanager
def _preserve_proposal_security(
    original_handle: int,
    proposal_handle: int,
    private_proposal_security: bytes | None,
    *,
    proposal_installed: Callable[[], bool],
    flush_proposal: Callable[[], None],
) -> Iterator[None]:
    """Keep a staged proposal private on every non-installing exit.

    The caller holds its data handle without sharing until this scope exits.
    Only a snapshot verified at private creation authorizes this transition;
    ordinary recovery callers retain the strict descriptor-equality preflight.
    """
    from mutaui.services.conflict_resolver import (
        _windows_security_descriptor,
        _windows_set_security_descriptor,
    )

    if private_proposal_security is None:
        yield
        return
    if _windows_security_descriptor(proposal_handle) != private_proposal_security:
        raise RecoveryJournalError("Proposal security changed after private preparation.")
    target_security = _windows_security_descriptor(original_handle)
    try:
        _windows_set_security_descriptor(proposal_handle, target_security)
        flush_proposal()
        yield
    finally:
        if not proposal_installed():
            _windows_set_security_descriptor(proposal_handle, private_proposal_security)
            flush_proposal()


def journaled_windows_quarantine_install(
    root: Path,
    record: dict[str, str],
    *,
    check_before_install: Callable[[], None] | None = None,
    private_proposal_security: bytes | None = None,
) -> str:
    """Record and move held files; caller must pause and isolate every observer."""
    if sys.platform != "win32" or not _valid_record(record):
        raise RecoveryJournalError("Invalid Windows recovery operation.")
    if record["proposal_device"] == "0" or record["proposal_inode"] == "0":
        raise RecoveryJournalError("A preparation record cannot install files.")
    if private_proposal_security is not None and (
        not isinstance(private_proposal_security, bytes) or not private_proposal_security
    ):
        raise RecoveryJournalError("A verified private proposal descriptor is required.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    from mutaui.services.conflict_resolver import (
        MAX_CONFLICT_BYTES,
        ConflictResolutionError,
        _close_windows_directory_handles,
        _open_windows_directory_chain,
        _windows_quarantine_install,
    )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    current_process = kernel.GetCurrentProcess
    current_process.restype = wintypes.HANDLE
    duplicate = kernel.DuplicateHandle
    duplicate.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    duplicate.restype = wintypes.BOOL
    set_info = kernel.SetFileInformationByHandle
    set_info.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    set_info.restype = wintypes.BOOL

    target, proposal, quarantine = (
        Path(record[key]) for key in ("target", "proposal", "quarantine")
    )
    directories: list[int] = []
    handles: list[int] = []
    descriptors: list[int] = []
    try:
        for parent in dict.fromkeys((target.parent, proposal.parent, quarantine.parent)):
            _require_fixed_ntfs(parent)
            pinned, _ = _open_windows_directory_chain(parent, add_file=True)
            directories.extend(pinned)
        for path, prefix in (
            (target.parent, "target_directory"),
            (quarantine.parent, "quarantine_directory"),
        ):
            info = path.stat()
            if (str(info.st_dev), str(info.st_ino)) != (
                record[f"{prefix}_device"],
                record[f"{prefix}_inode"],
            ):
                raise RecoveryJournalError("Recovery directory differs from the record.")
        for path in (target, proposal):
            access = 0xC0000000 | 0x10000
            share = 1
            if path == proposal and private_proposal_security is not None:
                access |= 0x40000 | 0x80000  # WRITE_DAC | WRITE_OWNER
                share = 0
            handle = create(str(path), access, share, None, 3, 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise RecoveryJournalError("Cannot exclusively hold a recovery file.")
            handles.append(handle)
            copy = wintypes.HANDLE()
            if not duplicate(
                current_process(), handle, current_process(), ctypes.byref(copy), 0, False, 2
            ):
                raise RecoveryJournalError("Cannot inspect a held recovery file.")
            copied_handle = copy.value
            if copied_handle is None:
                raise RecoveryJournalError("Cannot inspect a held recovery file.")
            try:
                fd = msvcrt.open_osfhandle(copied_handle, os.O_RDWR | os.O_BINARY)
            except Exception:
                close(copy)
                raise
            descriptors.append(fd)
            opened = os.fstat(fd)
            entry = path.lstat()
            if (
                not stat.S_ISREG(opened.st_mode)
                or getattr(opened, "st_file_attributes", 0) & 0x400
                or (opened.st_dev, opened.st_ino) != (entry.st_dev, entry.st_ino)
            ):
                raise RecoveryJournalError("A recovery file changed during inspection.")
        for descriptor, prefix in zip(descriptors, ("original", "proposal"), strict=True):
            opened = os.fstat(descriptor)
            digest = hashlib.sha256()
            size = 0
            while chunk := os.read(descriptor, 65536):
                size += len(chunk)
                if size > MAX_CONFLICT_BYTES:
                    raise RecoveryJournalError("Recovery file exceeds the safe size limit.")
                digest.update(chunk)
            if (str(opened.st_dev), str(opened.st_ino), digest.hexdigest()) != (
                record[f"{prefix}_device"],
                record[f"{prefix}_inode"],
                record[f"{prefix}_sha256"],
            ):
                raise RecoveryJournalError(
                    f"{prefix.title()} file differs from the recovery record."
                )
        name = create_windows_recovery_record(root, record)
        with require_private_journal_directory(root), _pinned_windows_record(root, name) as saved:
            if saved != record:
                raise RecoveryJournalError("Recovery record changed before the move.")
            for descriptor in descriptors:
                os.fsync(descriptor)

            movements = 0

            def persist_movement() -> None:
                nonlocal movements
                # The native port calls this immediately after each successful
                # no-replace move. Set the state before a barrier can fail.
                movements += 1
                _flush_windows_directory(target.parent)
                if os.path.normcase(str(target.parent)) != os.path.normcase(str(quarantine.parent)):
                    _flush_windows_directory(quarantine.parent)
                if movements == 1 and check_before_install is not None:
                    check_before_install()

            with _preserve_proposal_security(
                handles[0],
                handles[1],
                private_proposal_security,
                proposal_installed=lambda: movements >= 2,
                flush_proposal=lambda: os.fsync(descriptors[1]),
            ):
                _windows_quarantine_install(
                    set_info,
                    handles[0],
                    handles[1],
                    target,
                    quarantine,
                    persist_movement=persist_movement,
                )
        return name
    except (OSError, ConflictResolutionError) as exc:
        raise RecoveryJournalError(
            "Windows recovery operation stopped; inspect retained files."
        ) from exc
    finally:
        for fd in reversed(descriptors):
            os.close(fd)
        for handle in reversed(handles):
            close(handle)
        _close_windows_directory_handles(directories)


def install_windows_conflict(
    root: Path,
    record: dict[str, str],
    winner: FileEvidence,
    *,
    check_before_install: Callable[[], None] | None = None,
    private_proposal_security: bytes | None = None,
) -> str:
    """Install the exact winner while holding it; callers isolate and pause sessions."""
    if not _valid_record(record) or record["proposal_sha256"] != winner.sha256:
        raise RecoveryJournalError("The proposal does not match the selected source.")
    if private_proposal_security is not None and (
        not isinstance(private_proposal_security, bytes) or not private_proposal_security
    ):
        raise RecoveryJournalError("A verified private proposal descriptor is required.")
    source = os.path.normcase(str(winner.path))
    if source in {
        os.path.normcase(record[key]) for key in ("target", "proposal", "quarantine", "backup")
    }:
        raise RecoveryJournalError("The selected source overlaps a recovery path.")
    with hold_windows_conflict_source(winner):
        return journaled_windows_quarantine_install(
            root,
            record,
            check_before_install=check_before_install,
            private_proposal_security=private_proposal_security,
        )


def restore_windows_journaled_original(root: Path, name: str) -> None:
    """Restore only a vacant name; caller must consent and isolate observers."""
    if sys.platform != "win32" or not _RECORD_NAME.fullmatch(name):
        raise RecoveryJournalError("Invalid Windows recovery record name.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    from mutaui.services.conflict_resolver import (
        MAX_CONFLICT_BYTES,
        ConflictResolutionError,
        _close_windows_directory_handles,
        _open_windows_directory_chain,
        _windows_link_open_file,
    )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    _require_fixed_ntfs(root)
    directories: list[int] = []
    fd = -1
    with require_private_journal_directory(root), _pinned_windows_record(root, name) as saved:
        records = _read_windows_records(root)
        if name not in records or records[name] != saved:
            raise RecoveryJournalError("Recovery record is unavailable.")
        record = saved
        if record["proposal_device"] == "0" or record["proposal_inode"] == "0":
            raise RecoveryJournalError("A preparation record cannot restore files.")
        target, quarantine = Path(record["target"]), Path(record["quarantine"])
        try:
            for parent in dict.fromkeys((target.parent, quarantine.parent)):
                _require_fixed_ntfs(parent)
                pinned, _ = _open_windows_directory_chain(parent, add_file=True)
                directories.extend(pinned)
            for path, prefix in (
                (target.parent, "target_directory"),
                (quarantine.parent, "quarantine_directory"),
            ):
                info = path.stat()
                if (str(info.st_dev), str(info.st_ino)) != (
                    record[f"{prefix}_device"],
                    record[f"{prefix}_inode"],
                ):
                    raise RecoveryJournalError("Recovery directory differs from the record.")
            handle = create(str(quarantine), 0x80000000 | 0x10000, 1, None, 3, 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise RecoveryJournalError("Cannot exclusively hold the quarantined file.")
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            except Exception:
                close(handle)
                raise
            original, entry = os.fstat(fd), quarantine.lstat()
            if (
                not stat.S_ISREG(original.st_mode)
                or getattr(original, "st_file_attributes", 0) & 0x400
                or (original.st_dev, original.st_ino) != (entry.st_dev, entry.st_ino)
                or (str(original.st_dev), str(original.st_ino))
                != (record["original_device"], record["original_inode"])
            ):
                raise RecoveryJournalError("Quarantined file differs from the recovery record.")
            digest = hashlib.sha256()
            size = 0
            while chunk := os.read(fd, 65536):
                size += len(chunk)
                if size > MAX_CONFLICT_BYTES:
                    raise RecoveryJournalError("Recovery file exceeds the safe size limit.")
                digest.update(chunk)
            if digest.hexdigest() != record["original_sha256"]:
                raise RecoveryJournalError("Quarantined file differs from the recovery record.")
            _windows_link_open_file(msvcrt.get_osfhandle(fd), target)
            _flush_windows_directory(target.parent)
            restored = target.lstat()
            if (restored.st_dev, restored.st_ino) != (original.st_dev, original.st_ino):
                raise RecoveryJournalError("Recovery target changed; inspect retained files.")
        except (OSError, ConflictResolutionError) as exc:
            raise RecoveryJournalError("Windows recovery stopped; inspect retained files.") from exc
        finally:
            if fd >= 0:
                os.close(fd)
            _close_windows_directory_handles(directories)
