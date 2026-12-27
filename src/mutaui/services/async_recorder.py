"""Non-blocking SQLite event/metric writer for the GUI.

The UI never waits for SQLite commits: inserts are coalesced and performed by
one dedicated thread. A separate connection is used for GUI reads; SQLite WAL
provides consistent committed snapshots. Queue is bounded to cap memory usage.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from mutaui.services.monitoring import METRIC_COLUMNS, REMOTE_COLUMNS, HistoryStore, Sample


def _has_out_of_range_sqlite_integer(values: tuple[Any, ...]) -> bool:
    # sqlite3 cannot bind an exact Python integer outside signed 64 bits.
    return any(
        type(value) is int and not -(1 << 63) <= value < (1 << 63) for value in values
    )


class AsyncRecorder:
    """A single-writer, bounded, ordered, best-effort metrics/event recorder.

    On a clean close, the queue is drained. During forced process termination,
    only not-yet-committed measurements can be lost. `dropped` counts any
    records discarded because the producer outran the database.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        max_pending: int = 4096,
        batch_size: int = 64,
        flush_seconds: float = 0.4,
        retention_hours: int = 48,
    ):
        if str(path) == ":memory:":
            raise ValueError("Use a file-backed database for the background recorder")
        if max_pending < 1 or batch_size < 1 or flush_seconds <= 0:
            raise ValueError("Invalid recorder capacity or flush interval")
        self.path = str(path)
        self.retention_hours = retention_hours
        self.max_pending = max_pending
        self.batch_size = batch_size
        self.flush_seconds = flush_seconds
        self._queue: deque[tuple[str, Any]] = deque()
        self._condition = threading.Condition()
        self._closed = False
        self._busy = False
        self.dropped = 0
        self.dropped_metrics = 0
        self.dropped_events = 0
        self.failed = 0
        self.failed_metrics = 0
        self.failed_events = 0
        self.last_error = ""
        self._pending_clear_result: dict[str, Any] | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="MutagenHistoryWriter")
        self._thread.start()

    def _submit(self, kind: str, value: Any) -> bool:
        with self._condition:
            if self._closed:
                return False
            if len(self._queue) >= self.max_pending:
                # Prioritize high-severity operator events over metrics and info events.
                is_urgent_event = (
                    kind == "event"
                    and isinstance(value, tuple)
                    and len(value) >= 2
                    and value[1] in ("error", "warning")
                )
                metric_idx = next(
                    (i for i, (k, _) in enumerate(self._queue) if k in ("metric", "remote")),
                    None,
                )
                if metric_idx is not None:
                    # Drop a raw metric sample first to preserve events
                    del self._queue[metric_idx]
                    self.dropped += 1
                    self.dropped_metrics += 1
                elif is_urgent_event:
                    # A queued clear is an ordered command, never an eviction candidate.
                    info_idx = next(
                        (
                            i
                            for i, (k, v) in enumerate(self._queue)
                            if k == "event"
                            and isinstance(v, tuple)
                            and len(v) >= 2
                            and v[1] == "info"
                        ),
                        None,
                    )
                    victim = info_idx
                    if victim is None:
                        victim = next(
                            (i for i, (k, _) in enumerate(self._queue) if k == "event"), None
                        )
                    if victim is None:
                        self.dropped += 1
                        self.dropped_events += 1
                        return False
                    del self._queue[victim]
                    self.dropped += 1
                    self.dropped_events += 1
                elif kind == "event":
                    # An info event can displace another info event, but cannot displace urgent events
                    info_idx = next(
                        (
                            i
                            for i, (k, v) in enumerate(self._queue)
                            if k == "event"
                            and isinstance(v, tuple)
                            and len(v) >= 2
                            and v[1] == "info"
                        ),
                        None,
                    )
                    if info_idx is not None:
                        del self._queue[info_idx]
                        self.dropped += 1
                        self.dropped_events += 1
                    else:
                        # Only urgent events in queue; reject incoming non-urgent event
                        self.dropped += 1
                        self.dropped_events += 1
                        return False
                else:
                    # Reject an unaccepted control command without labelling it a metric.
                    self.dropped += 1
                    if kind in ("metric", "remote"):
                        self.dropped_metrics += 1
                    return False
            self._queue.append((kind, value))
            self._condition.notify()
            return True

    def add(self, sample: Sample) -> bool:
        return self._submit("metric", sample)

    def add_event(self, message: str, severity: str = "info", now: float | None = None) -> bool:
        return self._submit("event", (time.time() if now is None else now, severity, message))

    def add_remote(self, host: str, ts: float, data: dict[str, Any]) -> bool:
        return self._submit("remote", (host, float(ts), dict(data)))

    def clear_events(self) -> bool | None:
        result: dict[str, Any] = {"done": threading.Event(), "succeeded": False}
        with self._condition:
            if self._pending_clear_result is not None:
                return None
            self._pending_clear_result = result
            if not self._submit("clear_events", result):
                self._pending_clear_result = None
                return False
            return None

    def take_completed_clear_result(self) -> bool | None:
        with self._condition:
            result = self._pending_clear_result
            if result is None or not result["done"].is_set():
                return None
            self._pending_clear_result = None
            return bool(result["succeeded"])

    def _fail_records(self, records: list[tuple[str, Any]]) -> None:
        """Account only for records known not to have committed, once."""
        self.failed += len(records)
        for kind, value in records:
            if kind in ("metric", "remote"):
                self.failed_metrics += 1
            elif kind == "event":
                self.failed_events += 1
            elif kind == "clear_events" and isinstance(value, dict):
                value["done"].set()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Testing/shutdown aid, not called during normal GUI rendering."""
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._queue or self._busy:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(timeout=remaining)
            return True

    def request_close(self) -> None:
        """Stop accepting records and begin draining without blocking the GUI."""
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    @property
    def finished(self) -> bool:
        return not self._thread.is_alive()

    def close(self, timeout: float = 10.0) -> bool:
        self.request_close()
        self._thread.join(timeout)
        alive = self._thread.is_alive()
        if alive:
            with self._condition:
                if self._queue:
                    lost_count = len(self._queue)
                    self._fail_records(list(self._queue))
                    self._queue.clear()
                    self.last_error = f"Recorder timed out during shutdown; {lost_count} pending items not flushed."
                elif self._busy:
                    self.last_error = (
                        "Recorder shutdown is still waiting for the active transaction."
                    )
        return not alive

    def _run(self) -> None:
        store = None
        try:
            store = HistoryStore(self.path, retention_hours=self.retention_hours)
            metric_columns = ("ts", *METRIC_COLUMNS)
            last_prune = time.monotonic()
            while True:
                with self._condition:
                    if not self._queue and not self._closed:
                        self._condition.wait(self.flush_seconds)
                    if not self._queue and self._closed:
                        return
                    if not self._queue:
                        continue
                    # Coalesce a short burst into one transaction. This avoids
                    # a fsync/commit for each line of a noisy debug session.
                    until = time.monotonic() + self.flush_seconds
                    while not self._closed and len(self._queue) < self.batch_size:
                        left = until - time.monotonic()
                        if left <= 0:
                            break
                        self._condition.wait(left)
                    batch = [
                        self._queue.popleft() for _ in range(min(self.batch_size, len(self._queue)))
                    ]
                    self._busy = True
                rejected_metrics: list[tuple[str, Any]] = []
                try:
                    with store.db:
                        for kind, value in batch:
                            if kind == "metric":
                                fields = (value.ts,) + tuple(
                                    getattr(value, col) for col in METRIC_COLUMNS
                                )
                                if _has_out_of_range_sqlite_integer(fields):
                                    rejected_metrics.append((kind, value))
                                    continue
                                store.db.execute(
                                    f"INSERT OR REPLACE INTO metrics ({', '.join(metric_columns)}) VALUES ("
                                    + ",".join("?" for _ in fields)
                                    + ")",
                                    fields,
                                )
                            elif kind == "remote":
                                host, ts, data = value
                                fields = (host, ts) + tuple(data.get(col) for col in REMOTE_COLUMNS)
                                if _has_out_of_range_sqlite_integer(fields):
                                    rejected_metrics.append((kind, value))
                                    continue
                                columns = ("host", "ts") + REMOTE_COLUMNS
                                store.db.execute(
                                    "INSERT OR REPLACE INTO remote_metrics ("
                                    + ",".join(columns)
                                    + ") VALUES ("
                                    + ",".join("?" for _ in fields)
                                    + ")",
                                    fields,
                                )
                            elif kind == "event":
                                store.db.execute(
                                    "INSERT INTO events(ts, severity, message) VALUES (?,?,?)",
                                    value,
                                )
                            elif kind == "clear_events":
                                store.db.execute("DELETE FROM events")
                            else:
                                raise ValueError(f"Unknown async recorder record kind: {kind!r}")
                except (sqlite3.Error, OSError, ValueError, OverflowError) as exc:
                    with self._condition:
                        self._fail_records(batch)
                        self.last_error = str(exc)[:250]
                else:
                    # Only account for isolated binding-invalid measurements after
                    # the transaction committed. On a database/commit error above,
                    # the original entire batch is already counted exactly once.
                    if rejected_metrics:
                        with self._condition:
                            self._fail_records(rejected_metrics)
                            self.last_error = "Metric value exceeds the SQLite integer range."
                    else:
                        self.last_error = ""
                    for kind, value in batch:
                        if kind == "clear_events" and isinstance(value, dict):
                            value["succeeded"] = True
                            value["done"].set()
                    if (
                        len(rejected_metrics) < len(batch)
                        and time.monotonic() - last_prune >= 600
                    ):
                        try:
                            store.prune()
                        except (sqlite3.Error, OSError) as exc:
                            # The batch already committed. Retention failure is separate.
                            self.last_error = f"History retention failed: {exc}"[:250]
                        last_prune = time.monotonic()
                finally:
                    with self._condition:
                        self._busy = False
                        self._condition.notify_all()
        except (sqlite3.Error, OSError, ValueError) as exc:
            self.last_error = str(exc)[:250]
            with self._condition:
                self._closed = True
                self._fail_records(list(self._queue))
                self._queue.clear()
                self._busy = False
                self._condition.notify_all()
        finally:
            if store is not None:
                store.close()
