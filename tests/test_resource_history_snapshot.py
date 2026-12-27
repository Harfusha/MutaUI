"""Only synthetic local SQLite fixtures; no Mutagen daemon or user history."""

import ast
import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from mutaui.services import monitoring


def test_chart_and_summary_share_wal_snapshot(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    writer = monitoring.HistoryStore(path)
    try:
        assert writer.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        writer.add(monitoring.Sample(ts=900, cpu=2, memory=10, read_rate=None))
        writer.add(monitoring.Sample(ts=1000, cpu=4, memory=20, read_rate=0))
        expected_points = monitoring.query_metrics_from_file(path, 1, 120, now=1000)
        expected_summary = monitoring.statistics_from_file(path, 1, now=1000)
        original_query = monitoring._query_metrics_from_connection
        original_connect = sqlite3.connect
        calls, sql = [], []

        def observe_connect(*args, **kwargs):
            calls.append((args, kwargs))
            connection = original_connect(*args, **kwargs)
            connection.set_trace_callback(sql.append)
            return connection

        def commit_between_projections(connection, hours, max_points, now):
            assert connection.in_transaction
            points = original_query(connection, hours, max_points, now)
            # The independent WAL writer commits while the first read is still open.
            writer.add(monitoring.Sample(ts=1000, cpu=999, memory=90, read_rate=44))
            writer.add(monitoring.Sample(ts=990, cpu=77, memory=80, read_rate=33))
            writer.db.execute("DELETE FROM metrics WHERE ts=900")
            writer.db.commit()
            return points

        with patch.object(monitoring.sqlite3, "connect", observe_connect), patch.object(
            monitoring, "_query_metrics_from_connection", commit_between_projections
        ):
            points, summary = monitoring.resource_history_from_file(path, 1, 120, now=1000)

        assert points == expected_points
        assert summary == expected_summary
        assert len(calls) == 1
        assert "mode=ro" in calls[0][0][0]
        assert sql[0] == "BEGIN"
        assert len([statement for statement in sql if statement.lstrip().startswith("SELECT")]) == 2
        # The old independent second connection would now return different samples.
        later_summary = monitoring.statistics_from_file(path, 1, now=1000)
        assert later_summary != expected_summary
        assert later_summary["fields"]["cpu"]["latest"] == 999
        assert summary["fields"]["cpu"]["latest"] == 4
        assert summary["fields"]["read_rate"]["latest"] == 0
    finally:
        writer.close()


def test_single_time_bound_and_public_projection_parity(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    writer = monitoring.HistoryStore(path)
    try:
        for sample in (
            monitoring.Sample(ts=939, cpu=9),
            monitoring.Sample(ts=940, cpu=1, memory=None),
            monitoring.Sample(ts=980, cpu=0, memory=5),
            monitoring.Sample(ts=1000, cpu=None, memory=7),
            monitoring.Sample(ts=1001, cpu=999, memory=999),
        ):
            writer.add(sample)
        bounds = (1 / 60, 10)
        expected = (
            monitoring.query_metrics_from_file(path, *bounds, now=1000),
            monitoring.statistics_from_file(path, bounds[0], now=1000),
        )
        clock_reads = []

        def clock():
            clock_reads.append(True)
            return 1000 if len(clock_reads) == 1 else 1001

        with patch.object(monitoring.time, "time", clock):
            assert monitoring.resource_history_from_file(path, *bounds) == expected
        assert len(clock_reads) == 1
        clock_reads.clear()
        with patch.object(monitoring.time, "time", clock):
            assert monitoring.resource_history_from_file(path, *bounds, now=1000) == expected
        assert clock_reads == []
        points, summary = expected
        assert summary["samples"] == 3
        assert summary["fields"]["cpu"]["latest"] is None
        assert summary["fields"]["cpu"]["min"] == 0
        assert summary["fields"]["memory"]["latest"] == 7
        assert all(point["ts"] <= 1000 for point in points)
    finally:
        writer.close()


def test_empty_and_read_only_missing_path(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    writer = monitoring.HistoryStore(path)
    try:
        points, summary = monitoring.resource_history_from_file(path, now=1000)
        assert points == []
        assert summary["samples"] == 0
        assert summary == monitoring.statistics_from_file(path, now=1000)
    finally:
        writer.close()
    missing = tmp_path / "missing.sqlite3"
    try:
        monitoring.resource_history_from_file(missing, now=1000)
    except sqlite3.Error:
        pass
    else:
        raise AssertionError("read-only resource history created a missing DB")
    assert not missing.exists()


def _mcp_resource_tool(tmp_path, call_log):
    """Execute the actual registered function body without starting MCP or Mutagen."""
    source = Path(__file__).resolve().parents[1] / "src/mutaui/mcp_server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "get_resource_history"
    )
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])

    async def to_thread(fn, *args):
        call_log.append((fn.__name__, args))
        return fn(*args)

    scope = {
        "Context": object,
        "Any": Any,
        "settings_path": lambda: tmp_path / "settings.json",
        "ClientCapabilities": lambda **kwargs: kwargs,
        "ElicitationCapability": object,
        "_ActionConsent": object,
        "sqlite3": sqlite3,
        "asyncio": SimpleNamespace(to_thread=to_thread, gather=asyncio.gather),
        "resource_history_from_file": getattr(monitoring, "resource_history_from_file", None),
        "query_metrics_from_file": monitoring.query_metrics_from_file,
        "statistics_from_file": monitoring.statistics_from_file,
    }
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), scope)
    return scope["get_resource_history"]


def test_mcp_route_one_coherent_read_after_approval(tmp_path):
    path = tmp_path / "metrics.sqlite3"
    writer = monitoring.HistoryStore(path)
    try:
        import time

        writer.add(monitoring.Sample(ts=time.time() - 3, cpu=7, memory=8))
        calls, prompts = [], []
        tool = _mcp_resource_tool(tmp_path, calls)

        class Context:
            session = SimpleNamespace(check_client_capability=lambda required: True)

            async def elicit(self, prompt, schema):
                prompts.append(prompt)
                return SimpleNamespace(action="accept", data=SimpleNamespace(approve=True))

        result = asyncio.run(tool(Context(), 1, 120))
        assert result["status"] == "ok"
        assert len(prompts) == 1
        assert [name for name, _ in calls] == ["resource_history_from_file"]
        assert calls[0][1] == (path, 1, 120)
        assert result["summary"]["samples"] == 1
        assert result["points"][0]["cpu"] == 7
        assert result["returned_points"] == len(result["points"])
        assert result["source"] == "persisted MutaUI monitoring samples; not a live process query"
        calls.clear()

        class Decline(Context):
            async def elicit(self, prompt, schema):
                return SimpleNamespace(action="decline", data=None)

        result = asyncio.run(tool(Decline(), 1, 120))
        assert result["status"] == "cancelled"
        assert calls == []
        result = asyncio.run(tool(Context(), 49, 120))
        assert result["status"] == "rejected"
        assert calls == []
    finally:
        writer.close()
