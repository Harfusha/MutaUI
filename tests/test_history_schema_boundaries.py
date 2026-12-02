"""Real SQLite failure cases preserve measurements and the original schema generation."""

import sqlite3

import pytest

from mutaui.services import monitoring


@pytest.fixture
def history_path(tmp_path):
    path = tmp_path / "history.sqlite3"
    store = monitoring.HistoryStore(path)
    try:
        store.add(monitoring.Sample(ts=1000, cpu=42, memory=128))
        store.add_event("retained event", now=1000)
    finally:
        store.close()
    return path


@pytest.mark.parametrize("version", [-1, monitoring.HISTORY_SCHEMA_VERSION + 1])
def test_unsupported_history_generation_remains_unchanged(history_path, version):
    connection = sqlite3.connect(history_path)
    try:
        connection.execute(f"PRAGMA user_version={version}")
        connection.commit()
    finally:
        connection.close()
    before = history_path.read_bytes()

    with pytest.raises(sqlite3.DatabaseError, match="invalid|newer than supported"):
        monitoring.migrate_history_database(history_path)

    assert history_path.read_bytes() == before


@pytest.mark.parametrize("table", ["metrics", "events", "remote_metrics"])
def test_current_history_version_does_not_mask_missing_tables(history_path, table):
    connection = sqlite3.connect(history_path)
    try:
        connection.execute(f"DROP TABLE {table}")
        connection.commit()
    finally:
        connection.close()
    before = history_path.read_bytes()

    with pytest.raises(sqlite3.DatabaseError, match="incomplete"):
        monitoring.migrate_history_database(history_path)

    assert history_path.read_bytes() == before


@pytest.mark.parametrize("index", ["idx_events_ts", "idx_remote_ts"])
def test_missing_history_index_is_reported_without_rewriting_current_schema(history_path, index):
    connection = sqlite3.connect(history_path)
    try:
        connection.execute(f"DROP INDEX {index}")
        connection.commit()
    finally:
        connection.close()
    before = history_path.read_bytes()

    with pytest.raises(sqlite3.DatabaseError, match="missing indexes"):
        monitoring.migrate_history_database(history_path)

    assert history_path.read_bytes() == before


def test_failed_migration_rolls_back_version_and_preserves_existing_measurements(history_path):
    connection = sqlite3.connect(history_path)
    try:
        connection.execute("ALTER TABLE metrics DROP COLUMN cpu")
        connection.execute("PRAGMA user_version=4")
        connection.commit()

        with pytest.raises(sqlite3.DatabaseError, match="incomplete: metrics"):
            monitoring._migrate_history_schema(connection)

        assert not connection.in_transaction
        assert connection.execute("PRAGMA user_version").fetchone() == (4,)
        assert connection.execute("SELECT ts, memory FROM metrics").fetchall() == [(1000, 128)]
        assert connection.execute("SELECT message FROM events").fetchall() == [("retained event",)]
        # After the operator repairs the known missing column, the same connection can retry.
        connection.execute("ALTER TABLE metrics ADD COLUMN cpu REAL")
        connection.commit()
        monitoring._migrate_history_schema(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (
            monitoring.HISTORY_SCHEMA_VERSION,
        )
    finally:
        connection.close()


@pytest.mark.parametrize("operation", ["export", "statistics", "query"])
def test_file_worker_cannot_open_a_different_in_memory_database(tmp_path, operation):
    target = tmp_path / "previous.csv"
    target.write_bytes(b"previous successful export")
    with pytest.raises(ValueError, match="[Ii]n.memory"):
        if operation == "export":
            monitoring.export_metrics_csv_from_file(":memory:", target)
        elif operation == "statistics":
            monitoring.statistics_from_file(":memory:")
        else:
            monitoring.query_metrics_from_file(":memory:")
    assert target.read_bytes() == b"previous successful export"
    assert list(tmp_path.iterdir()) == [target]
