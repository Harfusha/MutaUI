"""Native NTFS descriptor preservation, denied access and rollback regressions."""

import errno
import hashlib
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_recovery_windows as windows
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_recovery_journal import RecoveryJournalError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows NTFS security descriptors")


def _icacls(path, *arguments):
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"
    subprocess.run(
        [str(executable), str(path), *arguments], check=True, capture_output=True, timeout=5
    )


def _security(path):
    import msvcrt

    descriptor = os.open(path, os.O_RDONLY | os.O_BINARY)
    try:
        return resolver._windows_security_descriptor(msvcrt.get_osfhandle(descriptor))
    finally:
        os.close(descriptor)


@contextmanager
def _native_handle(path, access):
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
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handle = create(str(path), access, 0, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError()
    try:
        yield handle
    finally:
        close(handle)


@pytest.fixture
def proposal(tmp_path):
    target_parent = tmp_path / "target"
    target_parent.mkdir()
    target = target_parent / "item.txt"
    target.write_bytes(b"original")
    backup = tmp_path / "private-backup"
    assert windows._create_private_journal_directory(backup)
    path = backup / ".mutaui-proposal.tmp"
    descriptor = windows._open_windows_record(path, write=True)
    try:
        os.write(descriptor, b"selected winner")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    with windows._require_private_journal_object(path, is_file=True) as private_security:
        assert isinstance(private_security, bytes)
    original_info, proposal_info = target.stat(), path.stat()
    original_parent, backup_info = target_parent.stat(), backup.stat()
    quarantine = backup / "original"
    record = {
        "session": "sync-native-security",
        "target": str(target),
        "proposal": str(path),
        "quarantine": str(quarantine),
        "backup": str(backup),
        "original_device": str(original_info.st_dev),
        "original_inode": str(original_info.st_ino),
        "original_sha256": hashlib.sha256(b"original").hexdigest(),
        "proposal_device": str(proposal_info.st_dev),
        "proposal_inode": str(proposal_info.st_ino),
        "proposal_sha256": hashlib.sha256(b"selected winner").hexdigest(),
        "native_digest": "native-security-conflict",
        "target_directory_device": str(original_parent.st_dev),
        "target_directory_inode": str(original_parent.st_ino),
        "quarantine_directory_device": str(backup_info.st_dev),
        "quarantine_directory_inode": str(backup_info.st_ino),
    }
    return SimpleNamespace(
        target=target,
        path=path,
        backup=backup,
        quarantine=quarantine,
        record=record,
        private_security=private_security,
        journal=tmp_path / "journal",
    )


@pytest.mark.parametrize("inheritance", ["inherited", "protected"])
def test_private_proposal_preserves_exact_target_security_after_native_install(
    proposal, inheritance
):
    _icacls(proposal.target, "/inheritance:e" if inheritance == "inherited" else "/inheritance:d")
    before = _security(proposal.target)
    assert before != proposal.private_security
    # Real inherited/protected descriptor input, not a synthetic control word.
    control = int.from_bytes(before[2:4], "little")
    assert bool(control & 0x1000) is (inheritance == "protected")
    assert control & 0x400
    windows.journaled_windows_quarantine_install(
        proposal.journal, proposal.record, private_proposal_security=proposal.private_security
    )
    assert proposal.target.read_bytes() == b"selected winner"
    assert proposal.quarantine.read_bytes() == b"original"
    assert not proposal.path.exists()
    assert _security(proposal.target) == before
    assert _security(proposal.quarantine) == before
    with windows.require_private_journal_directory(proposal.backup):
        pass


@pytest.mark.parametrize("missing_access", ["write_dac", "write_owner"])
def test_descriptor_setter_refuses_handles_without_required_access(proposal, missing_access):
    target_security = _security(proposal.target)
    access = 0x80000000 | (0x80000 if missing_access == "write_dac" else 0x40000)
    with _native_handle(proposal.path, access) as handle:
        before = resolver._windows_security_descriptor(handle)
        with pytest.raises(OSError) as error:
            resolver._windows_set_security_descriptor(handle, target_security)
        assert error.value.winerror == 5
        assert resolver._windows_security_descriptor(handle) == before
    assert _security(proposal.path) == proposal.private_security
    assert proposal.target.read_bytes() == b"original"
    assert not proposal.quarantine.exists()


def test_changed_proposal_descriptor_is_rejected_without_repair_or_namespace_change(proposal):
    _icacls(proposal.path, "/grant", "*S-1-1-0:R")
    changed = _security(proposal.path)
    assert changed != proposal.private_security
    with pytest.raises(RecoveryJournalError, match="changed after private preparation"):
        windows.journaled_windows_quarantine_install(
            proposal.journal, proposal.record, private_proposal_security=proposal.private_security
        )
    assert _security(proposal.path) == changed
    assert proposal.target.read_bytes() == b"original"
    assert proposal.path.read_bytes() == b"selected winner"
    assert not proposal.quarantine.exists()


@pytest.mark.parametrize("boundary", ["before_move", "after_original", "after_install"])
def test_security_is_private_until_install_and_restored_only_for_staged_proposal(
    proposal, monkeypatch, boundary
):
    target_security = _security(proposal.target)
    reached = []
    if boundary == "before_move":

        def reject_before_move(_set_info, original, replacement, *_args, **_kwargs):
            assert resolver._windows_security_descriptor(original) == target_security
            assert resolver._windows_security_descriptor(replacement) == target_security
            # While its target ACL is applied, the proposal denies a second
            # data reader using a real CreateFile sharing check.
            with pytest.raises(RecoveryJournalError, match="open"):
                descriptor = windows._open_windows_record(proposal.path, write=False)
                os.close(descriptor)
            reached.append(boundary)
            raise OSError(errno.EIO, "controlled pre-move rejection")

        monkeypatch.setattr(resolver, "_windows_quarantine_install", reject_before_move)
    if boundary == "after_install":
        native_flush = windows._flush_windows_directory

        def fail_after_install(path):
            if (
                path == proposal.target.parent
                and proposal.target.exists()
                and proposal.quarantine.exists()
            ):
                reached.append(boundary)
                raise OSError(errno.EIO, "controlled post-install barrier failure")
            native_flush(path)

        monkeypatch.setattr(windows, "_flush_windows_directory", fail_after_install)

    def check_before_install():
        if boundary == "after_original":
            assert not proposal.target.exists()
            assert proposal.quarantine.exists()
            reached.append(boundary)
            raise OSError(errno.EIO, "controlled pause checkpoint rejection")

    with pytest.raises(RecoveryJournalError):
        windows.journaled_windows_quarantine_install(
            proposal.journal,
            proposal.record,
            check_before_install=check_before_install,
            private_proposal_security=proposal.private_security,
        )
    assert reached == [boundary]
    if boundary == "after_install":
        assert not proposal.path.exists()
        assert proposal.target.read_bytes() == b"selected winner"
        assert _security(proposal.target) == target_security
    else:
        assert proposal.path.read_bytes() == b"selected winner"
        assert _security(proposal.path) == proposal.private_security
        with windows._require_private_journal_object(proposal.path, is_file=True):
            pass
        if boundary == "before_move":
            assert proposal.target.read_bytes() == b"original"
            assert not proposal.quarantine.exists()
        else:
            assert not proposal.target.exists()
    if boundary != "before_move":
        assert proposal.quarantine.read_bytes() == b"original"
        assert _security(proposal.quarantine) == target_security
    with windows.require_private_journal_directory(proposal.backup):
        pass


def test_native_security_change_is_reverted_when_its_readback_stage_fails(proposal, monkeypatch):
    native_set = resolver._windows_set_security_descriptor
    target_security = _security(proposal.target)
    applied = []

    def fail_first_readback(handle, snapshot):
        native_set(handle, snapshot)
        applied.append(snapshot)
        if len(applied) == 1:
            assert resolver._windows_security_descriptor(handle) == target_security
            raise OSError(errno.EIO, "controlled failure after actual ACL update")

    monkeypatch.setattr(resolver, "_windows_set_security_descriptor", fail_first_readback)
    with pytest.raises(RecoveryJournalError):
        windows.journaled_windows_quarantine_install(
            proposal.journal, proposal.record, private_proposal_security=proposal.private_security
        )
    assert applied == [target_security, proposal.private_security]
    assert _security(proposal.path) == proposal.private_security
    assert proposal.target.read_bytes() == b"original"
    assert not proposal.quarantine.exists()


def test_unprepared_mismatched_proposal_remains_rejected_by_native_equality(proposal):
    with pytest.raises(RecoveryJournalError):
        windows.journaled_windows_quarantine_install(proposal.journal, proposal.record)
    assert _security(proposal.path) == proposal.private_security
    assert proposal.target.read_bytes() == b"original"
    assert proposal.path.read_bytes() == b"selected winner"
    assert not proposal.quarantine.exists()
