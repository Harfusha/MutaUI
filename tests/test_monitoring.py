"""No Qt/Mutagen dependency: local metrics and rate handling."""

import csv
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mutaui.services.monitoring import (
    ForwardTrafficMeter,
    HistoryStore,
    Sample,
    query_metrics_from_file,
    statistics_from_file,
)


def session(name, outbound, inbound):
    return dict(identifier=name, totalOutboundData=outbound, totalInboundData=inbound)


def test_forward_rates_and_first_baseline():
    tracker = ForwardTrafficMeter()
    assert tracker.update([session("a", 1000, 500)], now=1) == (None, None)
    assert tracker.update([session("a", 1500, 1500)], now=3) == (250, 500)
    assert tracker.update([session("a", 1800, 1700), session("b", 9000, 8000)], now=4) == (
        None,
        None,
    )
    assert tracker.update([session("a", 2100, 1800), session("b", 9400, 8300)], now=6) == (
        350,
        200,
    )
    assert tracker.update([], now=8) == (None, None)
    assert tracker.update([], now=9) == (0, 0)
    assert tracker.update([session("a", 100, 400)], now=10) == (None, None)


def test_forward_rate_reset_requires_a_new_baseline():
    tracker = ForwardTrafficMeter()
    row = session("a", 1000, 500)
    tracker.update([row], now=1)

    tracker.reset()

    assert tracker.update([session("a", 2000, 1000)], now=2) == (None, None)
    assert tracker.update([session("a", 2050, 1020)], now=3) == (50, 20)


def test_forward_rates_keep_missing_directions_unknown_independently():
    tracker = ForwardTrafficMeter()
    assert tracker.update([session("a", 100, None)], now=1) == (None, None)
    assert tracker.update([session("a", 110, None)], now=2) == (10, None)
    assert tracker.update([session("a", 120, 50)], now=3) == (10, None)
    assert tracker.update([session("a", 130, 60)], now=4) == (10, 10)


def test_forward_rates_ignore_counter_updates_without_elapsed_time():
    tracker = ForwardTrafficMeter()
    assert tracker.update([session("session", 100, 200)], now=5) == (None, None)
    assert tracker.update([session("session", 500, 700)], now=5) == (None, None)


def test_forward_rates_skip_sessions_without_an_identifier():
    tracker = ForwardTrafficMeter()

    assert tracker.update([{"totalOutboundData": 100, "totalInboundData": 200}], now=5) == (0, 0)
    assert tracker.previous == {}


def test_store_persistence_aggregate_and_export(tmp_path):
    filepath = tmp_path / "metrics.sqlite3"
    store = HistoryStore(filepath)
    store.add(Sample(ts=1000, cpu=20, memory=100, read_rate=25, processes=1, active_sessions=1))
    store.add(Sample(ts=1001, cpu=40, memory=200, read_rate=50, processes=2, active_sessions=2))
    store.add(Sample(ts=1002, cpu=60, memory=300, read_rate=75, processes=3, active_sessions=3))
    store.add_event("Started", now=1000)
    assert store.events() == [(1000, "info", "Started")]
    store.close()
    store = HistoryStore(filepath)
    rows = store.query(hours=1, now=1010, max_points=10)
    assert rows
    assert max(r["cpu"] for r in rows) >= 40
    assert all(r["memory"] >= 100 for r in rows)
    path = tmp_path / "metrics.csv"
    store.export_csv(path, hours=1, now=1010)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        export = list(csv.DictReader(stream))
    assert len(export) == 3
    assert export[0]["cpu"] == "20.0"
    assert "forward_out_rate" in export[0]
    store.clear_events()
    assert store.events() == []
    store.close()


def test_export_preserves_unknown_metrics_as_csv_blanks(tmp_path):
    store = HistoryStore(tmp_path / "metrics.sqlite3")
    store.add(Sample(ts=1000, active_sessions=None, problem_sessions=None, forward_out_rate=None))
    path = tmp_path / "metrics.csv"

    store.export_csv(path, hours=1, now=1001)

    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["active_sessions"] == ""
    assert row["problem_sessions"] == ""
    assert row["forward_out_rate"] == ""
    store.close()


def test_store_add_ignores_newer_database_columns(tmp_path):
    store = HistoryStore(tmp_path / "metrics.sqlite3")
    store.db.execute("ALTER TABLE metrics ADD COLUMN future_metric REAL")
    store.db.commit()

    store.add(Sample(ts=1000, cpu=42))

    assert store.db.execute("SELECT ts, cpu, future_metric FROM metrics").fetchone() == (
        1000,
        42,
        None,
    )
    store.close()


