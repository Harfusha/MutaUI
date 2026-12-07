"""Portable journal policy with real file descriptors, not WinAPI/ACL evidence.

Windows-only adapters are replaced at their boundary. These tests exercise JSON,
bounded reads, issue classification and publication ordering; the native Windows
suite remains responsible for owner/DACL, handle sharing and no-replace behavior.
"""

import errno
import io
import json
import ntpath
import os
import stat
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_recovery_journal as journal
from mutaui.services import conflict_recovery_windows as windows
from mutaui.services import conflict_resolver as resolver


@pytest.mark.parametrize(
    "operation",
    [
        lambda _root: windows._private_windows_security_attributes(directory=True).__enter__(),
        lambda root: windows._create_private_journal_directory(root),
        lambda root: windows._require_private_journal_object(root, is_file=False).__enter__(),
        lambda root: windows._require_fixed_ntfs(root),
        lambda root: windows._flush_windows_directory(root),
        lambda root: windows._open_windows_record(root, write=False),
        lambda root: windows.hold_windows_conflict_source(None).__enter__(),
        lambda root: windows._publish_windows_record(0, root / "record.json"),
        lambda root: windows.journaled_windows_quarantine_install(root, {}),
        lambda root: windows.restore_windows_journaled_original(root, "record.json"),
    ],
    ids=[
        "security-attributes",
        "journal-create",
        "journal-object",
        "ntfs-volume",
        "directory-flush",
        "record-open",
        "source-hold",
        "record-publish",
        "quarantine-install",
        "restore-original",
    ],
)
def test_windows_recovery_primitives_fail_closed_off_windows(operation, tmp_path, monkeypatch):
    monkeypatch.setattr(windows, "sys", SimpleNamespace(platform="linux"))

    with pytest.raises(journal.RecoveryJournalError, match="Windows"):
        operation(tmp_path)


def _io_port(monkeypatch, **overrides):
    monkeypatch.setattr(windows, "os", SimpleNamespace(**{**vars(windows.os), **overrides}))


@pytest.fixture
def record(tmp_path):
    return {
        "session": "sync-exact",
        "target": str(tmp_path / "target"),
        "quarantine": str(tmp_path / "quarantine"),
        "proposal": str(tmp_path / "proposal"),
        "backup": str(tmp_path / "backup"),
        "original_device": "1",
        "original_inode": "2",
        "proposal_device": "1",
        "proposal_inode": "3",
        "proposal_sha256": "b" * 64,
        "target_directory_device": "1",
        "target_directory_inode": "4",
        "quarantine_directory_device": "1",
        "quarantine_directory_inode": "5",
        "original_sha256": "a" * 64,
        "native_digest": "native-conflict",
    }


@pytest.fixture
def descriptor_reader(monkeypatch):
    """Inject ordinary descriptors only; this deliberately supplies no ACL proof."""
    opened = []

    def open_record(path, *, write, renamable=False):
        assert not write and not renamable
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        opened.append(descriptor)
        return descriptor

    monkeypatch.setattr(windows, "_open_windows_record", open_record)
    yield opened
    for descriptor in opened:
        with pytest.raises(OSError) as error:
            os.fstat(descriptor)
        assert error.value.errno == errno.EBADF


