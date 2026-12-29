"""Filtering reuses that pass's exact visible rows for table height."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QApplication, QTableView

from mutaui.ui.controllers.session_table_controller import SessionTableMixin


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


class _Label:
    def __init__(self):
        self.props = {}
        self.value = ""
        self.visible = False

    def setProperty(self, key, value):
        self.props[key] = value

    def property(self, key):
        return self.props.get(key)

    def setText(self, text):
        self.value = text

    def text(self):
        return self.value

    def setVisible(self, visible):
        self.visible = visible

    def isVisible(self):
        return self.visible


class _Table:
    def __init__(self, total, matches, *, selected=None, heights=None):
        self.total = total
        self.entries = [
            (str(row), "needle" if row in matches else "other", "active", frozenset())
            for row in range(total)
        ]
        self.hidden = set()
        self.hidden_checks = 0
        self.hidden_writes = 0
        self.height_reads = 0
        self.selected = selected
        self.cleared = 0
        self.visible = True
        self.height = None
        self.heights = heights or {}
        self.height_order = []

    def model(self):
        return self

    def rowCount(self):
        return self.total

    def filter_entries(self):
        return self.entries

    def setUpdatesEnabled(self, _enabled):
        pass

    def isRowHidden(self, row):
        self.hidden_checks += 1
        return row in self.hidden

    def setRowHidden(self, row, hidden):
        self.hidden_writes += 1
        if hidden:
            self.hidden.add(row)
        else:
            self.hidden.discard(row)

    def currentIndex(self):
        row = self.selected
        return SimpleNamespace(
            isValid=lambda: row is not None,
            row=lambda: row,
            model=self.model,
            siblingAtColumn=lambda column: SimpleNamespace(
                data=lambda role: self.entries[row][0]
                if column == 0 and role == Qt.ItemDataRole.UserRole else None
            ),
        )

    def row_for_identifier(self, identifier):
        return next((i for i, entry in enumerate(self.entries) if entry[0] == identifier), None)

    def selectionModel(self):
        return SimpleNamespace(clear=self.clear, isSelected=lambda index: index.row() == self.selected)

    def clear(self):
        self.selected = None
        self.cleared += 1

    def rowHeight(self, row):
        assert row not in self.hidden
        self.height_reads += 1
        self.height_order.append(row)
        return self.heights.get(row, 40)

    def horizontalHeader(self):
        return SimpleNamespace(
            height=lambda: 30, sizeHint=lambda: SimpleNamespace(height=lambda: 28)
        )

    def horizontalScrollBar(self):
        return SimpleNamespace(sizeHint=lambda: SimpleNamespace(height=lambda: 16))

    def horizontalScrollBarPolicy(self):
        return Qt.ScrollBarPolicy.ScrollBarAsNeeded

    def frameWidth(self):
        return 1

    def setFixedHeight(self, height):
        self.height = height

    def setVisible(self, visible):
        self.visible = visible


def _holder(table, *, query="needle"):
    return SimpleNamespace(
        sync_table=table,
        sync_search=SimpleNamespace(text=lambda: query),
        sync_state_filter=SimpleNamespace(currentIndex=lambda: 0),
        sync_favorites_only=SimpleNamespace(isChecked=lambda: False),
        sync_server_filter=SimpleNamespace(currentData=lambda: "__all__"),
        favorites={"sync": set()},
        sync_filter_feedback=_Label(),
        sync_clear_filters=_Label(),
        sync_selection_hint=_Label(),
        fit_table_to_rows=SessionTableMixin.fit_table_to_rows,
    )


@pytest.mark.parametrize(
    ("matches", "height", "height_reads"),
    [
        (set(), 112, 0),
        ({9997, 9999}, 132, 2),
        (set(range(10000)), 520, 13),
    ],
)
def test_filter_height_never_rescans_hidden_rows(monkeypatch, matches, height, height_reads):
    from mutaui.ui.controllers import session_table_controller as controller
    monkeypatch.setattr(controller, "announce_accessible_message", lambda *_args: None)
    table = _Table(10000, matches)
    holder = _holder(table)
    SessionTableMixin.filter_table(holder, "sync")
    assert table.hidden == set(range(10000)) - matches
    assert table.hidden_checks == 10000
    assert table.hidden_writes == 10000 - len(matches)
    assert table.height == height and table.height_reads == height_reads
    assert table.visible == bool(matches)
    assert holder.sync_clear_filters.visible
    assert holder.sync_filter_feedback.visible


def test_filter_height_uses_new_visibility_and_preserves_selection(monkeypatch):
    from mutaui.ui.controllers import session_table_controller as controller
    monkeypatch.setattr(controller, "announce_accessible_message", lambda *_args: None)
    table = _Table(12, {10, 11}, selected=0, heights={10: 75, 11: 90})
    holder = _holder(table)
    SessionTableMixin.filter_table(holder, "sync")
    assert table.hidden_checks == 13  # one selection visibility check remains
    assert table.cleared == 1 and table.selected is None
    assert table.height_order == [10, 11] and table.height == 217
    table.selected = 10
    table.entries = [
        (str(row), "needle" if row in {1, 10} else "other", "active", frozenset())
        for row in range(12)
    ]
    table.hidden_checks = 0
    table.height_order.clear()
    SessionTableMixin.filter_table(holder, "sync")
    assert table.hidden_checks == 14  # 12 rows, current row, selection hint
    assert not holder.sync_selection_hint.visible
    assert table.cleared == 1 and table.selected == 10
    assert table.height_order == [1, 10] and table.height == 167


def test_real_qt_height_matches_default_scan_with_varied_rows(qapp):
    table = QTableView()
    model = QStandardItemModel(12, 1)
    table.setModel(model)
    try:
        table.setRowHeight(3, 73)
        table.setRowHeight(10, 91)
        visible = [3, 10]
        for row in range(12):
            table.setRowHidden(row, row not in visible)
        SessionTableMixin.fit_table_to_rows(table)
        expected_height = table.height()
        SessionTableMixin.fit_table_to_rows(table, visible_row_indices=visible)
        assert table.height() == expected_height
        for row in visible:
            table.setRowHidden(row, True)
        SessionTableMixin.fit_table_to_rows(table)
        expected_height = table.height()
        SessionTableMixin.fit_table_to_rows(table, visible_row_indices=[])
        assert table.height() == expected_height
    finally:
        table.close()
