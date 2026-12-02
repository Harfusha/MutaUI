"""Conflict reader policy over explicit directory and positional-read ports.

The bytes and file descriptors are real ordinary temporary files on every OS.
Directory tokens, no-follow requests and POSIX metadata are injected capability
contracts. These tests do not prove native openat/O_NOFOLLOW or atomic pread
semantics; the existing native suites retain that responsibility.
"""

import errno
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_resolver as resolver


@dataclass(eq=False)
class DirectoryPort:
    path: Path
    closed: bool = False


@pytest.fixture
def inspection(tmp_path, monkeypatch):
    parent = tmp_path / "watched"
    parent.mkdir()
    target = parent / "item"
    target.write_bytes(b"original\r\n\x1a\x00")
    state = SimpleNamespace(
        target=target,
        directories=[],
        open_descriptors=set(),
        closed_descriptors=[],
        events=[],
        initial_chain=None,
        changed_ancestor=False,
        metadata={"opened": {}, "after": {}, "entry": {}},
        fail_stage=None,
        before_read=None,
        stat_calls=0,
        chain_calls=0,
    )
    nofollow, nonblock = 1 << 28, 1 << 29

    def fail(stage):
        state.events.append(stage)
        if state.fail_stage == stage:
            raise OSError(errno.EIO, f"controlled {stage} failure")

    def open_chain(path):
        assert path == parent
        state.chain_calls += 1
        fail("initial_chain" if state.chain_calls == 1 else "verified_chain")
        tokens = [DirectoryPort(tmp_path), DirectoryPort(parent)]
        state.directories.extend(tokens)
        identities = tuple((item.path.stat().st_dev, item.path.stat().st_ino) for item in tokens)
        if state.chain_calls == 1:
            state.initial_chain = identities
        elif state.changed_ancestor:
            # A replaced ancestor is unsafe even if the immediate parent is
            # still reported as the same directory.
            identities = ((identities[0][0], identities[0][1] + 1), identities[1])
        return tokens, identities

    def open_file(name, flags, *, dir_fd):
        assert name == target.name
        assert isinstance(dir_fd, DirectoryPort) and not dir_fd.closed
        assert dir_fd.path == parent
        assert flags & nofollow and flags & nonblock
        fail("open")
        # The requested native flags are checked above, not forwarded to the
        # host or claimed to provide native name-binding protection here.
        descriptor = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        state.open_descriptors.add(descriptor)
        return descriptor

    def reported(info, stage):
        fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        values = {name: getattr(info, name) for name in fields}
        values.update(state.metadata[stage])
        return SimpleNamespace(**values)

    def fstat(descriptor):
        assert descriptor in state.open_descriptors
        state.stat_calls += 1
        stage = "opened" if state.stat_calls == 1 else "after"
        fail(f"{stage}_stat")
        return reported(os.fstat(descriptor), stage)

    def entry_stat(name, *, dir_fd, follow_symlinks):
        assert name == target.name and dir_fd.path == parent and not dir_fd.closed
        assert follow_symlinks is False
        fail("entry_stat")
        # Independent name lookup still has its own real identity. Use fd
        # metadata for both explicit reports: Windows CPython 3.12 path stat
        # exposes birth time as ctime, whereas fstat exposes change time.
        with target.open("rb") as entry:
            return reported(os.fstat(entry.fileno()), "entry")

    def read(descriptor, size):
        assert descriptor in state.open_descriptors
        assert 0 < size <= 65536
        fail("read")
        if state.before_read is not None:
            callback, state.before_read = state.before_read, None
            callback()
        return os.read(descriptor, size)

    def close(descriptor):
        if isinstance(descriptor, DirectoryPort):
            assert not descriptor.closed
            descriptor.closed = True
        else:
            assert descriptor in state.open_descriptors
            os.close(descriptor)
            state.open_descriptors.remove(descriptor)
            state.closed_descriptors.append(descriptor)

    monkeypatch.setattr(resolver, "_open_posix_directory_chain", open_chain)
    monkeypatch.setattr(
        resolver,
        "os",
        SimpleNamespace(
            **{
                **vars(os),
                "O_NOFOLLOW": nofollow,
                "O_NONBLOCK": nonblock,
                "open": open_file,
                "fstat": fstat,
                "stat": entry_stat,
                "read": read,
                "close": close,
            }
        ),
    )
    yield state
    # A failing cleanup assertion must not leak a descriptor into later tests.
    for descriptor in state.open_descriptors:
        os.close(descriptor)


