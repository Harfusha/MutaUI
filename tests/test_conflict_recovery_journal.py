import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services.conflict_recovery_journal import (
    RecoveryJournalError,
    create_recovery_record,
    inspect_recovery_journal,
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


@pytest.fixture
def prepared_journal_install(tmp_path):
    """Real descriptor-bound files, without pretending to isolate a Mutagen daemon."""
    live, held, backup = (tmp_path / name for name in ("live", "held", "backup"))
    for directory in (live, held, backup):
        directory.mkdir()
    target, proposal, quarantine = live / "item", live / "proposal", held / "original"
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    directory = os.open(live, os.O_RDONLY | os.O_DIRECTORY)
    quarantine_directory = os.open(held, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    replacement = os.open(proposal, os.O_RDONLY)
    source_info, target_info, held_info = (
        os.fstat(original),
        os.fstat(directory),
        os.fstat(quarantine_directory),
    )
    record = {
        **RECORD,
        **_proposal_fields(proposal),
        "target": str(target),
        "proposal": str(proposal),
        "quarantine": str(quarantine),
        "backup": str(backup),
        "original_device": str(source_info.st_dev),
        "original_inode": str(source_info.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "target_directory_device": str(target_info.st_dev),
        "target_directory_inode": str(target_info.st_ino),
        "quarantine_directory_device": str(held_info.st_dev),
        "quarantine_directory_inode": str(held_info.st_ino),
    }
    try:
        yield SimpleNamespace(
            root=tmp_path / "journal",
            record=record,
            target=target,
            proposal=proposal,
            quarantine=quarantine,
            arguments=(directory, original, quarantine_directory, replacement),
        )
    finally:
        for descriptor in (replacement, original, quarantine_directory, directory):
            os.close(descriptor)


@pytest.mark.parametrize("value", ["", "embedded\0nul", None], ids=["empty", "nul", "null"])
def test_invalid_record_text_cannot_create_a_journal(tmp_path, value):
    with pytest.raises(RecoveryJournalError, match="Invalid recovery record"):
        create_recovery_record(tmp_path / "journal", {**RECORD, "session": value})
    assert not list(tmp_path.iterdir())


def test_oversized_record_cannot_create_a_journal(tmp_path):
    with pytest.raises(RecoveryJournalError, match="too large"):
        create_recovery_record(tmp_path / "journal", {**RECORD, "native_digest": "x" * 65536})
    assert not list(tmp_path.iterdir())


def test_relative_journal_root_is_rejected_before_access():
    with pytest.raises(RecoveryJournalError, match="safe Linux journal directory"):
        inspect_recovery_journal(Path("relative-journal"))


@pytest.mark.parametrize(
    "name,message",
    [("../outside.json", "Invalid recovery record name"), ("0" * 32 + ".json", "unavailable")],
    ids=["outside", "missing"],
)
def test_restore_requires_an_available_record_inside_the_journal(tmp_path, name, message):
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    root = tmp_path / "journal"
    existing = create_recovery_record(root, RECORD)
    with pytest.raises(RecoveryJournalError, match=message):
        restore_journaled_original(root, name)
    assert list_recovery_records(root) == {existing: RECORD}


@pytest.mark.parametrize("zero_field", ["proposal_device", "proposal_inode"])
def test_restore_refuses_preparation_authority_without_namespace_changes(
    prepared_journal_install, zero_field
):
    from mutaui.services.conflict_recovery_journal import restore_journaled_original

    operation = prepared_journal_install
    operation.target.rename(operation.quarantine)
    record = {**operation.record, zero_field: "0"}
    name = create_recovery_record(operation.root, record)
    saved_bytes = (operation.root / name).read_bytes()
    original = operation.quarantine.stat()

    with pytest.raises(RecoveryJournalError, match="preparation record cannot restore"):
        restore_journaled_original(operation.root, name)

    assert not operation.target.exists()
    assert operation.quarantine.read_bytes() == b"old"
    assert operation.proposal.read_bytes() == b"new"
    retained = operation.quarantine.stat()
    assert (retained.st_dev, retained.st_ino, retained.st_nlink) == (
        original.st_dev,
        original.st_ino,
        original.st_nlink,
    )
    assert (operation.root / name).read_bytes() == saved_bytes
    assert list_recovery_records(operation.root) == {name: record}


def test_completed_journal_install_flushes_both_directories_and_preserves_original(
    prepared_journal_install, monkeypatch
):
    from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install

    operation = prepared_journal_install
    target_directory, _, held_directory, _ = operation.arguments
    flushes = []
    real_flush = os.fsync

    def observe_flush(descriptor):
        real_flush(descriptor)
        if descriptor in (target_directory, held_directory):
            flushes.append((descriptor, operation.target.exists(), operation.quarantine.exists()))

    monkeypatch.setattr(os, "fsync", observe_flush)
    name = journaled_posix_quarantine_install(
        operation.root, operation.record, *operation.arguments
    )
    assert operation.target.read_bytes() == b"new"
    assert operation.quarantine.read_bytes() == b"old"
    assert not operation.proposal.exists()
    assert list_recovery_records(operation.root) == {name: operation.record}
    assert flushes == [
        (target_directory, False, True),
        (held_directory, False, True),
        (target_directory, True, True),
        (held_directory, True, True),
    ]


@pytest.mark.parametrize("changed", ["directory_path", "record_directory", "original_inode"])
def test_journal_install_refuses_stale_authority_before_creating_records(
    prepared_journal_install, changed
):
    from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install

    operation = prepared_journal_install
    if changed == "directory_path":
        held = operation.quarantine.parent
        held.rename(held.with_name("moved-held"))
        held.mkdir()
    else:
        key = "target_directory_inode" if changed == "record_directory" else "original_inode"
        operation.record[key] = str(int(operation.record[key]) + 1)
    with pytest.raises(RecoveryJournalError):
        journaled_posix_quarantine_install(operation.root, operation.record, *operation.arguments)
    assert not operation.root.exists()
    assert operation.target.read_bytes() == b"old"
    assert operation.proposal.read_bytes() == b"new"
    assert not operation.quarantine.exists()


def test_journal_install_rechecks_original_after_record_publication(
    prepared_journal_install, monkeypatch
):
    from mutaui.services import conflict_recovery_journal as journal

    operation = prepared_journal_install
    create = journal.create_recovery_record

    def change_after_record(root, record):
        name = create(root, record)
        operation.target.write_bytes(b"a competing edit")
        return name

    monkeypatch.setattr(journal, "create_recovery_record", change_after_record)
    with pytest.raises(RecoveryJournalError, match="Original file no longer matches"):
        journal.journaled_posix_quarantine_install(
            operation.root, operation.record, *operation.arguments
        )
    assert operation.target.read_bytes() == b"a competing edit"
    assert operation.proposal.read_bytes() == b"new"
    assert not operation.quarantine.exists()
    assert list(list_recovery_records(operation.root).values()) == [operation.record]


def test_original_flush_failure_retains_both_files_and_the_record(
    prepared_journal_install, monkeypatch
):
    from mutaui.services.conflict_recovery_journal import journaled_posix_quarantine_install

    operation = prepared_journal_install
    real_flush = os.fsync

    def fail_original_flush(descriptor):
        if descriptor == operation.arguments[1]:
            raise OSError("source flush failed")
        real_flush(descriptor)

    monkeypatch.setattr(os, "fsync", fail_original_flush)
    with pytest.raises(RecoveryJournalError, match="Cannot verify the recovery operation"):
        journaled_posix_quarantine_install(operation.root, operation.record, *operation.arguments)
    assert operation.target.read_bytes() == b"old"
    assert operation.proposal.read_bytes() == b"new"
    assert not operation.quarantine.exists()
    assert list(list_recovery_records(operation.root).values()) == [operation.record]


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


def test_recovery_inspection_preserves_valid_entries_beside_corruption(tmp_path):
    root = tmp_path / "journal"
    valid = create_recovery_record(root, RECORD)
    corrupt = create_recovery_record(root, {**RECORD, "session": "other"})
    (root / corrupt).write_bytes(b'{"session":')
    (root / "unexpected.txt").write_bytes(b"not a record")
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {valid: RECORD}
    assert {issue.name for issue in inspection.issues} == {corrupt, "unexpected.txt"}
    assert not inspection.pending
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, RECORD)


@pytest.mark.parametrize("stage", ["created", "flushed"])
def test_interrupted_record_publication_preserves_previous_records(tmp_path, stage):
    root = tmp_path / "journal"
    existing = create_recovery_record(root, RECORD)
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services import conflict_recovery_journal as journal
if sys.argv[3] == 'created':
    original = os.open
    def interrupt(path, *args, **kwargs):
        fd = original(path, *args, **kwargs)
        if str(path).endswith('.pending'):
            os._exit(23)
        return fd
    os.open = interrupt
else:
    journal._publish_posix_record = lambda *args: os._exit(23)
journal.create_recovery_record(Path(sys.argv[1]), json.loads(sys.argv[2]))
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(RECORD), stage],
        env=env,
        check=False,
        timeout=15,
    )
    assert result.returncode == 23
    assert list_recovery_records(root) == {existing: RECORD}
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {existing: RECORD}
    assert len(inspection.pending) == 1
    assert not inspection.issues
    # An interrupted publication did not authorize any filesystem mutation and
    # does not prevent the next independently committed journal entry.
    created = create_recovery_record(root, {**RECORD, "session": "next"})
    assert created in list_recovery_records(root)