@pytest.mark.parametrize("kind", ["truncated", "encoding", "deeply_nested"])
def test_record_reader_rejects_incomplete_json_and_releases_descriptor(
    tmp_path, descriptor_reader, kind
):
    nesting = 4096
    payload = {
        "truncated": b'{"session":',
        "encoding": b"\xff",
        "deeply_nested": b"[" * nesting + b"]" * nesting,
    }[kind]
    path = tmp_path / "record"
    path.write_bytes(payload)
    # Some Python JSON decoders handle this depth iteratively; they must still
    # reject it as a schema violation rather than accepting recovery authority.
    expected = "(?:Incomplete|Invalid)" if kind == "deeply_nested" else "Incomplete"
    with pytest.raises(journal.RecoveryJournalError, match=f"{expected} recovery journal entry"):
        windows._read_windows_record_content(path)
    assert len(descriptor_reader) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        "not_object",
        "missing_field",
        "unknown_field",
        "null_text",
        "nul_text",
        "integer_identity",
        "negative_identity",
        "unicode_identity",
        "invalid_hash",
        "relative_path",
        "unnormalized_path",
        "duplicate_path",
    ],
)
def test_record_reader_refuses_invalid_authority_schema(
    tmp_path, record, descriptor_reader, invalid
):
    value = dict(record)
    if invalid == "not_object":
        value = [record]
    elif invalid == "missing_field":
        value.pop("original_sha256")
    elif invalid == "unknown_field":
        value["unreviewed_override"] = "yes"
    else:
        key, replacement = {
            "null_text": ("session", None),
            "nul_text": ("native_digest", "embedded\0nul"),
            "integer_identity": ("original_inode", 2),
            "negative_identity": ("original_inode", "-2"),
            "unicode_identity": ("original_inode", "٢"),
            "invalid_hash": ("original_sha256", "A" * 64),
            "relative_path": ("target", "relative-target"),
            "unnormalized_path": ("target", str(tmp_path / "parent" / ".." / "target")),
            "duplicate_path": ("target", record["quarantine"]),
        }[invalid]
        value[key] = replacement
    path = tmp_path / "record"
    path.write_bytes(json.dumps(value).encode("utf-8"))
    with pytest.raises(journal.RecoveryJournalError, match="Invalid recovery journal entry"):
        windows._read_windows_record_content(path)
    assert len(descriptor_reader) == 1


@pytest.mark.parametrize("extra", [0, 1])
def test_record_size_limit_is_applied_to_encoded_bytes(tmp_path, record, descriptor_reader, extra):
    encoded = json.dumps(record).encode("utf-8")
    record["native_digest"] += "x" * (journal._MAX_RECORD_BYTES - len(encoded) + extra)
    payload = json.dumps(record).encode("utf-8")
    assert len(payload) == journal._MAX_RECORD_BYTES + extra
    path = tmp_path / "record"
    path.write_bytes(payload)
    if extra:
        with pytest.raises(journal.RecoveryJournalError, match="Unsafe recovery journal entry"):
            windows._read_windows_record_content(path)
    else:
        assert windows._read_windows_record_content(path) == record


def test_record_reader_collects_fragmented_reads_without_losing_json(
    tmp_path, record, descriptor_reader, monkeypatch
):
    path = tmp_path / "record"
    payload = json.dumps(record).encode("utf-8")
    path.write_bytes(payload)
    fragments = []

    class FragmentedDescriptor(io.RawIOBase):
        def __init__(self, descriptor):
            self.descriptor = descriptor

        def readable(self):
            return True

        def readinto(self, buffer):
            chunk = os.read(self.descriptor, min(7, len(buffer)))
            buffer[: len(chunk)] = chunk
            fragments.append(chunk)
            return len(chunk)

    def fragmented_open(descriptor, mode, *, closefd):
        assert mode == "rb" and closefd is False
        return io.BufferedReader(FragmentedDescriptor(descriptor))

    _io_port(monkeypatch, fdopen=fragmented_open)
    assert windows._read_windows_record_content(path) == record
    assert b"".join(fragments) == payload
    assert all(len(chunk) <= 7 for chunk in fragments)


def test_record_reader_rejects_oversized_content_even_if_size_and_mtime_revert(
    tmp_path, record, descriptor_reader, monkeypatch
):
    payload = json.dumps(record).encode("utf-8")
    record["native_digest"] += "x" * (journal._MAX_RECORD_BYTES - len(payload))
    payload = json.dumps(record).encode("utf-8")
    path = tmp_path / "record"
    path.write_bytes(payload)
    before = path.stat()
    fdopen = os.fdopen
    requested = []

    @contextmanager
    def changing_read(descriptor, mode, *, closefd):
        with fdopen(descriptor, mode, closefd=closefd) as stream:

            def read(size):
                requested.append(size)
                with path.open("ab") as writer:
                    writer.write(b" ")
                result = stream.read(size)
                with path.open("r+b") as writer:
                    writer.truncate(before.st_size)
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                return result

            yield SimpleNamespace(read=read)

    # The ordinary descriptor port allows this controlled interleaving. This
    # tests the content bound independently of native Windows sharing claims.
    _io_port(monkeypatch, fdopen=changing_read)
    with pytest.raises(journal.RecoveryJournalError, match="Invalid recovery journal entry"):
        windows._read_windows_record_content(path)
    assert requested == [journal._MAX_RECORD_BYTES + 1]
    assert path.read_bytes() == payload


