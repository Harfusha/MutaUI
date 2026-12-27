import io
import os
from pathlib import Path

import pytest

from mutaui.adapters.log_stream import FileTail


def test_tail_incremental_lines_and_filterable_text(tmp_path: Path):
    file = tmp_path / "daemon.log"
    file.write_bytes(b"hello\nworld\npartial")
    tail = FileTail(file)
    assert tail.poll() == ["hello", "world"]
    assert tail.poll() == []
    with file.open("ab") as out:
        out.write(b" end\nnext\n")
    assert tail.poll() == ["partial end", "next"]


def test_tail_detects_truncation_and_rotation(tmp_path: Path):
    file = tmp_path / "daemon.log"
    file.write_text("something long\n")
    tail = FileTail(file)
    assert tail.poll() == ["something long"]
    file.write_text("x\n")
    assert tail.poll() == ["x"]
    file.rename(tmp_path / "old.log")
    file.write_text("new process\n")
    assert tail.poll() == ["new process"]


def test_tail_bounds_memory_with_large_file(tmp_path: Path):
    file = tmp_path / "large.log"
    file.write_bytes(b"line of data\n" * 10000)
    tail = FileTail(file, max_chunk=4096)
    result = tail.poll()
    assert 0 < len(result) < 10000
    assert tail.poll() == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX FIFO and nonblocking open")
def test_tail_rejects_fifo_without_blocking_or_changing_progress(tmp_path: Path, monkeypatch):
    path = tmp_path / "daemon.log"
    path.write_bytes(b"before\npartial")
    tail = FileTail(path)
    assert tail.poll() == ["before"]
    previous = (tail.offset, tail._pending, tail._identity)
    path.unlink()
    os.mkfifo(path)
    real_open, real_io_open = os.open, io.open
    opened = []

    def guarded_open(candidate, flags, *args, **kwargs):
        if candidate == path:
            assert flags & os.O_NONBLOCK, "Opening this FIFO must never wait for a writer"
        descriptor = real_open(candidate, flags, *args, **kwargs)
        if candidate == path:
            opened.append(descriptor)
        return descriptor

    def reject_blocking_open(candidate, *args, **kwargs):
        if candidate == path:
            pytest.fail("A buffered pathname open would block before FIFO validation")
        return real_io_open(candidate, *args, **kwargs)

    monkeypatch.setattr(os, "open", guarded_open)
    monkeypatch.setattr(io, "open", reject_blocking_open)
    assert tail.poll() == []
    assert tail.last_poll_status == "unavailable"
    assert (tail.offset, tail._pending, tail._identity) == previous
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])


def test_tail_still_accepts_symlink_to_regular_log(tmp_path: Path):
    source, link = tmp_path / "daemon.log", tmp_path / "current.log"
    source.write_bytes(b"first\n")
    try:
        link.symlink_to(source)
    except OSError as exc:
        if os.name == "nt" and exc.winerror == 1314:
            pytest.skip("Windows symlink privilege is unavailable")
        raise
    tail = FileTail(link)
    assert tail.poll() == ["first"]
    with source.open("ab") as stream:
        stream.write(b"second\n")
    assert tail.poll() == ["second"]


def test_tail_skips_one_unterminated_oversize_chunk_and_resumes_complete_lines(tmp_path):
    path = tmp_path / "long.log"
    path.write_bytes(b"x" * 16384)
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["[... skipped 12288 bytes ...]"]
    assert tail.offset == 16384
    assert not tail._pending
    assert tail.poll() == []
    with path.open("ab") as stream:
        stream.write(b"\nresumed\n")
    assert tail.poll() == ["resumed"]



def test_tail_discards_skipped_row_continuation_across_multiple_polls(tmp_path):
    path = tmp_path / "long.log"
    path.write_bytes(b"x" * 16384)
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["[... skipped 12288 bytes ...]"]
    for fragment in (b"partial", b" still partial"):
        with path.open("ab") as stream:
            stream.write(fragment)
        assert tail.poll() == []
        assert not tail._pending
    with path.open("ab") as stream:
        stream.write(b" end\nvisible\n")
    assert tail.poll() == ["visible"]
    assert tail.poll() == []


