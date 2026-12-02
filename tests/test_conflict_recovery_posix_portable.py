"""Common Linux-journal policy over explicit filesystem capability ports.

Ordinary temporary files and descriptors provide the bytes. Directory tokens,
reported POSIX ownership/modes, directory barriers, publication and mutation are
injected contracts. These tests do not implement or prove openat/O_NOFOLLOW,
renameat2, linkat, directory fsync durability or Linux recovery capability on
macOS/Windows. The existing Linux-only suite retains that responsibility.
"""

import errno
import hashlib
import json
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_recovery_journal as journal
from mutaui.services import conflict_resolver as resolver


@dataclass(eq=False)
class DirectoryPort:
    path: Path
    info: object
    closed: bool = False


@pytest.fixture
def files(tmp_path):
    live, held, backup = (tmp_path / name for name in ("live", "held", "backup"))
    for directory in (live, held, backup):
        directory.mkdir()
    target, proposal, quarantine = live / "item", live / "proposal", held / "original"
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original, proposed, target_dir, held_dir = (
        target.stat(),
        proposal.stat(),
        live.stat(),
        held.stat(),
    )
    record = {
        "session": "sync-exact",
        "target": str(target),
        "quarantine": str(quarantine),
        "proposal": str(proposal),
        "backup": str(backup),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "proposal_device": str(proposed.st_dev),
        "proposal_inode": str(proposed.st_ino),
        "proposal_sha256": hashlib.sha256(b"new").hexdigest(),
        "target_directory_device": str(target_dir.st_dev),
        "target_directory_inode": str(target_dir.st_ino),
        "quarantine_directory_device": str(held_dir.st_dev),
        "quarantine_directory_inode": str(held_dir.st_ino),
        "native_digest": "native-conflict",
    }
    return SimpleNamespace(
        live=live,
        held=held,
        target=target,
        proposal=proposal,
        quarantine=quarantine,
        backup=backup,
        root=tmp_path / "journal",
        record=record,
    )


