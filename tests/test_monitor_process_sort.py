"""Process table sorting uses real metrics, not their displayed units."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidget

from mutaui.adapters.mutagen_client import human_bytes
from mutaui.ui.controllers.monitoring_controller import MonitoringMixin


def _sample():
    return [
        {
            "pid": 9,
            "name": "Zulu",
            "cpu": 9.0,
            "memory": 900 * 1024,
            "read_rate": 1024**2,
            "write_rate": 900,
        },
        {
            "pid": 100,
            "name": "Alpha",
            "cpu": 100.0,
            "memory": 1024**2,
            "read_rate": 900 * 1024,
            "write_rate": 10 * 1024,
        },
        {
            "pid": 20,
            "name": "Bravo",
            "cpu": 20.0,
            "memory": 10 * 1024**2,
            "read_rate": 9 * 1024**2,
            "write_rate": 1024,
        },
    ]


@pytest.fixture
def view():
    app = QApplication.instance() or QApplication([])
    table = QTableWidget(0, 6)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    holder = SimpleNamespace(process_table=table, fit_table_to_rows=lambda _table: None)
    yield holder
    table.close()
    assert app is not None


def _fill(view, rows):
    MonitoringMixin.fill_processes(view, rows)


def _pids(table):
    return [table.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(table.rowCount())]


@pytest.mark.parametrize(
    ("column", "ascending"),
    [
        (0, [9, 20, 100]),
        (1, [100, 20, 9]),
        (2, [9, 20, 100]),
        (3, [9, 100, 20]),
        (4, [100, 9, 20]),
        (5, [9, 20, 100]),
    ],
)
def test_process_metric_sort_both_directions(view, column, ascending):
    table = view.process_table
    rows = _sample()
    _fill(view, rows)
    table.sortItems(column, Qt.SortOrder.AscendingOrder)
    assert _pids(table) == ascending
    table.sortItems(column, Qt.SortOrder.DescendingOrder)
    assert _pids(table) == list(reversed(ascending))
    by_pid = {row["pid"]: row for row in rows}
    for index, pid in enumerate(_pids(table)):
        proc = by_pid[pid]
        assert [table.item(index, col).text() for col in range(6)] == [
            str(pid),
            proc["name"],
            f"{proc['cpu']:.1f} %",
            human_bytes(proc["memory"]),
            human_bytes(proc["read_rate"]) + "/s",
            human_bytes(proc["write_rate"]) + "/s",
        ]


def test_process_sort_key_refreshes_even_when_rounded_text_does_not_change(view):
    table = view.process_table
    a, b, _c = _sample()
    a["cpu"], b["cpu"] = 9.01, 9.02
    _fill(view, [a, b])
    table.sortItems(2, Qt.SortOrder.AscendingOrder)
    assert _pids(table) == [9, 100]
    assert table.item(0, 2).text() == table.item(1, 2).text() == "9.0 %"
    original_items = [table.item(row, 2) for row in range(2)]
    a["cpu"], b["cpu"] = 9.03, 9.02
    _fill(view, [a, b])
    assert _pids(table) == [100, 9]
    assert all(
        any(table.item(row, 2) is original for original in original_items)
        for row in range(2)
    )


def test_process_refresh_keeps_selected_pid_not_reused_row(view):
    table = view.process_table
    rows = _sample()
    _fill(view, rows)
    table.sortItems(2, Qt.SortOrder.DescendingOrder)
    table.selectRow(_pids(table).index(20))
    # Reordering input while the table is sorted previously rewrote the highlighted row.
    changed = [dict(rows[0], cpu=80.0), dict(rows[1], cpu=3.0), dict(rows[2], cpu=40.0)]
    _fill(view, [changed[2], changed[0], changed[1]])
    selected = table.selectionModel().selectedRows(0)
    assert len(selected) == 1
    assert _pids(table)[selected[0].row()] == 20
    _fill(view, changed[:2])
    assert table.selectionModel().selectedRows(0) == []
    _fill(view, [])
    assert table.rowCount() == 0


def test_unknown_cpu_and_memory_are_not_sorted_or_rendered_as_measured_zero(view):
    table = view.process_table
    a, b, _c = _sample()
    a["cpu"], a["memory"] = None, None
    b["cpu"], b["memory"] = 0.0, 0
    _fill(view, [a, b])
    for column, zero_text in ((2, "0.0 %"), (3, "0 B")):
        table.sortItems(column, Qt.SortOrder.AscendingOrder)
        assert _pids(table) == [100, 9]
        assert table.item(0, column).text() == zero_text
        assert table.item(1, column).text() == "—"
        assert table.item(0, column).data(Qt.ItemDataRole.UserRole) == 0
        assert table.item(1, column).data(Qt.ItemDataRole.UserRole) is None