def test_record_publication_never_replaces_existing_record(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mutaui.services import conflict_recovery_journal as journal

    root = tmp_path / "journal"
    monkeypatch.setattr(journal, "uuid4", lambda: SimpleNamespace(hex="a" * 32))
    name = create_recovery_record(root, RECORD)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, {**RECORD, "session": "rival"})
    assert list_recovery_records(root) == {name: RECORD}


@pytest.mark.parametrize("suffix", ["json", "pending"])
def test_recovery_inspection_rejects_hardlinked_entries(tmp_path, suffix):
    root = tmp_path / "journal"
    valid = create_recovery_record(root, RECORD)
    source = tmp_path / "outside"
    source.write_bytes(json.dumps(RECORD).encode())
    source.chmod(0o600)
    name = "a" * 32 + "." + suffix
    os.link(source, root / name)
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {valid: RECORD}
    assert [issue.name for issue in inspection.issues] == [name]
    assert not inspection.pending
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)


def test_recovery_inspection_refuses_entry_changed_during_read(tmp_path, monkeypatch):
    from contextlib import contextmanager

    root = tmp_path / "journal"
    name = create_recovery_record(root, RECORD)
    original = os.fdopen

    @contextmanager
    def change_after_stat(fd, *args, **kwargs):
        (root / name).write_bytes(json.dumps({**RECORD, "session": "changed"}).encode())
        with original(fd, *args, **kwargs) as stream:
            yield stream

    monkeypatch.setattr(os, "fdopen", change_after_stat)
    inspection = inspect_recovery_journal(root)
    assert not inspection.records
    assert len(inspection.issues) == 1
    assert "changed during reading" in inspection.issues[0].message