@pytest.mark.parametrize("failure", ["changed", "read_error"])
def test_record_reader_releases_descriptor_after_a_changed_or_failed_read(
    tmp_path, record, descriptor_reader, monkeypatch, failure
):
    path = tmp_path / "record"
    path.write_bytes(json.dumps(record).encode("utf-8"))
    fdopen = os.fdopen

    @contextmanager
    def faulty_open(descriptor, mode, *, closefd):
        with fdopen(descriptor, mode, closefd=closefd) as stream:

            def read(size):
                if failure == "read_error":
                    raise OSError(errno.EIO, "controlled read failure")
                payload = stream.read(size)
                path.write_bytes(payload + b" ")
                return payload

            yield SimpleNamespace(read=read)

    _io_port(monkeypatch, fdopen=faulty_open)
    error = journal.RecoveryJournalError if failure == "changed" else OSError
    message = "changed during reading" if failure == "changed" else "controlled read failure"
    with pytest.raises(error, match=message):
        windows._read_windows_record_content(path)
    assert len(descriptor_reader) == 1


@pytest.mark.parametrize("metadata", ["nonregular", "hardlinked", "reparse"])
def test_record_reader_rejects_unsafe_descriptor_metadata_before_reading(
    tmp_path, record, descriptor_reader, monkeypatch, metadata
):
    path = tmp_path / "record"
    path.write_bytes(json.dumps(record).encode("utf-8"))
    fstat = os.fstat
    fdopen = os.fdopen

    def inspected_metadata(descriptor):
        info = fstat(descriptor)
        if descriptor not in descriptor_reader:
            return info
        values = {
            name: getattr(info, name)
            for name in ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns")
        }
        values.update(
            {
                "nonregular": {"st_mode": stat.S_IFDIR | 0o700},
                "hardlinked": {"st_nlink": 2},
                "reparse": {"st_file_attributes": 0x400},
            }[metadata]
        )
        return SimpleNamespace(**values)

    def forbid_read(descriptor, *args, **kwargs):
        assert descriptor not in descriptor_reader, "Unsafe entry reached the content reader"
        return fdopen(descriptor, *args, **kwargs)

    _io_port(monkeypatch, fstat=inspected_metadata, fdopen=forbid_read)
    with pytest.raises(journal.RecoveryJournalError, match="Unsafe recovery journal entry"):
        windows._read_windows_record_content(path)


