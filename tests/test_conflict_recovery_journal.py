import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mutaui.services.conflict_recovery_journal import (
    RecoveryJournalError,
    create_recovery_record,
    list_recovery_records,
)

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux durable journal semantics")
RECORD = {
    "session": "sync-123",
    "target": "/tmp/target",
    "quarantine": "/tmp/quarantine",
    "proposal": "/tmp/proposal",
    "backup": "/tmp/backup",
    "original_device": "1",
    "original_inode": "2",
    "proposal_device": "1",
    "proposal_inode": "5",
    "proposal_sha256": "b" * 64,
    "target_directory_device": "1",
    "target_directory_inode": "3",
    "quarantine_directory_device": "1",
    "quarantine_directory_inode": "4",
    "original_sha256": "a" * 64,
    "native_digest": "b" * 64,
}


def _proposal_fields(path):
    info = path.stat()
    return {
        "proposal_device": str(info.st_dev),
        "proposal_inode": str(info.st_ino),
        "proposal_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_recovery_journal_rejects_incomplete_operation(tmp_path):
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(tmp_path / "journal", {"session": "sync-123"})


def test_recovery_journal_rejects_unsafe_operation_paths(tmp_path):
    for path in ("relative", "/tmp/../other", "/tmp/target/", "/tmp/quarantine"):
        with pytest.raises(RecoveryJournalError):
            create_recovery_record(tmp_path / "journal", {**RECORD, "target": path})


def test_recovery_journal_preserves_native_digest_as_opaque_text(tmp_path):
    root = tmp_path / "journal"
    record = {**RECORD, "native_digest": "AbC+/opaque=="}
    name = create_recovery_record(root, record)
    assert list_recovery_records(root) == {name: record}


def test_recovery_record_survives_abrupt_process_exit(tmp_path):
    root = tmp_path / "journal"
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services.conflict_recovery_journal import create_recovery_record
create_recovery_record(Path(sys.argv[1]), json.loads(sys.argv[2]))
os._exit(0)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(RECORD)],
        check=True,
        timeout=10,
        env=env,
    )
    records = list_recovery_records(root)
    assert len(records) == 1
    entry = next(iter(records.values()))
    assert entry["session"] == "sync-123"
    assert entry["target"] == "/tmp/target"


def test_recovery_journal_refuses_malformed_entry(tmp_path):
    root = tmp_path / "journal"
    create_recovery_record(root, RECORD)
    record = next(root.iterdir())
    record.write_text('{"session":', encoding="utf-8")
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, RECORD)


def test_recovery_journal_refuses_untrusted_directory(tmp_path):
    root = tmp_path / "journal"
    root.mkdir(mode=0o777)
    root.chmod(0o777)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, RECORD)


def test_recovery_journal_refuses_symlinked_entry(tmp_path):
    root = tmp_path / "journal"
    create_recovery_record(root, RECORD)
    record = next(root.iterdir())
    record.unlink()
    target = tmp_path / "elsewhere"
    target.write_text(json.dumps({"session": "sync-123", "target": "/tmp/target"}))
    os.symlink(target, record)
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)


def test_recovery_journal_refuses_moved_directory(tmp_path, monkeypatch):
    root = tmp_path / "journal"
    root.mkdir(mode=0o700)
    fsync = os.fsync
    moved = False

    def move_after_flush(fd):
        nonlocal moved
        fsync(fd)
        if not moved and os.fstat(fd).st_ino == root.stat().st_ino:
            root.rename(tmp_path / "moved")
            root.mkdir(mode=0o700)
            moved = True

    monkeypatch.setattr(os, "fsync", move_after_flush)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, RECORD)
    assert moved
    assert len(list((tmp_path / "moved").iterdir())) == 1