def assert_inspection_closed(inspection):
    assert not inspection.open_descriptors
    assert all(token.closed for token in inspection.directories)
    for descriptor in inspection.closed_descriptors:
        with pytest.raises(OSError) as error:
            os.fstat(descriptor)
        assert error.value.errno == errno.EBADF


@pytest.mark.parametrize("capture_bytes", [False, True], ids=["hash", "capture"])
@pytest.mark.parametrize("payload", [b"", b"\x00\r\n\x1a" + b"x" * 65535], ids=["empty", "chunks"])
def test_evidence_hashes_exact_bounded_binary_content(
    inspection, monkeypatch, payload, capture_bytes
):
    inspection.target.write_bytes(payload)
    monkeypatch.setattr(resolver, "MAX_CONFLICT_BYTES", len(payload))
    capture = [b"previous capture"] if capture_bytes else None

    evidence = resolver._file_evidence_posix(inspection.target, capture=capture)

    assert evidence.path == inspection.target
    assert evidence.sha256 == hashlib.sha256(payload).hexdigest()
    assert evidence.size_bytes == len(payload)
    assert evidence.parent_chain_identities == inspection.initial_chain
    assert (evidence.parent_device, evidence.parent_inode) == inspection.initial_chain[-1]
    with inspection.target.open("rb") as source:
        info = os.fstat(source.fileno())
    assert (evidence.device, evidence.inode, evidence.modified_ns, evidence.mode) == (
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
        info.st_mode,
    )
    if capture_bytes:
        assert capture == [b"previous capture", payload]
    assert inspection.target.read_bytes() == payload
    assert_inspection_closed(inspection)


def test_evidence_requires_no_follow_capability_before_opening_anything(inspection, monkeypatch):
    monkeypatch.delattr(resolver.os, "O_NOFOLLOW")
    with pytest.raises(resolver.ConflictResolutionError, match="unsupported"):
        resolver._file_evidence_posix(inspection.target)
    assert inspection.events == []
    assert_inspection_closed(inspection)


@pytest.mark.parametrize("metadata", [{"st_mode": stat.S_IFIFO | 0o600}, {"st_size": 17}])
def test_evidence_refuses_invalid_initial_metadata_before_reading(
    inspection, monkeypatch, metadata
):
    monkeypatch.setattr(resolver, "MAX_CONFLICT_BYTES", 16)
    inspection.metadata["opened"] = metadata
    capture = [b"previous capture"]
    with pytest.raises(resolver.ConflictResolutionError, match="bounded regular files"):
        resolver._file_evidence_posix(inspection.target, capture=capture)
    assert "read" not in inspection.events
    assert capture == [b"previous capture"]
    assert_inspection_closed(inspection)


def test_evidence_bounds_growth_after_initial_metadata_without_publishing_partial_capture(
    inspection, monkeypatch
):
    original = inspection.target.read_bytes()
    monkeypatch.setattr(resolver, "MAX_CONFLICT_BYTES", len(original))

    def grow():
        with inspection.target.open("ab") as writer:
            writer.write(b"extra")

    inspection.before_read = grow
    capture = [b"previous capture"]
    with pytest.raises(resolver.ConflictResolutionError, match="exceeds the size limit"):
        resolver._file_evidence_posix(inspection.target, capture=capture)
    assert capture == [b"previous capture"]
    assert inspection.target.read_bytes() == original + b"extra"
    assert "after_stat" not in inspection.events
    assert_inspection_closed(inspection)


@pytest.mark.parametrize("stage", ["after", "entry"], ids=["held_file", "name_binding"])
@pytest.mark.parametrize("field", ["st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns"])
def test_evidence_rejects_each_changed_identity_field(inspection, stage, field):
    original = inspection.target.read_bytes()
    with inspection.target.open("rb") as source:
        baseline = os.fstat(source.fileno())
    inspection.metadata[stage] = {field: getattr(baseline, field) + 1}
    capture = [b"previous capture"]
    with pytest.raises(resolver.ConflictResolutionError, match="file changed while"):
        resolver._file_evidence_posix(inspection.target, capture=capture)
    assert capture == [b"previous capture"]
    assert inspection.chain_calls == 1
    assert inspection.target.read_bytes() == original
    assert_inspection_closed(inspection)