def test_history_migrates_tray_and_cli_metrics_without_backfilling(tmp_path):
    import sqlite3

    path = tmp_path / "metrics.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE metrics (ts REAL PRIMARY KEY, cpu REAL, memory REAL, "
            "read_rate REAL, write_rate REAL, forward_out_rate REAL, forward_in_rate REAL, "
            "processes INTEGER, active_sessions INTEGER, problem_sessions INTEGER)"
        )
        db.execute(
            "INSERT INTO metrics VALUES (?,?,?,?,?,?,?,?,?,?)",
            (1000, 20, 100, 0, 0, 0, 0, 1, 1, 0),
        )

    store = HistoryStore(path)
    store.add(Sample(ts=1001, tray_idle_seconds=0.75, cli_launches=2))
    assert store.db.execute(
        "SELECT ts, tray_idle_seconds, cli_launches FROM metrics ORDER BY ts"
    ).fetchall() == [(1000.0, None, None), (1001.0, 0.75, 2)]

    export = tmp_path / "metrics.csv"
    store.export_csv(export, now=1002)
    with export.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["tray_idle_seconds"] == ""
    assert rows[0]["cli_launches"] == ""
    assert rows[1]["tray_idle_seconds"] == "0.75"
    assert rows[1]["cli_launches"] == "2"