@pytest.mark.parametrize(
    "kind", ["invalid_schema", "recursive_json", "oversized_pending", "public_pending"]
)
def test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records(tmp_path, kind):
    root = tmp_path / "journal"
    valid = create_recovery_record(root, RECORD)
    pending = kind.endswith("pending")
    name = "a" * 32 + (".pending" if pending else ".json")
    entry = root / name
    payload = {
        "invalid_schema": b'{"session":"wrong"}',
        "recursive_json": b"[" * 2000 + b"]" * 2000,
        "oversized_pending": b"x" * 65537,
        "public_pending": b"partial",
    }[kind]
    entry.write_bytes(payload)
    entry.chmod(0o644 if kind == "public_pending" else 0o600)
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {valid: RECORD}
    assert [issue.name for issue in inspection.issues] == [name]
    assert not inspection.pending
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, RECORD)


def test_recovery_inspection_rejects_directory_permissions_changed_during_read(
    tmp_path, monkeypatch
):
    from mutaui.services import conflict_recovery_journal as journal

    root = tmp_path / "journal"
    create_recovery_record(root, RECORD)
    read_entry = journal._read_posix_entry

    def make_public_after_read(directory, name, *, pending):
        record = read_entry(directory, name, pending=pending)
        root.chmod(0o707)
        return record

    monkeypatch.setattr(journal, "_read_posix_entry", make_public_after_read)
    with pytest.raises(RecoveryJournalError, match="security changed"):
        inspect_recovery_journal(root)


def test_failed_record_flush_never_publishes_recovery_authority(tmp_path, monkeypatch):
    import stat

    root = tmp_path / "journal"
    existing = create_recovery_record(root, RECORD)
    flush = os.fsync

    def fail_record_flush(descriptor):
        if stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("journal disk full")
        flush(descriptor)

    monkeypatch.setattr(os, "fsync", fail_record_flush)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, {**RECORD, "session": "uncommitted"})
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {existing: RECORD}
    assert len(inspection.pending) == 1
    assert not inspection.issues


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

    import mutaui.services.conflict_resolver as resolver

    rename = resolver._posix_rename_no_replace

    def interrupt(*args):
        if args[1].endswith(".pending"):
            return rename(*args)
        assert list(journal.list_recovery_records(journal_root).values()) == [record]
        assert target.read_bytes() == b"old"
        raise RuntimeError("crash before first rename")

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
    if args[1].endswith('.pending'):
        return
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