def test_tail_preserves_complete_row_at_exact_skip_boundary(tmp_path):
    path = tmp_path / "boundary.log"
    prefix = b"x" * 5000 + b"\n"
    bounded = b"first\n" + b"z" * 4089 + b"\n"
    assert len(bounded) == 4096
    path.write_bytes(prefix + bounded)
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["[... skipped 5001 bytes ...]", "first", "z" * 4089]
    assert tail.poll() == []


def test_tail_later_gap_reestablishes_exact_line_boundary(tmp_path):
    path = tmp_path / "later-gap.log"
    path.write_bytes(b"x" * 16384)
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["[... skipped 12288 bytes ...]"]
    with path.open("ab") as stream:
        stream.write(b"still partial" + b"x" * 5000 + b"\n")
        stream.write(b"first\n" + b"z" * 4089 + b"\n")
    assert tail.poll() == ["[... skipped 5014 bytes ...]", "first", "z" * 4089]


@pytest.mark.parametrize("change", ["truncate", "rotate"])
def test_tail_resets_skipped_partial_row_on_actual_file_change(tmp_path, change):
    path = tmp_path / "changed.log"
    path.write_bytes(b"x" * 16384)
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["[... skipped 12288 bytes ...]"]
    if change == "rotate":
        path.rename(tmp_path / "old.log")
    path.write_bytes(b"new first\n")
    assert tail.poll() == [
        "[Log file rotated / replaced; resuming from start]"
        if change == "rotate" else "[Log file truncated; resuming from start]",
        "new first",
    ]


def test_tail_retains_only_bounded_suffix_after_complete_lines(tmp_path):
    path = tmp_path / "mixed.log"
    path.write_bytes(b"complete\n" + b"x" * 6000)
    tail = FileTail(path, max_chunk=8192, annotate_gaps=True)
    lines = tail.poll()
    assert "complete" in lines
    assert any("long log line truncated" in line for line in lines)
    assert len(tail._pending) == 4096
    with path.open("ab") as stream:
        stream.write(b" end\nnext\n")
    assert tail.poll() == ["x" * 4092 + " end", "next"]


def test_tail_truncates_complete_oversized_utf8_lines_with_visible_marker(tmp_path):
    path = tmp_path / "complete-long.log"
    original = "€" * 2000
    path.write_bytes(original.encode("utf-8") + b"\n")
    tail = FileTail(path, max_chunk=8192, annotate_gaps=True)

    lines = tail.poll()

    assert any("long log line truncated" in line for line in lines)
    retained = next(line for line in lines if "long log line truncated" not in line)
    assert retained == "€" * 1365
    assert len(retained.encode("utf-8")) <= 4096


def test_tail_truncates_multi_poll_oversized_utf8_suffix_once(tmp_path):
    path = tmp_path / "partial-long-utf8.log"
    path.write_bytes(("€" * 2000).encode("utf-8"))
    tail = FileTail(path, max_chunk=8192, annotate_gaps=True)

    first = tail.poll()
    with path.open("ab") as stream:
        stream.write(b"\n")
    second = tail.poll()

    assert len(first) == 1 and "long log line truncated" in first[0]
    assert second == ["€" * 1365]
    assert "\ufffd" not in second[0]


@pytest.mark.parametrize("change", ["prefix", "anchor"])
def test_tail_detects_same_inode_rewrite_even_when_the_file_does_not_shrink(tmp_path, change):
    path = tmp_path / "rewritten.log"
    prefix = b"a" * 64
    path.write_bytes(prefix + b"\nold\n")
    tail = FileTail(path, annotate_gaps=True)
    assert tail.poll() == [prefix.decode(), "old"]
    identity = path.stat().st_ino
    replacement = (b"b" * 64 if change == "prefix" else prefix) + b"\nnew\n"
    path.write_bytes(replacement)
    assert path.stat().st_ino == identity
    assert tail.poll() == [
        "[Log file rotated / replaced; resuming from start]",
        replacement[:64].decode(),
        "new",
    ]