@pytest.mark.parametrize(
    "target,valid",
    [
        (r"C:\sync\file.txt", True),
        (r"C:\sync\file.txt:secret", False),
        (r"C:\sync\file.txt.", False),
        ("C:\\sync\\file.txt ", False),
        (r"C:\sync\NUL.txt", False),
        (r"C:relative.txt", False),
        (r"C:\sync\..\file.txt", False),
        (r"c:\recovery\ORIGINAL", False),
    ],
    ids=[
        "regular",
        "stream",
        "trailing_dot",
        "trailing_space",
        "reserved",
        "relative",
        "parent",
        "alias",
    ],
)
def test_windows_path_schema_without_winapi(monkeypatch, record, target, valid):
    # PureWindowsPath and ntpath model syntax only. No filesystem authority or
    # Windows handle security is inferred from these checks.
    monkeypatch.setattr(journal, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(journal, "Path", PureWindowsPath)
    monkeypatch.setattr(journal, "os", SimpleNamespace(path=ntpath))
    record.update(
        target=target,
        proposal=r"C:\recovery\proposal",
        quarantine=r"C:\recovery\original",
        backup=r"C:\recovery\backup",
    )
    assert journal._valid_record(record) is valid


@contextmanager
def _accepted_object_boundary(_path, *, is_file):
    assert is_file
    yield


def test_inventory_keeps_good_records_beside_corrupt_and_pending_entries(
    tmp_path, record, descriptor_reader, monkeypatch
):
    root = tmp_path / "journal"
    root.mkdir()
    good, bad, pending, bad_pending = (
        f"{index:032x}.{suffix}"
        for index, suffix in ((0, "json"), (1, "json"), (2, "pending"), (3, "pending"))
    )
    (root / good).write_bytes(json.dumps(record).encode("utf-8"))
    (root / bad).write_bytes(b'{"session":')
    (root / pending).write_bytes(b"unfinished bytes need not be valid JSON")
    (root / bad_pending).write_bytes(b"x" * (journal._MAX_RECORD_BYTES + 1))
    (root / "unrecognized.txt").write_bytes(b"preserve this evidence")
    monkeypatch.setattr(windows, "_require_private_journal_object", _accepted_object_boundary)

    inspection = windows._inspect_windows_records(root)
    assert inspection.records == {good: record}
    assert inspection.pending == (pending,)
    assert [issue.name for issue in inspection.issues] == [bad, bad_pending, "unrecognized.txt"]
    assert "Incomplete" in inspection.issues[0].message
    assert "Unsafe pending" in inspection.issues[1].message
    assert "Unexpected" in inspection.issues[2].message
    with pytest.raises(journal.RecoveryJournalError, match=bad):
        windows._read_windows_records(root)
    assert sorted(path.name for path in root.iterdir()) == sorted(
        (good, bad, pending, bad_pending, "unrecognized.txt")
    )


def test_inventory_reports_a_denied_entry_without_hiding_other_records(
    tmp_path, record, descriptor_reader, monkeypatch
):
    good, denied = tmp_path / ("0" * 32 + ".json"), tmp_path / ("1" * 32 + ".json")
    for path in (good, denied):
        path.write_bytes(json.dumps(record).encode("utf-8"))

    @contextmanager
    def trust_boundary(path, *, is_file):
        assert is_file
        if path == denied:
            raise PermissionError(errno.EACCES, "controlled access denial")
        yield

    monkeypatch.setattr(windows, "_require_private_journal_object", trust_boundary)
    inspection = windows._inspect_windows_records(tmp_path)
    assert inspection.records == {good.name: record}
    assert inspection.pending == ()
    assert [issue.name for issue in inspection.issues] == [denied.name]
    assert "controlled access denial" in inspection.issues[0].message
    assert len(descriptor_reader) == 1


@pytest.mark.parametrize("kind", ["directory", "hardlink"])
def test_pending_inventory_requires_a_single_regular_file(tmp_path, monkeypatch, kind):
    root = tmp_path / "journal"
    root.mkdir()
    pending = root / ("0" * 32 + ".pending")
    if kind == "directory":
        pending.mkdir()
    else:
        outside = tmp_path / "outside"
        outside.write_bytes(b"preserve outside bytes")
        os.link(outside, pending)
    monkeypatch.setattr(windows, "_require_private_journal_object", _accepted_object_boundary)
    inspection = windows._inspect_windows_records(root)
    assert inspection.records == {}
    assert inspection.pending == ()
    assert [issue.name for issue in inspection.issues] == [pending.name]
    assert "Unsafe pending" in inspection.issues[0].message
    assert pending.exists()
    if kind == "hardlink":
        assert outside.read_bytes() == b"preserve outside bytes"


def test_pinned_record_releases_both_descriptors_when_consumer_fails(
    tmp_path, record, descriptor_reader, monkeypatch
):
    path = tmp_path / ("0" * 32 + ".json")
    path.write_bytes(json.dumps(record).encode("utf-8"))
    monkeypatch.setattr(windows, "_require_private_journal_object", _accepted_object_boundary)
    with (
        pytest.raises(RuntimeError, match="consumer stopped"),
        windows._pinned_windows_record(tmp_path, path.name) as saved,
    ):
        assert saved == record
        assert len(descriptor_reader) == 2
        os.fstat(descriptor_reader[0])
        with pytest.raises(OSError):
            os.fstat(descriptor_reader[1])
        raise RuntimeError("consumer stopped")


@pytest.mark.parametrize("proposal_identity", [("0", "0"), ("0", "9"), ("9", "0")])
def test_deduplication_never_converts_partial_preparation_into_install_authority(
    record, proposal_identity
):
    partial = dict(
        record, proposal_device=proposal_identity[0], proposal_inode=proposal_identity[1]
    )
    changed_original = dict(partial, original_inode="999")
    changed_native = dict(partial, native_digest="new-conflict")
    changed_source = dict(partial, proposal_sha256="c" * 64)
    records = {
        "partial": partial,
        "installed": record,
        "changed_original": changed_original,
        "changed_native": changed_native,
        "changed_source": changed_source,
    }
    assert windows._deduplicate_preparation_records(records) == {
        key: value for key, value in records.items() if key != "partial"
    }
    assert windows._deduplicate_preparation_records({"partial": partial}) == {"partial": partial}
    assert records["partial"] == partial


@pytest.mark.parametrize("invalid", ["relative_root", "schema", "size"])
def test_windows_creation_preflight_never_reaches_native_io_for_invalid_records(
    tmp_path, record, monkeypatch, invalid
):
    root = tmp_path / "journal"
    expected = "Invalid Windows recovery record"
    if invalid == "relative_root":
        root = Path("relative-journal")
    elif invalid == "schema":
        record["session"] = ""
    else:
        record["native_digest"] = "x" * journal._MAX_RECORD_BYTES
        expected = "Recovery record is too large"

    def native_io(_path):
        pytest.fail("Invalid recovery authority reached native filesystem access")

    monkeypatch.setattr(windows, "_require_fixed_ntfs", native_io)
    with pytest.raises(journal.RecoveryJournalError, match=expected):
        windows.create_windows_recovery_record(root, record)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("field", ["target", "proposal", "quarantine", "backup"])
def test_installer_refuses_source_overlap_before_acquiring_windows_handles(
    tmp_path, record, monkeypatch, field
):
    source = SimpleNamespace(path=Path(record[field]), sha256=record["proposal_sha256"])

    def hold(_evidence):
        pytest.fail("Overlapping source reached native handle acquisition")

    monkeypatch.setattr(windows, "hold_windows_conflict_source", hold)
    with pytest.raises(journal.RecoveryJournalError, match="source overlaps"):
        windows.install_windows_conflict(tmp_path / "journal", record, source)
    assert list(tmp_path.iterdir()) == []


def test_installer_refuses_source_hash_mismatch_before_acquiring_windows_handles(tmp_path, record):
    source = SimpleNamespace(path=tmp_path / "winner", sha256="c" * 64)
    with pytest.raises(journal.RecoveryJournalError, match="does not match the selected source"):
        windows.install_windows_conflict(tmp_path / "journal", record, source)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("install_fails", [False, True])
@pytest.mark.parametrize("private_security", [None, b"verified private proposal descriptor"])
def test_install_delegation_keeps_source_hold_through_the_pause_callback_and_releases_it(
    tmp_path, record, monkeypatch, install_fails, private_security
):
    source = SimpleNamespace(path=tmp_path / "winner", sha256=record["proposal_sha256"])
    events = []
    held = False

    @contextmanager
    def hold(evidence):
        nonlocal held
        assert evidence is source
        held = True
        events.append("held")
        try:
            yield b"source contents belong to the native hold port"
        finally:
            held = False
            events.append("released")

    def require_paused():
        assert held
        events.append("pause_checked")

    def install(root, saved, *, check_before_install, private_proposal_security):
        assert root == tmp_path / "journal"
        assert saved is record
        assert held
        assert check_before_install is require_paused
        assert private_proposal_security is private_security
        check_before_install()
        if install_fails:
            raise OSError(errno.EIO, "controlled install failure")
        return "record.json"

    monkeypatch.setattr(windows, "hold_windows_conflict_source", hold)
    monkeypatch.setattr(windows, "journaled_windows_quarantine_install", install)
    if install_fails:
        with pytest.raises(OSError, match="controlled install failure"):
            windows.install_windows_conflict(
                tmp_path / "journal",
                record,
                source,
                check_before_install=require_paused,
                private_proposal_security=private_security,
            )
    else:
        assert (
            windows.install_windows_conflict(
                tmp_path / "journal",
                record,
                source,
                check_before_install=require_paused,
                private_proposal_security=private_security,
            )
            == "record.json"
        )
    assert events == ["held", "pause_checked", "released"]
    assert held is False


@pytest.mark.parametrize("invalid", [b"", "descriptor", True])
def test_install_rejects_unverified_security_arguments_before_native_access(
    tmp_path, record, monkeypatch, invalid
):
    source = SimpleNamespace(path=tmp_path / "winner", sha256=record["proposal_sha256"])
    monkeypatch.setattr(windows, "sys", SimpleNamespace(platform="win32"))

    def unavailable(_evidence):
        pytest.fail("Invalid security authority reached native source acquisition")

    monkeypatch.setattr(windows, "hold_windows_conflict_source", unavailable)
    with pytest.raises(journal.RecoveryJournalError, match="verified private proposal"):
        windows.install_windows_conflict(
            tmp_path / "journal", record, source, private_proposal_security=invalid
        )
    with pytest.raises(journal.RecoveryJournalError, match="verified private proposal"):
        windows.journaled_windows_quarantine_install(
            tmp_path / "journal", record, private_proposal_security=invalid
        )
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def publication_adapters(monkeypatch):
    """Portable I/O ports for publication policy; never a Windows safety claim."""
    events, descriptors = [], {}
    open_handles = object()
    native_open = windows._open_windows_record
    native_publish = windows._publish_windows_record

    def acquire_parent(path):
        events.append(("parent_open", path))
        return open_handles, ()

    def release_parent(handles):
        assert handles is open_handles
        events.append(("parent_closed", None))

    def make_directory(path):
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            return False
        return True

    @contextmanager
    def accepted_directory(path):
        events.append(("directory_entered", path))
        try:
            yield
        finally:
            events.append(("directory_left", path))

    def open_record(path, *, write, renamable=False):
        assert renamable is write
        if os.name == "nt":
            # The CRT does not allow rename of its open file. Use the real
            # Windows primitive here, without emulating its sharing behavior.
            descriptor = native_open(path, write=write, renamable=renamable)
        else:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL if write else os.O_RDONLY
            descriptor = os.open(path, flags, 0o600)
        descriptors[descriptor] = path
        events.append(("writer_opened" if write else "reader_opened", path))
        return descriptor

    fsync = os.fsync

    def flush_file(descriptor):
        fsync(descriptor)
        events.append(("file_flushed", descriptors[descriptor]))

    def publish(descriptor, destination):
        source = descriptors[descriptor]
        events.append(("publish", destination))
        # This is a local test adapter for the commit boundary. The native
        # handle-based no-replace contract is tested separately on Windows.
        if os.name == "nt":
            native_publish(descriptor, destination)
        else:
            os.link(source, destination)
            source.unlink()

    monkeypatch.setattr(resolver, "_open_windows_directory_chain", acquire_parent)
    monkeypatch.setattr(resolver, "_close_windows_directory_handles", release_parent)
    monkeypatch.setattr(
        windows, "_require_fixed_ntfs", lambda path: events.append(("filesystem", path))
    )
    monkeypatch.setattr(windows, "_create_private_journal_directory", make_directory)
    monkeypatch.setattr(windows, "require_private_journal_directory", accepted_directory)
    monkeypatch.setattr(windows, "_require_private_journal_object", _accepted_object_boundary)
    monkeypatch.setattr(windows, "_open_windows_record", open_record)
    monkeypatch.setattr(windows, "_publish_windows_record", publish)
    monkeypatch.setattr(
        windows, "_flush_windows_directory", lambda path: events.append(("directory_flushed", path))
    )
    _io_port(monkeypatch, fsync=flush_file)
    yield SimpleNamespace(events=events, descriptors=descriptors)
    for descriptor in descriptors:
        with pytest.raises(OSError) as error:
            os.fstat(descriptor)
        assert error.value.errno == errno.EBADF


@pytest.mark.parametrize("existing_root", [False, True])
def test_publication_policy_flushes_file_before_commit_and_validates_before_directory_flush(
    tmp_path, record, publication_adapters, existing_root
):
    root = tmp_path / "journal"
    if existing_root:
        root.mkdir()
    name = windows.create_windows_recovery_record(root, record)
    assert journal._RECORD_NAME.fullmatch(name)
    assert list(root.iterdir()) == [root / name]
    assert json.loads((root / name).read_bytes()) == record
    events = publication_adapters.events
    steps = [kind for kind, _path in events]
    assert steps.index("file_flushed") < steps.index("publish") < steps.index("reader_opened")
    assert events.index(("reader_opened", root / name)) < events.index(("directory_flushed", root))
    assert (("directory_flushed", root.parent) in events) is (not existing_root)
    assert steps[-2:] == ["directory_left", "parent_closed"]


@pytest.mark.parametrize("failure", ["file_flush", "publish", "readback", "directory_flush"])
def test_publication_failure_preserves_pending_or_final_evidence_and_releases_handles(
    tmp_path, record, publication_adapters, monkeypatch, failure
):
    root = tmp_path / "journal"
    if failure == "file_flush":

        def failed_flush(_descriptor):
            raise OSError(errno.EIO, "controlled file flush failure")

        _io_port(monkeypatch, fsync=failed_flush)
    elif failure == "publish":

        def failed_publish(_descriptor, _destination):
            raise OSError(errno.EIO, "controlled publication failure")

        monkeypatch.setattr(windows, "_publish_windows_record", failed_publish)
    elif failure == "readback":
        read_record = windows._read_windows_record

        def corrupt_before_readback(path):
            path.write_bytes(b'{"incomplete":')
            return read_record(path)

        monkeypatch.setattr(windows, "_read_windows_record", corrupt_before_readback)
    else:

        def failed_directory_flush(path):
            if path == root:
                raise OSError(errno.EIO, "controlled directory flush failure")

        monkeypatch.setattr(windows, "_flush_windows_directory", failed_directory_flush)

    with pytest.raises(journal.RecoveryJournalError):
        windows.create_windows_recovery_record(root, record)
    steps = [kind for kind, _path in publication_adapters.events]
    assert steps[-1] == "parent_closed"
    assert "directory_left" in steps
    entries = list(root.iterdir())
    assert len(entries) == 1
    assert entries[0].suffix == (".pending" if failure in {"file_flush", "publish"} else ".json")
    if failure == "readback":
        inspection = windows._inspect_windows_records(root)
        assert not inspection.records
        assert [issue.name for issue in inspection.issues] == [entries[0].name]
    else:
        assert json.loads(entries[0].read_bytes()) == record


def test_creation_never_appends_to_a_journal_with_an_unreadable_authority_record(
    tmp_path, record, publication_adapters
):
    root = tmp_path / "journal"
    root.mkdir()
    old = root / ("0" * 32 + ".json")
    old.write_bytes(b"corrupt authority")
    with pytest.raises(journal.RecoveryJournalError, match=old.name):
        windows.create_windows_recovery_record(root, record)
    assert list(root.iterdir()) == [old]
    assert old.read_bytes() == b"corrupt authority"
    assert "writer_opened" not in [kind for kind, _path in publication_adapters.events]
    assert publication_adapters.events[-1] == ("parent_closed", None)


def test_public_inventory_deduplicates_preparation_but_preserves_issues_and_pending(
    tmp_path, record, publication_adapters
):
    root = tmp_path / "journal"
    root.mkdir()
    names = [f"{index:032x}.json" for index in range(3)]
    (root / names[0]).write_bytes(
        json.dumps(dict(record, proposal_device="0", proposal_inode="0")).encode("utf-8")
    )
    (root / names[1]).write_bytes(json.dumps(record).encode("utf-8"))
    (root / names[2]).write_bytes(b"broken")
    pending = root / ("f" * 32 + ".pending")
    pending.write_bytes(b"interrupted")

    inspection = windows.inspect_windows_recovery_journal(root)
    assert inspection.records == {names[1]: record}
    assert [issue.name for issue in inspection.issues] == [names[2]]
    assert inspection.pending == (pending.name,)
    with pytest.raises(journal.RecoveryJournalError, match=names[2]):
        windows.list_windows_recovery_records(root)
    (root / names[2]).unlink()
    assert windows.list_windows_recovery_records(root) == {names[1]: record}
    assert (root / names[0]).is_file()
    assert pending.is_file()