@pytest.fixture
def ports(files, monkeypatch):
    state = SimpleNamespace(
        files=files,
        events=[],
        directories=[],
        descriptors={},
        caller_descriptors=[],
        caller_directories=[],
        metadata={},
        entry_metadata={},
        published={},
        fail_open=None,
        fail_sync=None,
        fail_publish=False,
        deny_directory=False,
        on_read=None,
        after_publish=None,
        after_restore=None,
        native_calls=[],
    )
    owner = 1000

    def reported(info, path, *, entry=False):
        values = {
            name: getattr(info, name)
            for name in (
                "st_dev",
                "st_ino",
                "st_mode",
                "st_nlink",
                "st_size",
                "st_mtime_ns",
                "st_ctime_ns",
            )
        }
        # Native POSIX permission inspection is a separate port. The shared
        # policy receives an explicitly private, owned metadata model by default.
        values.update(st_uid=owner, st_gid=owner)
        values["st_mode"] = stat.S_IFMT(info.st_mode) | (
            0o700 if stat.S_ISDIR(info.st_mode) else 0o600
        )
        values.update(state.metadata.get(path, {}))
        if entry:
            values.update(state.entry_metadata.get(path, {}))
        return SimpleNamespace(**values)

    def directory(path):
        token = DirectoryPort(path, reported(path.stat(), path))
        state.directories.append(token)
        return token

    def resolve(name, dir_fd):
        if dir_fd is None:
            return Path(name)
        assert isinstance(dir_fd, DirectoryPort) and not dir_fd.closed
        return dir_fd.path / name

    def open_file(name, flags, mode=0o600, *, dir_fd=None):
        path = resolve(name, dir_fd)
        if path == state.fail_open:
            raise PermissionError(errno.EACCES, "controlled file-open denial")
        # Only the portable CRT/open flags reach the host. No native no-follow
        # or directory-relative access guarantee is inferred from this adapter.
        ordinary_flags = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TRUNC)
        descriptor = os.open(path, ordinary_flags | getattr(os, "O_BINARY", 0), mode)
        state.descriptors[descriptor] = path
        state.events.append(("open_file", path))
        return descriptor

    def close(value):
        if isinstance(value, DirectoryPort):
            assert not value.closed
            value.closed = True
            state.events.append(("close_directory", value.path))
        else:
            os.close(value)
            state.events.append(("close_file", state.descriptors[value]))

    def fstat(value):
        if isinstance(value, DirectoryPort):
            assert not value.closed
            return value.info
        return reported(os.fstat(value), state.descriptors[value])

    def entry_stat(name, *, dir_fd, follow_symlinks):
        assert follow_symlinks is False
        path = resolve(name, dir_fd)
        # Use the same host timestamp API for both explicit POSIX metadata
        # reports. On Windows CPython 3.12, path stat/lstat reports birth time
        # as ctime while fstat reports change time. Opening the name separately
        # still reports its own device/inode/link count/size; injected entry
        # changes remain independent of the already-held descriptor's report.
        with path.open("rb") as entry:
            return reported(os.fstat(entry.fileno()), path, entry=True)

    def sync(value):
        path = value.path if isinstance(value, DirectoryPort) else state.descriptors[value]
        if path == state.fail_sync:
            raise OSError(errno.EIO, "controlled persistence-barrier failure")
        if isinstance(value, DirectoryPort):
            assert not value.closed
            state.events.append(("sync_directory", path))
        else:
            os.fsync(value)
            state.events.append(("sync_file", path))

    @contextmanager
    def stream(descriptor, mode, *, closefd):
        with os.fdopen(descriptor, mode, closefd=closefd) as opened:
            if mode != "rb":
                yield opened
                return

            def read(size):
                state.events.append(("read", (state.descriptors[descriptor], size)))
                payload = opened.read(size)
                if state.on_read is not None:
                    return state.on_read(descriptor, payload, size)
                return payload

            yield SimpleNamespace(read=read)

    @contextmanager
    def journal_directory(root, *, create):
        state.events.append(("journal_access", root))
        if state.deny_directory:
            raise journal.RecoveryJournalError("Directory capability port refused access")
        if create:
            root.mkdir(exist_ok=True)
        token = directory(root)
        try:
            yield token
        except OSError as error:
            raise journal.RecoveryJournalError("Directory capability port failed") from error
        finally:
            close(token)

    def list_entries(token):
        assert isinstance(token, DirectoryPort) and not token.closed
        return os.listdir(token.path)

    def publish(token, pending, name):
        assert not token.closed
        payload = (token.path / pending).read_bytes()
        if state.fail_publish:
            raise OSError(errno.EIO, "controlled publication failure")
        state.published[name] = payload
        state.events.append(("publish", token.path / name))
        if state.after_publish is not None:
            state.after_publish()

    def open_chain(path):
        token = directory(path)
        return [token], ((token.info.st_dev, token.info.st_ino),)

    def digest(descriptor):
        position = os.lseek(descriptor, 0, os.SEEK_CUR)
        os.lseek(descriptor, 0, os.SEEK_SET)
        result = hashlib.sha256()
        try:
            while chunk := os.read(descriptor, 65536):
                result.update(chunk)
        finally:
            os.lseek(descriptor, position, os.SEEK_SET)
        return result.hexdigest()

    def install(*arguments, persist_movement):
        state.native_calls.append(("install", arguments))
        state.events.append(("install", None))
        # The native port models two successful mutation boundaries; no rename
        # syscall or preservation guarantee is emulated here.
        persist_movement()
        persist_movement()

    def restore(*arguments):
        state.native_calls.append(("restore", arguments))
        state.events.append(("restore", None))
        if state.after_restore is not None:
            state.after_restore()

    def install_arguments():
        target_directory, quarantine_directory = directory(files.live), directory(files.held)
        original = open_file(files.target, os.O_RDWR)
        replacement = open_file(files.proposal, os.O_RDWR)
        state.caller_descriptors.extend((original, replacement))
        state.caller_directories.extend((target_directory, quarantine_directory))
        return target_directory, original, quarantine_directory, replacement

    monkeypatch.setattr(journal, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(journal, "_journal_directory", journal_directory)
    monkeypatch.setattr(journal, "_publish_posix_record", publish)
    monkeypatch.setattr(
        journal,
        "os",
        SimpleNamespace(
            **{
                **vars(os),
                "O_NOFOLLOW": 0,
                "O_NONBLOCK": 0,
                "open": open_file,
                "close": close,
                "fstat": fstat,
                "stat": entry_stat,
                "fsync": sync,
                "fdopen": stream,
                "listdir": list_entries,
                "geteuid": lambda: owner,
            }
        ),
    )
    monkeypatch.setattr(resolver, "_open_posix_directory_chain", open_chain)
    monkeypatch.setattr(resolver, "_posix_file_digest", digest)
    monkeypatch.setattr(resolver, "_posix_quarantine_install", install)
    monkeypatch.setattr(resolver, "_linux_restore_quarantined", restore)
    state.install_arguments = install_arguments
    state.directory = directory
    state.close = close
    yield state
    for descriptor in state.caller_descriptors:
        close(descriptor)
    for token in state.caller_directories:
        close(token)
    assert all(token.closed for token in state.directories)
    for descriptor in state.descriptors:
        with pytest.raises(OSError) as error:
            os.fstat(descriptor)
        assert error.value.errno == errno.EBADF


def _entry(files, payload, *, index=0, suffix="json"):
    files.root.mkdir(exist_ok=True)
    path = files.root / f"{index:032x}.{suffix}"
    path.write_bytes(payload)
    return path


@pytest.mark.parametrize("kind", ["truncated", "encoding", "schema"])
def test_posix_reader_reports_invalid_authority_without_leaking_descriptors(files, ports, kind):
    payload = {"truncated": b'{"session":', "encoding": b"\xff", "schema": b"{}"}[kind]
    path = _entry(files, payload)
    inspection = journal.inspect_recovery_journal(files.root)
    assert inspection.records == {}
    assert [issue.name for issue in inspection.issues] == [path.name]
    assert inspection.pending == ()
    assert path.read_bytes() == payload


@pytest.mark.parametrize(
    "condition", ["foreign_owner", "public_mode", "nonregular", "hardlink", "oversize"]
)
def test_posix_entry_metadata_policy_rejects_unsafe_authority_before_read(files, ports, condition):
    path = _entry(files, json.dumps(files.record).encode("utf-8"))
    ports.metadata[path] = {
        "foreign_owner": {"st_uid": 1001},
        "public_mode": {"st_mode": stat.S_IFREG | 0o644},
        "nonregular": {"st_mode": stat.S_IFDIR | 0o700},
        "hardlink": {"st_nlink": 2},
        "oversize": {"st_size": journal._MAX_RECORD_BYTES + 1},
    }[condition]
    inspection = journal.inspect_recovery_journal(files.root)
    assert inspection.records == {}
    assert [issue.name for issue in inspection.issues] == [path.name]
    assert "Unsafe recovery journal entry" in inspection.issues[0].message
    assert not [event for event in ports.events if event[0] == "read"]


@pytest.mark.parametrize(
    "changed", ["content", "owner", "change_time", "name_identity", "oversized_read"]
)
def test_posix_reader_rechecks_reported_metadata_name_binding_and_content_bound(
    files, ports, changed
):
    path = _entry(files, json.dumps(files.record).encode("utf-8"))

    def intervene(descriptor, payload, requested):
        assert requested == journal._MAX_RECORD_BYTES + 1
        if changed == "content":
            path.write_bytes(payload + b" ")
        elif changed == "owner":
            ports.metadata[path] = {"st_uid": 1001}
        elif changed == "change_time":
            ports.metadata[path] = {"st_ctime_ns": os.fstat(descriptor).st_ctime_ns + 1}
        elif changed == "name_identity":
            ports.entry_metadata[path] = {"st_ino": path.stat().st_ino + 1}
        else:
            return payload + b" " * (requested - len(payload))
        return payload

    ports.on_read = intervene
    inspection = journal.inspect_recovery_journal(files.root)
    assert inspection.records == {}
    assert [issue.name for issue in inspection.issues] == [path.name]
    assert "changed during reading" in inspection.issues[0].message


def test_posix_inventory_keeps_good_records_and_partial_publications_separate(files, ports):
    good = _entry(files, json.dumps(files.record).encode("utf-8"))
    corrupt = _entry(files, b"truncated", index=1)
    pending = _entry(files, b"incomplete and not JSON", index=2, suffix="pending")
    unknown = files.root / "unexpected.txt"
    unknown.write_bytes(b"preserve unrelated evidence")
    inspection = journal.inspect_recovery_journal(files.root)
    assert inspection.records == {good.name: files.record}
    assert inspection.pending == (pending.name,)
    assert [issue.name for issue in inspection.issues] == [corrupt.name, unknown.name]
    with pytest.raises(journal.RecoveryJournalError, match=corrupt.name):
        journal.list_recovery_records(files.root)
    corrupt.unlink()
    unknown.unlink()
    assert journal.list_recovery_records(files.root) == {good.name: files.record}
    assert pending.read_bytes() == b"incomplete and not JSON"


def test_posix_inventory_preserves_readable_records_beside_an_io_denial(files, ports):
    good = _entry(files, json.dumps(files.record).encode("utf-8"))
    denied = _entry(files, b"unreadable", index=1)
    ports.fail_open = denied
    inspection = journal.inspect_recovery_journal(files.root)
    assert inspection.records == {good.name: files.record}
    assert [issue.name for issue in inspection.issues] == [denied.name]
    assert "controlled file-open denial" in inspection.issues[0].message


def test_posix_inventory_does_not_downgrade_a_denied_directory_into_entry_diagnostics(files, ports):
    path = _entry(files, json.dumps(files.record).encode("utf-8"))
    ports.deny_directory = True
    with pytest.raises(journal.RecoveryJournalError, match="Directory capability port refused"):
        journal.inspect_recovery_journal(files.root)
    assert not ports.descriptors
    assert json.loads(path.read_bytes()) == files.record


@pytest.mark.parametrize("invalid", ["schema", "size", "unicode_expansion"])
def test_posix_creation_checks_serialized_authority_before_directory_access(files, ports, invalid):
    record = dict(files.record)
    if invalid == "schema":
        record["session"] = ""
    else:
        record["native_digest"] = "x" * 65536 if invalid == "size" else "é" * 12000
    with pytest.raises(journal.RecoveryJournalError):
        journal.create_recovery_record(files.root, record)
    assert ports.events == []
    assert not files.root.exists()


def test_posix_publication_policy_orders_file_barrier_commit_and_directory_barrier(files, ports):
    name = journal.create_recovery_record(files.root, files.record)
    assert journal._RECORD_NAME.fullmatch(name)
    assert json.loads(ports.published[name]) == files.record
    operations = [event[0] for event in ports.events]
    assert (
        operations.index("sync_file")
        < operations.index("publish")
        < operations.index("sync_directory")
    )
    assert operations.index("sync_directory") < operations.index("close_file")
    assert operations[-1] == "close_directory"


@pytest.mark.parametrize("failure", ["file_sync", "publish", "directory_sync"])
def test_posix_publication_failure_keeps_evidence_and_releases_owned_descriptors(
    files, ports, monkeypatch, failure
):
    if failure == "file_sync":
        original_sync = journal.os.fsync

        def fail_file(descriptor):
            if not isinstance(descriptor, DirectoryPort):
                raise OSError(errno.EIO, "controlled record flush failure")
            return original_sync(descriptor)

        monkeypatch.setattr(journal.os, "fsync", fail_file)
    elif failure == "publish":
        ports.fail_publish = True
    else:
        ports.fail_sync = files.root
    with pytest.raises(journal.RecoveryJournalError):
        journal.create_recovery_record(files.root, files.record)
    pending = list(files.root.glob("*.pending"))
    assert len(pending) == 1
    assert json.loads(pending[0].read_bytes()) == files.record
    assert bool(ports.published) is (failure == "directory_sync")
    assert ports.events[-1] == ("close_directory", files.root)


def test_posix_creation_refuses_to_append_after_a_corrupt_committed_record(files, ports):
    damaged = _entry(files, b"damaged authority")
    with pytest.raises(journal.RecoveryJournalError, match=damaged.name):
        journal.create_recovery_record(files.root, files.record)
    assert list(files.root.iterdir()) == [damaged]
    assert ports.published == {}


@pytest.mark.parametrize("field", ["original_inode", "proposal_sha256", "target_directory_inode"])
def test_posix_install_rechecks_record_authority_before_publishing(files, ports, field):
    arguments = ports.install_arguments()
    record = dict(files.record)
    record[field] = "c" * 64 if field.endswith("sha256") else str(int(record[field]) + 1)
    with pytest.raises(journal.RecoveryJournalError):
        journal.journaled_posix_quarantine_install(files.root, record, *arguments)
    assert ports.published == {}
    assert ports.native_calls == []
    assert files.target.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"


@pytest.mark.parametrize("invalid", ["schema", "root_target"])
def test_posix_install_rejects_invalid_record_scope_before_directory_access(files, ports, invalid):
    record = dict(files.record)
    if invalid == "schema":
        record["native_digest"] = ""
    else:
        record["target"] = files.target.anchor
    with pytest.raises(journal.RecoveryJournalError):
        journal.journaled_posix_quarantine_install(files.root, record, -1, -1, -1, -1)
    assert ports.events == []
    assert not files.root.exists()
    assert files.target.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"


def test_posix_install_rejects_a_directory_port_for_a_different_location(files, ports):
    arguments = list(ports.install_arguments())
    wrong_directory = ports.directory(files.backup)
    ports.caller_directories.append(wrong_directory)
    arguments[0] = wrong_directory
    with pytest.raises(journal.RecoveryJournalError, match="Recovery directory changed"):
        journal.journaled_posix_quarantine_install(files.root, files.record, *arguments)
    assert ports.published == {}
    assert ports.native_calls == []
    assert files.target.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"


@pytest.mark.parametrize("changed", ["original", "proposal"])
def test_posix_install_rechecks_file_evidence_after_record_commit(files, ports, changed):
    arguments = ports.install_arguments()
    path = files.target if changed == "original" else files.proposal
    ports.after_publish = lambda: path.write_bytes(b"new external content")
    with pytest.raises(journal.RecoveryJournalError, match="no longer matches"):
        journal.journaled_posix_quarantine_install(files.root, files.record, *arguments)
    assert len(ports.published) == 1
    assert path.read_bytes() == b"new external content"
    assert ports.native_calls == []


@pytest.mark.parametrize("failure", ["original_flush", "movement_barrier"])
def test_posix_install_propagates_persistence_failures_without_losing_journal(
    files, ports, failure
):
    arguments = ports.install_arguments()
    ports.fail_sync = files.target if failure == "original_flush" else files.live
    with pytest.raises(journal.RecoveryJournalError, match="Cannot verify the recovery operation"):
        journal.journaled_posix_quarantine_install(files.root, files.record, *arguments)
    assert len(ports.published) == 1
    assert len(ports.native_calls) == (1 if failure == "movement_barrier" else 0)
    assert files.target.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"


@pytest.mark.parametrize("same_directory", [False, True])
def test_posix_install_supplies_a_barrier_for_each_reported_native_move(
    files, ports, same_directory
):
    if same_directory:
        files.held = files.live
        files.quarantine = files.live / "original"
        files.record.update(
            quarantine=str(files.quarantine),
            quarantine_directory_device=files.record["target_directory_device"],
            quarantine_directory_inode=files.record["target_directory_inode"],
        )
    arguments = ports.install_arguments()
    name = journal.journaled_posix_quarantine_install(files.root, files.record, *arguments)
    assert name in ports.published
    assert len(ports.native_calls) == 1
    offset = ports.events.index(("install", None))
    barriers = [path for event, path in ports.events[offset:] if event == "sync_directory"]
    assert barriers == ([files.live] * 2 if same_directory else [files.live, files.held] * 2)
    # Installation itself is an injected port, so this is callback/order proof.
    assert files.target.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"


def _ready_restore(files):
    files.target.rename(files.quarantine)
    return _entry(files, json.dumps(files.record).encode("utf-8"))


@pytest.mark.parametrize("zero_field", ["proposal_device", "proposal_inode"])
def test_posix_restore_refuses_preparation_before_opening_recovery_paths(files, ports, zero_field):
    files.record[zero_field] = "0"
    path = _ready_restore(files)
    saved = path.read_bytes()
    with pytest.raises(journal.RecoveryJournalError, match="preparation record cannot restore"):
        journal.restore_journaled_original(files.root, path.name)
    assert not files.target.exists()
    assert files.quarantine.read_bytes() == b"old"
    assert files.proposal.read_bytes() == b"new"
    assert path.read_bytes() == saved
    assert ports.native_calls == []
    assert all(token.path == files.root for token in ports.directories)


@pytest.mark.parametrize(
    "invalid",
    ["outside_name", "absent_record", "directory_identity", "original_identity", "original_digest"],
)
def test_posix_restore_refuses_invalid_authority_before_delegating(files, ports, invalid):
    if invalid == "directory_identity":
        files.record["target_directory_inode"] = str(
            int(files.record["target_directory_inode"]) + 1
        )
    elif invalid == "original_identity":
        files.record["original_inode"] = str(int(files.record["original_inode"]) + 1)
    elif invalid == "original_digest":
        files.record["original_sha256"] = "c" * 64
    path = _ready_restore(files)
    name = (
        "../outside.json"
        if invalid == "outside_name"
        else "f" * 32 + ".json"
        if invalid == "absent_record"
        else path.name
    )
    with pytest.raises(journal.RecoveryJournalError):
        journal.restore_journaled_original(files.root, name)
    assert ports.native_calls == []
    assert not files.target.exists()
    assert files.quarantine.read_bytes() == b"old"
    assert path.is_file()


@pytest.mark.parametrize("changed", ["content", "directory"])
def test_posix_restore_rechecks_content_and_directory_after_native_port_returns(
    files, ports, changed
):
    path = _ready_restore(files)

    def intervene():
        if changed == "content":
            files.quarantine.write_bytes(b"external recovered-file edit")
        else:
            files.live.rename(files.live.with_name("old-live"))
            files.live.mkdir()

    ports.after_restore = intervene
    expected = "changed during recovery" if changed == "content" else "Recovery directory changed"
    with pytest.raises(journal.RecoveryJournalError, match=expected):
        journal.restore_journaled_original(files.root, path.name)
    assert len(ports.native_calls) == 1
    assert path.is_file()
    assert not files.target.exists()


def test_posix_restore_closes_owned_files_and_directories_after_barrier_error(files, ports):
    path = _ready_restore(files)
    ports.fail_sync = files.live
    with pytest.raises(journal.RecoveryJournalError, match="Recovery stopped"):
        journal.restore_journaled_original(files.root, path.name)
    assert len(ports.native_calls) == 1
    assert files.quarantine.read_bytes() == b"old"
    assert path.is_file()


def test_posix_restore_passes_exact_names_and_retains_the_journal_for_review(files, ports):
    path = _ready_restore(files)
    saved = path.read_bytes()
    journal.restore_journaled_original(files.root, path.name)
    assert len(ports.native_calls) == 1
    kind, arguments = ports.native_calls[0]
    assert kind == "restore"
    held, held_name, _original_fd, target, target_name = arguments
    assert (held.path, held_name, target.path, target_name) == (
        files.held,
        "original",
        files.live,
        "item",
    )
    assert ("sync_directory", files.live) in ports.events
    assert path.read_bytes() == saved
    assert files.quarantine.read_bytes() == b"old"


@pytest.mark.parametrize(
    "operation", ["inspect", "list", "create", "restore", "read_entry", "scan", "install"]
)
def test_linux_journal_entry_points_do_not_claim_an_unsupported_platform(
    files, monkeypatch, operation
):
    monkeypatch.setattr(journal, "sys", SimpleNamespace(platform="unsupported"))
    calls = {
        "inspect": lambda: journal.inspect_recovery_journal(files.root),
        "list": lambda: journal.list_recovery_records(files.root),
        "create": lambda: journal.create_recovery_record(files.root, files.record),
        "restore": lambda: journal.restore_journaled_original(files.root, "0" * 32 + ".json"),
        "read_entry": lambda: journal._read_posix_entry(-1, "0" * 32 + ".json", pending=False),
        "scan": lambda: journal._inspect_posix_records(-1),
        "install": lambda: journal.journaled_posix_quarantine_install(
            files.root, files.record, -1, -1, -1, -1
        ),
    }
    with pytest.raises(journal.RecoveryJournalError):
        calls[operation]()
    assert not files.root.exists()


def test_posix_publication_port_preserves_the_exclusive_rename_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(resolver, "_posix_rename_no_replace", lambda *args: calls.append(args))
    directory = object()
    journal._publish_posix_record(directory, "0" * 32 + ".pending", "0" * 32 + ".json")
    assert calls == [(directory, "0" * 32 + ".pending", directory, "0" * 32 + ".json")]