def test_corrupt_settings_and_history_after_process_crash(tmp_path):
    from mutaui.adapters.settings import load_settings

    repo_root = Path(__file__).resolve().parents[1]
    code = """
import os
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / "src"))
from mutaui.services.monitoring import HistoryStore, Sample
from mutaui.adapters.settings import DEFAULT_SETTINGS, write_settings
root = Path(sys.argv[2])
write_settings(root / "settings.json", {**DEFAULT_SETTINGS, "theme": "dark"})
(root / "settings.json").write_bytes(b"{")
store = HistoryStore(root / "metrics.sqlite3")
store.add(Sample(ts=1000, cpu=20, memory=100, read_rate=25, processes=1, active_sessions=1))
store.db.execute("BEGIN IMMEDIATE")
store.db.execute(
    "INSERT INTO metrics (ts, cpu, memory, read_rate, write_rate, forward_out_rate, "
    "forward_in_rate, processes, active_sessions, problem_sessions) VALUES (?,?,?,?,?,?,?,?,?,?)",
    (1001, 99, 999, 0, 0, 0, 0, 1, 1, 0),
)
(root / "crashed").write_text("ready", encoding="ascii")
os._exit(23)
"""

    result = subprocess.run(  # noqa: S603 - fixed in-test Python crash fixture
        [sys.executable, "-c", code, str(repo_root), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 23, result.stderr
    assert (tmp_path / "crashed").read_text(encoding="ascii") == "ready"
    settings = load_settings(tmp_path / "settings.json")
    assert settings.values["theme"] == "system"
    assert settings.warnings
    assert not list(tmp_path.glob("settings.json.*.bak"))
    assert (tmp_path / "settings.json").read_bytes() == b"{"

    store = HistoryStore(tmp_path / "metrics.sqlite3")
    assert store.db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    rows = store.db.execute("SELECT ts, cpu FROM metrics ORDER BY ts").fetchall()
    assert rows == [(1000.0, 20.0)]
    store.close()


def test_unmeasured_sample_fields_remain_missing_in_history_and_csv(tmp_path):
    store = HistoryStore(tmp_path / "missing-metrics.sqlite3")
    store.add(Sample(ts=1000))

    rows = store.query(hours=1, now=1010, max_points=10)
    assert rows[0]["cpu"] is None
    assert rows[0]["memory"] is None
    assert rows[0]["forward_out_rate"] is None

    path = tmp_path / "missing-metrics.csv"
    store.export_csv(path, hours=1, now=1010)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["cpu"] == ""
    assert row["memory"] == ""
    assert row["forward_out_rate"] == ""
    store.close()


def test_retention_and_query_bounding(tmp_path):
    store = HistoryStore(tmp_path / "m.sqlite", retention_hours=48)
    store.add(Sample(ts=0, cpu=100))
    store.add(Sample(ts=180001, cpu=25))
    store.prune(180001)
    assert len(store.query(hours=48, now=180005)) == 1
    for i in range(1000):
        store.add(Sample(ts=180100 + i, cpu=i / 10))
    assert len(store.query(hours=1, max_points=30, now=181100)) <= 32
    store.close()


def test_process_sampler_calculates_deltas_and_excludes_other_apps(monkeypatch):
    from types import SimpleNamespace

    from mutaui.adapters import mutagen_client

    class Process:
        pid = 42
        info = {"name": "mutagen.exe", "memory_info": SimpleNamespace(rss=123456)}
        total = 3
        read = 100
        write = 200

        def create_time(self):
            return 10

        def is_running(self):
            return True

        def cpu_times(self):
            return SimpleNamespace(user=self.total, system=0)

        def io_counters(self):
            return SimpleNamespace(read_bytes=self.read, write_bytes=self.write)

    process = Process()
    monkeypatch.setattr(mutagen_client.psutil, "process_iter", lambda fields: [process])
    import time

    timestamps = iter([10, 12])
    monkeypatch.setattr(time, "monotonic", lambda: next(timestamps))
    sampler = mutagen_client.ProcessSampler()
    first = sampler.sample_detailed()
    assert first["cpu"] is None and first["memory"] == 123456 and first["processes"] == 1
    process.total += 1
    process.read += 400
    process.write += 1000
    second = sampler.sample_detailed()
    assert second["cpu"] == 50
    assert second["read_rate"] == 200 and second["write_rate"] == 500
    assert sampler.last_processes[0]["pid"] == 42


def test_separate_chart_connection_returns_same_bins(tmp_path):
    import time

    from mutaui.services.monitoring import HistoryStore, Sample, query_metrics_from_file

    path = tmp_path / "chart.sqlite3"
    store = HistoryStore(path)
    now = time.time()
    for i in range(300):
        store.add(Sample(ts=now - 300 + i, cpu=(i % 11) * 5, memory=100 + i))
    first = store.query(hours=0.5, max_points=25, now=now)
    second = query_metrics_from_file(path, hours=0.5, max_points=25, now=now)
    assert first == second
    store.close()


def test_chart_buckets_keep_metric_gaps_in_memory_and_read_only_queries(tmp_path):
    path = tmp_path / "chart-gaps.sqlite3"
    store = HistoryStore(path)
    store.add(Sample(ts=1000, cpu=20, memory=100))
    store.add(Sample(ts=1001, cpu=None, memory=200))

    in_memory = store.query(hours=1 / 60, max_points=10, now=1010)
    read_only = query_metrics_from_file(path, hours=1 / 60, max_points=10, now=1010)

    assert in_memory == read_only
    assert len(in_memory) == 1
    assert in_memory[0]["cpu"] is None
    assert in_memory[0]["memory"] == 150
    store.close()


def test_file_statistics_and_chart_queries_clamp_ranges_and_reject_memory_databases(tmp_path):
    path = tmp_path / "statistics.sqlite3"
    store = HistoryStore(path)
    store.add(Sample(ts=1000, cpu=20, memory=100))
    store.add(Sample(ts=1001, cpu=40, memory=200))
    store.close()

    summary = statistics_from_file(path, hours=1000, retention_hours=48, now=1010)
    assert summary
    assert query_metrics_from_file(path, hours=0, max_points=1, now=1010)
    assert query_metrics_from_file(path, hours=1000, max_points=5000, now=1010)
    with pytest.raises(ValueError, match="In-memory database"):
        statistics_from_file(":memory:")
    with pytest.raises(ValueError, match="HistoryStore.query"):
        query_metrics_from_file(":memory:")


def test_statistics_reads_only_the_six_measured_columns_once():
    store = HistoryStore(":memory:")
    try:
        for i in range(10):
            store.add(Sample(
                ts=100 + i, cpu=float(i), memory=i * 1024, read_rate=0.0,
                write_rate=None if i == 9 else 4.5, processes=999, active_sessions=777,
                problem_sessions=555, tray_idle_seconds=333.0, cli_launches=111,
            ))
        statements = []
        store.db.set_trace_callback(statements.append)
        summary = store.statistics(hours=1, now=200)
        queries = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
        assert len(queries) == 1
        assert queries[0].startswith(
            "SELECT cpu, memory, read_rate, write_rate, forward_out_rate, forward_in_rate FROM metrics"
        )
        assert summary["samples"] == 10
        assert summary["fields"]["cpu"]["p95"] == 9
        assert summary["fields"]["write_rate"]["latest"] is None
        assert summary["fields"]["write_rate"]["measured_samples"] == 9
        assert summary["fields"]["read_rate"]["avg"] == 0.0
        assert summary["fields"]["forward_out_rate"]["avg"] is None
    finally:
        store.close()


def test_file_statistics_use_same_raw_window_and_measured_fields(tmp_path):
    path = tmp_path / "synthetic-statistics.sqlite3"
    store = HistoryStore(path)
    try:
        for ts, value in ((100, 1.0), (105, None), (110, 3.0), (200, 999.0)):
            store.add(Sample(ts=ts, cpu=value, memory=2048, processes=999))
        expected = store.statistics(hours=1, now=110)
        actual = statistics_from_file(path, hours=1, now=110)
        assert actual == expected
        assert actual["samples"] == 3
        assert actual["fields"]["cpu"]["latest"] == 3.0
        assert actual["fields"]["cpu"]["measured_samples"] == 2
        assert actual["fields"]["cpu"]["p95"] == 3.0
    finally:
        store.close()