def test_tracked_ring_allows_incremental_rendering_through_wrap_and_clear():
    from mutaui.adapters.log_stream import TrackedLogLines

    lines = TrackedLogLines(maxlen=3)
    lines.extend(["a", "b", "c"])
    assert lines.total == 3 and lines.since(0) == ["a", "b", "c"]
    assert lines.since(2) == ["c"]
    lines.extend(["d", "e"])
    assert lines.total == 5
    assert lines.since(3) == ["d", "e"]
    assert list(lines) == ["c", "d", "e"]
    epoch = lines.epoch
    lines.clear()
    assert lines.total == 0 and lines.epoch == epoch + 1
    lines.append("f")
    assert lines.since(0) == ["f"]


def test_tracked_ring_rejects_nonpositive_capacity():
    from mutaui.adapters.log_stream import TrackedLogLines

    with pytest.raises(ValueError, match="maxlen must be positive"):
        TrackedLogLines(maxlen=0)



def test_tail_reports_readable_empty_unavailable_and_resumed_without_losing_progress(tmp_path):
    path = tmp_path / "live.log"
    path.write_bytes(b"first\npartial")
    tail = FileTail(path, annotate_gaps=True)
    assert tail.last_poll_status == "unchecked"
    assert tail.poll() == ["first"]
    assert tail.last_poll_status == "readable"
    assert tail.poll() == []
    assert tail.last_poll_status == "readable"
    previous = (tail.offset, tail._pending, tail._identity, tuple(tail.gaps))
    path.rename(tmp_path / "rotated.log")
    assert tail.poll() == []
    assert tail.last_poll_status == "unavailable"
    assert (tail.offset, tail._pending, tail._identity, tuple(tail.gaps)) == previous
    path.write_bytes(b"new first\n")
    lines = tail.poll()
    assert tail.last_poll_status == "readable"
    assert lines[-1] == "new first"
    assert any("rotated" in line or "truncated" in line for line in lines)


def test_tail_read_failure_rolls_back_uncommitted_rotation_gap_and_offset(tmp_path, monkeypatch):
    path = tmp_path / "live.log"
    path.write_bytes(b"first\npartial")
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True)
    assert tail.poll() == ["first"]
    previous = (
        tail.offset, tail._pending, tail._pending_truncated, tail._discard_partial_line,
        tail._identity, tail._prefix_sample, tail._anchor_sample, tail.last_skipped_bytes,
        tuple(tail.gaps),
    )
    path.write_bytes(b"x" * 16384)
    real_fdopen = os.fdopen

    class FailingRead:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, size):
            if size == tail.max_chunk:
                raise OSError("synthetic read failure")
            return self.stream.read(size)

    monkeypatch.setattr(os, "fdopen", lambda descriptor, mode: FailingRead(real_fdopen(descriptor, mode)))
    assert tail.poll() == []
    assert tail.last_poll_status == "unavailable"
    assert (
        tail.offset, tail._pending, tail._pending_truncated, tail._discard_partial_line,
        tail._identity, tail._prefix_sample, tail._anchor_sample, tail.last_skipped_bytes,
        tuple(tail.gaps),
    ) == previous
    monkeypatch.setattr(os, "fdopen", real_fdopen)
    lines = tail.poll()
    assert tail.last_poll_status == "readable"
    assert any("rotated" in line for line in lines)
    assert any("skipped" in line for line in lines)


def test_tail_missing_first_observation_is_not_readable_until_file_appears(tmp_path):
    path = tmp_path / "not-yet.log"
    tail = FileTail(path)
    assert tail.poll() == []
    assert tail.last_poll_status == "unavailable"
    assert tail.offset == 0
    path.write_bytes(b"")
    assert tail.poll() == []
    assert tail.last_poll_status == "readable"


def test_visible_cap_retains_exact_suffix_and_reports_omitted_complete_rows(tmp_path):
    path = tmp_path / "synthetic.log"
    rows = [f"row-{index}" for index in range(3000)]
    payload = ("\n".join(rows) + "\n").encode()
    path.write_bytes(payload)
    tail = FileTail(path, annotate_gaps=True, max_visible_lines=1200)
    found = tail.poll()
    assert len(found) == 1200
    assert found[0] == "[... omitted 1801 complete log lines from the live view ...]"
    assert found[1:] == rows[-1199:]
    assert tail.last_omitted_lines == 1801
    assert tail.last_skipped_bytes == 0 and tail.offset == len(payload)
    assert tail.poll() == [] and tail.last_omitted_lines == 0


