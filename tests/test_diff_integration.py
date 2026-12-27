import os
from pathlib import Path

import pytest

import mutaui.services.diff_integration as diff_integration
from mutaui.services import conflict_resolver as resolver
from mutaui.services.diff_integration import (
    DiffIntegrationError,
    copy_local_conflict_for_diff,
    external_diff_arguments,
)


def test_diff_copy_is_bounded_contained_and_read_only(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "nested").mkdir()
    source = root / "nested" / "file.txt"
    source.write_bytes(b"local side")
    temp = tmp_path / "private"
    temp.mkdir()

    copy = copy_local_conflict_for_diff(str(root), "nested/file.txt", destination_directory=temp)

    assert copy.path.read_bytes() == b"local side"
    assert copy.size_bytes == 10
    assert len(copy.sha256) == 64
    assert source.read_bytes() == b"local side"

    with pytest.raises(DiffIntegrationError, match="missing or outside"):
        copy_local_conflict_for_diff(str(root), "../outside", destination_directory=temp)
    with pytest.raises(DiffIntegrationError, match="size limit"):
        copy_local_conflict_for_diff(
            str(root), "nested/file.txt", destination_directory=temp, max_bytes=2
        )


def test_external_diff_uses_exact_argument_vector_without_shell(tmp_path):
    executable = tmp_path / "Meld.exe"
    executable.write_bytes(b"binary placeholder")
    left = tmp_path / "left copy.txt"
    right = tmp_path / "right copy.txt"
    left.write_text("left", encoding="utf-8")
    right.write_text("right", encoding="utf-8")
    arguments = external_diff_arguments(executable, left, right)

    assert arguments == (str(executable.absolute()), str(left.absolute()), str(right.absolute()))


def test_external_diff_refuses_missing_or_symlinked_inputs(tmp_path):
    executable = tmp_path / "diff.exe"
    executable.write_text("x", encoding="utf-8")
    left = tmp_path / "left"
    left.write_text("left", encoding="utf-8")
    with pytest.raises(DiffIntegrationError, match="existing regular local copies"):
        external_diff_arguments(executable, left, tmp_path / "missing")
    with pytest.raises(DiffIntegrationError, match="regular diff-tool executable"):
        external_diff_arguments(tmp_path / "missing-tool", left, left)


