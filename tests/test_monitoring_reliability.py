"""Regression tests for real thread ownership and persistence failure boundaries."""

import csv
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from mutaui.services import async_recorder
from mutaui.services.async_recorder import AsyncRecorder
from mutaui.services.monitoring import (
    HistoryStore,
    Sample,
    export_metrics_csv_from_file,
    write_metrics_csv,
)


def test_worker_exports_committed_history_without_sharing_gui_connection(tmp_path):
    source, target = tmp_path / "history.sqlite3", tmp_path / "metrics.csv"
    store = HistoryStore(source)
    try:
        store.add(Sample(ts=1000, cpu=42, active_sessions=None))
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(export_metrics_csv_from_file, source, target, now=1001).result()
        with target.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 1
        assert rows[0]["cpu"] == "42.0"
        assert rows[0]["active_sessions"] == ""
    finally:
        store.close()


def test_export_failure_preserves_previous_file_and_cleans_temporary(tmp_path):
    target = tmp_path / "metrics.csv"
    target.write_bytes(b"previous successful export")

    def broken_rows():
        yield (1000, 1)
        raise sqlite3.DatabaseError("read interrupted")

    with pytest.raises(sqlite3.DatabaseError, match="read interrupted"):
        write_metrics_csv(target, broken_rows())
    assert target.read_bytes() == b"previous successful export"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_export_cannot_replace_its_live_database(tmp_path, suffix):
    source = tmp_path / "history.sqlite3"
    store = HistoryStore(source)
    try:
        with pytest.raises(ValueError, match="overwrite the history"):
            export_metrics_csv_from_file(source, str(source) + suffix)
        store.add(Sample(ts=1000, cpu=1))
        assert store.db.execute("SELECT cpu FROM metrics").fetchone() == (1,)
    finally:
        store.close()


def test_writer_startup_failure_rejects_later_work_and_completes_clear(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def fail_open(*_args, **_kwargs):
        entered.set()
        assert release.wait(2)
        raise OSError("read-only volume")

    monkeypatch.setattr(async_recorder, "HistoryStore", fail_open)
    recorder = AsyncRecorder(tmp_path / "history.db")
    assert entered.wait(1)
    assert recorder.clear_events() is None
    release.set()
    recorder._thread.join(2)
    assert not recorder._thread.is_alive()
    assert recorder.take_completed_clear_result() is False
    assert not recorder.add_event("cannot be saved")
    assert recorder.clear_events() is False
    assert not recorder._queue
    assert recorder.close()


def test_retention_failure_does_not_count_committed_batch_as_failed(tmp_path, monkeypatch):
    source = tmp_path / "history.db"
    real_store = HistoryStore
    pruned = threading.Event()

    class RetentionFailure(real_store):
        def prune(self, now=None):
            pruned.set()
            raise sqlite3.OperationalError("retention busy")

    monkeypatch.setattr(async_recorder, "HistoryStore", RetentionFailure)
    # Advance the writer's retention clock without changing threading's real clock.
    ticks = iter((0.0, 601.0))
    monkeypatch.setattr(
        async_recorder,
        "time",
        SimpleNamespace(monotonic=lambda: next(ticks, 601.0), time=async_recorder.time.time),
    )
    recorder = AsyncRecorder(source, flush_seconds=0.01)
    assert recorder.add_event("committed before maintenance")
    assert recorder.close()
    assert pruned.is_set()
    assert "retention busy" in recorder.last_error
    assert recorder.failed == 0
    store = real_store(source)
    try:
        assert [row[2] for row in store.events()] == ["committed before maintenance"]
    finally:
        store.close()


def test_csv_publication_callback_preserves_previous_complete_file(tmp_path):
    target = tmp_path / "metrics.csv"
    target.write_bytes(b"previous")
    checked = []

    def refuse():
        checked.append(True)
        assert target.read_bytes() == b"previous"
        assert any(p.name.startswith(".metrics.csv.") for p in tmp_path.iterdir())
        raise ValueError("synthetic destination review changed")

    with pytest.raises(ValueError, match="destination review changed"):
        write_metrics_csv(target, [(1000, 1)], before_publish=refuse)
    assert checked == [True]
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_file_csv_passes_existing_read_only_snapshot_through_publication_review(tmp_path):
    source, target = tmp_path / "history.sqlite3", tmp_path / "metrics.csv"
    store = HistoryStore(source)
    checked = []
    try:
        store.add(Sample(ts=1000, cpu=42))
        def review():
            checked.append(True)
            assert not target.exists()
        export_metrics_csv_from_file(source, target, now=1001, before_publish=review)
        assert checked == [True]
        with target.open(encoding="utf-8-sig", newline="") as stream:
            assert list(csv.DictReader(stream))[0]["cpu"] == "42.0"
    finally:
        store.close()
