"""Durable local metrics and rate calculations for Mutagen Control.

All disk access is local. No telemetry is sent to an external service.
"""

from __future__ import annotations

import csv
import os
import sqlite3
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

METRIC_COLUMNS = (
    "cpu",
    "memory",
    "read_rate",
    "write_rate",
    "forward_out_rate",
    "forward_in_rate",
    "processes",
    "active_sessions",
    "problem_sessions",
    "tray_idle_seconds",
    "cli_launches",
)
HISTORY_SCHEMA_VERSION = 5


def _add_missing_columns(
    db: sqlite3.Connection, table: str, columns: tuple[tuple[str, str], ...]
) -> None:
    existing = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns:
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _verify_history_schema(db: sqlite3.Connection) -> None:
    required = {
        "metrics": {"ts", *METRIC_COLUMNS},
        "events": {"id", "ts", "severity", "message"},
        "remote_metrics": {"host", "ts", *REMOTE_COLUMNS},
    }
    for table, expected in required.items():
        actual = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if not expected <= actual:
            raise sqlite3.DatabaseError(
                f"History schema v{HISTORY_SCHEMA_VERSION} is incomplete: {table}"
            )
    indexes = {row[1] for row in db.execute("PRAGMA index_list(events)")}
    remote_indexes = {row[1] for row in db.execute("PRAGMA index_list(remote_metrics)")}
    if "idx_events_ts" not in indexes or "idx_remote_ts" not in remote_indexes:
        raise sqlite3.DatabaseError(f"History schema v{HISTORY_SCHEMA_VERSION} is missing indexes.")


