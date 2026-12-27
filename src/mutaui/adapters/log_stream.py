"""Bounded, read-only incremental tailer for explicitly chosen log files."""

from __future__ import annotations

import os
import stat
from collections import deque
from collections.abc import Iterable, Iterator
from itertools import islice
from pathlib import Path

_MAX_LOG_LINE_BYTES = 4096


def _bounded_utf8_suffix(value: bytes) -> bytes:
    suffix = value[-_MAX_LOG_LINE_BYTES:]
    while suffix and suffix[0] & 0xC0 == 0x80:
        suffix = suffix[1:]
    return suffix


class FileTail:
    def __init__(
        self,
        path: str | Path,
        *,
        max_chunk: int = 128 * 1024,
        annotate_gaps: bool = False,
        max_visible_lines: int | None = None,
    ) -> None:
        self.path = Path(path)
        self.offset = 0
        self.max_chunk = max(4096, min(int(max_chunk), 1_048_576))
        self._pending = b""
        self._pending_truncated = False
        self._discard_partial_line = False
        self._identity: tuple[int, int] | None = None
        self._prefix_sample = b""
        self._anchor_sample = b""
        self.annotate_gaps = annotate_gaps
        if max_visible_lines is not None and (
            type(max_visible_lines) is not int or max_visible_lines < 4 or not annotate_gaps
        ):
            raise ValueError("A visible line cap requires gap annotations and capacity of at least four.")
        self.max_visible_lines = max_visible_lines
        self.last_skipped_bytes = 0
        self.last_omitted_lines = 0
        self.last_poll_status = "unchecked"
        self.gaps: deque[str] = deque(maxlen=128)

    def _gap(self, message: str, visible: list[str]) -> None:
        self.gaps.append(message)
        if self.annotate_gaps:
            visible.append(message)

    def poll(self) -> list[str]:
        """Read one bounded chunk through one handle, including rotation checks."""
        gap_lines: list[str] = []
        source_gaps: list[str] = []
        discard_no_line = False
        previous = (
            self.offset, self._pending, self._pending_truncated,
            self._discard_partial_line, self._identity, self._prefix_sample,
            self._anchor_sample, self.last_skipped_bytes,
        )
        try:
            descriptor = os.open(
                self.path,
                os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0),
            )
            with os.fdopen(descriptor, "rb") as stream:
                st = os.fstat(stream.fileno())
                if not stat.S_ISREG(st.st_mode):
                    self.last_poll_status = "unavailable"
                    return gap_lines
                identity = (st.st_dev, st.st_ino)
                replaced = self._identity is not None and identity != self._identity
                truncated = st.st_size < self.offset
                if not replaced and not truncated and (self._prefix_sample or self._anchor_sample):
                    replaced = stream.read(len(self._prefix_sample)) != self._prefix_sample
                    if not replaced and self._anchor_sample:
                        stream.seek(self.offset - len(self._anchor_sample))
                        replaced = stream.read(len(self._anchor_sample)) != self._anchor_sample
                if replaced or truncated:
                    self.offset = 0
                    self._pending = b""
                    self._pending_truncated = False
                    self._discard_partial_line = False
                    self._prefix_sample = b""
                    self._anchor_sample = b""
                    source_gaps.append(
                        "[Log file rotated / replaced; resuming from start]"
                        if replaced
                        else "[Log file truncated; resuming from start]"
                    )
                self._identity = identity
                skipped_bytes = max(0, st.st_size - self.offset - self.max_chunk)
                self.last_skipped_bytes = skipped_bytes
                if skipped_bytes:
                    self.offset += skipped_bytes
                    self._pending = b""
                    self._pending_truncated = False
                    # The bounded jump may land exactly at a complete line.
                    # Otherwise remember the missing prefix across later polls.
                    stream.seek(self.offset - 1)
                    self._discard_partial_line = stream.read(1) != b"\n"
                    source_gaps.append(f"[... skipped {skipped_bytes} bytes ...]")
                if not self._prefix_sample:
                    stream.seek(0)
                    self._prefix_sample = stream.read(64)
                stream.seek(self.offset)
                data = stream.read(self.max_chunk)
                self.offset = stream.tell()
                if data:
                    self._anchor_sample = data[-64:]
                if self._discard_partial_line:
                    # Keep discarding an incomplete skipped row until its first
                    # newline, even if the writer appends it over several polls.
                    _, separator, data = data.partition(b"\n")
                    if not separator:
                        discard_no_line = True
                    else:
                        self._discard_partial_line = False
        except OSError:
            (
                self.offset, self._pending, self._pending_truncated,
                self._discard_partial_line, self._identity, self._prefix_sample,
                self._anchor_sample, self.last_skipped_bytes,
            ) = previous
            self.last_poll_status = "unavailable"
            return gap_lines
        self.last_poll_status = "readable"
        self.last_omitted_lines = 0
        for message in source_gaps:
            self._gap(message, gap_lines)
        if discard_no_line:
            return gap_lines
        incoming = self._pending + data
        if b"\n" not in incoming:
            if len(incoming) > _MAX_LOG_LINE_BYTES:
                self._pending = _bounded_utf8_suffix(incoming)
            else:
                self._pending = incoming
            if len(incoming) > _MAX_LOG_LINE_BYTES and not self._pending_truncated:
                self._pending_truncated = True
                self._gap("[... long log line truncated to its last 4096 bytes ...]", gap_lines)
            return gap_lines
        pending_truncated = self._pending_truncated
        omitted = 0
        cap = self.max_visible_lines
        if cap is None:
            *lines, self._pending = incoming.split(b"\n")
        else:
            # The UI ring can only retain a suffix. Count delimiters in C and
            # locate at most cap complete rows from the end without allocating
            # a Python bytes/string object for every discarded row.
            last_break = incoming.rfind(b"\n")
            self._pending = incoming[last_break + 1 :]
            count = incoming.count(b"\n", 0, last_break + 1)
            retained = min(count, cap)
            start = 0
            if count > retained:
                cursor = last_break
                for _ in range(retained):
                    cursor = incoming.rfind(b"\n", 0, cursor)
                start = cursor + 1
            omitted = count - retained
            lines = incoming[start:last_break].split(b"\n")

        self._pending_truncated = False
        if len(self._pending) > _MAX_LOG_LINE_BYTES:
            self._pending = _bounded_utf8_suffix(self._pending)
            self._pending_truncated = True
            self._gap("[... long log line truncated to its last 4096 bytes ...]", gap_lines)

        if cap is not None:
            # Reserve slots for the existing source/pending markers and each
            # retained row's possible truncation marker. The omitted-lines
            # marker is part of the output cap, not an extra evicted row.
            costs = [
                1 + (
                    len(line) > _MAX_LOG_LINE_BYTES
                    and (omitted + index != 0 or not pending_truncated)
                )
                for index, line in enumerate(lines)
            ]
            if len(gap_lines) + sum(costs) + bool(omitted) > cap:
                available = cap - len(gap_lines) - 1
                retained = 0
                for cost in reversed(costs):
                    if cost > available:
                        break
                    available -= cost
                    retained += 1
                omitted += len(lines) - retained
                lines = lines[-retained:] if retained else []
            if omitted:
                self.last_omitted_lines = omitted
                self._gap(f"[... omitted {omitted} complete log lines from the live view ...]", gap_lines)

        decoded = []
        for index, line in enumerate(lines):
            if len(line) > _MAX_LOG_LINE_BYTES:
                line = _bounded_utf8_suffix(line)
                if omitted + index != 0 or not pending_truncated:
                    self._gap("[... long log line truncated to its last 4096 bytes ...]", gap_lines)
            decoded.append(line.decode("utf-8", "replace").rstrip("\r"))
        return gap_lines + decoded


class TrackedLogLines:
    """Bounded log ring with a monotonic append count for O(new lines) rendering."""

    def __init__(self, maxlen: int = 1200) -> None:
        if maxlen <= 0:
            raise ValueError("maxlen must be positive")
        self.lines: deque[str] = deque(maxlen=maxlen)
        self.total = 0
        self.epoch = 0

    @property
    def capacity(self) -> int:
        maximum = self.lines.maxlen
        assert maximum is not None
        return maximum

    def append(self, line: str) -> None:
        self.lines.append(str(line))
        self.total += 1

    def extend(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.append(line)

    def clear(self) -> None:
        self.lines.clear()
        self.total = 0
        self.epoch += 1

    def __iter__(self) -> Iterator[str]:
        return iter(self.lines)

    def __len__(self) -> int:
        return len(self.lines)

    def since(self, count: int) -> list[str]:
        if count >= self.total:
            return []
        result = list(islice(reversed(self.lines), min(self.total - count, len(self.lines))))
        result.reverse()
        return result
