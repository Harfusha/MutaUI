"""Synthetic event history only; exercises the registered MCP read function without a server."""

import ast
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mutaui.services.insights import session_log_report


def create_history(tmp_path):
    path = tmp_path / "metrics.sqlite3"
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, ts REAL, severity TEXT, message TEXT)")
    db.executemany("INSERT INTO events VALUES(?,?,?,?)", [
        (1, 1000, "info", "synthetic-old"),
        (2, 1001, "warning", "synthetic-review"),
        (3, 1002, "other", "x" * 4500),
    ])
    db.commit()
    return path, db


def actual_tool(tmp_path, *, after_rows=None, fail_count=False):
    """Use a real SQLite connection proxy to trace queries and inject a separate WAL writer."""
    source = Path(__file__).resolve().parents[1] / "src/mutaui/mcp_server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "get_event_history"
    )
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])
    queries, opened, closed = [], [], []

    class Cursor:
        def __init__(self, cursor, trigger):
            self.cursor = cursor
            self.trigger = trigger

        def fetchall(self):
            result = self.cursor.fetchall()
            if self.trigger and after_rows:
                after_rows()
            return result

        def fetchone(self):
            return self.cursor.fetchone()

    class Connection:
        def __init__(self, db):
            self.db = db

        def execute(self, query, parameters=()):
            queries.append(query)
            if fail_count and query.startswith("SELECT COUNT"):
                raise sqlite3.OperationalError("synthetic read failure")
            cursor = self.db.execute(query, parameters)
            return Cursor(cursor, query.startswith("SELECT ts,"))

        def close(self):
            closed.append(True)
            self.db.close()

        def __enter__(self):
            self.db.__enter__()
            return self

        def __exit__(self, *args):
            return self.db.__exit__(*args)

    def connect(database, **kwargs):
        opened.append((database, kwargs))
        return Connection(sqlite3.connect(database, **kwargs))

    scope = {
        "Any": Any,
        "settings_path": lambda: tmp_path / "settings.json",
        "sqlite3": SimpleNamespace(connect=connect, Error=sqlite3.Error),
        "session_log_report": session_log_report,
    }
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), scope)
    return scope["get_event_history"], queries, opened, closed


def test_default_does_not_fetch_message_and_count_uses_same_wal_snapshot(tmp_path):
    _, writer = create_history(tmp_path)
    try:
        def change():
            writer.execute("DELETE FROM events")
            writer.execute("INSERT INTO events VALUES(4,1003,'info','synthetic-new')")
            writer.commit()

        tool, queries, opened, closed = actual_tool(tmp_path, after_rows=change)
        result = tool(limit=2)
        assert result["status"] == "ok"
        assert result["schema"] == "mutagen-control-session-logs-v1"
        assert result["event_count"] == 3
        assert result["returned_event_count"] == 2
        assert result["event_count_capped"] is True
        assert result["events"] == [
            {"timestamp_unix": 1001.0, "severity": "warning"},
            {"timestamp_unix": 1002.0, "severity": "unknown"},
        ]
        assert queries == [
            "PRAGMA query_only=ON", "BEGIN",
            "SELECT ts, severity FROM events ORDER BY id DESC LIMIT ?",
            "SELECT COUNT(*) FROM events",
        ]
        assert len(opened) == 1 and "mode=ro" in opened[0][0]
        assert closed == [True]
        assert writer.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        latest, *_ = actual_tool(tmp_path)
        assert latest()["event_count"] == 1
    finally:
        writer.close()


def test_explicit_messages_preserve_bounded_existing_projection(tmp_path):
    _, writer = create_history(tmp_path)
    try:
        tool, queries, _, closed = actual_tool(tmp_path)
        result = tool(limit=2, include_messages=True)
        assert result["event_count"] == 3 and result["returned_event_count"] == 2
        assert result["events"] == [
            {"timestamp_unix": 1001.0, "severity": "warning", "message": "synthetic-review"},
            {"timestamp_unix": 1002.0, "severity": "unknown", "message": "x" * 4000},
        ]
        assert queries[2] == "SELECT ts, severity, message FROM events ORDER BY id DESC LIMIT ?"
        assert closed == [True]
        tool, *_ = actual_tool(tmp_path)
        assert tool(limit=0)["returned_event_count"] == 1
        assert tool(limit=5000)["returned_event_count"] == 3
    finally:
        writer.close()


def test_read_failure_closes_connection_and_missing_history_does_not_open(tmp_path):
    tool, queries, opened, closed = actual_tool(tmp_path)
    assert tool() == {"status": "empty", "events": [], "event_count": 0}
    assert queries == opened == closed == []
    _, writer = create_history(tmp_path)
    try:
        broken, queries, opened, closed = actual_tool(tmp_path, fail_count=True)
        result = broken()
        assert result["status"] == "unavailable"
        assert "synthetic read failure" in result["message"]
        assert len(opened) == 1 and closed == [True]
        writer.execute("DELETE FROM events")
        writer.commit()
        empty, _, _, closed = actual_tool(tmp_path)
        result = empty()
        assert result["status"] == "ok" and result["event_count"] == 0
        assert result["events"] == [] and result["returned_event_count"] == 0
        assert closed == [True]
    finally:
        writer.close()