def _migrate_history_schema(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version < 0:
        raise sqlite3.DatabaseError(f"History database schema version is invalid: {version}.")
    if version > HISTORY_SCHEMA_VERSION:
        raise sqlite3.DatabaseError(
            f"History database schema v{version} is newer than supported v{HISTORY_SCHEMA_VERSION}."
        )
    if version == HISTORY_SCHEMA_VERSION:
        _verify_history_schema(db)
        return

    db.execute("BEGIN IMMEDIATE")
    try:
        for target_version in range(version + 1, HISTORY_SCHEMA_VERSION + 1):
            if target_version == 1:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS metrics (ts REAL PRIMARY KEY, cpu REAL, memory REAL, "
                    "read_rate REAL, write_rate REAL, forward_out_rate REAL, forward_in_rate REAL, "
                    "processes INTEGER, active_sessions INTEGER, problem_sessions INTEGER)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "ts REAL NOT NULL, severity TEXT NOT NULL, message TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS remote_metrics (host TEXT NOT NULL, ts REAL NOT NULL, "
                    "cpu REAL, mem_used REAL, mem_total REAL, agent_cpu REAL, agent_mem REAL, "
                    "agent_count INTEGER, net_rx_rate REAL, net_tx_rate REAL, "
                    "agent_read_rate REAL, agent_write_rate REAL, PRIMARY KEY (host, ts))"
                )
            elif target_version == 2:
                _add_missing_columns(
                    db, "metrics", (("tray_idle_seconds", "REAL"), ("cli_launches", "INTEGER"))
                )
            elif target_version == 3:
                _add_missing_columns(
                    db,
                    "remote_metrics",
                    (
                        ("root_used", "REAL"),
                        ("root_total", "REAL"),
                        ("uptime_sec", "REAL"),
                        ("load1", "REAL"),
                    ),
                )
            elif target_version == 4:
                db.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")
                db.execute("CREATE INDEX IF NOT EXISTS idx_remote_ts ON remote_metrics(ts)")
            db.execute(f"PRAGMA user_version={target_version}")
        _verify_history_schema(db)
        db.commit()
    except Exception:
        db.rollback()
        raise


def migrate_history_database(path: Path | str) -> None:
    """Upgrade an on-disk history database in one transaction before normal use."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(target, timeout=5)
    try:
        db.execute("PRAGMA busy_timeout=5000")
        _migrate_history_schema(db)
    finally:
        db.close()


# Remote metrics are opt-in and keyed by an SSH endpoint identifier.
# Identifiers can contain private host/user information: never include in safe reports.
REMOTE_COLUMNS = (
    "cpu",
    "mem_used",
    "mem_total",
    "agent_cpu",
    "agent_mem",
    "agent_count",
    "net_rx_rate",
    "net_tx_rate",
    "agent_read_rate",
    "agent_write_rate",
    "root_used",
    "root_total",
    "uptime_sec",
    "load1",
)


@dataclass(frozen=True)
class Sample:
    ts: float
    cpu: float | None = None
    memory: int | None = None
    read_rate: float | None = None
    write_rate: float | None = None
    forward_out_rate: float | None = None
    forward_in_rate: float | None = None
    processes: int | None = None
    active_sessions: int | None = None
    problem_sessions: int | None = None
    tray_idle_seconds: float | None = None
    cli_launches: int | None = None


class ForwardTrafficMeter:
    """Compute bytes/sec from per-session *cumulative* forwarding counters.

    New sessions and reset counters establish a baseline instead of creating
    an artificial network spike. Results are aggregate application counters,
    not system-wide network interface traffic.
    """

    def __init__(self) -> None:
        self.previous: dict[str, tuple[float, int | None, int | None]] = {}

    def reset(self) -> None:
        self.previous.clear()

    def update(
        self, sessions: list[dict[str, Any]], now: float | None = None
    ) -> tuple[float | None, float | None]:
        now = time.monotonic() if now is None else now
        current: dict[str, tuple[float, int | None, int | None]] = {}
        outgoing = incoming = 0.0
        known_outgoing = known_incoming = True
        for session in sessions:
            identifier = str(session.get("identifier") or "")
            if not identifier:
                continue
            raw_out = session.get("totalOutboundData")
            raw_in = session.get("totalInboundData")
            out_total = max(0, int(raw_out)) if raw_out is not None else None
            in_total = max(0, int(raw_in)) if raw_in is not None else None
            previous = self.previous.get(identifier)
            if previous is None or now <= previous[0]:
                known_outgoing = known_incoming = False
            else:
                dt = now - previous[0]
                prev_out = previous[1]
                prev_in = previous[2]
                if out_total is None or prev_out is None or out_total < prev_out:
                    known_outgoing = False
                else:
                    outgoing += (out_total - prev_out) / dt
                if in_total is None or prev_in is None or in_total < prev_in:
                    known_incoming = False
                else:
                    incoming += (in_total - prev_in) / dt
            current[identifier] = (now, out_total, in_total)
        membership_changed = current.keys() != self.previous.keys()
        self.previous = current
        if membership_changed:
            known_outgoing = known_incoming = False
        if not current and not membership_changed:
            return 0.0, 0.0
        return (
            round(outgoing, 2) if known_outgoing else None,
            round(incoming, 2) if known_incoming else None,
        )


class HistoryStore:
    """SQLite time series with bounded retention and aggregated chart queries."""

    def __init__(self, path: Path | str = ":memory:", retention_hours: int = 48) -> None:
        self.path = str(path)
        if self.path == ":memory:":
            self.db = sqlite3.connect(self.path, timeout=5)
            self.db.execute("PRAGMA busy_timeout=5000")
            _migrate_history_schema(self.db)
        else:
            migrate_history_database(self.path)
            self.db = sqlite3.connect(self.path, timeout=5)
        self.retention_hours = retention_hours
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA journal_mode=WAL")
        # History is replaceable measurement data; NORMAL reduces sync-to-disk
        # overhead while retaining SQLite consistency and WAL crash recovery.
        self.db.execute("PRAGMA synchronous=NORMAL")
        self._last_prune = 0.0

    def add(self, sample: Sample) -> None:
        columns = ("ts", *METRIC_COLUMNS)
        values = (sample.ts,) + tuple(getattr(sample, column) for column in METRIC_COLUMNS)
        self.db.execute(
            f"INSERT OR REPLACE INTO metrics ({', '.join(columns)}) "
            f"VALUES ({','.join('?' for _ in columns)})",  # noqa: S608 - static columns, parameterized data
            values,
        )
        self.db.commit()
        if sample.ts - self._last_prune > 600:
            self.prune(sample.ts)
            self._last_prune = sample.ts

    def prune(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.db.execute("DELETE FROM metrics WHERE ts < ?", (now - self.retention_hours * 3600,))
        self.db.execute("DELETE FROM events WHERE ts < ?", (now - 30 * 86400,))
        self.db.execute(
            "DELETE FROM remote_metrics WHERE ts < ?", (now - self.retention_hours * 3600,)
        )
        self.db.commit()

    def query(
        self, hours: float = 1.0, max_points: int = 440, now: float | None = None
    ) -> list[dict[str, Any]]:
        """Return one aggregated point per interval, within the selected window."""
        hours = max(1 / 60, min(float(hours), self.retention_hours))
        max_points = max(10, min(2000, int(max_points)))
        now = time.time() if now is None else now
        start_ts = now - hours * 3600
        interval = max(1.0, (hours * 3600) / max_points)
        cols = ", ".join(
            f"CASE WHEN COUNT({col}) = COUNT(*) THEN AVG({col}) END" for col in METRIC_COLUMNS
        )
        cursor = self.db.execute(
            f"SELECT AVG(ts), {cols} FROM metrics WHERE ts >= ? AND ts <= ? "
            "GROUP BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER)) "
            "ORDER BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER))",
            (start_ts, now, max_points - 1, start_ts, interval, max_points - 1, start_ts, interval),
        )
        points = [
            {"ts": ts, **dict(zip(METRIC_COLUMNS, fields, strict=True))} for ts, *fields in cursor
        ]
        if len(points) > max_points:
            points = points[-max_points:]
        return points

    def statistics(self, hours: float = 1.0, now: float | None = None) -> dict[str, Any]:
        """Summary of raw measurements over the range (not downsampled chart points)."""
        now = time.time() if now is None else now
        hours = max(1 / 60, min(float(hours), self.retention_hours))
        return _statistics_from_connection(self.db, hours, now)

    def csv_rows(self, hours: float = 24.0, now: float | None = None) -> list[tuple[Any, ...]]:
        """Snapshot an in-memory history on the connection's owning thread."""
        now = time.time() if now is None else now
        hours = max(1 / 60, min(float(hours), self.retention_hours))
        return list(_csv_cursor(self.db, hours, now))

    def export_csv(self, path: Path | str, hours: float = 24.0, now: float | None = None) -> None:
        """Export atomically on this connection's thread; workers use the file API."""
        source = self.path
        check_history_export_destination(source, path)
        now = time.time() if now is None else now
        hours = max(1 / 60, min(float(hours), self.retention_hours))
        write_metrics_csv(
            path, _csv_cursor(self.db, hours, now),
            before_publish=lambda: check_history_export_destination(source, path),
        )

    def add_event(self, message: str, severity: str = "info", now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.db.execute(
            "INSERT INTO events(ts, severity, message) VALUES (?,?,?)", (now, severity, message)
        )
        self.db.commit()

    def events(self, limit: int = 500) -> list[tuple[float, str, str]]:
        return list(
            reversed(
                self.db.execute(
                    "SELECT ts, severity, message FROM events ORDER BY id DESC LIMIT ?",
                    (max(1, min(limit, 5000)),),
                ).fetchall()
            )
        )

    def clear_events(self) -> None:
        self.db.execute("DELETE FROM events")
        self.db.commit()

    def add_remote(self, host: str, ts: float, data: dict[str, Any]) -> None:
        """Save one opt-in sample from a remote SSH endpoint."""
        values = [host, float(ts)] + [data.get(col) for col in REMOTE_COLUMNS]
        columns = ("host", "ts") + REMOTE_COLUMNS
        self.db.execute(
            "INSERT OR REPLACE INTO remote_metrics ("
            + ",".join(columns)
            + ") VALUES ("
            + ",".join("?" for _ in values)
            + ")",
            values,
        )
        self.db.commit()
        if ts - self._last_prune > 600:
            self.prune(ts)
            self._last_prune = ts

    def query_remote(
        self, host: str, hours: float = 1.0, max_points: int = 320, now: float | None = None
    ) -> list[dict[str, Any]]:
        """Aggregate only a selected host's metrics, preserving NULL rates."""
        now = time.time() if now is None else now
        hours = max(1 / 60, min(float(hours), self.retention_hours))
        bounded_max = max(10, min(1000, int(max_points)))
        start_ts = now - hours * 3600
        interval = max(1.0, (hours * 3600) / bounded_max)
        columns = ", ".join(
            "CASE WHEN COUNT(" + col + ") = COUNT(*) THEN AVG(" + col + ") END"
            for col in REMOTE_COLUMNS
        )
        cursor = self.db.execute(
            f"SELECT AVG(ts), {columns} FROM remote_metrics WHERE host=? AND ts>=? AND ts<=? "
            "GROUP BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER)) "
            "ORDER BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER))",
            (
                host,
                start_ts,
                now,
                bounded_max - 1,
                start_ts,
                interval,
                bounded_max - 1,
                start_ts,
                interval,
            ),
        )
        points = [
            {"ts": ts, **dict(zip(REMOTE_COLUMNS, values, strict=True))} for ts, *values in cursor
        ]
        if len(points) > bounded_max:
            points = points[-bounded_max:]
        return points

    def export_remote(self, path: Path | str, host: str, hours: float = 24.0) -> None:
        """Export a chosen host's raw measurements. Host strings are private."""
        after = time.time() - max(1 / 60, min(float(hours), self.retention_hours)) * 3600
        with open(path, "w", newline="", encoding="utf-8-sig") as target:
            writer = csv.writer(target)
            writer.writerow(("host", "timestamp_unix") + REMOTE_COLUMNS)
            cursor = self.db.execute(
                "SELECT host, ts, "
                + ",".join(REMOTE_COLUMNS)
                + " FROM remote_metrics WHERE host=? AND ts>=? ORDER BY ts",
                (host, after),
            )
            writer.writerows(cursor)

    def close(self) -> None:
        self.db.close()


def _csv_cursor(db: sqlite3.Connection, hours: float, now: float) -> sqlite3.Cursor:
    return db.execute(
        "SELECT ts, "
        + ", ".join(METRIC_COLUMNS)
        + " FROM metrics WHERE ts >= ? AND ts <= ? ORDER BY ts",
        (now - hours * 3600, now),
    )


def check_history_export_destination(source: Path | str, target: Path | str) -> None:
    """Never export over the active database or any of its SQLite sidecars."""
    if str(source) == ":memory:":
        return
    try:
        # Keep both the supplied and resolved database names: SQLite sidecar
        # files may be named from either when a database path is an alias.
        source_path = Path(source).absolute()
        source_names = {source_path, source_path.resolve()}
        target_path = Path(target).resolve()
        protected = {
            Path(f"{name}{suffix}").resolve()
            for name in source_names
            for suffix in ("", "-wal", "-shm", "-journal")
        }
    except RuntimeError as exc:
        raise ValueError("Could not verify the export destination.") from exc
    message = "Export cannot overwrite the history database or its journal."
    if target_path in protected:
        raise ValueError(message)
    try:
        target_info = target_path.stat()
    except FileNotFoundError:
        return
    for protected_path in protected:
        try:
            protected_info = protected_path.stat()
        except FileNotFoundError:
            continue
        if os.path.samestat(target_info, protected_info):
            raise ValueError(message)


def write_metrics_csv(
    path: Path | str, rows: Iterable[tuple[Any, ...]],
    *, before_publish: Callable[[], None] | None = None,
) -> None:
    """Publish a complete export; read/write failures leave an existing file intact."""
    target = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    pending = Path(temporary)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(("timestamp_unix",) + METRIC_COLUMNS)
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        if before_publish is not None:
            before_publish()
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def export_metrics_csv_from_file(
    source: Path | str,
    target: Path | str,
    hours: float = 24.0,
    retention_hours: int = 48,
    now: float | None = None,
    *, before_publish: Callable[[], None] | None = None,
) -> None:
    """Stream a consistent read-only snapshot using a connection owned by this worker."""
    if str(source) == ":memory:":
        raise ValueError("Snapshot in-memory history on its originating thread.")
    check_history_export_destination(source, target)
    now = time.time() if now is None else now
    hours = max(1 / 60, min(float(hours), retention_hours))
    def recheck() -> None:
        check_history_export_destination(source, target)
        if before_publish is not None:
            before_publish()

    connection = sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        write_metrics_csv(
            target, _csv_cursor(connection, hours, now), before_publish=recheck,
        )
    finally:
        connection.close()


def _statistics_from_connection(
    connection: sqlite3.Connection, hours: float, now: float
) -> dict[str, Any]:
    from mutaui.services.insights import MEASUREMENT_FIELDS, measurement_summary

    names = ", ".join(MEASUREMENT_FIELDS)
    cursor = connection.execute(
        f"SELECT {names} FROM metrics WHERE ts >= ? AND ts <= ? ORDER BY ts",
        (now - hours * 3600, now),
    )
    return measurement_summary(
        dict(zip(MEASUREMENT_FIELDS, values, strict=True)) for values in cursor
    )


def statistics_from_file(
    path: Path | str, hours: float = 1.0, retention_hours: int = 48, now: float | None = None
) -> dict[str, Any]:
    """Compute exact raw-sample statistics on a separate SQLite read connection.

    Intended for a QThreadPool worker so that 48h of samples never forces a
    percentile sort on the GUI thread. Read-only URI cannot change the DB.
    """
    now = time.time() if now is None else now
    hours = max(1 / 60, min(float(hours), retention_hours))
    path = Path(path)
    if str(path) == ":memory:":
        raise ValueError("In-memory database must be read via its originating connection")
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        return _statistics_from_connection(connection, hours, now)
    finally:
        connection.close()


def _query_metrics_from_connection(
    connection: sqlite3.Connection, hours: float, max_points: int, now: float
) -> list[dict[str, Any]]:
    start_ts = now - hours * 3600
    interval = max(1.0, (hours * 3600) / max_points)
    cols = ", ".join(
        f"CASE WHEN COUNT({col}) = COUNT(*) THEN AVG({col}) END" for col in METRIC_COLUMNS
    )
    cursor = connection.execute(
        f"SELECT AVG(ts), {cols} FROM metrics WHERE ts >= ? AND ts <= ? "
        "GROUP BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER)) "
        "ORDER BY MIN(?, CAST(MAX(0.0, (ts - ?)) / ? AS INTEGER))",
        (start_ts, now, max_points - 1, start_ts, interval, max_points - 1, start_ts, interval),
    )
    points = [
        {"ts": ts, **dict(zip(METRIC_COLUMNS, values, strict=True))} for ts, *values in cursor
    ]
    if len(points) > max_points:
        points = points[-max_points:]
    return points


def query_metrics_from_file(
    path: Path | str,
    hours: float = 1.0,
    max_points: int = 440,
    retention_hours: int = 48,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Read chart bins on a separate, read-only SQLite connection.

    Heavy GROUP BY queries for 48 hours of 1 Hz telemetry must not freeze the
    Qt thread. This is intentionally the same query as HistoryStore.query.
    """
    path = Path(path)
    if str(path) == ":memory:":
        raise ValueError("Use HistoryStore.query for an in-memory demo database")
    now = time.time() if now is None else now
    hours = max(1 / 60, min(float(hours), retention_hours))
    max_points = max(10, min(2000, int(max_points)))
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        return _query_metrics_from_connection(connection, hours, max_points, now)
    finally:
        connection.close()


def resource_history_from_file(
    path: Path | str,
    hours: float = 1.0,
    max_points: int = 440,
    retention_hours: int = 48,
    now: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read chart and exact raw summary from one bounded WAL snapshot."""
    path = Path(path)
    if str(path) == ":memory:":
        raise ValueError("In-memory database must be read via its originating connection")
    now = time.time() if now is None else now
    hours = max(1 / 60, min(float(hours), retention_hours))
    max_points = max(10, min(2000, int(max_points)))
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        # SELECT does not implicitly begin a SQLite read transaction. Hold the
        # exact same committed snapshot across both existing projections.
        connection.execute("BEGIN")
        points = _query_metrics_from_connection(connection, hours, max_points, now)
        summary = _statistics_from_connection(connection, hours, now)
        return points, summary
    finally:
        connection.close()
