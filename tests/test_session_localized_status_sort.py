"""Session status ordering follows the displayed language, not raw CLI text."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPersistentModelIndex, Qt
from PySide6.QtWidgets import QApplication

from mutaui.ui.widgets.session_table import SessionTableModel


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _sessions():
    return [
        {"identifier": "watching", "name": "Zulu", "status": "Watching"},
        {"identifier": "error", "name": "Alpha", "lastError": "synthetic"},
        {"identifier": "paused", "name": "Bravo", "paused": True},
    ]


def _ids(model):
    return [
        model.data(model.index(row, 0), Qt.ItemDataRole.UserRole)
        for row in range(model.rowCount())
    ]


def _status_keys(model):
    displayed = [
        model.data(model.index(row, 1), Qt.ItemDataRole.DisplayRole)
        for row in range(model.rowCount())
    ]
    role_keys = [
        model.data(model.index(row, 1), Qt.ItemDataRole.UserRole + 1)
        for row in range(model.rowCount())
    ]
    assert role_keys == [value.casefold() for value in displayed]
    return role_keys


@pytest.mark.parametrize("dashboard", [False, True])
def test_status_sort_matches_czech_display_and_refresh(qapp, dashboard):
    headers = ("Name", "Status", "Source", "Target") if dashboard else (
        "Name", "Status", "Source", "Target", "Problems"
    )
    model = SessionTableModel(headers, "sync", dashboard=dashboard)
    model.set_ui_language("cs")
    model.set_sessions(_sessions())
    model.sort(1, Qt.SortOrder.AscendingOrder)
    assert _ids(model) == ["paused", "watching", "error"]
    assert _status_keys(model) == sorted(_status_keys(model))
    model.set_sessions(list(reversed(_sessions())))
    assert _ids(model) == ["paused", "watching", "error"]
    model.sort(1, Qt.SortOrder.DescendingOrder)
    assert _ids(model) == ["error", "watching", "paused"]
    assert _status_keys(model) == sorted(_status_keys(model), reverse=True)


def test_forward_status_sort_uses_localized_labels(qapp):
    model = SessionTableModel(
        ("Name", "Status", "Source", "Destination", "Connections"), "forward"
    )
    model.set_ui_language("cs")
    model.set_sessions(
        [
            {"identifier": "active", "status": "Forwarding", "openConnections": 2},
            {"identifier": "error", "lastError": "synthetic", "openConnections": 1},
            {"identifier": "paused", "paused": True, "openConnections": 0},
        ]
    )
    model.sort(1, Qt.SortOrder.AscendingOrder)
    assert _ids(model) == ["paused", "active", "error"]
    assert _status_keys(model) == sorted(_status_keys(model))


def test_language_switch_resorts_active_status_and_keeps_persistent_identity(qapp):
    model = SessionTableModel(("Name", "Status", "A", "B", "Problems"), "sync")
    model.set_ui_language("en")
    model.set_sessions(_sessions())
    model.sort(1, Qt.SortOrder.AscendingOrder)
    assert _ids(model) == ["error", "paused", "watching"]
    saved = QPersistentModelIndex(model.index(model.row_for_identifier("error"), 1))
    layout_changes = []
    model.layoutChanged.connect(lambda *_args: layout_changes.append(True))
    model.set_ui_language("cs")
    assert _ids(model) == ["paused", "watching", "error"]
    assert saved.isValid() and saved.row() == 2 and saved.column() == 1
    assert saved.data() == "Vyžaduje pozornost"
    assert layout_changes == [True]
    model.set_ui_language("cs")
    assert layout_changes == [True]
    model.set_sessions(_sessions())
    assert _ids(model) == ["paused", "watching", "error"]
    assert saved.isValid() and saved.row() == 2
    model.sort(1, Qt.SortOrder.DescendingOrder)
    model.set_ui_language("en")
    assert _ids(model) == ["watching", "paused", "error"]


def test_language_change_does_not_resort_numeric_or_name_columns(qapp):
    model = SessionTableModel(("Name", "Status", "Source", "Destination", "Connections"), "forward")
    sessions = [
        {"identifier": "ten", "name": "Bravo", "status": "forwarding", "openConnections": 10},
        {"identifier": "one", "name": "Zulu", "status": "forwarding", "openConnections": 1},
        {"identifier": "two", "name": "Alpha", "status": "forwarding", "openConnections": 2},
    ]
    model.set_ui_language("en")
    model.set_sessions(sessions)
    model.sort(4, Qt.SortOrder.AscendingOrder)
    assert _ids(model) == ["one", "two", "ten"]
    events = []
    model.layoutChanged.connect(lambda *_args: events.append(True))
    model.set_ui_language("cs")
    assert _ids(model) == ["one", "two", "ten"] and events == []
    model.sort(0, Qt.SortOrder.AscendingOrder)
    assert _ids(model) == ["two", "ten", "one"]
    events.clear()
    model.set_ui_language("en")
    assert _ids(model) == ["two", "ten", "one"] and events == []