def test_visible_cap_bounds_maximum_empty_line_chunk_without_losing_next_line(tmp_path):
    path = tmp_path / "synthetic.log"
    path.write_bytes(b"\n" * 1_048_576)
    tail = FileTail(path, max_chunk=1_048_576, annotate_gaps=True, max_visible_lines=1200)
    lines = tail.poll()
    assert lines == [
        "[... omitted 1047377 complete log lines from the live view ...]",
        *[""] * 1199,
    ]
    assert tail.offset == 1_048_576 and tail.last_omitted_lines == 1_047_377
    with path.open("ab") as stream:
        stream.write(b"next\n")
    assert tail.poll() == ["next"]
    assert tail.last_omitted_lines == 0


def test_visible_cap_preserves_pending_utf8_bytes_and_exact_future_lines(tmp_path):
    path = tmp_path / "synthetic.log"
    word = "příští".encode("utf-8")
    initial = b"old\n" * 20 + word[:3]
    path.write_bytes(initial)
    tail = FileTail(path, annotate_gaps=True, max_visible_lines=4)
    assert tail.poll() == [
        "[... omitted 17 complete log lines from the live view ...]", "old", "old", "old",
    ]
    assert tail._pending == word[:3] and tail.offset == len(initial)
    with path.open("ab") as stream:
        stream.write(word[3:] + b"\nnext\n")
    assert tail.poll() == ["příští", "next"]
    assert tail.last_omitted_lines == 0


def test_visible_cap_reserves_retained_long_line_marker_within_capacity(tmp_path):
    path = tmp_path / "synthetic.log"
    path.write_bytes(b"old1\nold2\nold3\n" + b"x" * 5000 + b"\nend\n")
    tail = FileTail(path, annotate_gaps=True, max_visible_lines=4)
    lines = tail.poll()
    assert lines == [
        "[... omitted 3 complete log lines from the live view ...]",
        "[... long log line truncated to its last 4096 bytes ...]",
        "x" * 4096,
        "end",
    ]
    assert tail.last_omitted_lines == 3


def test_visible_cap_retains_rotation_and_byte_skip_markers(tmp_path):
    path = tmp_path / "synthetic.log"
    path.write_bytes(b"first\n")
    tail = FileTail(path, max_chunk=4096, annotate_gaps=True, max_visible_lines=4)
    assert tail.poll() == ["first"]
    replacement = tmp_path / "replacement.log"
    replacement.write_bytes(b"new\n" * 10)
    replacement.replace(path)
    assert tail.poll() == [
        "[Log file rotated / replaced; resuming from start]",
        "[... omitted 8 complete log lines from the live view ...]",
        "new", "new",
    ]
    path2 = tmp_path / "skipped.log"
    path2.write_bytes(b"a\n" * 4000)
    tail2 = FileTail(path2, max_chunk=4096, annotate_gaps=True, max_visible_lines=4)
    assert tail2.poll() == [
        "[... skipped 3904 bytes ...]",
        "[... omitted 2046 complete log lines from the live view ...]",
        "a", "a",
    ]
    assert tail2.last_skipped_bytes == 3904
    assert tail2.offset == 8000 and tail2.last_omitted_lines == 2046


def test_visible_cap_requires_annotations_and_room_for_source_markers(tmp_path):
    for limit, annotate in ((3, True), (False, True), (1200, False)):
        with pytest.raises(ValueError):
            FileTail(tmp_path / "unused", annotate_gaps=annotate, max_visible_lines=limit)


def test_ring_since_visits_only_requested_suffix():
    from collections import deque
    from mutaui.adapters.log_stream import TrackedLogLines

    class CountingDeque(deque):
        visited = 0

        def __iter__(self):
            raise AssertionError("incremental since must not copy the whole ring")

        def __reversed__(self):
            for value in super().__reversed__():
                self.visited += 1
                yield value

    ring = TrackedLogLines(maxlen=1200)
    ring.extend(str(index) for index in range(2000))
    assert ring.capacity == 1200
    ring.lines = CountingDeque(ring.lines, maxlen=1200)
    assert ring.since(1999) == ["1999"]
    assert ring.lines.visited == 1
    assert ring.since(1997) == ["1997", "1998", "1999"]
    assert ring.lines.visited == 4