def test_evidence_rejects_changed_ancestor_and_closes_both_directory_chains(inspection):
    inspection.changed_ancestor = True
    capture = [b"previous capture"]
    with pytest.raises(resolver.ConflictResolutionError, match="directory changed while"):
        resolver._file_evidence_posix(inspection.target, capture=capture)
    assert inspection.chain_calls == 2
    assert len(inspection.directories) == 4
    assert capture == [b"previous capture"]
    assert_inspection_closed(inspection)


@pytest.mark.parametrize(
    "stage",
    ["initial_chain", "open", "opened_stat", "read", "after_stat", "entry_stat", "verified_chain"],
)
def test_evidence_releases_owned_resources_after_access_failure(inspection, stage):
    inspection.fail_stage = stage
    original = inspection.target.read_bytes()
    capture = [b"previous capture"]
    with pytest.raises(resolver.ConflictResolutionError, match="became inaccessible") as error:
        resolver._file_evidence_posix(inspection.target, capture=capture)
    assert isinstance(error.value.__cause__, OSError)
    assert error.value.__cause__.errno == errno.EIO
    assert capture == [b"previous capture"]
    assert inspection.target.read_bytes() == original
    assert_inspection_closed(inspection)


@pytest.fixture
def positional_reader(tmp_path, monkeypatch):
    target = tmp_path / "content"
    target.write_bytes(b"a\r\n\x1abc\x00")
    descriptor = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    state = SimpleNamespace(target=target, descriptor=descriptor, calls=[], fail_offset=None)

    def positional_read(opened, size, offset):
        assert opened == descriptor
        assert 0 < size <= 65536
        state.calls.append(offset)
        if offset == state.fail_offset:
            raise OSError(errno.EIO, "controlled positional-read failure")
        position = os.lseek(opened, 0, os.SEEK_CUR)
        try:
            os.lseek(opened, offset, os.SEEK_SET)
            # Short reads are legal. This port implements the requested result
            # using an ordinary descriptor; it does not emulate atomic pread.
            return os.read(opened, min(size, 3))
        finally:
            os.lseek(opened, position, os.SEEK_SET)

    monkeypatch.setattr(resolver, "os", SimpleNamespace(**{**vars(os), "pread": positional_read}))
    os.lseek(descriptor, 2, os.SEEK_SET)
    try:
        yield state
    finally:
        os.close(descriptor)


@pytest.mark.parametrize("empty", [False, True], ids=["short_reads", "empty"])
def test_digest_accepts_exact_limit_and_preserves_callers_descriptor(
    positional_reader, monkeypatch, empty
):
    port = positional_reader
    if empty:
        port.target.write_bytes(b"")
    payload = port.target.read_bytes()
    monkeypatch.setattr(resolver, "MAX_CONFLICT_BYTES", len(payload))
    assert resolver._posix_file_digest(port.descriptor) == hashlib.sha256(payload).hexdigest()
    assert port.calls == ([0] if empty else [0, 3, 6, 7])
    assert os.lseek(port.descriptor, 0, os.SEEK_CUR) == 2
    assert os.fstat(port.descriptor).st_size == len(payload)


def test_digest_rejects_limit_crossed_by_short_reads_without_closing_caller(
    positional_reader, monkeypatch
):
    port = positional_reader
    monkeypatch.setattr(resolver, "MAX_CONFLICT_BYTES", 6)
    with pytest.raises(resolver.ConflictResolutionError, match="exceeds the size limit"):
        resolver._posix_file_digest(port.descriptor)
    assert port.calls == [0, 3, 6]
    assert os.lseek(port.descriptor, 0, os.SEEK_CUR) == 2
    assert os.fstat(port.descriptor).st_size == 7


def test_digest_propagates_read_failure_without_closing_caller(positional_reader):
    port = positional_reader
    port.fail_offset = 3
    with pytest.raises(OSError) as error:
        resolver._posix_file_digest(port.descriptor)
    assert error.value.errno == errno.EIO
    assert port.calls == [0, 3]
    assert os.lseek(port.descriptor, 0, os.SEEK_CUR) == 2
    assert os.fstat(port.descriptor).st_size == 7


def test_digest_refuses_unavailable_positional_read_without_touching_caller(
    positional_reader, monkeypatch
):
    port = positional_reader
    monkeypatch.delattr(resolver.os, "pread")
    with pytest.raises(resolver.ConflictResolutionError, match="inspection is unavailable"):
        resolver._posix_file_digest(port.descriptor)
    assert port.calls == []
    assert os.lseek(port.descriptor, 0, os.SEEK_CUR) == 2
    assert os.fstat(port.descriptor).st_size == 7