def test_failed_copy_does_not_delete_a_preexisting_destination_file(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    source = root / "file.txt"
    source.write_text("source", encoding="utf-8")
    destination = tmp_path / "private"
    destination.mkdir()
    protected = destination / "local-conflict-copy"
    protected.write_text("existing operator file", encoding="utf-8")

    with pytest.raises(FileExistsError):
        copy_local_conflict_for_diff(str(root), "file.txt", destination_directory=destination)

    assert protected.read_text(encoding="utf-8") == "existing operator file"


def test_copy_removes_its_partial_output_when_durable_write_fails(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    source = root / "file.txt"
    source.write_text("source", encoding="utf-8")
    destination = tmp_path / "private"
    destination.mkdir()
    monkeypatch.setattr(
        diff_integration.os,
        "fsync",
        lambda _descriptor: (_ for _ in ()).throw(OSError("disk full")),
    )

    with pytest.raises(OSError, match="disk full"):
        diff_integration.copy_local_conflict_for_diff(
            str(root), "file.txt", destination_directory=destination
        )

    assert not (destination / "local-conflict-copy").exists()


def test_diff_copy_rejects_non_directory_and_oversized_source(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    source = root / "file.txt"
    source.write_text("large", encoding="utf-8")
    destination_file = tmp_path / "not-a-directory"
    destination_file.write_text("x", encoding="utf-8")

    with pytest.raises(DiffIntegrationError, match="existing private temporary directory"):
        diff_integration.copy_local_conflict_for_diff(
            str(root), "file.txt", destination_directory=destination_file
        )

    destination = tmp_path / "private"
    destination.mkdir()
    with pytest.raises(DiffIntegrationError, match="within the size limit"):
        diff_integration.copy_local_conflict_for_diff(
            str(root), "file.txt", destination_directory=destination, max_bytes=2
        )
    assert not (destination / "local-conflict-copy").exists()


@pytest.mark.parametrize("race", ["growth", "changed-after-copy"])
def test_diff_copy_rejects_source_mutation_during_copy(tmp_path, monkeypatch, race):
    root = tmp_path / "root"
    root.mkdir()
    source = root / "file.txt"
    source.write_bytes(b"x")
    destination = tmp_path / f"private-{race}"
    destination.mkdir()
    original_evidence = diff_integration._file_evidence

    if race == "growth":
        def racing_evidence(*args, **kwargs):
            with source.open("ab") as stream:
                stream.write(b"grew")
            return original_evidence(*args, **kwargs)

        monkeypatch.setattr(diff_integration, "_file_evidence", racing_evidence)
        expected = "exceeded the size limit"
        limit = 1
    else:
        if os.name == "nt":
            # The pinned native Windows file denies writes while held. Change
            # its pathname immediately after that descriptor closes, before
            # the independent name verification, instead.
            real_open = resolver._open_windows_inspection_fd
            real_close = os.close
            opened = None

            def track_open(path):
                nonlocal opened
                opened = real_open(path)
                return opened

            def racing_close(descriptor):
                real_close(descriptor)
                if descriptor == opened:
                    source.write_bytes(b"changed after the copy")

            monkeypatch.setattr(resolver, "_open_windows_inspection_fd", track_open)
            monkeypatch.setattr(resolver.os, "close", racing_close)
        else:
            def racing_evidence(*args, **kwargs):
                finish = kwargs["finish"]

                def mutate_after_finish():
                    finish()
                    source.write_bytes(b"changed after the copy")

                return original_evidence(*args, **{**kwargs, "finish": mutate_after_finish})

            monkeypatch.setattr(diff_integration, "_file_evidence", racing_evidence)
        expected = "changed while its diff copy was made"
        limit = 10

    with pytest.raises(DiffIntegrationError, match=expected):
        copy_local_conflict_for_diff(
            str(root), "file.txt", destination_directory=destination, max_bytes=limit
        )
    assert not (destination / "local-conflict-copy").exists()


def test_diff_copy_refuses_foreign_opened_identity_before_any_byte_read(tmp_path, monkeypatch):
    root, destination = tmp_path / "root", tmp_path / "private"
    root.mkdir()
    destination.mkdir()
    source, foreign = root / "item.txt", tmp_path / "foreign.txt"
    source.write_bytes(b"local original")
    foreign.write_bytes(b"foreign bytes!")
    real_open, real_read = os.open, os.read
    opened = None

    def foreign_open():
        nonlocal opened
        opened = real_open(foreign, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        return opened

    if os.name == "nt":
        monkeypatch.setattr(resolver, "_open_windows_inspection_fd", lambda _path: foreign_open())
    else:
        def racing_open(name, flags, *args, **kwargs):
            if name == source.name and kwargs.get("dir_fd") is not None:
                return foreign_open()
            return real_open(name, flags, *args, **kwargs)

        monkeypatch.setattr(resolver.os, "open", racing_open)

    def guarded_read(descriptor, size):
        assert descriptor != opened, "An unreviewed opened file must never be read."
        return real_read(descriptor, size)

    monkeypatch.setattr(resolver.os, "read", guarded_read)
    with pytest.raises(DiffIntegrationError, match="changed while"):
        copy_local_conflict_for_diff(str(root), source.name, destination_directory=destination)
    assert source.read_bytes() == b"local original"
    assert foreign.read_bytes() == b"foreign bytes!"
    assert not (destination / "local-conflict-copy").exists()


@pytest.mark.skipif(os.name == "nt", reason="Native POSIX openat and special file semantics")
@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_diff_copy_refuses_leaf_swap_at_open_without_blocking(tmp_path, monkeypatch, kind):
    root, destination = tmp_path / "root", tmp_path / "private"
    root.mkdir()
    destination.mkdir()
    source, saved, foreign = root / "item.txt", root / "saved.txt", tmp_path / "foreign.txt"
    source.write_bytes(b"local original")
    foreign.write_bytes(b"foreign bytes!")
    real_open = os.open

    def racing_open(name, flags, *args, **kwargs):
        if name != source.name or kwargs.get("dir_fd") is None:
            return real_open(name, flags, *args, **kwargs)
        assert flags & os.O_NOFOLLOW
        assert flags & os.O_NONBLOCK, "A swapped FIFO must never wait for a writer."
        source.rename(saved)
        try:
            if kind == "symlink":
                source.symlink_to(foreign)
            else:
                os.mkfifo(source)
            return real_open(name, flags, *args, **kwargs)
        finally:
            source.unlink(missing_ok=True)
            saved.rename(source)

    monkeypatch.setattr(resolver.os, "open", racing_open)
    with pytest.raises(DiffIntegrationError, match="changed while"):
        copy_local_conflict_for_diff(str(root), source.name, destination_directory=destination)
    assert source.read_bytes() == b"local original"
    assert foreign.read_bytes() == b"foreign bytes!"
    assert not (destination / "local-conflict-copy").exists()


def test_diff_copy_streams_exact_custom_bound_and_empty_content(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    import hashlib

    for index, content in enumerate((b"", b"\x00\r\n" + b"x" * 131072)):
        source = root / f"item-{index}"
        source.write_bytes(content)
        destination = tmp_path / f"private-{index}"
        destination.mkdir()
        result = copy_local_conflict_for_diff(
            str(root), source.name, destination_directory=destination, max_bytes=len(content)
        )
        assert result.path.read_bytes() == content
        assert result.size_bytes == len(content)
        assert result.sha256 == hashlib.sha256(content).hexdigest()
        assert source.read_bytes() == content



def test_diff_copy_withdraws_short_destination_write(tmp_path, monkeypatch):
    root, destination = tmp_path / "root", tmp_path / "private"
    root.mkdir()
    destination.mkdir()
    source = root / "item.txt"
    source.write_bytes(b"synthetic local content")
    target = destination / "local-conflict-copy"
    original_open = Path.open

    class ShortWriter:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def write(self, data):
            return self.stream.write(data[:-1])

    def racing_open(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        return ShortWriter(stream) if path == target and mode == "xb" else stream

    monkeypatch.setattr(Path, "open", racing_open)
    with pytest.raises(OSError, match="write was incomplete"):
        copy_local_conflict_for_diff(str(root), source.name, destination_directory=destination)
    assert source.read_bytes() == b"synthetic local content"
    assert not target.exists()


def test_diff_copy_requires_exact_expected_resolved_source(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    source = root / "file.txt"
    source.write_bytes(b"source")
    destination = tmp_path / "private"
    destination.mkdir()

    with pytest.raises(DiffIntegrationError, match="missing or outside"):
        copy_local_conflict_for_diff(
            str(root),
            source.name,
            destination_directory=destination,
            expected_source=root / "different.txt",
        )
    assert not (destination / "local-conflict-copy").exists()