def test_journaled_install_records_before_first_namespace_change(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_recovery_journal as journal

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    backup = tmp_path / "backup"
    backup.mkdir()
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original_fd = os.open(target, os.O_RDONLY)
    proposal_fd = os.open(proposal, os.O_RDONLY)
    original_info = os.fstat(original_fd)
    directory_info = os.fstat(directory)
    record = {
        **RECORD,
        **_proposal_fields(proposal),
        "target": str(target),
        "quarantine": str(quarantine),
        "proposal": str(proposal),
        "backup": str(backup),
        "original_device": str(original_info.st_dev),
        "original_inode": str(original_info.st_ino),
        "target_directory_device": str(directory_info.st_dev),
        "target_directory_inode": str(directory_info.st_ino),
        "quarantine_directory_device": str(directory_info.st_dev),
        "quarantine_directory_inode": str(directory_info.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    journal_root = tmp_path / "journal"

    def interrupt(*_args):
        assert list(journal.list_recovery_records(journal_root).values()) == [record]
        assert target.read_bytes() == b"old"
        raise RuntimeError("crash before first rename")

    import mutaui.services.conflict_resolver as resolver

    monkeypatch.setattr(resolver, "_posix_rename_no_replace", interrupt)
    try:
        with pytest.raises(RuntimeError, match="crash"):
            journal.journaled_posix_quarantine_install(
                journal_root, record, directory, original_fd, directory, proposal_fd
            )
    finally:
        os.close(proposal_fd)
        os.close(original_fd)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert proposal.read_bytes() == b"new"
    assert not quarantine.exists()


def test_journaled_install_refuses_proposal_changed_after_capture(tmp_path):
    from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"winner")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    replacement = os.open(proposal, os.O_RDONLY)
    original_info, directory_info = os.fstat(original), os.fstat(directory)
    record = {
        **RECORD,
        **_proposal_fields(proposal),
        "target": str(target),
        "proposal": str(proposal),
        "quarantine": str(quarantine),
        "backup": str(tmp_path / "backup"),
        "original_device": str(original_info.st_dev),
        "original_inode": str(original_info.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(directory_info.st_dev),
        "target_directory_inode": str(directory_info.st_ino),
        "quarantine_directory_device": str(directory_info.st_dev),
        "quarantine_directory_inode": str(directory_info.st_ino),
    }
    proposal.write_bytes(b"rival")
    try:
        with pytest.raises(RecoveryJournalError, match="Proposed file"):
            journaled_posix_quarantine_install(
                tmp_path / "journal", record, directory, original, directory, replacement
            )
    finally:
        os.close(replacement)
        os.close(original)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert proposal.read_bytes() == b"rival"
    assert not quarantine.exists()


@pytest.mark.parametrize("phase", ["first", "second"])
def test_journaled_install_stops_if_directory_sync_fails_after_move(tmp_path, monkeypatch, phase):
    import hashlib

    from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install
    from mutaui.services.conflict_resolver import ConflictResolutionError

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    replacement = os.open(proposal, os.O_RDONLY)
    original_info, directory_info = os.fstat(original), os.fstat(directory)
    record = {
        **RECORD,
        **_proposal_fields(proposal),
        "target": str(target),
        "proposal": str(proposal),
        "quarantine": str(quarantine),
        "backup": str(tmp_path / "backup"),
        "original_device": str(original_info.st_dev),
        "original_inode": str(original_info.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(directory_info.st_dev),
        "target_directory_inode": str(directory_info.st_ino),
        "quarantine_directory_device": str(directory_info.st_dev),
        "quarantine_directory_inode": str(directory_info.st_ino),
    }
    root = tmp_path / "journal"
    fsync = os.fsync

    def fail_after_move(fd):
        if quarantine.exists() and (target.exists() == (phase == "second")):
            raise OSError("injected directory sync failure")
        fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_after_move)
    try:
        with pytest.raises(ConflictResolutionError):
            journaled_posix_quarantine_install(
                root, record, directory, original, directory, replacement
            )
    finally:
        os.close(replacement)
        os.close(original)
        os.close(directory)
    if phase == "first":
        assert not target.exists()
    else:
        assert target.read_bytes() == b"new"
    assert quarantine.read_bytes() == b"old"
    if phase == "first":
        assert proposal.read_bytes() == b"new"
    else:
        assert not proposal.exists()
    assert list(list_recovery_records(root).values()) == [record]


@pytest.mark.parametrize("crash_after", [1, 2])
def test_journaled_install_survives_exit_after_original_move(tmp_path, crash_after):
    import hashlib

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    backup = tmp_path / "backup"
    backup.mkdir()
    original = target.stat()
    directory_info = tmp_path.stat()
    record = {
        **RECORD,
        **_proposal_fields(proposal),
        "target": str(target),
        "quarantine": str(quarantine),
        "proposal": str(proposal),
        "backup": str(backup),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "target_directory_device": str(directory_info.st_dev),
        "target_directory_inode": str(directory_info.st_ino),
        "quarantine_directory_device": str(directory_info.st_dev),
        "quarantine_directory_inode": str(directory_info.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    journal_root = tmp_path / "journal"
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install
record = json.loads(sys.argv[2])
directory = os.open(sys.argv[3], os.O_RDONLY | os.O_DIRECTORY)
original = os.open(record['target'], os.O_RDONLY)
replacement = os.open(record['proposal'], os.O_RDONLY)
rename = resolver._posix_rename_no_replace
calls = 0
def exit_after_rename(*args):
    global calls
    rename(*args)
    calls += 1
    if calls == int(sys.argv[4]):
        os._exit(23)
resolver._posix_rename_no_replace = exit_after_rename
journaled_posix_quarantine_install(Path(sys.argv[1]), record, directory, original, directory, replacement)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(journal_root),
            json.dumps(record),
            str(tmp_path),
            str(crash_after),
        ],
        check=False,
        timeout=15,
        env=env,
    )
    assert result.returncode == 23
    records = list_recovery_records(journal_root)
    assert list(records.values()) == [record]
    assert quarantine.read_bytes() == b"old"
    if crash_after == 1:
        assert not target.exists()
        assert proposal.read_bytes() == b"new"
    else:
        assert target.read_bytes() == b"new"
        assert not proposal.exists()
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    journal_name = next(iter(records))
    if crash_after == 1:
        target.write_bytes(b"competing")
    else:
        (tmp_path / "saved-proposal").write_bytes(target.read_bytes())
    with pytest.raises(RecoveryJournalError):
        restore_journaled_original(journal_root, journal_name)
    assert target.read_bytes() == (b"competing" if crash_after == 1 else b"new")
    target.unlink()
    restore_journaled_original(journal_root, journal_name)
    assert target.read_bytes() == b"old"
    assert quarantine.read_bytes() == b"old"
    assert (proposal if crash_after == 1 else tmp_path / "saved-proposal").read_bytes() == b"new"


def test_recovery_refuses_fifo_without_waiting(tmp_path):
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    quarantine = tmp_path / "held"
    os.mkfifo(quarantine)
    directory_info = tmp_path.stat()
    record = {
        **RECORD,
        "target": str(tmp_path / "target"),
        "proposal": str(tmp_path / "proposal"),
        "quarantine": str(quarantine),
        "backup": str(tmp_path / "backup"),
        "original_device": str(quarantine.stat().st_dev),
        "original_inode": str(quarantine.stat().st_ino),
        "target_directory_device": str(directory_info.st_dev),
        "target_directory_inode": str(directory_info.st_ino),
        "quarantine_directory_device": str(directory_info.st_dev),
        "quarantine_directory_inode": str(directory_info.st_ino),
    }
    journal_root = tmp_path / "journal"
    name = create_recovery_record(journal_root, record)
    with pytest.raises(RecoveryJournalError):
        restore_journaled_original(journal_root, name)
    assert not (tmp_path / "target").exists()


def test_recovery_refuses_replaced_target_directory(tmp_path):
    import hashlib

    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    target_dir = tmp_path / "target-dir"
    target_dir.mkdir()
    quarantine = tmp_path / "held"
    quarantine.write_bytes(b"old")
    target_info, quarantine_info, original = target_dir.stat(), tmp_path.stat(), quarantine.stat()
    record = {
        **RECORD,
        "target": str(target_dir / "file"),
        "quarantine": str(quarantine),
        "proposal": str(tmp_path / "proposal"),
        "backup": str(tmp_path / "backup"),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(target_info.st_dev),
        "target_directory_inode": str(target_info.st_ino),
        "quarantine_directory_device": str(quarantine_info.st_dev),
        "quarantine_directory_inode": str(quarantine_info.st_ino),
    }
    root = tmp_path / "journal"
    name = create_recovery_record(root, record)
    target_dir.rename(tmp_path / "previous-target-dir")
    target_dir.mkdir()
    with pytest.raises(RecoveryJournalError):
        restore_journaled_original(root, name)
    assert not (target_dir / "file").exists()
    assert quarantine.read_bytes() == b"old"


def test_recovery_reports_concurrent_change_before_link(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_resolver as resolver
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    quarantine = tmp_path / "held"
    quarantine.write_bytes(b"old")
    original, directory = quarantine.stat(), tmp_path.stat()
    target = tmp_path / "target"
    record = {
        **RECORD,
        "target": str(target),
        "quarantine": str(quarantine),
        "proposal": str(tmp_path / "proposal"),
        "backup": str(tmp_path / "backup"),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(directory.st_dev),
        "target_directory_inode": str(directory.st_ino),
        "quarantine_directory_device": str(directory.st_dev),
        "quarantine_directory_inode": str(directory.st_ino),
    }
    root = tmp_path / "journal"
    name = create_recovery_record(root, record)
    restore = resolver._linux_restore_quarantined

    def competing_write(*args):
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; open(sys.argv[1], 'wb').write(b'newer')",
                str(quarantine),
            ],
            check=True,
            timeout=10,
        )
        restore(*args)

    monkeypatch.setattr(resolver, "_linux_restore_quarantined", competing_write)
    with pytest.raises(RecoveryJournalError, match="changed"):
        restore_journaled_original(root, name)
    assert target.read_bytes() == b"newer"
    assert quarantine.read_bytes() == b"newer"
    assert len(list_recovery_records(root)) == 1


def test_recovery_reports_directory_moved_during_link(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_resolver as resolver
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    target_dir = tmp_path / "target-dir"
    target_dir.mkdir()
    quarantine = tmp_path / "held"
    quarantine.write_bytes(b"old")
    target_info, quarantine_info, original = target_dir.stat(), tmp_path.stat(), quarantine.stat()
    record = {
        **RECORD,
        "target": str(target_dir / "file"),
        "quarantine": str(quarantine),
        "proposal": str(tmp_path / "proposal"),
        "backup": str(tmp_path / "backup"),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(target_info.st_dev),
        "target_directory_inode": str(target_info.st_ino),
        "quarantine_directory_device": str(quarantine_info.st_dev),
        "quarantine_directory_inode": str(quarantine_info.st_ino),
    }
    root = tmp_path / "journal"
    name = create_recovery_record(root, record)
    restore = resolver._linux_restore_quarantined

    def move_after_link(*args):
        restore(*args)
        target_dir.rename(tmp_path / "moved")
        target_dir.mkdir()

    monkeypatch.setattr(resolver, "_linux_restore_quarantined", move_after_link)
    with pytest.raises(RecoveryJournalError, match="directory changed"):
        restore_journaled_original(root, name)
    assert not (target_dir / "file").exists()
    assert (tmp_path / "moved" / "file").read_bytes() == b"old"
    assert quarantine.read_bytes() == b"old"
