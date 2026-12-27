"""Session model keeps row identity and rendering data through large snapshots."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QItemSelectionModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem, QTableView, QTableWidget

from app import MainWindow
from mutaui.ui.preferences import theme_color
from mutaui.ui.widgets.session_table import BLUE, SessionStatusDelegate, SessionTableModel


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_forward_status_width_includes_badge_margins(qapp):
    table = QTableView()
    model = SessionTableModel(["Name", "Status", "Source", "Destination", "Connection"], "forward")
    model.set_sessions([{"identifier": "fwrd_fixture", "status": "forwarding"}])
    table.setModel(model)
    delegate = SessionStatusDelegate(table)
    table.setItemDelegateForColumn(1, delegate)
    option = QStyleOptionViewItem()
    option.initFrom(table)
    index = model.index(0, 1)
    delegate.initStyleOption(option, index)

    assert option.text == "forwarding"
    assert table.sizeHintForColumn(1) >= option.fontMetrics.horizontalAdvance(option.text) + 33


def test_session_model_handles_reviewed_snapshot_sizes(qapp):
    model = SessionTableModel(["NAME", "STATUS", "ALPHA", "BETA", "CONFLICTS"], "sync")
    for count in (10, 100, 500, 1000):
        sessions = [
            {
                "identifier": f"session-{index}",
                "name": f"Project {index}",
                "status": 6,
                "alpha": {"path": f"C:/alpha/{index}"},
                "beta": {"path": f"C:/beta/{index}"},
            }
            for index in range(count)
        ]
        model.set_sessions(sessions)

        assert model.rowCount() == count
        assert model.index(count - 1, 0).data(Qt.ItemDataRole.UserRole) == f"session-{count - 1}"
        assert model.index(count - 1, 0).data() == f"Project {count - 1}"


def test_session_model_sort_retains_stable_identifiers(qapp):
    model = SessionTableModel(["NAME", "STATUS", "ALPHA", "BETA", "CONFLICTS"], "sync")
    model.set_sessions(
        [
            {"identifier": "b", "name": "Beta", "status": 6},
            {"identifier": "a", "name": "Alpha", "status": 6},
        ]
    )

    model.sort(0, Qt.SortOrder.AscendingOrder)

    assert model.index(0, 0).data(Qt.ItemDataRole.UserRole) == "a"
    assert model.row_for_identifier("b") == 1


def test_session_model_exposes_full_cell_values_to_tooltips_and_accessibility(qapp):
    model = SessionTableModel(["NAME", "STATUS", "ALPHA", "BETA", "CONFLICTS"], "sync")
    model.set_sessions(
        [
            {
                "identifier": "session-long",
                "name": "A deliberately long session name that must remain available",
                "status": 6,
                "alpha": {"path": "C:/a/very/long/source/path/that/is/clipped/in/the/table"},
                "beta": {"path": "user@example.test:/a/very/long/destination/path"},
            }
        ]
    )

    for column in (0, 2, 3):
        index = model.index(0, column)
        full_value = model.data(index, Qt.ItemDataRole.DisplayRole)
        assert model.data(index, Qt.ItemDataRole.ToolTipRole) == full_value
        assert model.data(index, Qt.ItemDataRole.AccessibleTextRole) == full_value


def test_session_table_height_stays_bounded_for_large_snapshots(qapp):
    table = QTableWidget(1000, 1)
    table.setHorizontalHeaderLabels(["NAME"])

    MainWindow.fit_table_to_rows(table)

    assert table.height() <= 520
    assert table.verticalScrollBar().maximum() > 0


def test_session_model_empty_headers_and_favorite_unnamed_session(qapp):
    model = SessionTableModel([], "sync")
    model.set_sessions([{"identifier": "", "name": "", "status": 6}], favorites=("",))

    assert model._cells(model.sessions[0])[0][0] == "★ (unnamed)"
    model.set_ui_language("cs")
    assert model.columnCount() == 0


def test_session_model_localizes_unnamed_fallback_after_language_change(qapp):
    model = SessionTableModel(["NAME"], "sync")
    model.set_sessions([{"identifier": "", "name": "", "status": 6}], favorites=("",))

    model.set_ui_language("cs")
    assert model.data(model.index(0, 0)) == "★ (bez názvu)"


def test_session_model_invalid_indexes_unknown_colors_and_sort_guards(qapp):
    model = SessionTableModel(["NAME", "STATUS", "ALPHA", "BETA", "CONFLICTS"], "sync")
    model.set_sessions([{"identifier": "x", "name": "X", "status": 999}])

    assert model.data(QModelIndex()) is None
    assert model.data(model.index(4, 0)) is None
    assert model.data(model.index(0, 1), Qt.ItemDataRole.ForegroundRole) is not None
    assert "999" in model.data(model.index(0, 1))
    assert model.data(model.index(0, 4), Qt.ItemDataRole.UserRole + 1) == 0
    assert model.rowCount(model.index(0, 0)) == 0
    assert model.columnCount(model.index(0, 0)) == 0
    assert model.headerData(99, Qt.Orientation.Horizontal) is None
    assert model.headerData(0, Qt.Orientation.Vertical) is None
    assert model.data(model.index(0, 1), Qt.ItemDataRole.ToolTipRole) is not None
    assert model.data(model.index(0, 0), Qt.ItemDataRole.ToolTipRole) is not None

    # Status colors
    for s_dict in (
        {"identifier": "s1", "status": 6},  # active
        {"identifier": "s2", "status": 4},  # busy
        {"identifier": "s3", "paused": True},  # paused
        {"identifier": "s4", "lastError": "err"},  # error
    ):
        m = SessionTableModel(["NAME", "STATUS"], "sync")
        m.set_sessions([s_dict])
        color = m.data(m.index(0, 1), Qt.ItemDataRole.ForegroundRole)
        assert color is not None

    # FontRole and unhandled role
    font = model.data(model.index(0, 0), Qt.ItemDataRole.FontRole)
    assert font is not None and font.bold()
    assert model.data(model.index(0, 0), 9999) is None

    # set_ui_language on populated model and set_sessions with active sort
    model.set_ui_language("cs")
    model.sort_column = 0
    model.set_sessions([{"identifier": "sort1", "name": "Sort1", "status": 6}])
    dashboard = SessionTableModel(["NAME", "STATUS"], "sync", dashboard=True)
    dashboard.set_sessions([{"identifier": "x", "name": "MiXeD", "status": 6}])
    assert dashboard.data(dashboard.index(0, 0), Qt.ItemDataRole.UserRole + 1) == "mixed"
    model.sort(-1)
    model.sort(99)

    forward = SessionTableModel(["NAME", "STATUS", "SOURCE", "DEST", "CONNECTIONS"], "forward")
    forward.set_sessions(
        [
            {"identifier": "valid", "name": "Valid", "openConnections": 4},
            {"identifier": "invalid", "name": "Invalid", "openConnections": "unknown"},
        ]
    )
    forward.sort(4)
    assert [session["identifier"] for session in forward.sessions] == ["invalid", "valid"]


def test_busy_badge_text_meets_contrast_on_table_row_and_selection_fills():
    def rgb(value):
        return tuple(int(value[index : index + 2], 16) for index in (1, 3, 5))

    def luminance(value):
        channels = [channel / 255 for channel in rgb(value)]
        linear = [
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        ]
        return sum(
            channel * weight
            for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True)
        )

    def contrast(first, second):
        lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
        return (lighter + 0.05) / (darker + 0.05)

    def badge_fill(ink, background):
        foreground, base = rgb(ink), rgb(background)
        return "#" + "".join(
            f"{round((front * 31 + back * 224) / 255):02X}"
            for front, back in zip(foreground, base, strict=True)
        )

    dark_backgrounds = ("#1A2330", "#1E2A3A", "#233D4F")
    light_backgrounds = ("#FFFFFF", "#F5F8FE", "#DDE8F6")
    for theme, backgrounds in (("dark", dark_backgrounds), ("light", light_backgrounds)):
        ink = theme_color(BLUE, theme)
        assert all(contrast(ink, badge_fill(ink, background)) >= 4.5 for background in backgrounds)


def test_unchanged_snapshot_does_not_reset_model_and_preserves_index(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    sessions = [
        {"identifier": "stable-a", "name": "Alpha", "status": 6},
        {"identifier": "stable-b", "name": "Beta", "status": 6},
    ]
    model.set_sessions(sessions)
    reset = QSignalSpy(model.modelReset)
    changed = QSignalSpy(model.dataChanged)
    index = model.index(1, 0)
    model.set_sessions([dict(x) for x in sessions])
    assert reset.count() == 0
    assert changed.count() == 0
    assert index.isValid()
    assert index.data(Qt.ItemDataRole.UserRole) == "stable-b"

    modified = [dict(x) for x in sessions]
    modified[1]["name"] = "Beta (changed)"
    model.set_sessions(modified)
    assert reset.count() == 0
    assert changed.count() == 1
    assert index.data() == "Beta (changed)"


def test_changed_row_order_uses_safe_structural_reset(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions(
        [
            {"identifier": "a", "name": "A"},
            {"identifier": "b", "name": "B"},
        ]
    )
    reset = QSignalSpy(model.modelReset)
    model.set_sessions(
        [
            {"identifier": "b", "name": "B"},
            {"identifier": "a", "name": "A"},
        ]
    )
    assert reset.count() == 1
    assert model.row_for_identifier("a") == 1


def test_sorted_stable_snapshot_keeps_selection_and_no_reset(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions(
        [
            {"identifier": "b", "name": "Beta"},
            {"identifier": "a", "name": "Alpha"},
        ]
    )
    model.sort(0)
    reset = QSignalSpy(model.modelReset)
    model.set_sessions(
        [
            {"identifier": "b", "name": "Beta"},
            {"identifier": "a", "name": "Alpha"},
        ]
    )
    assert reset.count() == 0
    assert model.row_for_identifier("a") == 0


def test_sort_preserves_persistent_indexes_in_nonfirst_columns(qapp) -> None:
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions(
        [
            {"identifier": "b", "name": "Beta", "status": 6},
            {"identifier": "a", "name": "Alpha", "status": 6},
        ]
    )
    persistent_status = QPersistentModelIndex(model.index(0, 1))
    persistent_name = QPersistentModelIndex(model.index(0, 0))
    model.sort(0)
    assert persistent_status.isValid()
    assert persistent_status.row() == 1
    assert persistent_status.column() == 1
    assert persistent_name.row() == 1
    assert persistent_name.data() == "Beta"


def test_sort_preserves_persistent_index_for_duplicate_ids(qapp) -> None:
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions(
        [
            {"identifier": "dup", "name": "Zed", "status": 6},
            {"identifier": "dup", "name": "Alpha", "status": 6},
        ]
    )
    persistent = QPersistentModelIndex(model.index(0, 1))
    model.sort(0)
    assert persistent.isValid()
    assert persistent.row() == 1
    assert persistent.column() == 1
    assert model.index(1, 0).data() == "Zed"


def test_incremental_insert_and_remove_preserve_persistent_selection(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions(
        [
            {"identifier": "a", "name": "Alpha"},
            {"identifier": "b", "name": "Beta"},
        ]
    )
    selected_status = QPersistentModelIndex(model.index(1, 1))
    inserted = QSignalSpy(model.rowsInserted)
    removed = QSignalSpy(model.rowsRemoved)
    resets = QSignalSpy(model.modelReset)

    model.set_sessions(
        [
            {"identifier": "a", "name": "Alpha"},
            {"identifier": "new", "name": "New"},
            {"identifier": "b", "name": "Beta"},
        ]
    )
    assert inserted.count() == 1
    assert resets.count() == 0
    assert selected_status.isValid()
    assert selected_status.row() == 2
    assert selected_status.column() == 1
    assert model.row_for_identifier("b") == 2

    model.set_sessions(
        [
            {"identifier": "a", "name": "Alpha"},
            {"identifier": "b", "name": "Beta edited"},
        ]
    )
    assert removed.count() == 1
    assert resets.count() == 0
    assert selected_status.row() == 1
    assert model.index(1, 0).data() == "Beta edited"


def test_table_view_keeps_selection_and_scroll_during_incremental_refresh(qapp):
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    sessions = [{"identifier": f"row-{index}", "name": f"Row {index:03}"} for index in range(100)]
    view = QTableView()
    view.setModel(model)
    owner = SimpleNamespace(
        favorites={"sync": ()},
        on_select=lambda _kind: None,
        fit_table_to_rows=MainWindow.fit_table_to_rows,
    )
    MainWindow.fill_table(owner, view, sessions, "sync")
    view.selectRow(70)
    view.verticalScrollBar().setValue(40)

    scroll_before = view.verticalScrollBar().value()
    selected = view.selectionModel().selectedRows()[0]
    selected_id = selected.data(Qt.ItemDataRole.UserRole)

    MainWindow.fill_table(owner, view, [{"identifier": "new", "name": "New"}, *sessions], "sync")

    selected = view.selectionModel().selectedRows()[0]
    assert selected.data(Qt.ItemDataRole.UserRole) == selected_id == "row-70"
    assert view.verticalScrollBar().value() == scroll_before

    MainWindow.fill_table(owner, view, sessions, "sync")
    selected = view.selectionModel().selectedRows()[0]
    assert selected.data(Qt.ItemDataRole.UserRole) == selected_id
    assert view.verticalScrollBar().value() == scroll_before


def test_duplicate_ids_still_use_safe_reset(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions([{"identifier": "a", "name": "Alpha"}])
    resets = QSignalSpy(model.modelReset)
    model.set_sessions(
        [
            {"identifier": "a", "name": "Alpha"},
            {"identifier": "a", "name": "Duplicate"},
        ]
    )
    assert resets.count() == 1


def test_many_insertions_fall_back_to_bounded_reset(qapp):
    from PySide6.QtTest import QSignalSpy

    model = SessionTableModel(["NAME", "STATUS"], "sync")
    model.set_sessions([{"identifier": "stable", "name": "Stable"}])
    resets = QSignalSpy(model.modelReset)
    model.set_sessions(
        [{"identifier": "stable", "name": "Stable"}]
        + [{"identifier": f"new-{index}", "name": f"New {index}"} for index in range(65)]
    )
    assert resets.count() == 1
    assert model.rowCount() == 66


def _selection_owner(view, sessions):
    owner = SimpleNamespace(
        sync_table=view,
        forward_table=view,
        snapshot=SimpleNamespace(sync=sessions, forward=[]),
        favorites={"sync": ()},
        current_kind="sync",
        current_id="",
        detail_results=[],
        fit_table_to_rows=MainWindow.fit_table_to_rows,
    )
    owner.selected_session = lambda kind: MainWindow.selected_session(owner, kind)
    owner.on_select = lambda kind: MainWindow.on_select(owner, kind)
    owner.refresh_detail = lambda kind: owner.detail_results.append(owner.selected_session(kind))
    return owner


def test_removed_selected_session_does_not_authorize_neighbor(qapp):
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    sessions = [{"identifier": key, "name": key} for key in ("a", "b", "c")]
    owner = _selection_owner(view, sessions)
    MainWindow.fill_table(owner, view, sessions, "sync")
    view.selectRow(1)
    owner.on_select("sync")
    assert owner.current_id == "b"

    owner.snapshot.sync = [sessions[0], sessions[2]]
    MainWindow.fill_table(owner, view, owner.snapshot.sync, "sync")
    assert not view.currentIndex().isValid()
    assert not view.selectionModel().hasSelection()
    assert owner.selected_session("sync") is None
    assert owner.current_id == ""
    assert owner.detail_results[-1] is None


def test_current_index_without_selection_never_owns_session_details(qapp):
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    sessions = [{"identifier": key, "name": key} for key in ("a", "b")]
    owner = _selection_owner(view, sessions)
    MainWindow.fill_table(owner, view, sessions, "sync")
    view.selectRow(1)
    assert owner.selected_session("sync") == sessions[1]
    # This is the Qt invariant behind the regression: clearing selected
    # cells alone does not clear the current index.
    view.clearSelection()
    assert view.currentIndex().isValid()
    assert not view.selectionModel().hasSelection()
    owner.on_select("sync")
    assert owner.selected_session("sync") is None
    assert owner.current_id == ""
    MainWindow.fill_table(owner, view, sessions, "sync")
    assert not view.currentIndex().isValid()

    # Real keyboard-style row selection (including a non-first column) survives.
    view.selectionModel().setCurrentIndex(
        model.index(1, 1),
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    owner.on_select("sync")
    assert owner.current_id == "b"
    MainWindow.fill_table(owner, view, list(sessions), "sync")
    assert owner.selected_session("sync") == sessions[1]


def test_duplicate_or_hidden_current_row_has_no_action_identity(qapp):
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    first, second = {"identifier": "a", "name": "First"}, {"identifier": "b", "name": "Second"}
    owner = _selection_owner(view, [first, second])
    MainWindow.fill_table(owner, view, owner.snapshot.sync, "sync")
    view.selectRow(0)

    # A newer snapshot arrived before the view refresh: its duplicate identity is
    # already ambiguous even though the old visible row still looks unique.
    owner.snapshot.sync = [first, {"identifier": "a", "name": "Duplicate"}, second]
    assert owner.selected_session("sync") is None
    MainWindow.fill_table(owner, view, owner.snapshot.sync, "sync")
    assert model.row_for_identifier("a") == -1
    assert not view.currentIndex().isValid()
    view.selectRow(0)
    owner.on_select("sync")
    assert owner.selected_session("sync") is None
    assert owner.current_id == ""
    model.sort(0)
    assert model.row_for_identifier("a") == -1

    owner.snapshot.sync = [first, second]
    MainWindow.fill_table(owner, view, owner.snapshot.sync, "sync")
    view.selectRow(model.row_for_identifier("b"))
    assert owner.selected_session("sync") == second
    view.setRowHidden(model.row_for_identifier("b"), True)
    owner.on_select("sync")
    assert owner.selected_session("sync") is None
    assert owner.current_id == ""


def test_unavailable_navigator_identity_clears_previous_action_target(qapp):
    model = SessionTableModel(["NAME", "STATUS"], "sync")
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    sessions = [
        {"identifier": "a", "name": "First"},
        {"identifier": "a", "name": "Duplicate"},
        {"identifier": "b", "name": "Previous"},
    ]
    owner = _selection_owner(view, sessions)
    owner.set_page = lambda _index: None
    owner.reset_session_filters = lambda _kind: None
    MainWindow.fill_table(owner, view, sessions, "sync")
    view.selectRow(model.row_for_identifier("b"))
    owner.on_select("sync")
    assert owner.current_id == "b"

    assert not MainWindow.focus_session_from_navigator(owner, "sync", "a")
    assert not view.currentIndex().isValid()
    assert owner.selected_session("sync") is None
    assert owner.current_id == ""
