"""Offline tests for GUI interactions and asynchronous refresh decisions."""

import json
import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import os as _app_os
import sqlite3 as _app_sqlite3
import sys as _app_sys
import time as _app_time
from datetime import UTC as _app_UTC
from datetime import datetime as _app_datetime
from pathlib import Path as _app_Path

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtCore import Qt as _app_Qt
from PySide6.QtCore import QThreadPool as _app_QThreadPool
from PySide6.QtCore import QTime as _app_QTime
from PySide6.QtCore import QTimer as _app_QTimer
from PySide6.QtGui import QAccessible, QCloseEvent, QFontDatabase, QTextCursor, QTextDocument
from PySide6.QtGui import QAction as _app_QAction
from PySide6.QtGui import QKeySequence as _app_QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)
from PySide6.QtWidgets import QApplication as _app_QApplication
from PySide6.QtWidgets import QCheckBox as _app_QCheckBox
from PySide6.QtWidgets import QComboBox as _app_QComboBox
from PySide6.QtWidgets import QDialog as _app_QDialog
from PySide6.QtWidgets import QFileDialog as _app_QFileDialog
from PySide6.QtWidgets import QInputDialog as _app_QInputDialog
from PySide6.QtWidgets import QLabel as _app_QLabel
from PySide6.QtWidgets import QLineEdit as _app_QLineEdit
from PySide6.QtWidgets import QMessageBox as _app_QMessageBox
from PySide6.QtWidgets import QPlainTextEdit as _app_QPlainTextEdit
from PySide6.QtWidgets import QPushButton as _app_QPushButton
from PySide6.QtWidgets import QSystemTrayIcon as _app_QSystemTrayIcon
from PySide6.QtWidgets import QTableView as _app_QTableView
from PySide6.QtWidgets import QToolTip as _app_QToolTip
from PySide6.QtWidgets import QWidget as _app_QWidget

import app as app_module
import mutaui.services.instance_lifecycle as instance_lifecycle
import mutaui.ui.controllers.command_controller as command_controller_module
import mutaui.ui.controllers.diagnostics_controller as diagnostics_controller_module
import mutaui.ui.controllers.monitoring_controller as monitoring_controller_module
import mutaui.ui.controllers.onboarding_controller as onboarding_controller_module
import mutaui.ui.controllers.pages_controller as pages_controller_module
import mutaui.ui.controllers.servers_endpoints_controller as servers_endpoints_controller_module
import mutaui.ui.controllers.session_actions_controller as session_actions_controller_module
import mutaui.ui.controllers.session_table_controller as session_table_controller_module
import mutaui.ui.controllers.settings_bundle_controller as settings_bundle_controller_module
import mutaui.ui.controllers.snapshot_controller as snapshot_controller_module
import mutaui.ui.formatters as formatters_module
import mutaui.ui.main_window as main_window_module
import mutaui.ui.preferences as preferences_module
import mutaui.ui.session_dialog as session_dialog_module
import mutaui.ui.ssh_profile_manager as ssh_dialog_module
import mutaui.ui.tray_status as tray_status_module
from mutaui import __version__ as _app_APP_VERSION
from mutaui.adapters.mutagen_client import MutagenClient as _app_MutagenClient
from mutaui.adapters.mutagen_client import MutagenError as _app_MutagenError
from mutaui.adapters.mutagen_client import Snapshot as _app_Snapshot
from mutaui.adapters.mutagen_client import example_snapshot as _app_example_snapshot
from mutaui.adapters.mutagen_client import (
    session_preflight_fingerprint as _app_session_preflight_fingerprint,
)
from mutaui.adapters.settings import load_settings as _app_load_settings
from mutaui.services.action_planner import ActionRequest as _app_ActionRequest
from mutaui.services.connection_profiles import ConnectionProfile as _app_ConnectionProfile
from mutaui.services.connection_profiles import (
    ConnectionProfileStore as _app_ConnectionProfileStore,
)
from mutaui.services.forward_configuration import (
    FORWARD_CONFIG_FIELDS as _app_FORWARD_CONFIG_FIELDS,
)
from mutaui.services.forward_configuration import (
    forward_configuration_rows as _app_forward_configuration_rows,
)
from mutaui.services.sync_configuration import SYNC_CONFIG_FIELDS as _app_SYNC_CONFIG_FIELDS
from mutaui.services.sync_configuration import (
    session_configuration_rows as _app_session_configuration_rows,
)
from mutaui.ui.connection_profiles_dialog import (
    ConnectionProfilesDialog as _app_ConnectionProfilesDialog,
)
from mutaui.ui.formatters import _czech_plural
from mutaui.ui.formatters import get_settings_path as _app_settings_path
from mutaui.ui.formatters import read_settings as _app_read_settings
from mutaui.ui.formatters import settings_warning_message as _app_settings_warning_message
from mutaui.ui.localization import _LOCALIZED_ITEM_ROLE as _app_LOCALIZED_ITEM_ROLE
from mutaui.ui.page_shell import PAGE_ROUTES as _app_PAGE_ROUTES
from mutaui.ui.portable_import_preview import PortableImportPreviewDialog
from mutaui.ui.preferences import ADVANCED_ROUTE_IDS
from mutaui.ui.preferences import active_language as _app_active_language
from mutaui.ui.preferences import set_active_language as _app_set_active_language
from mutaui.ui.preferences import translate as _app_translate
from mutaui.ui.preferences import translate_text as _app_translate_text
from mutaui.ui.quick_navigator import QuickNavigator
from mutaui.ui.session_configuration_table import fill_session_configuration_table
from mutaui.ui.session_dialog import SessionDialog
from mutaui.ui.settings_page import build_settings_page as _app_build_settings_page
from mutaui.ui.settings_registry import setting_tooltip as _app_setting_tooltip
from mutaui.ui.ssh_profile_manager import SSHProfileManagerDialog as _app_SSHProfileManagerDialog
from mutaui.ui.support_bundle_dialog import SupportBundleDialog
from mutaui.ui.widgets.graph import Graph as _app_Graph
from mutaui.ui.widgets.health_ring import HealthRing as _app_HealthRing
from mutaui.ui.worker import Worker as _app_Worker


def _daemon_preflight_request(action):
    return _app_ActionRequest(
        action=f"daemon_{action}",
        target_ids=("daemon:reviewed-fixture",),
        argv=("daemon", action),
        preflight_fingerprint="fixture-native-daemon-state",
        capabilities=(f"daemon_{action}",),
    )


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(tmp_path, monkeypatch, qapp):
    monkeypatch.setattr(formatters_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(
        settings_bundle_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    monkeypatch.setattr(
        command_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    monkeypatch.setattr(
        session_actions_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)
    instance = app_module.MainWindow(demo=True)
    yield instance
    instance.timer.stop()
    instance.metric_timer.stop()
    instance.tail_timer.stop()
    instance._allow_exit = True
    instance.close()
    instance.history.close()
    if hasattr(instance, "cleanup_worker_dispatcher"):
        instance.cleanup_worker_dispatcher()
    instance.deleteLater()
    qapp.sendPostedEvents(instance, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_overview_daemon_recovery_follows_current_state(window, monkeypatch):
    actions = []
    monkeypatch.setattr(window, "run_command", lambda *args: actions.append(args))
    monkeypatch.setattr(window, "set_page", lambda page: actions.append(page))
    recovery = window.overview_recovery
    stopped = replace(window.snapshot, binary="mutagen", daemon=False, daemon_state="stopped")
    window.apply_snapshot(stopped)
    assert recovery.isHidden()
    window.demo = False
    try:
        window.apply_snapshot(stopped)
        assert not recovery.isHidden() and recovery.isEnabled()
        recovery.click()
        window.pending_action = True
        recovery.click()
        window.apply_snapshot(stopped)
        assert not recovery.isEnabled()
        window.apply_snapshot(replace(stopped, daemon_state="unconfigured", binary=""))
        assert recovery.isEnabled()
        recovery.click()
        window.apply_snapshot(replace(stopped, daemon_state="unavailable"))
        assert recovery.isEnabled()
        recovery.click()
        window.pending_action = False
        for state in ("checking", "running"):
            observation = replace(stopped, daemon=state == "running")
            observation.daemon_state = state
            window.apply_snapshot(observation)
            assert recovery.isHidden()
            recovery.click()
        window.apply_snapshot(replace(stopped, daemon_state="unconfigured", binary=""))
        recovery.click()
        window.apply_snapshot(replace(stopped, daemon_state="unavailable"))
        recovery.click()
        timeout = "Error: unable to connect to daemon: connection timed out (is the daemon running?)"
        failed = replace(stopped, daemon_state="unavailable", sync_error=timeout)
        window.apply_snapshot(failed)
        assert not window.start_button.isEnabled()
        window.apply_snapshot(replace(failed, forward_error=timeout))
        assert window.start_button.isEnabled()
        assert not window.stop_button.isEnabled()
        recovery.click()
        assert actions == [("daemon", "start"), 5, 7, 5, 7, ("daemon", "start")]
    finally:
        window.demo = True
        window.pending_action = False


def test_quick_navigator_filters_words_and_selects_page(window):
    navigator = QuickNavigator(window)

    navigator.filter("ENDPOINT daemon")
    assert navigator.list.count() == 1
    assert navigator.list.item(0).data(_app_Qt.ItemDataRole.UserRole) == 9

    navigator.choose()
    assert navigator.target == 9
    navigator.filter("no matching page")
    assert navigator.list.count() == 0
    assert navigator.list.isHidden()
    assert not navigator.no_results.isHidden()
    navigator.target = None
    navigator.choose()
    assert navigator.target is None
    navigator.close()


def test_live_language_switch_retranslates_navigation_and_page_header(window):
    settings_index = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "settings"
    )
    window.set_ui_mode("advanced")
    window.set_page(settings_index)
    language = window.language_input

    language.setCurrentIndex(language.findData("cs"))

    assert "Přehled" in window.nav[0].text()
    assert window.page_name.text() == "Nastavení"

    language.setCurrentIndex(language.findData("en"))

    assert "Overview" in window.nav[0].text()
    assert window.page_name.text() == "Settings"


def test_dashboard_fits_narrow_window_without_horizontal_scroll(window, qapp):
    if os.name == "nt":
        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for font_name in ("segoeui.ttf", "seguisym.ttf", "seguiemj.ttf"):
            font_file = font_dir / font_name
            if font_file.is_file():
                QFontDatabase.addApplicationFont(str(font_file))
    window.set_ui_mode("advanced")
    window.apply_theme("dark")
    window.apply_ui_language("cs")
    window.resize(1200, 675)
    window.show()
    qapp.processEvents()
    window.apply_snapshot(window.snapshot)
    window.set_page(0)
    qapp.processEvents()

    dashboard_scroll = window.pages.widget(0)
    assert dashboard_scroll.horizontalScrollBar().maximum() == 0, (
        f"window={window.size()}, pages={window.pages.size()}, "
        f"viewport={dashboard_scroll.viewport().size()}, body={dashboard_scroll.widget().size()}"
    )
    vertical_scroll = dashboard_scroll.verticalScrollBar()
    graph_bottom = window.mem_chart.mapTo(
        dashboard_scroll.widget(), QPoint(0, window.mem_chart.height())
    ).y()
    required_scroll = max(0, graph_bottom - dashboard_scroll.viewport().height())
    assert vertical_scroll.maximum() >= required_scroll
    vertical_scroll.setValue(required_scroll)
    qapp.processEvents()
    assert (
        window.mem_chart.mapTo(
            dashboard_scroll.viewport(), QPoint(0, window.mem_chart.height())
        ).y()
        <= dashboard_scroll.viewport().height()
    )


def test_navigation_remains_scrollable_at_narrow_window(window, qapp):
    window.set_ui_mode("advanced")
    window.resize(720, 520)
    window.show()
    qapp.processEvents()

    nav_scroller = window.nav_scroller
    nav_scroller.verticalScrollBar().setValue(0)
    target_index = len(window.nav) - 1
    window.set_page(target_index)
    qapp.processEvents()

    target = window.nav[target_index]
    top = target.mapTo(nav_scroller.viewport(), QPoint(0, 0)).y()
    assert top >= 0
    assert top + target.height() <= nav_scroller.viewport().height()
    assert nav_scroller.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    if nav_scroller.horizontalScrollBar().maximum() > 0:
        assert nav_scroller.horizontalScrollBar().isVisible()


def test_overview_history_warning_is_plain_keyboard_accessible_and_announced(window, monkeypatch):
    window.pages.setCurrentIndex(0)

    def fail_history_query(**_kwargs):
        raise _app_sqlite3.OperationalError("<b>database busy</b>")

    monkeypatch.setattr(window.history, "query", fail_history_query)
    window.refresh_charts(force=True)

    warning = window.overview_history_warning
    assert "<b>database busy</b>" in warning.text()
    assert warning.textFormat() == _app_Qt.TextFormat.PlainText
    assert warning.focusPolicy() == _app_Qt.FocusPolicy.TabFocus
    assert (
        QAccessible.queryAccessibleInterface(warning).text(QAccessible.Text.Name) == warning.text()
    )


def test_dashboard_metric_values_follow_light_and_dark_theme(window):
    values = window.findChildren(QPushButton, "metricValue")
    assert len(values) == 4

    window.apply_theme("light")
    light_colors = ["#17212B", "#087F68", "#9A6200", "#B91C1C"]
    for value, color in zip(values, light_colors, strict=True):
        assert color in value.styleSheet()

    window.apply_theme("dark")
    dark_colors = ["#F1F6FA", "#61E0B9", "#F2BF70", "#FB8696"]
    for value, color in zip(values, dark_colors, strict=True):
        assert color in value.styleSheet()


def test_dashboard_metric_accessible_names_follow_language(window):
    values = window.findChildren(QPushButton, "metricValue")
    assert len(values) == 4

    for language, names in (
        (
            "cs",
            [
                "Celkem relací. Otevřít odpovídající relace",
                "Aktivní. Otevřít odpovídající relace",
                "Pozastaveno. Otevřít odpovídající relace",
                "Problémy. Otevřít odpovídající relace",
            ],
        ),
        (
            "en",
            [
                "Total Sessions. Open matching sessions",
                "Active. Open matching sessions",
                "Paused. Open matching sessions",
                "Issues. Open matching sessions",
            ],
        ),
    ):
        window.apply_ui_language(language)
        assert [
            QAccessible.queryAccessibleInterface(value).text(QAccessible.Text.Name)
            for value in values
        ] == names


def test_global_yaml_actions_are_exported_from_their_ui_module():
    from mutaui.ui import global_config_editor

    assert callable(global_config_editor.browse_global_config)
    assert callable(global_config_editor.load_global_config)
    assert callable(global_config_editor.show_global_yaml_recovery)
    assert callable(global_config_editor.preview_global_config)


def test_quick_navigator_exposes_commands_and_session_match(window):
    navigator = QuickNavigator(
        window,
        commands=[
            ("open_project", None, None, "Open native project", "mutagen yaml"),
            ("focus_session", "sync", "sync-123", "Focus sync: source", "source sync-123"),
            ("flush_session", "sync", "sync-123", "Flush sync: source", "source sync-123"),
        ],
    )

    navigator.filter("sync-123")
    assert navigator.list.count() == 2
    navigator.choose()
    assert navigator.command == ("focus_session", "sync", "sync-123")

    navigator.filter("open native project")
    assert navigator.list.count() == 1
    navigator.choose()
    assert navigator.command == ("open_project", None, None)
    navigator.close()


@pytest.mark.parametrize(
    ("kind", "table_name", "search_name", "state_name", "favorites_name"),
    [
        ("sync", "sync_table", "sync_search", "sync_state_filter", "sync_favorites_only"),
        (
            "forward",
            "forward_table",
            "forward_search",
            "forward_state_filter",
            "forward_favorites_only",
        ),
    ],
)
def test_focus_session_from_navigator_clears_filters_and_selects_row(
    window, monkeypatch, kind, table_name, search_name, state_name, favorites_name
):
    raw = getattr(window.snapshot, kind)[0]
    identifier = raw["identifier"]

    class Model:
        def row_for_identifier(self, candidate):
            return 3 if candidate == identifier else -1

        @staticmethod
        def index(row, column):
            return row, column

    class Table:
        def model(self):
            return Model()

        def selectRow(self, row):
            self.selected_row = row

        def scrollTo(self, index):
            self.scrolled_to = index

        def setFocus(self, reason):
            self.focus_reason = reason

    table = Table()
    monkeypatch.setattr(window, table_name, table)
    monkeypatch.setattr(window, "set_page", lambda index: window.pages.setCurrentIndex(index))
    monkeypatch.setattr(window, "filter_table", lambda *_args: None)
    search = getattr(window, search_name)
    state_filter = getattr(window, state_name)
    favorites = getattr(window, favorites_name)
    search.setText("no-match")
    state_filter.setCurrentIndex(1)
    favorites.setChecked(True)
    if kind == "sync":
        window.sync_server_filter.setCurrentIndex(1)

    window.focus_session_from_navigator(kind, identifier)

    assert window.pages.currentIndex() == (1 if kind == "sync" else 2)
    assert search.text() == ""
    assert state_filter.currentIndex() == 0
    assert favorites.isChecked() is False
    assert table.selected_row == 3
    assert table.scrolled_to == (3, 0)
    assert table.focus_reason == Qt.FocusReason.ShortcutFocusReason
    if kind == "sync":
        assert window.sync_server_filter.currentIndex() == 0


@pytest.mark.parametrize(("kind", "page"), [("sync", 1), ("forward", 2)])
def test_open_session_launch_reveals_exact_filtered_row(window, qapp, kind, page):
    window.apply_snapshot(window.snapshot)
    window.set_page(page)
    table = getattr(window, f"{kind}_table")
    session = getattr(window.snapshot, kind)[0]
    identifier = session["identifier"]
    row = table.model().row_for_identifier(identifier)
    assert row >= 0
    search = getattr(window, f"{kind}_search")
    search.setText("no matching session")
    assert table.isRowHidden(row)
    window.set_page(0)

    window.handle_launch_request({"command": "open_session", "session_id": identifier})
    qapp.processEvents()

    assert window.pages.currentIndex() == page
    assert search.text() == ""
    assert table.currentIndex().isValid()
    assert not table.isRowHidden(table.currentIndex().row())
    assert window.selected_session(kind) == session
    assert window.current_id == identifier


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_navigator_focuses_session_table_for_details_shortcut(window, qapp, kind):
    window.apply_snapshot(window.snapshot)
    window.show()
    window.activateWindow()
    window.findChild(QPushButton, "themeToggle").setFocus()
    qapp.processEvents()
    session = getattr(window.snapshot, kind)[0]

    def choose_session():
        dialog = window.findChild(QuickNavigator)
        dialog.search.setText(session["name"])
        QTest.keyClick(dialog.search, Qt.Key.Key_Return)

    accept_result = _app_QTimer(window)
    accept_result.setSingleShot(True)
    accept_result.timeout.connect(choose_session)
    accept_result.start(0)
    window.open_navigator()
    window.activateWindow()
    qapp.processEvents()

    table = getattr(window, f"{kind}_table")
    assert window.selected_session(kind) == session
    assert window.focusWidget() is table
    QTest.keyClick(table, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    assert window.focusWidget() is getattr(window, f"{kind}_details")


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_shift_f10_opens_session_menu_for_exact_current_row(window, qapp, monkeypatch, kind):
    sessions = [
        {**getattr(window.snapshot, kind)[0], "identifier": identifier, "name": "Shared name"}
        for identifier in ("first-id", "second-id")
    ]
    window.apply_snapshot(replace(window.snapshot, **{kind: sessions}))
    window.show()
    window.activateWindow()
    assert window.focus_session_from_navigator(kind, "second-id")
    qapp.processEvents()
    table = getattr(window, f"{kind}_table")
    assert window.focusWidget() is table
    opened = []
    menu = SimpleNamespace(
        addAction=lambda *_args: None,
        addSeparator=lambda: None,
        exec=lambda _position: opened.append(window.selected_session(kind)["identifier"]),
    )
    monkeypatch.setattr(session_actions_controller_module, "QMenu", lambda _parent: menu)

    QTest.keyClick(table, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)

    assert opened == ["second-id"]
    search = getattr(window, f"{kind}_search")
    search.setFocus()
    QTest.keyClick(search, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    assert opened == ["second-id"]
    table.setFocus()
    table.setCurrentIndex(table.model().index(-1, -1))
    QTest.keyClick(table, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    assert opened == ["second-id"]


@pytest.mark.parametrize(("kind", "identifier"), [("unknown", "sync-1"), ("sync", "")])
def test_focus_session_from_navigator_ignores_invalid_request(window, kind, identifier):
    current_page = window.pages.currentIndex()

    window.focus_session_from_navigator(kind, identifier)

    assert window.pages.currentIndex() == current_page


def test_focus_session_from_navigator_keeps_page_when_identifier_is_missing(window):
    window.focus_session_from_navigator("forward", "missing-session")

    assert window.pages.currentIndex() == 2
    assert window.forward_table.selectionModel().selectedRows() == []


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_filter_releases_only_the_selection_it_hides(window, kind):
    window.apply_snapshot(window.snapshot)
    window.set_page(1 if kind == "sync" else 2)
    table = getattr(window, f"{kind}_table")
    search = getattr(window, f"{kind}_search")
    table.selectRow(0)
    selected = window.selected_session(kind)
    assert selected is not None

    search.setText(selected["name"])
    assert window.selected_session(kind) == selected

    search.setText("no matching session")
    assert table.isRowHidden(0)
    assert window.selected_session(kind) is None
    assert table.selectionModel().selectedRows() == []
    assert not getattr(window, f"{kind}_favorite_button").isEnabled()

    search.clear()
    assert window.selected_session(kind) is None


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
@pytest.mark.parametrize(("kind", "page"), [("sync", 1), ("forward", 2)])
def test_dashboard_keyboard_opens_exact_session_despite_filters(window, qapp, key, kind, page):
    window.apply_snapshot(window.snapshot)
    getattr(window, f"{kind}_search").setText("no matching session")
    window.show()
    window.overview_session_tabs.setCurrentIndex(page - 1)
    preview = window.dashboard_table if kind == "sync" else window.dashboard_forward_table
    preview.selectRow(0)
    preview.setFocus()
    qapp.processEvents()

    QTest.keyClick(preview, key)

    assert window.pages.currentIndex() == page
    assert window.selected_session(kind) == getattr(window.snapshot, kind)[0]
    table = getattr(window, f"{kind}_table")
    assert not table.isRowHidden(table.currentIndex().row())


def test_localized_form_labels_name_their_controls(window):
    window.set_page(5)
    for language, expected in (("en", "Session Refresh"), ("cs", "Obnovování relací")):
        window.apply_ui_language(language)
        control = QAccessible.queryAccessibleInterface(window.interval_input)
        assert control.text(QAccessible.Text.Name) == expected


@pytest.mark.parametrize(
    ("kind", "metric_key", "expected_index"),
    [
        ("sync", "all", 0),
        ("sync", "running", 3),
        ("forward", "paused", 4),
        ("forward", "errors", 5),
    ],
)
def test_open_metric_sessions_routes_to_correct_filter(window, kind, metric_key, expected_index):
    filters = window.sync_state_filter if kind == "sync" else window.forward_state_filter
    search = window.sync_search if kind == "sync" else window.forward_search
    favorites = window.sync_favorites_only if kind == "sync" else window.forward_favorites_only
    search.setText("no-match")
    favorites.setChecked(True)

    window.open_metric_sessions(kind, metric_key)

    assert window.pages.currentIndex() == (1 if kind == "sync" else 2)
    assert filters.currentIndex() == expected_index
    assert search.text() == ""
    assert favorites.isChecked() is False


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize(
    ("metric_key", "expected_counts", "en", "cs"),
    [
        ("all", (2, 2), "All Sessions", "Všechny relace"),
        ("running", (2, 0), "Active / Working", "Aktivní / pracuje"),
        ("paused", (0, 1), "Paused", "Pozastaveno"),
        ("errors", (0, 1), "Issues", "Problémy"),
    ],
)
def test_show_metric_menu_counts_both_kinds_and_routes_actions(
    window, monkeypatch, language, metric_key, expected_counts, en, cs
):
    class Signal:
        def connect(self, callback):
            self.callback = callback

    class Action:
        def __init__(self, text):
            self.text = text
            self.triggered = Signal()

    class Menu:
        instance = None

        def __init__(self, _parent):
            self.actions = []
            Menu.instance = self

        def addAction(self, text):
            action = Action(text)
            self.actions.append(action)
            return action

        def exec(self, _position):
            self.executed = True

    class Button:
        @staticmethod
        def rect():
            return SimpleNamespace(bottomLeft=lambda: "bottom-left")

        @staticmethod
        def mapToGlobal(position):
            return ("global", position)

    sessions = [
        {"state": "active"},
        {"state": "busy"},
        {"state": "paused"},
        {"state": "error"},
    ]
    window.snapshot = SimpleNamespace(sync=sessions[:2], forward=sessions[2:])
    window.metric_widgets = {metric_key: Button()}
    opened = []
    monkeypatch.setattr(pages_controller_module, "QMenu", Menu)
    monkeypatch.setattr(
        pages_controller_module, "classify", lambda session, _kind: (session["state"], "")
    )
    monkeypatch.setattr(
        window, "open_metric_sessions", lambda kind, key: opened.append((kind, key))
    )

    previous_language = preferences_module.active_language()
    preferences_module.set_active_language(language)
    try:
        window.show_metric_menu(metric_key)
    finally:
        preferences_module.set_active_language(previous_language)

    menu = Menu.instance
    assert menu.executed
    kinds = ("Sync", "Forwarding") if language == "en" else ("Synchronizace", "Přesměrování")
    title = en if language == "en" else cs
    assert [action.text for action in menu.actions] == [
        f"{kind} · {title} ({count})" for kind, count in zip(kinds, expected_counts, strict=True)
    ]
    for action in menu.actions:
        action.triggered.callback(False)
    assert opened == [("sync", metric_key), ("forward", metric_key)]


def test_open_navigator_builds_searchable_session_commands_and_flush_gate(window, monkeypatch):
    eligible = {
        "identifier": "sync-live",
        "name": "Live sync",
        "alpha": "./source",
        "beta": {"host": "example.org", "path": "/srv/app"},
        "tags": ["production", "daily"],
    }
    window.snapshot = SimpleNamespace(
        sync=[
            None,
            {"name": "missing identifier"},
            eligible,
            {"identifier": "paused", "paused": True},
        ],
        forward=[{"identifier": "forward-live", "source": 42, "tags": "not-a-list"}],
        sessions_stale=False,
    )
    window.demo = False
    window.pending_action = False

    class Navigator:
        captured = None

        def __init__(self, _parent, commands):
            Navigator.captured = commands

        def exec(self):
            return _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(pages_controller_module, "QuickNavigator", Navigator)

    window.open_navigator()

    commands = Navigator.captured
    assert [(command[0], command[1], command[2]) for command in commands] == [
        ("doctor", None, None),
        ("open_project", None, None),
        ("focus_session", "sync", "sync-live"),
        ("flush_session", "sync", "sync-live"),
        ("focus_session", "sync", "paused"),
        ("focus_session", "forward", "forward-live"),
    ]
    searchable = commands[2][4]
    assert all(
        term in searchable
        for term in ("sync-live", "Live sync", "./source", "example.org", "/srv/app", "production")
    )


@pytest.mark.parametrize(
    ("command", "target", "accepted", "project_path", "expected"),
    [
        (("doctor", None, None), None, True, "", [("page", 7)]),
        (("open_project", None, None), None, True, "", []),
        (
            ("open_project", None, None),
            None,
            True,
            "C:/repo/mutagen.yml",
            [("launch", "C:/repo/mutagen.yml")],
        ),
        (
            ("focus_session", "forward", "forward-1"),
            None,
            True,
            "",
            [("focus", "forward", "forward-1")],
        ),
        (
            ("flush_session", "sync", "sync-1"),
            None,
            True,
            "",
            [("focus", "sync", "sync-1"), ("action", "sync", "flush")],
        ),
        (
            ("flush_session", "sync", "sync-missing"),
            None,
            True,
            "",
            [("focus", "sync", "sync-missing")],
        ),
        (None, 4, True, "", [("page", 4)]),
        (None, 4, False, "", []),
    ],
)
def test_open_navigator_routes_dialog_result(
    window, monkeypatch, command, target, accepted, project_path, expected
):
    window.snapshot = SimpleNamespace(sync=[], forward=[], sessions_stale=False)
    window.demo = True
    events = []

    class Navigator:
        def __init__(self, _parent, commands):
            self.command = command
            self.target = target

        def exec(self):
            result = _app_QDialog.DialogCode.Accepted
            return result if accepted else _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(pages_controller_module, "QuickNavigator", Navigator)
    monkeypatch.setattr(window, "set_page", lambda index: events.append(("page", index)))

    def focus(kind, identifier):
        events.append(("focus", kind, identifier))
        return identifier != "sync-missing"

    monkeypatch.setattr(window, "focus_session_from_navigator", focus)
    monkeypatch.setattr(
        window, "session_action", lambda kind, action: events.append(("action", kind, action))
    )
    monkeypatch.setattr(
        window, "handle_launch_request", lambda message: events.append(("launch", message["path"]))
    )
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (project_path, ""))

    window.open_navigator()

    assert events == expected


@pytest.mark.parametrize(
    ("command", "expected_page"),
    [("focus", None), ("doctor", 7), ("unknown", None)],
)
def test_handle_launch_request_routes_simple_commands(qapp, monkeypatch, command, expected_page):
    events = []
    fake_window = SimpleNamespace(
        showNormal=lambda: events.append("show"),
        raise_=lambda: events.append("raise"),
        activateWindow=lambda: events.append("activate"),
        set_page=lambda page: events.append(("page", page)),
    )

    app_module.MainWindow.handle_launch_request(fake_window, {"command": command})

    expected = ["show", "raise", "activate"]
    if expected_page is not None:
        expected.append(("page", expected_page))
    assert events == expected


def test_handle_launch_request_validates_and_opens_native_project(qapp, monkeypatch, tmp_path):
    from mutaui.ui import project_viewer

    warnings = []
    opened = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))

    class Dialog:
        def __init__(self, path, **kwargs):
            opened.append((path, kwargs))

        def exec(self):
            opened.append("exec")

    monkeypatch.setattr(project_viewer, "NativeProjectViewerDialog", Dialog)
    fake_window = SimpleNamespace(
        showNormal=lambda: None,
        raise_=lambda: None,
        activateWindow=lambda: None,
        client=SimpleNamespace(binary=None),
    )

    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_project", "path": str(tmp_path / "notes.txt")}
    )
    assert warnings == ["Choose a mutagen.yml or mutagen.yaml file."]
    assert opened == []

    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_project", "path": str(tmp_path / "MUTAGEN.YAML")}
    )
    assert opened[0][0].name == "MUTAGEN.YAML"
    assert opened[0][1]["executor"] is None
    assert opened[0][1]["audit_path"].name == "mutagen-project-actions.jsonl"
    assert opened[1] == "exec"


@pytest.mark.parametrize(
    ("observed_at", "stale", "expected_stale"),
    [
        (_app_datetime(2026, 11, 13, tzinfo=_app_UTC), False, None),
        (None, False, "Native snapshot is stale or has no observation timestamp"),
        (
            _app_datetime(2026, 11, 13, tzinfo=_app_UTC),
            True,
            "Native snapshot is stale or has no observation timestamp",
        ),
    ],
)
def test_open_conflict_inspector_uses_valid_sync_rows_and_marks_staleness(
    qapp, monkeypatch, tmp_path, observed_at, stale, expected_stale
):
    captured = []

    class Dialog:
        def __init__(self, sessions, _parent, **kwargs):
            captured.append((sessions, kwargs))

        def exec(self):
            captured.append("exec")

    monkeypatch.setattr(diagnostics_controller_module, "ConflictInspectorDialog", Dialog)
    monkeypatch.setattr(
        diagnostics_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    fake_window = SimpleNamespace(
        snapshot=SimpleNamespace(
            sync=[None, {}, {"identifier": 42}, {"identifier": "sync-1"}],
            sync_observed_at=observed_at,
            sessions_stale=stale,
        )
    )

    app_module.MainWindow.open_conflict_inspector(fake_window)

    sessions, kwargs = captured[0]
    assert len(sessions) == 1
    assert sessions[0].identity.identifier == "sync-1"
    assert sessions[0].stale_reason == expected_stale
    assert kwargs["audit_path"].name == "mutagen-remote-inspection.jsonl"
    assert kwargs["recommendation_path"].name == "conflict-recommendations.json"
    recovery_path = kwargs["recovery_path"]
    if diagnostics_controller_module.sys.platform in {"linux", "win32"}:
        assert recovery_path == tmp_path / "conflict-recovery"
    else:
        assert recovery_path is None
    assert captured[1] == "exec"


def test_fill_processes_reuses_table_cells_and_updates_changed_values(window, monkeypatch):
    monkeypatch.setattr(window, "fit_table_to_rows", lambda _table: None)
    process = {
        "pid": 120,
        "name": "mutagen.exe",
        "cpu": 4.5,
        "memory": 2_000_000,
        "read_rate": 1024,
        "write_rate": 2048,
    }

    window.fill_processes([process])
    table = window.process_table
    assert table.rowCount() == 1
    assert table.item(0, 0).text() == "120"
    assert table.item(0, 0).data(_app_Qt.ItemDataRole.UserRole) == 120
    assert table.item(0, 1).text() == "mutagen.exe"

    window.fill_processes([process.copy()])
    changed = {**process, "name": "mutagen-agent.exe", "pid": 121}
    window.fill_processes([changed])
    assert table.item(0, 0).text() == "121"
    assert table.item(0, 0).data(_app_Qt.ItemDataRole.UserRole) == 121
    assert table.item(0, 1).text() == "mutagen-agent.exe"

    window.fill_processes([])
    assert table.rowCount() == 0


@pytest.mark.parametrize(
    ("frozen", "page", "visible", "ready", "expected_queries"),
    [
        (True, 0, True, True, 0),
        (False, 2, True, True, 0),
        (False, 0, False, True, 0),
        (False, 0, True, False, 0),
        (False, 0, True, True, 1),
    ],
)
def test_refresh_charts_respects_visibility_and_cadence_gates(
    frozen, page, visible, ready, expected_queries
):
    events = []

    class Gate:
        def ready(self, force=False):
            events.append(("ready", force))
            return ready

    class Chart:
        def set_data(self, rows):
            events.append(("chart", list(rows)))

    fake_window = SimpleNamespace(
        chart_frozen=frozen,
        pages=SimpleNamespace(currentIndex=lambda: page),
        isVisible=lambda: visible,
        _chart_dashboard_gate=Gate(),
        _chart_monitor_gate=Gate(),
        history=SimpleNamespace(
            query=lambda **kwargs: (
                events.append(("query", kwargs)) or [{"ts": 1, "cpu": 2, "memory": 3}]
            )
        ),
        cpu_chart=Chart(),
        mem_chart=Chart(),
    )

    app_module.MainWindow.refresh_charts(fake_window)

    assert sum(event[0] == "query" for event in events) == expected_queries
    assert sum(event[0] == "chart" for event in events) == expected_queries * 2


def test_refresh_monitor_charts_uses_demo_history_and_statistics():
    events = []
    history_rows = [{"ts": 2, "cpu": 3}]
    stats = {"p95": 90, "maximum": 99}
    fake_window = SimpleNamespace(
        chart_frozen=False,
        pages=SimpleNamespace(currentIndex=lambda: 6),
        isVisible=lambda: True,
        _chart_dashboard_gate=SimpleNamespace(ready=lambda _force: True),
        _chart_monitor_gate=SimpleNamespace(ready=lambda _force: True),
        monitor_graphs=object(),
        monitor_range=SimpleNamespace(currentData=lambda: 2),
        demo=True,
        history=SimpleNamespace(
            path=":memory:",
            query=lambda **kwargs: events.append(("query", kwargs)) or history_rows,
            statistics=lambda **kwargs: events.append(("statistics", kwargs)) or stats,
        ),
        _chart_query_pending=False,
        _chart_query_reschedule=False,
        _stats_cache_range=None,
        _stats_cache_at=0,
        _stats_pending=False,
        apply_monitor_chart_data=lambda rows, hours: events.append(("monitor", rows, hours)),
        apply_statistics=lambda values, hours: events.append(("stats", values, hours)),
    )

    app_module.MainWindow.refresh_charts(fake_window)

    assert ("monitor", history_rows, 2.0) in events
    assert ("stats", stats, 2.0) in events
    assert [event[0] for event in events] == ["query", "monitor", "statistics", "stats"]


def test_refresh_monitor_charts_runs_database_work_in_workers(monkeypatch):
    events = []
    rows = [{"ts": 4, "cpu": 5}]
    stats = {"p95": 70, "maximum": 90}
    monkeypatch.setattr(
        monitoring_controller_module, "query_metrics_from_file", lambda path, hours: rows
    )
    monkeypatch.setattr(
        monitoring_controller_module, "statistics_from_file", lambda path, hours: stats
    )
    monkeypatch.setattr(
        monitoring_controller_module,
        "set_localized_text",
        lambda widget, text, **_kwargs: events.append(("status", text)),
    )

    def submit(function, on_result, on_error=None, on_done=None):
        result = function()
        on_result(result)
        if on_done:
            on_done()

    fake_window = SimpleNamespace(
        chart_frozen=False,
        pages=SimpleNamespace(currentIndex=lambda: 6),
        isVisible=lambda: True,
        _chart_dashboard_gate=SimpleNamespace(ready=lambda _force: True),
        _chart_monitor_gate=SimpleNamespace(ready=lambda _force: True, reset=lambda: None),
        monitor_graphs=object(),
        monitor_range=SimpleNamespace(currentData=lambda: 3),
        demo=False,
        history=SimpleNamespace(path="history.sqlite"),
        _chart_query_pending=False,
        _chart_query_reschedule=False,
        _stats_cache_range=None,
        _stats_cache_at=0,
        _stats_pending=False,
        chart_history_warning=lambda *_args: "",
        stats_label=SimpleNamespace(setText=lambda text: events.append(("status", text))),
        submit=submit,
        apply_monitor_chart_data=lambda values, hours: events.append(("monitor", values, hours)),
        apply_statistics=lambda values, hours: events.append(("stats", values, hours)),
    )

    app_module.MainWindow.refresh_charts(fake_window)

    assert ("monitor", rows, 3.0) in events
    assert ("stats", stats, 3.0) in events
    assert fake_window._chart_query_pending is False
    assert fake_window._stats_pending is False


def test_worker_result_callback_runs_in_gui_thread(qapp):
    gui_thread_id = threading.get_ident()
    delivered = []
    pool = _app_QThreadPool()
    fake_window = SimpleNamespace(
        workers=set(),
        _shutdown_pending=False,
        pool=pool,
        report_error=lambda message: delivered.append(("error", message, threading.get_ident())),
    )

    app_module.MainWindow.submit(
        fake_window,
        threading.get_ident,
        lambda result: delivered.append(("result", result, threading.get_ident())),
        on_done=lambda: delivered.append(("done", None, threading.get_ident())),
    )

    def fail_in_worker():
        raise RuntimeError(str(threading.get_ident()))

    app_module.MainWindow.submit(
        fake_window,
        fail_in_worker,
        lambda result: delivered.append(("unexpected result", result, threading.get_ident())),
        on_error=lambda message: delivered.append(("error", message, threading.get_ident())),
        on_done=lambda: delivered.append(("done", None, threading.get_ident())),
    )

    assert pool.waitForDone(2_000)
    qapp.processEvents()

    result = next(item for item in delivered if item[0] == "result")
    error = next(item for item in delivered if item[0] == "error")
    assert result[1] != gui_thread_id
    assert int(error[1]) != gui_thread_id
    assert len([item for item in delivered if item[0] == "done"]) == 2
    assert all(item[2] == gui_thread_id for item in delivered)
    assert fake_window.workers == set()


def test_refresh_monitor_charts_defers_stats_when_cache_is_fresh():
    events = []
    fake_window = SimpleNamespace(
        chart_frozen=False,
        pages=SimpleNamespace(currentIndex=lambda: 6),
        isVisible=lambda: True,
        _chart_dashboard_gate=SimpleNamespace(ready=lambda _force: True),
        _chart_monitor_gate=SimpleNamespace(ready=lambda _force: True),
        monitor_graphs=object(),
        monitor_range=SimpleNamespace(currentData=lambda: 3),
        demo=True,
        history=SimpleNamespace(
            path=":memory:",
            query=lambda **_kwargs: [],
            statistics=lambda **_kwargs: events.append("statistics"),
        ),
        _chart_query_pending=False,
        _chart_query_reschedule=False,
        _stats_cache_range=3.0,
        _stats_cache_at=_app_time.monotonic(),
        _stats_pending=False,
        apply_monitor_chart_data=lambda *_args: events.append("monitor"),
        apply_statistics=lambda *_args: events.append("stats"),
    )

    app_module.MainWindow.refresh_charts(fake_window)

    assert events == ["monitor"]


def test_refresh_resources_uses_demo_values_and_localizes_worker_errors(monkeypatch):
    monkeypatch.setattr(preferences_module, "active_language", lambda: "en")
    events = []
    demo_window = SimpleNamespace(
        demo=True,
        apply_resource_metrics=lambda values: events.append(("demo", values)),
    )
    app_module.MainWindow.refresh_resources(demo_window)
    assert events[0][0] == "demo"

    pending_window = SimpleNamespace(demo=False, _resource_pending=True)
    app_module.MainWindow.refresh_resources(pending_window)
    assert pending_window._resource_pending is True

    sampled = []
    error_callbacks = []
    tooltips = []
    worker = SimpleNamespace(sample_detailed=lambda: "sample")

    done_callbacks = []

    def submit(function, on_result, on_error=None, on_done=None):
        sampled.append(function())
        error_callbacks.append(on_error)
        done_callbacks.append(on_done)

    live_window = SimpleNamespace(
        demo=False,
        _resource_pending=False,
        sampler=worker,
        submit=submit,
        footer=SimpleNamespace(setToolTip=tooltips.append),
        apply_resource_metrics=lambda values, **_kwargs: sampled.append(values),
    )
    app_module.MainWindow.refresh_resources(live_window)
    error_callbacks[0]("unavailable")
    done_callbacks[0]()
    assert sampled[0] == "sample"
    assert sampled[1]["cpu"] is None
    assert live_window._resource_pending is False
    assert tooltips == ["Process monitoring: unavailable"]


def test_onboarding_local_test_error_uses_translated_prefix(window, monkeypatch):
    monkeypatch.setattr(preferences_module, "active_language", lambda: "en")
    window.open_onboarding()
    window.client = SimpleNamespace(binary="mutagen")
    callbacks = []
    monkeypatch.setattr(
        window,
        "submit",
        lambda _work, _result, on_error=None, on_done=None: callbacks.append(on_error),
    )
    window.run_onboarding_local_test()
    callbacks[0]("permission denied")

    assert window.onboarding_test_status.text() == "Test failed: permission denied"


@pytest.mark.parametrize(
    ("recorder", "expected_status", "expected_tooltip"),
    [
        (None, "History: demo mode", None),
        (SimpleNamespace(last_error="disk error", dropped=2), "History: write error", "disk error"),
        (
            SimpleNamespace(last_error="", dropped=3, failed=0),
            "History: 3 records reported dropped or failed",
            None,
        ),
        (
            SimpleNamespace(last_error="", dropped=0, failed=2),
            "History: 2 records reported dropped or failed",
            None,
        ),
        (
            SimpleNamespace(last_error="", dropped=0, failed=0, add_result=False),
            "History: last record not accepted",
            None,
        ),
        (
            SimpleNamespace(last_error="", dropped=3, failed=2, add_result=False),
            "History: last record not accepted; 5 reported drops or failures",
            None,
        ),
        (SimpleNamespace(last_error="", dropped=0), "History: saving continuously", None),
    ],
)
def test_apply_resource_metrics_updates_history_status_and_snapshot(
    recorder, expected_status, expected_tooltip, monkeypatch
):
    monkeypatch.setattr(preferences_module, "active_language", lambda: "en")
    events = []

    class Label:
        text = ""
        tooltip = ""

        def __init__(self):
            self.properties = {}

        def setText(self, text):
            self.text = text

        def setToolTip(self, text):
            self.tooltip = text

        def toolTip(self):
            return self.tooltip

        def setProperty(self, key, value):
            self.properties[key] = value

        def property(self, key):
            return self.properties.get(key)

    class Recorder:
        def __init__(self, source):
            self.last_error = source.last_error
            self.dropped = source.dropped
            self.failed = getattr(source, "failed", 0)
            self.add_result = getattr(source, "add_result", True)

        def add(self, _sample):
            return self.add_result

    label = Label()
    footer = Label()
    snapshot = SimpleNamespace(cpu=0, memory=0, processes=0, resource_observed_at=None)
    history = SimpleNamespace(add=lambda sample: events.append(sample))
    fake_window = SimpleNamespace(
        demo=True,
        conf={},
        recorder=Recorder(recorder) if recorder is not None else None,
        writer_status=label,
        footer=footer,
        snapshot=snapshot,
        session_counts=(2, 1),
        traffic_rates=(0, 0),
        _traffic_sample_pending=False,
        client=SimpleNamespace(cli_launch_count=0),
        _last_recorded_cli_launch_count=0,
        tray_idle_seconds=lambda: 0.0,
        commit_tray_idle_sample=lambda: None,
        cpu_value=Label(),
        mem_value=Label(),
        history=history,
        ui_language="en",
        refresh_charts=lambda: events.append("charts"),
    )

    app_module.MainWindow.apply_resource_metrics(
        fake_window,
        {"cpu": 4.5, "memory": 2048, "processes": 2, "read_rate": 1, "write_rate": 2},
    )

    assert fake_window.writer_status.text == expected_status
    assert fake_window.writer_status.tooltip == (expected_tooltip or "")
    assert snapshot.cpu == 4.5
    assert snapshot.memory == 2048
    assert snapshot.processes == 2
    assert snapshot.resource_observed_at is not None
    assert events[-1] == "charts"


def test_history_footer_tooltip_clears_only_its_own_message(window):
    footer = window.footer
    footer.setToolTip("")
    footer.setProperty("mutauiSourceTooltip", None)
    footer.setProperty("mutauiCzechTooltip", None)
    window.apply_ui_language("en")
    monitoring_controller_module._update_history_footer_tooltip(
        window, "History record was not accepted", localized=True
    )
    assert footer.toolTip() == "History record was not accepted"
    window.apply_ui_language("cs")
    assert footer.toolTip() == "Záznam historie nebyl přijat"
    monitoring_controller_module._update_history_footer_tooltip(window, None)
    assert footer.toolTip() == ""
    assert footer.property("mutauiSourceTooltip") is None

    window.apply_ui_language("en")
    monitoring_controller_module._update_history_footer_tooltip(
        window, "History record was not accepted", localized=True
    )
    footer.setToolTip("Other status")
    monitoring_controller_module._update_history_footer_tooltip(window, None)
    assert footer.toolTip() == "Other status"


def test_history_footer_reclaims_error_tooltip_after_foreign_tooltip_is_cleared(window):
    footer = window.footer
    footer.setToolTip("")
    footer.setProperty("mutauiSourceTooltip", None)
    footer.setProperty("mutauiCzechTooltip", None)
    footer.setProperty("mutauiHistoryFooterTooltip", None)
    monitoring_controller_module._update_history_footer_tooltip(window, "History: first error")
    assert footer.toolTip() == "History: first error"

    footer.setToolTip("Other status")
    monitoring_controller_module._update_history_footer_tooltip(window, None)
    assert footer.toolTip() == "Other status"
    assert footer.property("mutauiHistoryFooterTooltip") is None

    footer.setToolTip("")
    monitoring_controller_module._update_history_footer_tooltip(window, "History: next error")
    assert footer.toolTip() == "History: next error"
    assert footer.property("mutauiHistoryFooterTooltip") == "History: next error"


@pytest.mark.parametrize(
    ("alerts_enabled", "tray_visible", "quiet", "expected_notifications"),
    [
        (True, True, False, 1),
        (False, True, False, 0),
        (True, False, False, 0),
        (True, True, True, 0),
    ],
)
def test_apply_resource_metrics_shows_alerts_only_when_enabled_and_tray_visible(
    monkeypatch, alerts_enabled, tray_visible, quiet, expected_notifications
):
    monkeypatch.setattr(
        monitoring_controller_module, "quiet_hours_active", lambda *_args, **_kwargs: quiet
    )
    notifications = []
    logs = []
    label = SimpleNamespace(
        setText=lambda _text: None,
        setToolTip=lambda _text: None,
        setProperty=lambda _key, _value: None,
        property=lambda _key: None,
    )
    alert = SimpleNamespace(key="cpu", message="CPU limit exceeded")
    fake_window = SimpleNamespace(
        demo=False,
        conf={"alerts": alerts_enabled},
        alert_engine=SimpleNamespace(evaluate=lambda *_args, **_kwargs: [alert]),
        tray=SimpleNamespace(
            isVisible=lambda: tray_visible,
            showMessage=lambda *args: notifications.append(args),
        ),
        recorder=None,
        writer_status=label,
        snapshot=SimpleNamespace(cpu=0, memory=0, processes=0, resource_observed_at=None),
        session_counts=(0, 0),
        traffic_rates=(0, 0),
        _traffic_sample_pending=False,
        client=SimpleNamespace(cli_launch_count=0),
        _last_recorded_cli_launch_count=0,
        tray_idle_seconds=lambda: 0.0,
        commit_tray_idle_sample=lambda: None,
        cpu_value=label,
        mem_value=label,
        history=SimpleNamespace(add=lambda _sample: None),
        ui_language="en",
        add_log=logs.append,
        refresh_charts=lambda: None,
    )

    app_module.MainWindow.apply_resource_metrics(
        fake_window,
        {"cpu": 95, "memory": 2048, "processes": 2, "read_rate": 1, "write_rate": 2},
    )

    assert len(notifications) == expected_notifications
    assert logs == ["WARNING: CPU limit exceeded"]


def _wait_for_ssh_operation(manager):
    assert _app_QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert not manager._running


def test_ssh_profile_manager_resolves_alias_safely(window, monkeypatch, tmp_path):
    profile = SimpleNamespace(alias="deploy", unsupported=("Match exec",))
    parsed = SimpleNamespace(valid=True, profiles=(profile,), warnings=("Wildcard ignored",))
    monkeypatch.setattr(ssh_dialog_module, "parse_ssh_config", lambda _path: parsed)
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )
    manager = _app_SSHProfileManagerDialog(window, tmp_path / "config")
    monkeypatch.setattr(
        ssh_dialog_module,
        "resolve_ssh_options",
        lambda _alias, **_kwargs: SimpleNamespace(
            success=True,
            message="",
            stderr="",
            options={
                "hostname": ("example.org",),
                "identityfile": (str(tmp_path / "private-key"),),
                "stricthostkeychecking": ("no",),
            },
        ),
    )

    manager.resolve_selected()
    _wait_for_ssh_operation(manager)

    details = manager.details.toPlainText()
    assert "Alias: deploy" in details
    assert "hostname: example.org" in details
    assert "Key file exists: No (contents not read)" in details
    assert "Unexpanded directives in config listing: Match exec" in details
    assert "disables strict host-key checking" in details

    manager._config_valid = False
    manager.details.setPlainText("unchanged")
    manager.resolve_selected()
    assert manager.details.toPlainText() == "unchanged"
    manager._config_valid = True
    manager.alias_input.setCurrentIndex(-1)
    manager.details.setPlainText("no selection")
    manager.resolve_selected()
    assert manager.details.toPlainText() == "no selection"
    manager.close()


@pytest.mark.parametrize(
    ("valid", "profiles", "enabled"),
    [(False, (), False), (True, (), False), (True, (SimpleNamespace(alias="deploy"),), True)],
)
def test_ssh_profile_manager_reload_gates_aliases(
    window, monkeypatch, tmp_path, valid, profiles, enabled
):
    monkeypatch.setattr(
        ssh_dialog_module,
        "parse_ssh_config",
        lambda _path: SimpleNamespace(valid=valid, profiles=profiles, warnings=("read notice",)),
    )

    manager = _app_SSHProfileManagerDialog(window, tmp_path / "config")

    assert manager.alias_input.isEnabled() is enabled
    assert manager.alias_input.count() == len(profiles)
    if not valid:
        assert "SSH operations are disabled" in manager.config_status.text()
    manager.close()


def test_ssh_profile_manager_reports_failed_resolution_and_connection(
    window, monkeypatch, tmp_path
):
    profile = SimpleNamespace(alias="deploy", unsupported=())
    monkeypatch.setattr(
        ssh_dialog_module,
        "parse_ssh_config",
        lambda _path: SimpleNamespace(valid=True, profiles=(profile,), warnings=()),
    )
    manager = _app_SSHProfileManagerDialog(window, tmp_path / "config")
    monkeypatch.setattr(
        ssh_dialog_module,
        "resolve_ssh_options",
        lambda _alias, **_kwargs: SimpleNamespace(
            success=False, message="ssh -G failed", stderr="bad config"
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )

    manager.resolve_selected()
    _wait_for_ssh_operation(manager)
    assert "ssh -G failed" in manager.details.toPlainText()
    assert "bad config" in manager.details.toPlainText()

    prompts = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Cancel,
    )
    monkeypatch.setattr(
        ssh_dialog_module, "test_ssh_connection", lambda _alias: prompts.append("called")
    )
    manager.test_selected()
    assert prompts == []

    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        ssh_dialog_module,
        "test_ssh_connection",
        lambda _alias: SimpleNamespace(
            success=False, message="connection failed", stderr="host key rejected"
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, _title, message: messages.append(message),
    )

    manager.test_selected()
    _wait_for_ssh_operation(manager)

    assert len(messages) == 1
    assert "connection failed" in messages[0]
    assert "host key rejected" in messages[0]
    manager.close()


def test_ssh_profile_manager_reports_successful_connection(window, monkeypatch, tmp_path):
    profile = SimpleNamespace(alias="deploy", unsupported=())
    monkeypatch.setattr(
        ssh_dialog_module,
        "parse_ssh_config",
        lambda _path: SimpleNamespace(valid=True, profiles=(profile,), warnings=()),
    )
    manager = _app_SSHProfileManagerDialog(window, tmp_path / "config")
    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    monkeypatch.setattr(
        ssh_dialog_module,
        "test_ssh_connection",
        lambda _alias: SimpleNamespace(success=True, message="Connected", stderr=""),
    )

    manager.test_selected()
    _wait_for_ssh_operation(manager)

    assert messages == ["Connected"]
    manager.close()


@pytest.mark.parametrize(
    ("demo", "pending", "stale"),
    [(True, False, False), (False, True, False), (False, False, True)],
)
def test_sync_replacement_requires_fresh_live_snapshot(qapp, monkeypatch, demo, pending, stale):
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    fake_window = SimpleNamespace(
        demo=demo,
        pending_action=pending,
        snapshot=SimpleNamespace(sessions_stale=stale, sync_observed_at=None, sync=[]),
    )

    app_module.MainWindow.review_sync_replacement(fake_window, "sync-1")

    assert warnings == ["Refresh current native sessions first."]


@pytest.mark.parametrize(
    ("observed_at", "sessions", "expected"),
    [
        (None, [], "Session status is stale. Refresh and review again."),
        (
            _app_datetime(2000, 1, 1, tzinfo=_app_UTC),
            [],
            "Session status is stale. Refresh and review again.",
        ),
        ("fresh", [], "The exact session is no longer loaded."),
        (
            "fresh",
            [{"identifier": "sync-1", "labels": ["malformed"]}],
            "Project-owned sessions must be changed through their native project workflow.",
        ),
        (
            "fresh",
            [{"identifier": "sync-1", "labels": {"io.mutagen.project": "project-1"}}],
            "Project-owned sessions must be changed through their native project workflow.",
        ),
    ],
)
def test_sync_replacement_rejects_stale_missing_or_project_owned_target(
    qapp, monkeypatch, observed_at, sessions, expected
):
    if observed_at == "fresh":
        observed_at = _app_datetime.now(_app_UTC)
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(sessions_stale=False, sync_observed_at=observed_at, sync=sessions),
    )

    app_module.MainWindow.review_sync_replacement(fake_window, "sync-1")

    assert warnings == [expected]


def test_sync_replacement_requires_verified_provenance_and_saved_proposal(qapp, monkeypatch):
    errors = []
    observed_at = _app_datetime.now(_app_UTC)
    session = {"identifier": "sync-1", "labels": {}}
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False, sync_observed_at=observed_at, sync=[session]
        ),
        report_error=errors.append,
        session_provenance=SimpleNamespace(get=lambda _identifier: None),
        conf={},
    )

    app_module.MainWindow.review_sync_replacement(fake_window, "sync-1")

    assert errors == ["This session has no verified local creation provenance."]

    errors.clear()
    fake_window.session_provenance.get = lambda _identifier: SimpleNamespace(
        create_arguments=("sync", "create", "source", "target")
    )
    fake_window.conf = {"session_prefs": {"sync-1": {"configuration_proposal": {}}}}

    app_module.MainWindow.review_sync_replacement(fake_window, "sync-1")

    assert errors == ["Save at least one configuration proposal before replacement."]


@pytest.mark.parametrize(
    ("proposal", "changes", "expected"),
    [
        (
            {"mode": "two-way-safe"},
            (),
            "The native snapshot is incomplete, contains unknown fields, or has no effective changes.",
        ),
        (
            {"mode": "one-way-replica"},
            (SimpleNamespace(path="mode", current="two-way-safe", proposed="one-way-replica"),),
            "Replica mode is a destructive change and cannot use this replacement flow.",
        ),
    ],
)
def test_sync_replacement_rejects_noop_and_replica_proposals(
    window, monkeypatch, proposal, changes, expected
):
    identifier = "sync-exact-1"
    window.demo = False
    window.pending_action = False
    window.snapshot = SimpleNamespace(
        sessions_stale=False,
        sync_observed_at=datetime.now(_app_UTC),
        sync=[{"identifier": identifier, "labels": {}}],
    )
    window.conf = {"session_prefs": {identifier: {"configuration_proposal": proposal}}}
    monkeypatch.setattr(
        window.session_provenance,
        "get",
        lambda _identifier: SimpleNamespace(
            create_arguments=("sync", "create", "--mode=two-way-safe", "source", "target")
        ),
    )
    monkeypatch.setattr(
        window.client,
        "command",
        lambda *_args, **_kwargs: "--mode string (two-way-safe|one-way-replica)",
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_sync_configuration",
        lambda _session: {"mode": "two-way-safe"},
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "render_sync_replacement_arguments",
        lambda *_args: ("sync", "create", "--mode=one-way-replica", "source", "target"),
    )
    monkeypatch.setattr(
        session_actions_controller_module, "from_session_dict", lambda *_args, **_kwargs: object()
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "validate_native_command_snapshot",
        lambda *_args, **_kwargs: SimpleNamespace(snapshot_inputs_complete=True),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "build_reconfiguration_preview",
        lambda *_args, **_kwargs: SimpleNamespace(source_sha256="source-hash", changes=changes),
    )
    errors = []
    monkeypatch.setattr(window, "report_error", errors.append)

    window._review_sync_replacement(
        identifier, help_text="--mode string (two-way-safe|one-way-replica)"
    )

    assert errors == [expected]
    assert window.pending_action is False


def test_sync_replacement_cancels_prepared_plan_without_consent(qapp, monkeypatch):
    observed_at = _app_datetime.now(_app_UTC)
    session = {"identifier": "sync-1", "labels": {}}
    plan = SimpleNamespace(plan_id="plan-1", target_ids=("sync-1",))
    cancellations = []
    fake_client = SimpleNamespace(
        command=lambda *_args, **_kwargs: "Options:\n  --sync-mode=<mode>\n",
        action_planner=SimpleNamespace(
            prepare=lambda _request: plan,
            cancel=cancellations.append,
        ),
    )
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False, sync_observed_at=observed_at, sync=(session,)
        ),
        session_provenance=SimpleNamespace(
            get=lambda _identifier: SimpleNamespace(
                create_arguments=("sync", "create", "source", "target")
            )
        ),
        conf={"session_prefs": {"sync-1": {"configuration_proposal": {"mode": "two-way-safe"}}}},
        client=fake_client,
        report_error=lambda _message: pytest.fail("unexpected replacement error"),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_sync_configuration",
        lambda _session: {"mode": "two-way-safe"},
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "render_sync_replacement_arguments",
        lambda *_args: ["sync", "create", "--sync-mode=two-way-safe", "source", "target"],
    )
    monkeypatch.setattr(
        session_actions_controller_module, "from_session_dict", lambda *_args, **_kwargs: object()
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "validate_native_command_snapshot",
        lambda *_args, **_kwargs: SimpleNamespace(snapshot_inputs_complete=True),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "build_reconfiguration_preview",
        lambda *_args, **_kwargs: SimpleNamespace(
            source_sha256="source-hash",
            changes=(
                SimpleNamespace(path="mode", current="two-way-safe", proposed="two-way-safe"),
            ),
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.No,
    )

    app_module.MainWindow._review_sync_replacement(
        fake_window, "sync-1", help_text="Options:\n  --sync-mode=<mode>\n"
    )

    assert cancellations == ["plan-1"]
    assert fake_window.pending_action is False


def test_close_event_defers_application_exit_while_worker_is_active(window):
    window._allow_exit = True
    window.workers.add(object())
    event = QCloseEvent()

    try:
        window.closeEvent(event)
        assert not event.isAccepted()
        assert window._shutdown_pending
        assert window._refresh_cancel_event.is_set()
    finally:
        window.workers.clear()
        window._shutdown_pending = False
        window._refresh_cancel_event.clear()


def test_endpoint_session_selector_and_details_follow_language(window):
    window.set_page(9)
    window.update_endpoint_sessions(window.snapshot)
    assert window.endpoint_combo.count() > 0
    window.apply_ui_language("cs")

    current = window.endpoint_combo.currentIndex()
    tooltip_role = _app_Qt.ItemDataRole.ToolTipRole
    assert "Sledování změn" not in window.endpoint_combo.currentText()
    assert "Stav: Sledování změn" in window.endpoint_combo.itemData(current, tooltip_role)
    assert "Sledování změn" in window.endpoint_status.text()
    assert window.endpoint_cards["left"]["conn"].text() == "● Připojeno"

    window.apply_ui_language("en")

    assert "Watching" not in window.endpoint_combo.currentText()
    assert "Status: Watching" in window.endpoint_combo.itemData(current, tooltip_role)
    assert "Watching" in window.endpoint_status.text()
    assert window.endpoint_cards["left"]["conn"].text() == "● Connected"


def test_endpoint_selector_keeps_exact_ids_and_preserves_filter_draft(window):
    base = dict(window.snapshot.sync[0])
    first = {**base, "identifier": "sync-a-long-id", "name": "Duplicate"}
    second = {**base, "identifier": "sync-b-long-id", "name": "Duplicate"}
    unique = {**base, "identifier": "sync-unique-id", "name": "Unique"}
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=[first, second, unique]))
    window.set_page(9)
    window.apply_ui_language("cs")

    combo = window.endpoint_combo
    identity_role = _app_Qt.ItemDataRole.UserRole
    search_role = int(identity_role) + 1
    indexes = {combo.itemData(index, identity_role)[1]: index for index in range(combo.count())}
    first_index = indexes["sync-a-long-id"]
    unique_index = indexes["sync-unique-id"]
    first_text = combo.itemText(first_index)
    first_tooltip = combo.itemData(first_index, _app_Qt.ItemDataRole.ToolTipRole)

    assert first_text.startswith("Synchronizace · Duplicate (sync-a-l)")
    assert "sync-a-long-id" in first_tooltip
    assert "Stav: " in first_tooltip
    assert "sync-a-long-id" in combo.itemData(first_index, search_role)
    assert combo.itemData(first_index, identity_role) == ("sync", "sync-a-long-id")
    assert "sync-unique-id" not in combo.itemText(unique_index)

    combo.setEditText("pending endpoint filter")
    combo.lineEdit().setCursorPosition(8)
    changed = [{**first, "name": "Duplicate updated"}, second, unique]
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=changed))

    assert combo.currentText() == "pending endpoint filter"
    assert combo.lineEdit().cursorPosition() == 8


def test_endpoint_selector_localizes_forwarding_tooltip_labels(window):
    seed = dict(window.snapshot.sync[0])
    forward = {
        **seed,
        "identifier": "forward-tooltip-id",
        "name": "Forwarding tooltip",
        "source": {"protocol": 0, "path": "localhost:8080"},
        "destination": {"protocol": 1, "host": "remote.example", "path": "/srv/data"},
    }
    window.apply_snapshot(replace(window.snapshot, sync=[], forward=[forward]))
    window.set_page(9)
    window.apply_ui_language("cs")

    combo = window.endpoint_combo
    identity_role = _app_Qt.ItemDataRole.UserRole
    tooltip_role = _app_Qt.ItemDataRole.ToolTipRole
    index = next(
        i
        for i in range(combo.count())
        if combo.itemData(i, identity_role) == ("forward", "forward-tooltip-id")
    )
    tooltip = combo.itemData(index, tooltip_role)
    assert "Stav: " in tooltip
    assert "Zdroj: " in tooltip
    assert "Cíl: " in tooltip
    assert "Source:" not in tooltip
    assert "Destination:" not in tooltip

    window.apply_ui_language("en")
    index = next(
        i
        for i in range(combo.count())
        if combo.itemData(i, identity_role) == ("forward", "forward-tooltip-id")
    )
    tooltip = combo.itemData(index, tooltip_role)
    assert "Status: " in tooltip
    assert "Source: " in tooltip
    assert "Destination: " in tooltip
    assert "Zdroj:" not in tooltip
    assert "Cíl:" not in tooltip


def test_selected_session_uses_native_id_when_display_name_collides(window):
    first = {"identifier": "sync-first", "name": "sync-target"}
    second = {"identifier": "sync-target", "name": "Duplicate"}
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=[first, second]))

    row = window.sync_table.model().row_for_identifier("sync-first")
    window.sync_table.selectRow(row)

    assert window.selected_session("sync") is first


def test_fill_table_preserves_exact_selection_and_clears_removed_session(window):
    first = {"identifier": "sync-first", "name": "First"}
    second = {"identifier": "sync-second", "name": "Second"}
    table = window.sync_table

    window.fill_table(table, [first, second], "sync")
    selected_row = table.model().row_for_identifier("sync-second")
    assert selected_row >= 0
    table.selectRow(selected_row)
    table.setCurrentIndex(table.model().index(selected_row, 0))
    assert (
        table.currentIndex().siblingAtColumn(0).data(_app_Qt.ItemDataRole.UserRole) == "sync-second"
    )
    window.fill_table(table, [first, second], "sync")
    assert (
        table.currentIndex().siblingAtColumn(0).data(_app_Qt.ItemDataRole.UserRole) == "sync-second"
    )

    window.fill_table(table, [first], "sync")
    assert not table.selectionModel().hasSelection()


def test_metric_chart_preserves_missing_measurements_instead_of_drawing_zero(window):
    chart = window.cpu_chart
    chart.set_data([(1.0, None, None), (2.0, 5.0, None)])

    assert list(chart.points) == [(1.0, None, None), (2.0, 5.0, None)]
    assert chart.amount(None) == "—"
    assert not chart.grab().isNull()


def test_advanced_forward_overwrite_discloses_remote_path_is_uninspected(qapp, monkeypatch):
    dialog = SessionDialog("forward", ui_mode="advanced")
    dialog.a.setText("operator@example.test:unix:/run/mutagen-forward.sock")
    dialog.b.setText("tcp:localhost:8080")
    dialog.socket_overwrite_source.setCurrentIndex(
        dialog.socket_overwrite_source.findData("overwrite")
    )
    warnings = []

    def capture_warning(*args):
        warnings.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(_app_QMessageBox, "warning", capture_warning)
    dialog.validate()

    assert len(warnings) == 1
    assert "remote path not inspected" in warnings[0][2]
    dialog.close()


def test_forward_favorites_action_uses_selected_language(window):
    window.set_page(2)
    window.apply_ui_language("cs")
    window.forward_table.selectRow(0)

    assert window.forward_favorite_button.text() == "☆ Přidat k oblíbeným"


def test_settings_page_is_lazy_without_changing_its_route(window):
    assert window.pages.count() == 11
    assert not window.pages.is_page_built(5)

    window.set_page(5)

    assert window.pages.is_page_built(5)
    assert window.pages.currentIndex() == 5
    assert window.page_name.text() == "Settings"

    window.set_page(0)
    window.set_page(5)
    assert window.pages.widget(5) is not None


def test_settings_page_builder_is_exported_from_its_ui_module():
    from mutaui.ui.settings_page import build_settings_page

    assert _app_build_settings_page is build_settings_page


def test_settings_exposes_ssh_and_portable_data_tools(window):
    window.set_page(5)
    titles = {button.text() for button in window.findChildren(_app_QPushButton)}

    assert "Inspect SSH Profiles…" in titles
    assert "Export Portable Bundle…" in titles
    assert "Import Portable Bundle…" in titles
    assert "Import and Export" in {widget.text() for widget in window.findChildren(_app_QLabel)}


def test_health_settings_persist_and_update_tracker_without_running_recovery(window, monkeypatch):
    saved = []
    monkeypatch.setattr(pages_controller_module, "write_settings", lambda values: saved.append(values))
    page = window.alerts_page()
    window.health_mode.setCurrentIndex(window.health_mode.findData("assisted"))
    window.health_failure_count.setValue(4)
    window.health_failure_elapsed.setValue(180)
    window.quiet_hours_enabled.setChecked(True)
    window.quiet_hours_start.setTime(_app_QTime(21, 30))
    window.quiet_hours_end.setTime(_app_QTime(6, 45))

    window.save_alert_rules()

    assert saved[-1]["health_mode"] == "assisted"
    assert window.conf["health_mode"] == "assisted"
    assert window.health_tracker.policy.mode == "assisted"
    assert window.health_tracker.policy.failure_count_threshold == 4
    assert window.health_tracker.policy.failure_elapsed_seconds == 180
    assert window.conf["quiet_hours_enabled"] is True
    assert window.conf["quiet_hours_start"] == "21:30"
    assert window.conf["quiet_hours_end"] == "06:45"
    assert not window.pending_action
    page.close()


def test_health_description_localizes_and_describes_auto_safe_as_informational(window):
    previous_language = _app_active_language()
    page = None
    try:
        _app_set_active_language("cs")
        page = window.alerts_page()
        descriptions = [
            widget.text()
            for widget in page.findChildren(_app_QLabel)
            if "Auto-safe" in widget.text()
        ]

        assert len(descriptions) == 1
        assert "Auto-safe pouze zaznamenává" in descriptions[0]
        assert "nespouští příkazy ani nemění relace nebo soubory" in descriptions[0]
        assert "triggers non-invasive" not in descriptions[0]
        tooltip = _app_setting_tooltip("health_mode", "cs")
        assert "read-only" not in tooltip
        assert "přesného session" not in tooltip
        assert "nespouští příkazy" in tooltip.casefold()
    finally:
        if page is not None:
            page.close()
        _app_set_active_language(previous_language)


def test_portable_bundle_actions_export_and_import_settings(window, tmp_path, monkeypatch):
    from mutaui.adapters.settings import load_settings, write_settings
    from mutaui.services.connection_profiles import ConnectionProfileStore, load_profile_store
    from mutaui.services.portable_bundle import build_bundle, load_bundle

    profile_path = _app_settings_path().with_name("connection-profiles.json")
    outgoing = ConnectionProfileStore(profile_path)
    outgoing.create("Outgoing", "./source", "deploy@host:/dest", kind="sync")
    exported_path = tmp_path / "portable.json"
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(exported_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args, **_kwargs: _app_QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(_app_QMessageBox, "information", lambda *_args: None)

    window.export_portable_bundle()

    exported = load_bundle(exported_path.read_bytes())
    assert exported.valid
    assert len(exported.data["items"]["connection_profiles"]) == 1

    incoming_store = ConnectionProfileStore(tmp_path / "incoming-profiles.json")
    incoming = incoming_store.create("Incoming", "./input", "host:/output", kind="sync")
    incoming_path = tmp_path / "incoming.json"
    imported_favorites = {"sync": ["sync-imported"], "forward": ["forward-imported"]}
    incoming_path.write_text(
        build_bundle(
            [incoming],
            {"theme": "dark", "alerts": False, "favorites": imported_favorites},
            app_version="8.2",
        ).text,
        encoding="utf-8",
    )
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(incoming_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        PortableImportPreviewDialog,
        "exec",
        lambda _dialog: _app_QDialog.DialogCode.Accepted,
    )
    monkeypatch.setattr(
        PortableImportPreviewDialog,
        "profile_choices",
        lambda _dialog: {incoming.id: "create"},
    )
    monkeypatch.setattr(
        PortableImportPreviewDialog,
        "selected_preferences",
        lambda _dialog: {"theme", "alerts", "favorites"},
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args, **_kwargs: _app_QMessageBox.StandardButton.Yes,
    )
    current_settings_path = _app_settings_path()
    write_settings(
        current_settings_path,
        {
            "schema_version": 1,
            "theme": "light",
            "session_prefs": {"local-id": {"note": "local note", "notifications": False}},
        },
    )
    window.conf["theme"] = "light"
    window.set_page(5)
    window.theme_input.setCurrentIndex(window.theme_input.findData("light"))

    window.import_portable_bundle()

    assert incoming.id in {profile.id for profile in load_profile_store(profile_path).profiles}
    current = load_settings(current_settings_path).values
    assert current["theme"] == "dark"
    assert window.theme_input.currentData() == "dark"
    assert current["alerts"] is False
    assert window.conf["alerts"] is False
    assert window.alert_input.isChecked() is False
    assert current["favorites"] == imported_favorites
    assert window.favorites == {kind: set(ids) for kind, ids in imported_favorites.items()}
    assert current["session_prefs"]["local-id"]["note"] == "local note"


def test_portable_import_staging_failure_leaves_profile_unchanged(window, tmp_path, monkeypatch):
    from mutaui.adapters.settings import write_settings
    from mutaui.services.connection_profiles import ConnectionProfileStore
    from mutaui.services.portable_bundle import apply_profile_import, build_bundle

    settings_file = _app_settings_path()
    profiles_file = settings_file.with_name("connection-profiles.json")
    store = ConnectionProfileStore(profiles_file)
    store.create("Existing", "./existing", "./destination", kind="sync")
    profiles_before = profiles_file.read_bytes()
    write_settings(settings_file, {"theme": "light"})
    settings_before = settings_file.read_bytes()
    incoming = ConnectionProfileStore(tmp_path / "incoming.json").create(
        "Incoming", "./incoming", "./remote", kind="sync"
    )
    source = tmp_path / "bundle.json"
    imported_favorites = {"sync": ["incoming-sync"], "forward": ["incoming-forward"]}
    source.write_text(
        build_bundle(
            [incoming],
            {"theme": "dark", "alerts": False, "favorites": imported_favorites},
            app_version="8.2",
        ).text,
        encoding="utf-8",
    )

    class Preview:
        def __init__(self, *_args):
            pass

        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return {"theme", "alerts", "favorites"}

        def profile_choices(self):
            return {incoming.id: "create"}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

    real_apply = apply_profile_import

    def write_then_fail(*args):
        real_apply(*args)
        raise ValueError("injected failure after profile write")

    warnings = []
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (str(source), "JSON"))
    monkeypatch.setattr(settings_bundle_controller_module, "PortableImportPreviewDialog", Preview)
    monkeypatch.setattr(settings_bundle_controller_module, "apply_profile_import", write_then_fail)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    window.set_page(5)
    window.conf.update(theme="light", alerts=True)
    window.alert_input.setChecked(True)
    kept_favorites = {"sync": {"kept-sync"}, "forward": {"kept-forward"}}
    window.favorites = {kind: set(ids) for kind, ids in kept_favorites.items()}

    window.import_portable_bundle()

    assert incoming.id not in {
        profile.id for profile in ConnectionProfileStore(profiles_file).profiles
    }
    assert profiles_file.read_bytes() == profiles_before
    assert settings_file.read_bytes() == settings_before
    assert len(warnings) == 1
    assert "injected failure after profile write" in warnings[0]
    assert window.conf["alerts"] is True
    assert window.alert_input.isChecked() is True
    assert window.favorites == kept_favorites
    assert not settings_file.with_name(settings_file.name + ".last-valid.bak").exists()


def test_settings_tooltips_use_registry_metadata(window):
    window.set_page(5)
    assert window.interval_input.toolTip() == _app_setting_tooltip("interval", "en")
    assert window.theme_input.toolTip() == _app_setting_tooltip("theme", "en")

    window.set_page(8)
    assert window.cpu_alert_limit.toolTip() == _app_setting_tooltip("cpu_alert_limit", "en")


@pytest.fixture
def global_yaml_mode(window):
    window.demo = False


def test_settings_page_loads_global_mutagen_yaml_without_saving(tmp_path, window, global_yaml_mode):
    config = tmp_path / "mutagen.yml"
    original = b"# keep\nsync:\n  defaults:\n    watch: true\n"
    config.write_bytes(original)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))

    window.load_global_config()
    _wait_for_global_yaml(window)

    assert window.global_config_editor.toPlainText().startswith("# keep")
    assert window._global_config_snapshot.valid
    assert "SHA-256" not in window.global_config_status.text()
    assert window._global_config_snapshot.sha256 in window.global_config_status.toolTip()
    assert config.read_bytes() == original


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("change_path", [False, True])
def test_global_yaml_load_preserves_unsaved_draft_until_explicit_discard(
    tmp_path, monkeypatch, window, global_yaml_mode, language, change_path
):
    first = tmp_path / "first.yml"
    second = tmp_path / "second.yml"
    first.write_bytes(b"# original\r\nsync: {}\r\n")
    second.write_bytes(b"# second\nsync: {}\n")
    window.set_page(5)
    window.apply_ui_language(language)
    window.global_config_path_input.setText(str(first))
    prompts = []
    answer = [_app_QMessageBox.StandardButton.No]

    def question(*args):
        prompts.append(args)
        return answer[0]

    monkeypatch.setattr(_app_QMessageBox, "question", question)
    window.load_global_config()
    _wait_for_global_yaml(window)
    window.load_global_config()
    _wait_for_global_yaml(window)
    assert prompts == [], "First load and unchanged CRLF source must not prompt."
    draft = "# unsaved\nsync: {}\n"
    window.global_config_editor.setPlainText(draft)
    old_snapshot = window._global_config_snapshot
    if change_path:
        window.global_config_path_input.setText(str(second))
    window.load_global_config()
    _wait_for_global_yaml(window)
    assert window.global_config_editor.toPlainText() == draft
    assert window._global_config_snapshot is old_snapshot
    assert not window.global_config_editor.isReadOnly()
    assert len(prompts) == 1
    assert prompts[0][-1] == _app_QMessageBox.StandardButton.No
    assert prompts[0][1] == preferences_module.translate_text(
        "Discard unsaved global YAML?", language
    )
    answer[0] = _app_QMessageBox.StandardButton.Yes
    window.load_global_config()
    _wait_for_global_yaml(window)
    assert len(prompts) == 2
    assert window.global_config_editor.toPlainText() == (
        "# second\nsync: {}\n" if change_path else "# original\nsync: {}\n"
    )
    assert first.read_bytes() == b"# original\r\nsync: {}\r\n"
    assert second.read_bytes() == b"# second\nsync: {}\n"

def test_global_yaml_discard_consent_does_not_cover_new_path_or_draft(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    first = tmp_path / "first.yml"
    second = tmp_path / "second.yml"
    first.write_text("sync: {}\n", encoding="utf-8")
    second.write_text("# other\nsync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(first))
    window.load_global_config()
    _wait_for_global_yaml(window)
    old_snapshot = window._global_config_snapshot
    window.global_config_editor.setPlainText("# initial draft\nsync: {}\n")

    def stale_consent(*_args):
        window.global_config_path_input.setText(str(second))
        window.global_config_editor.setPlainText("# newer draft\nsync: {}\n")
        return _app_QMessageBox.StandardButton.Yes

    monkeypatch.setattr(_app_QMessageBox, "question", stale_consent)
    window.load_global_config()
    _wait_for_global_yaml(window)
    assert window._global_config_snapshot is old_snapshot
    assert window.global_config_editor.toPlainText() == "# newer draft\nsync: {}\n"
    assert not window.global_config_editor.isReadOnly()

def test_global_yaml_editor_defaults_to_mutagens_native_user_config(window, global_yaml_mode):
    window.set_page(5)

    assert window.global_config_path_input.text() == str(_app_Path.home() / ".mutagen.yml")


def test_invalid_global_yaml_opens_read_only_recovery_view_and_copy(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    config = tmp_path / "mutagen.yml"
    source = "sync: [broken\n"
    config.write_text(source, encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: None)
    captured = {}

    def inspect_dialog(dialog):
        captured["source"] = dialog.findChild(QPlainTextEdit, "globalYamlRecoverySource")
        captured["copy"] = dialog.findChild(QPushButton, "copyGlobalYamlRecovery")
        return 0

    monkeypatch.setattr(_app_QDialog, "exec", inspect_dialog)
    window.load_global_config()
    _wait_for_global_yaml(window)

    assert window._global_config_snapshot.valid is False
    assert window.global_config_editor.isReadOnly()
    window.show_global_yaml_recovery()
    assert captured["source"].toPlainText() == source
    assert captured["source"].isReadOnly()
    captured["copy"].click()
    assert _app_QApplication.clipboard().text().replace("\r\n", "\n") == source
    assert config.read_text(encoding="utf-8") == source


@pytest.mark.parametrize(
    ("choice", "expected_editor", "expected_baseline"),
    [
        ("Reload external changes", "external", "external"),
        ("Compare with draft", "draft", "original"),
        ("Keep draft and merge manually", "draft", "external"),
        ("Cancel", "draft", "original"),
    ],
)
def test_global_yaml_external_change_offers_reload_merge_or_cancel(
    tmp_path, monkeypatch, window, choice, expected_editor, expected_baseline, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync:\n  defaults:\n    watch: true\n"
    external = b"sync:\n  defaults:\n    watch: false\n"
    draft = "sync:\n  defaults:\n    watch: true\n    probeMode: accelerated\n"
    config.write_bytes(original)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.load_global_config()
    _wait_for_global_yaml(window)
    original_snapshot = window._global_config_snapshot
    window.global_config_editor.setPlainText(draft)
    config.write_bytes(external)

    selected_buttons = []

    def execute_dialog(dialog):
        if not selected_buttons:
            label = "Save reviewed changes"
        elif choice == "Compare with draft" and len(selected_buttons) > 1:
            label = "Cancel"
        else:
            label = choice
        selected_buttons.append(
            next(button for button in dialog.buttons() if button.text() == label)
        )
        return 0

    monkeypatch.setattr(_app_QMessageBox, "exec", execute_dialog)
    monkeypatch.setattr(_app_QMessageBox, "clickedButton", lambda _dialog: selected_buttons[-1])
    compared = []
    monkeypatch.setattr(
        global_config_editor,
        "show_config_compare_dialog",
        lambda _parent, external_text, draft_text: compared.append((external_text, draft_text)),
    )

    window.preview_global_config()
    _wait_for_global_yaml(window)

    assert config.read_bytes() == external
    if expected_editor == "external":
        assert window.global_config_editor.toPlainText() == external.decode()
    else:
        assert window.global_config_editor.toPlainText() == draft
    expected_baseline_bytes = external if expected_baseline == "external" else original
    assert window._global_config_snapshot.raw_bytes == expected_baseline_bytes
    if expected_baseline == "original":
        assert window._global_config_snapshot is original_snapshot
    if choice == "Compare with draft":
        assert compared == [(external.decode(), draft)]
        assert len(selected_buttons) == 3  # save, compare, explicit cancel
        assert "Your draft was kept" in window.global_config_status.text()


def _wait_for_global_yaml(window):
    deadline = _app_time.monotonic() + 5
    while window._global_yaml_busy and _app_time.monotonic() < deadline:
        QTest.qWait(10)
    assert not window._global_yaml_busy


@pytest.mark.parametrize("source", [b"x" * (4 * 1024 * 1024 + 1), b"\xff\xfe\xfd"])
def test_global_yaml_recovery_does_not_offer_missing_text(
    tmp_path, monkeypatch, window, source, global_yaml_mode
):
    config = tmp_path / "mutagen.yml"
    config.write_bytes(source)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: None)
    captured = {}

    def inspect_dialog(dialog):
        captured["source"] = dialog.findChild(QPlainTextEdit, "globalYamlRecoverySource")
        captured["copy"] = dialog.findChild(QPushButton, "copyGlobalYamlRecovery")
        captured["guidance"] = [child.text() for child in dialog.findChildren(_app_QLabel)]
        return 0

    monkeypatch.setattr(_app_QDialog, "exec", inspect_dialog)
    window.load_global_config()
    _wait_for_global_yaml(window)

    assert window._global_config_snapshot.text is None
    assert window.global_config_editor.toPlainText() == ""
    window.show_global_yaml_recovery()
    assert captured["source"].toPlainText() == ""
    assert not captured["copy"].isEnabled()
    assert any("source text is unavailable" in text.lower() for text in captured["guidance"])
    assert any("external editor" in text.lower() for text in captured["guidance"])
    assert config.read_bytes() == source


@pytest.mark.parametrize(
    ("language", "expected_status"),
    [
        ("en", "Source text unavailable; preserved editor draft is not loaded source."),
        ("cs", "Text zdroje není dostupný; zachovaný návrh v editoru není načtený zdroj."),
    ],
)
def test_global_yaml_reload_preserves_draft_when_source_text_is_unavailable(
    tmp_path, monkeypatch, window, language, expected_status, global_yaml_mode
):
    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"\xff\xfe\xfd")
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.set_page(5)
    window.apply_ui_language(language)
    window.global_config_path_input.setText(str(config))
    window.global_config_editor.setPlainText(draft)
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: None)

    window.load_global_config()
    _wait_for_global_yaml(window)

    assert window._global_config_snapshot.text is None
    assert window.global_config_editor.toPlainText() == draft
    assert window.global_config_editor.isReadOnly()
    assert window.global_config_status.text() == expected_status
    assert config.read_bytes() == b"\xff\xfe\xfd"


def test_global_yaml_reload_loads_valid_empty_source(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.global_config_editor.setPlainText("old draft")
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: None)

    window.load_global_config()
    _wait_for_global_yaml(window)

    assert window._global_config_snapshot.text == ""
    assert window.global_config_editor.toPlainText() == ""
    assert not window.global_config_editor.isReadOnly()


@pytest.mark.parametrize("source", [b"\xff\xfe\xfd", b""])
def test_global_yaml_conflict_only_offers_actions_supported_by_latest_text(
    monkeypatch, window, source, global_yaml_mode
):
    from mutaui.adapters.yaml_config import parse_yaml_bytes
    from mutaui.adapters.yaml_config_editor import ConcurrentConfigChange
    from mutaui.ui import global_config_editor

    latest = parse_yaml_bytes(source)
    assert latest.text == (None if source else "")
    window.set_page(5)
    window.global_config_editor.setPlainText("draft must survive")
    window._global_config_snapshot = original_snapshot = object()
    captured = {}

    def inspect_dialog(dialog):
        captured["details"] = dialog.detailedText()
        captured["buttons"] = [button.text() for button in dialog.buttons()]
        captured["cancel"] = next(
            button for button in dialog.buttons() if button.text() == "Cancel"
        )
        return 0

    monkeypatch.setattr(_app_QMessageBox, "exec", inspect_dialog)
    monkeypatch.setattr(_app_QMessageBox, "clickedButton", lambda _dialog: captured["cancel"])

    global_config_editor._handle_yaml_conflict(window, ConcurrentConfigChange(latest))

    assert window.global_config_editor.toPlainText() == "draft must survive"
    assert window._global_config_snapshot is original_snapshot
    if source:
        assert captured["details"] == latest.error
        assert set(captured["buttons"]) == {
            "Reload external changes",
            "Cancel",
            "Show Details...",
        }
    else:
        assert captured["details"] == ""
        assert set(captured["buttons"]) == {
            "Reload external changes",
            "Compare with draft",
            "Keep draft and merge manually",
            "Cancel",
        }


def test_global_yaml_conflict_can_reload_when_latest_text_is_unavailable(
    monkeypatch, window, global_yaml_mode
):
    from mutaui.adapters.yaml_config import parse_yaml_bytes
    from mutaui.adapters.yaml_config_editor import ConcurrentConfigChange
    from mutaui.ui import global_config_editor

    window.set_page(5)
    window.global_config_editor.setPlainText("draft must survive until reload")
    reloads = []
    monkeypatch.setattr(
        global_config_editor,
        "load_global_config",
        lambda _host, *, discard_confirmed=False: reloads.append(discard_confirmed),
    )

    def select_reload(dialog):
        return next(
            button for button in dialog.buttons() if button.text() == "Reload external changes"
        )

    monkeypatch.setattr(_app_QMessageBox, "exec", lambda _dialog: 0)
    monkeypatch.setattr(_app_QMessageBox, "clickedButton", select_reload)

    global_config_editor._handle_yaml_conflict(
        window, ConcurrentConfigChange(parse_yaml_bytes(b"\xff\xfe\xfd"))
    )

    assert reloads == [True]


def test_global_yaml_load_runs_off_gui_thread(tmp_path, monkeypatch, window, global_yaml_mode):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    real_load = global_config_editor.load_yaml_file
    worker_started = threading.Event()
    worker_on_gui_thread = []

    def slow_load(path):
        worker_started.set()
        worker_on_gui_thread.append(threading.current_thread() is threading.main_thread())
        threading.Event().wait(0.15)
        return real_load(path)

    monkeypatch.setattr(global_config_editor, "load_yaml_file", slow_load)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))

    started_at = _app_time.monotonic()
    window.load_global_config()
    submit_duration = _app_time.monotonic() - started_at

    assert worker_started.wait(1)
    _wait_for_global_yaml(window)
    assert submit_duration < 0.1
    assert worker_on_gui_thread == [False]
    assert window._global_config_snapshot.valid


def test_global_yaml_cancel_after_preview_does_not_write_and_unlocks_editor(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    config.write_bytes(original)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.load_global_config()
    _wait_for_global_yaml(window)
    window.global_config_editor.setPlainText("sync:\n  defaults:\n    watch: true\n")
    applied = []
    monkeypatch.setattr(
        global_config_editor, "apply_yaml_edit", lambda preview, **kwargs: applied.append(preview)
    )
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda _dialog: 0)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button
            for button in dialog.buttons()
            if dialog.buttonRole(button) == _app_QMessageBox.ButtonRole.RejectRole
        ),
    )

    window.preview_global_config()
    _wait_for_global_yaml(window)

    assert not applied
    assert config.read_bytes() == original
    assert window.global_config_editor.toPlainText() == "sync:\n  defaults:\n    watch: true\n"
    assert not window.global_config_editor.isReadOnly()
    assert not window._global_yaml_busy


def test_global_yaml_preview_and_save_callbacks_run_in_gui_thread(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.load_global_config()
    _wait_for_global_yaml(window)
    window.global_config_editor.setPlainText("sync:\n  defaults:\n    watch: true\n")
    callback_threads = []
    original_set_status = global_config_editor._set_yaml_status

    def observe_status_update(host, text, details=""):
        if text == "Saved safely.":
            callback_threads.append(threading.get_ident())
        original_set_status(host, text, details)

    monkeypatch.setattr(global_config_editor, "_set_yaml_status", observe_status_update)
    monkeypatch.setattr(
        _app_QMessageBox,
        "exec",
        lambda _dialog: callback_threads.append(threading.get_ident()) or 0,
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button
            for button in dialog.buttons()
            if dialog.buttonRole(button) == _app_QMessageBox.ButtonRole.AcceptRole
        ),
    )

    gui_thread_id = threading.get_ident()
    window.preview_global_config()
    _wait_for_global_yaml(window)

    assert callback_threads == [gui_thread_id, gui_thread_id]
    assert "Saved safely" in window.global_config_status.text()
    backups = list(config.parent.glob("mutagen.yml.*.bak"))
    assert not backups
    assert "watch: true" in config.read_text(encoding="utf-8")


def test_stale_global_yaml_load_cannot_replace_new_path_or_draft(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    submitted = []

    def defer(_host, work, on_result, on_error):
        submitted.append((work, on_result, on_error))

    monkeypatch.setattr(global_config_editor, "submit_background_task", defer)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.load_global_config()

    window.global_config_path_input.setText(str(tmp_path / "other.yml"))
    window.global_config_editor.setPlainText("new draft")
    work, on_result, _ = submitted.pop()
    on_result(work())

    assert getattr(window, "_global_config_snapshot", None) is None
    assert window.global_config_editor.toPlainText() == "new draft"
    assert not window._global_yaml_busy


def test_global_yaml_preview_requires_snapshot_path_match(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window.load_global_config()
    _wait_for_global_yaml(window)
    window.global_config_path_input.setText(str(tmp_path / "other.yml"))
    informed = []
    monkeypatch.setattr(_app_QMessageBox, "information", lambda *_args: informed.append(True))

    window.preview_global_config()

    assert informed
    assert not window._global_yaml_busy
    assert config.read_text(encoding="utf-8") == "sync: {}\n"


def test_global_yaml_submit_failure_and_shutdown_leave_editor_unlocked(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: None)
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("pool stopped")),
    )

    window.load_global_config()
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()

    window._shutdown_pending = True
    window.load_global_config()
    assert not window._global_yaml_busy


@pytest.mark.parametrize(
    ("language", "status_text"),
    [
        (
            "en",
            "Saved to {path}, but the reloaded source is invalid: external invalid replacement. The editor still contains your draft, not loaded source.",
        ),
        (
            "cs",
            "Soubor byl uložen do {path}, ale znovu načtený zdroj je neplatný: external invalid replacement. Editor stále obsahuje váš návrh, nikoli načtený zdroj.",
        ),
    ],
)
def test_global_yaml_save_tracks_target_and_preserves_draft_on_invalid_reload(
    tmp_path, monkeypatch, window, language, status_text, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    config.write_bytes(original)
    snapshot = global_config_editor.load_yaml_file(config)
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.set_page(5)
    window.apply_ui_language(language)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = snapshot
    window.global_config_editor.setPlainText(draft)
    submitted = []

    def defer(_host, work, on_result, on_error):
        submitted.append((work, on_result, on_error))

    monkeypatch.setattr(global_config_editor, "submit_background_task", defer)
    monkeypatch.setattr(
        _app_QMessageBox,
        "exec",
        lambda _dialog: 0,
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button
            for button in dialog.buttons()
            if dialog.buttonRole(button) == _app_QMessageBox.ButtonRole.AcceptRole
        ),
    )
    monkeypatch.setattr(
        global_config_editor,
        "load_yaml_file",
        lambda _path: SimpleNamespace(
            valid=False, text=None, error="external invalid replacement", source_path=str(config)
        ),
    )

    window.preview_global_config()
    work, on_result, _ = submitted.pop()
    on_result(work())
    assert window.global_config_path_input.isEnabled() is False
    window.global_config_path_input.setText(str(tmp_path / "new-selection.yml"))
    work, on_result, _ = submitted.pop()
    on_result(work())

    assert not window._global_yaml_busy
    assert window.global_config_editor.toPlainText() == draft
    assert window.global_config_path_input.text() == str(tmp_path / "new-selection.yml")
    assert window.global_yaml_recovery_button.isEnabled()
    assert window.global_config_status.text() == status_text.format(path=config)
    assert "SHA-256" not in window.global_config_status.text()
    assert window.global_config_editor.isReadOnly()
    assert config.read_bytes() != original


@pytest.mark.parametrize(
    ("language", "status_text"),
    [
        (
            "en",
            "Saved to {path}, but could not reload the file. The editor still contains your draft, which is not verified as the current source: reload denied",
        ),
        (
            "cs",
            "Soubor byl uložen do {path}, ale nepodařilo se jej znovu načíst. Editor stále obsahuje váš návrh, který není ověřen jako aktuální zdroj: reload denied",
        ),
    ],
)
def test_global_yaml_save_reload_error_keeps_draft_and_stale_write_protection(
    tmp_path, monkeypatch, window, language, status_text, global_yaml_mode
):
    from mutaui.adapters.yaml_config_editor import ConcurrentConfigChange
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    config.write_bytes(original)
    snapshot = global_config_editor.load_yaml_file(config)
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.set_page(5)
    window.apply_ui_language(language)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = snapshot
    window.global_config_editor.setPlainText(draft)
    submitted = []

    def defer(_host, work, on_result, on_error):
        submitted.append((work, on_result, on_error))

    monkeypatch.setattr(global_config_editor, "submit_background_task", defer)
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda _dialog: 0)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button
            for button in dialog.buttons()
            if dialog.buttonRole(button) == _app_QMessageBox.ButtonRole.AcceptRole
        ),
    )
    monkeypatch.setattr(
        global_config_editor,
        "load_yaml_file",
        lambda _path: (_ for _ in ()).throw(OSError("reload denied")),
    )

    window.preview_global_config()
    work, on_result, _ = submitted.pop()
    on_result(work())
    work, on_result, _ = submitted.pop()
    payload = work()
    assert payload[3] == "reload denied"
    on_result(payload)

    assert window.global_config_editor.toPlainText() == draft
    assert window.global_config_status.text() == status_text.format(path=config)
    assert not window.global_config_editor.isReadOnly()
    assert window._global_config_snapshot is snapshot
    saved_bytes = config.read_bytes()
    assert b"watch: true" in saved_bytes
    with pytest.raises(ConcurrentConfigChange):
        global_config_editor.apply_yaml_edit(
            global_config_editor.preview_yaml_text(snapshot, draft)
        )
    assert config.read_bytes() == saved_bytes


def test_stale_global_yaml_preview_cannot_prompt_or_write_after_draft_changes(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"sync: {}\n")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    window.global_config_editor.setPlainText("sync:\n  defaults:\n    watch: true\n")
    submitted = []
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda _host, work, on_result, on_error: submitted.append((work, on_result, on_error)),
    )
    prompts = []
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda *_args: prompts.append(True))

    window.preview_global_config()
    work, on_result, _ = submitted.pop()
    window.global_config_editor.setPlainText("sync:\n  defaults:\n    watch: false\n")
    on_result(work())

    assert not prompts
    assert config.read_bytes() == b"sync: {}\n"
    assert window.global_config_editor.toPlainText().endswith("watch: false\n")
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()


def test_shutdown_guard_does_not_submit_global_yaml_work(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    submitted = []
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda *args: submitted.append(args),
    )
    window._shutdown_pending = True

    window.load_global_config()

    assert not submitted
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()
    assert getattr(window, "_global_config_snapshot", None) is None


def test_global_yaml_save_submit_failure_keeps_file_and_unlocks_draft(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    config.write_bytes(original)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.global_config_editor.setPlainText(draft)
    submitted = []

    def defer(_host, work, on_result, on_error):
        submitted.append((work, on_result, on_error))

    monkeypatch.setattr(global_config_editor, "submit_background_task", defer)
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda *_args: 0)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button for button in dialog.buttons() if "Save reviewed changes" in button.text()
        ),
    )
    warnings = []
    monkeypatch.setattr(_app_QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

    window.preview_global_config()
    preview_work, preview_result, _ = submitted.pop()
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("worker pool stopped")),
    )
    preview_result(preview_work())

    assert config.read_bytes() == original
    assert warnings == ["worker pool stopped"]
    assert window.global_config_editor.toPlainText() == draft
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()
    assert window.global_config_path_input.isEnabled()


def test_global_yaml_reports_saved_file_when_reload_fails(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"sync: {}\n")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.global_config_editor.setPlainText(draft)
    submitted = []
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda _host, work, on_result, on_error: submitted.append((work, on_result, on_error)),
    )
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda *_args: 0)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button for button in dialog.buttons() if "Save reviewed changes" in button.text()
        ),
    )

    window.preview_global_config()
    preview_work, preview_result, _ = submitted.pop()
    preview_result(preview_work())
    save_work, save_result, _ = submitted.pop()
    monkeypatch.setattr(
        global_config_editor,
        "load_yaml_file",
        lambda _path: (_ for _ in ()).throw(OSError("readback unavailable")),
    )
    save_result(save_work())

    assert "watch: true" in config.read_text(encoding="utf-8")
    assert window.global_config_editor.toPlainText() == draft
    assert "Saved to" in window.global_config_status.text()
    assert "readback unavailable" in window.global_config_status.text()
    assert not window._global_yaml_busy
    assert window.global_config_path_input.isEnabled()


def test_global_yaml_keeps_draft_when_file_changes_between_save_and_reload(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"sync: {}\n")
    draft = "sync:\n  defaults:\n    watch: true\n"
    external = b"sync:\n  defaults:\n    watch: false\n"
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    window.global_config_editor.setPlainText(draft)
    submitted = []
    warnings = []
    real_apply = global_config_editor.apply_yaml_edit

    def defer(_host, work, on_result, on_error):
        submitted.append((work, on_result, on_error))

    def save_then_external_change(preview, *, keep_backup):
        result = real_apply(preview, keep_backup=keep_backup)
        config.write_bytes(external)
        return result

    monkeypatch.setattr(global_config_editor, "submit_background_task", defer)
    monkeypatch.setattr(global_config_editor, "apply_yaml_edit", save_then_external_change)
    monkeypatch.setattr(_app_QMessageBox, "exec", lambda *_args: 0)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button for button in dialog.buttons() if "Save reviewed changes" in button.text()
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, title, message: warnings.append((title, message)),
    )

    window.preview_global_config()
    preview_work, preview_result, _ = submitted.pop()
    preview_result(preview_work())
    save_work, save_result, _ = submitted.pop()
    save_result(save_work())

    assert config.read_bytes() == external
    assert window.global_config_editor.toPlainText() == draft
    assert window._global_config_snapshot.raw_bytes == external
    assert warnings == [
        (
            "Mutagen config changed",
            "The file changed after save and before reload. Your draft was kept; the current file was not overwritten.",
        )
    ]
    assert "Saved safely" not in window.global_config_status.text()
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()


def test_global_yaml_comparing_invalid_external_change_keeps_old_baseline(
    tmp_path, monkeypatch, window, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    config.write_text("sync: {}\n", encoding="utf-8")
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    original_snapshot = window._global_config_snapshot
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.global_config_editor.setPlainText(draft)
    invalid_external = "sync: [broken\n"
    config.write_text(invalid_external, encoding="utf-8")
    selected = []

    def choose_dialog_button(dialog):
        if not selected:
            name = "Save reviewed changes"
        elif len(selected) == 1:
            name = "Compare with draft"
        else:
            name = "Cancel"
        selected.append(next(button for button in dialog.buttons() if button.text() == name))
        return 0

    compared = []
    monkeypatch.setattr(_app_QMessageBox, "exec", choose_dialog_button)
    monkeypatch.setattr(_app_QMessageBox, "clickedButton", lambda _dialog: selected[-1])
    monkeypatch.setattr(
        global_config_editor,
        "show_config_compare_dialog",
        lambda _parent, external_text, draft_text: compared.append((external_text, draft_text)),
    )

    window.preview_global_config()
    _wait_for_global_yaml(window)

    assert len(compared) == 1
    assert compared[0][0].replace("\r\n", "\n") == invalid_external
    assert compared[0][1] == draft
    assert window._global_config_snapshot is original_snapshot
    assert window.global_config_editor.toPlainText() == draft
    assert config.read_text(encoding="utf-8") == invalid_external
    assert not window._global_yaml_busy


@pytest.mark.parametrize("change", ["draft", "path"])
def test_global_yaml_rechecks_target_and_draft_after_save_consent(
    tmp_path, monkeypatch, window, change, global_yaml_mode
):
    from mutaui.ui import global_config_editor

    config = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    config.write_bytes(original)
    window.set_page(5)
    window.global_config_path_input.setText(str(config))
    window._global_config_snapshot = global_config_editor.load_yaml_file(config)
    draft = "sync:\n  defaults:\n    watch: true\n"
    window.global_config_editor.setPlainText(draft)
    submitted = []
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda _host, work, on_result, on_error: submitted.append((work, on_result, on_error)),
    )

    def alter_selection_during_consent(dialog):
        if change == "draft":
            window.global_config_editor.setPlainText("newer draft")
        else:
            window.global_config_path_input.setText(str(tmp_path / "other.yml"))
        return 0

    monkeypatch.setattr(_app_QMessageBox, "exec", alter_selection_during_consent)
    monkeypatch.setattr(
        _app_QMessageBox,
        "clickedButton",
        lambda dialog: next(
            button for button in dialog.buttons() if "Save reviewed changes" in button.text()
        ),
    )

    window.preview_global_config()
    preview_work, preview_result, _ = submitted.pop()
    preview_result(preview_work())

    assert not submitted
    assert config.read_bytes() == original
    assert window.global_config_editor.toPlainText() == (
        "newer draft" if change == "draft" else draft
    )
    assert window.global_config_path_input.text() == (
        str(config) if change == "draft" else str(tmp_path / "other.yml")
    )
    assert not window._global_yaml_busy
    assert not window.global_config_editor.isReadOnly()


def _select_preferences_session(window, monkeypatch, session, kind="sync"):
    window.conf = _app_read_settings()
    window.snapshot = replace(window.snapshot, binary=window.client.binary, **{kind: [session]})
    monkeypatch.setattr(window, "report_error", pytest.fail)
    monkeypatch.setattr(
        window, "selected_session", lambda selected: session if selected == kind else None
    )
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, title, message: pytest.fail(f"{title}: {message}")
    )


def test_advanced_session_settings_show_full_raw_native_json(window, monkeypatch):
    session = {
        "identifier": "exact-session-id",
        "name": "Example",
        "paused": False,
        "futureNativeOption": {"preserved": [1, 2]},
    }
    _select_preferences_session(window, monkeypatch, session)
    dialogs = []
    monkeypatch.setattr(_app_QDialog, "exec", lambda dialog: dialogs.append(dialog) or 0)

    # In both advanced and basic mode, raw JSON button is cleanly removed from the UI
    window.set_ui_mode("advanced")
    window.open_session_preferences("sync")
    assert dialogs[-1].findChild(QPushButton, "rawNativeSessionJson") is None
    assert any(
        checkbox.property("mutauiSourceText") == "Notify about session issues and recovery"
        for checkbox in dialogs[-1].findChildren(_app_QCheckBox)
    )

    window.set_ui_mode("basic")
    window.open_session_preferences("sync")
    assert dialogs[-1].findChild(QPushButton, "rawNativeSessionJson") is None

    # Underlying programmatic helper remains functional and safe
    window.show_raw_native_session_json(session)
    raw_dialog = dialogs[-1]
    raw_view = raw_dialog.findChild(QPlainTextEdit, "rawNativeSessionJsonSource")
    assert raw_view is not None
    assert raw_view.isReadOnly()
    assert json.loads(raw_view.toPlainText()) == session
    raw_dialog.findChild(QPushButton, "copyRawNativeSessionJson").click()
    assert json.loads(_app_QApplication.clipboard().text()) == session


def test_session_settings_save_uses_controller_for_typed_proposal(window, monkeypatch):
    session = {
        "identifier": "sync-1",
        "name": "Example",
        "watch": {"pollingInterval": 20},
    }
    _select_preferences_session(window, monkeypatch, session)
    monkeypatch.setattr(window, "refresh_detail", lambda _kind: None)
    monkeypatch.setattr(window, "add_log", lambda _message: None)

    def save(dialog):
        table = next(
            item
            for item in dialog.findChildren(QTableWidget)
            if item.accessibleName() == "Project configuration table"
        )
        row = next(
            index
            for index in range(table.rowCount())
            if table.item(index, 0).text() == "Polling interval"
        )
        table.setItem(row, 5, QTableWidgetItem("30"))
        controls = dialog.findChild(QDialogButtonBox)
        controls.button(QDialogButtonBox.StandardButton.Save).click()
        return int(dialog.result())

    monkeypatch.setattr(_app_QDialog, "exec", save)

    window.open_session_preferences("sync")

    assert window.conf["session_prefs"]["sync-1"]["configuration_proposal"] == {
        "watch.pollingInterval": 30
    }


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_session_configuration_table_keeps_native_values_read_only(kind, qapp):
    if kind == "sync":
        fields = _app_SYNC_CONFIG_FIELDS
        rows = _app_session_configuration_rows({}, {})
        proposal_tooltip = (
            "Local proposal only. Installed Mutagen support must be verified before replacement."
        )
    else:
        fields = _app_FORWARD_CONFIG_FIELDS
        rows = _app_forward_configuration_rows({}, {})
        proposal_tooltip = "Local proposal only. CLI, endpoint and platform support must be verified before replacement."
    table = QTableWidget(len(rows), 6)

    fill_session_configuration_table(
        table,
        rows,
        {field.key: field for field in fields},
        {},
        proposal_tooltip=proposal_tooltip,
    )

    assert table.rowCount() == len(rows)
    assert table.item(0, 0).text() == fields[0].label
    assert all(
        not table.item(0, column).flags() & _app_Qt.ItemFlag.ItemIsEditable for column in range(5)
    )
    assert table.item(0, 5).flags() & _app_Qt.ItemFlag.ItemIsEditable
    assert table.item(0, 5).toolTip() == proposal_tooltip


def test_basic_advanced_switch_preserves_in_progress_settings_drafts(window):
    settings_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "settings"
    )
    draft = "# unsaved draft\nsync:\n  defaults:\n    watch:\n      mode: force-poll\n"

    window.set_ui_mode("advanced")
    window.set_page(settings_page)
    window.binary_edit.setText("C:/tools/mutagen-custom.exe")
    window.interval_input.setValue(9)
    window.metric_interval_input.setCurrentIndex(window.metric_interval_input.count() - 1)
    window.adaptive_input.setChecked(False)
    window.fast_interval_input.setValue(7)
    window.idle_interval_input.setValue(45)
    window.quiet_after_input.setValue(180)
    window.new_sync_profile_input.setCurrentIndex(window.new_sync_profile_input.count() - 1)
    window.eco_tray_input.setChecked(False)
    window.tray_input.setChecked(False)
    window.alert_input.setChecked(False)
    window.global_config_editor.setPlainText(draft)
    settings_values = (
        window.binary_edit.text(),
        window.interval_input.value(),
        window.metric_interval_input.currentData(),
        window.adaptive_input.isChecked(),
        window.fast_interval_input.value(),
        window.idle_interval_input.value(),
        window.quiet_after_input.value(),
        window.new_sync_profile_input.currentData(),
        window.eco_tray_input.isChecked(),
        window.tray_input.isChecked(),
        window.alert_input.isChecked(),
    )
    window.set_ui_mode("basic")

    assert window.pages.currentIndex() == settings_page

    window.set_ui_mode("advanced")
    window.set_page(settings_page)
    assert window.global_config_editor.toPlainText() == draft
    assert (
        window.binary_edit.text(),
        window.interval_input.value(),
        window.metric_interval_input.currentData(),
        window.adaptive_input.isChecked(),
        window.fast_interval_input.value(),
        window.idle_interval_input.value(),
        window.quiet_after_input.value(),
        window.new_sync_profile_input.currentData(),
        window.eco_tray_input.isChecked(),
        window.tray_input.isChecked(),
        window.alert_input.isChecked(),
    ) == settings_values


def test_sync_mode_help_explains_direction_and_data_loss_for_every_mode(window):
    dialog = SessionDialog("sync", window, ui_mode="advanced", executable="mutagen.exe")
    expected_phrases = {
        "two-way-safe": ("changes from alpha and beta flow both ways", "manual resolution"),
        "two-way-resolved": (
            "alpha wins every conflict",
            "beta changes can be overwritten or deleted",
        ),
        "one-way-safe": (
            "only changes from alpha to beta propagate",
            "beta-only content is preserved",
            "deletions of alpha content on beta are restored from alpha",
        ),
        "one-way-replica": (
            "exact copy of alpha",
            "deletes beta-only content",
            "overwrites beta changes",
        ),
    }

    for mode, phrases in expected_phrases.items():
        dialog.mode.setCurrentText(mode)
        description = dialog.mode_help.text().casefold()
        assert all(phrase in description for phrase in phrases), mode

    dialog.close()


def test_sync_mode_help_is_czech_when_czech_is_selected(window):
    previous_language = _app_active_language()
    _app_set_active_language("cs")
    dialog = SessionDialog("sync", window, ui_mode="advanced", executable="mutagen.exe")
    expected_phrases = {
        "two-way-safe": ("obousměrná synchronizace", "ručnímu vyřešení"),
        "two-way-resolved": ("alpha vyhrává každý konflikt", "změnu na beta"),
        "one-way-safe": ("změny z alpha na beta", "obsah pouze na beta zůstává"),
        "one-way-replica": ("přesnou kopií alpha", "smaže obsah jen na beta"),
    }
    try:
        for mode, phrases in expected_phrases.items():
            dialog.mode.setCurrentText(mode)
            description = dialog.mode_help.text().casefold()
            assert all(phrase in description for phrase in phrases), mode
    finally:
        dialog.close()
        _app_set_active_language(previous_language)


def test_basic_advanced_switch_preserves_in_progress_sync_wizard_draft(window):
    dialog = SessionDialog("sync", window, ui_mode="basic", executable="mutagen.exe")
    window.show()
    dialog.show()
    QApplication.processEvents()
    dialog.name.setText("draft-sync")
    dialog.a.setText("C:/alpha")
    dialog.b.setText("user@host:/beta")
    dialog.mode.setCurrentText("one-way-safe")
    dialog.profile.setCurrentIndex(dialog.profile.findData("fast_poll"))
    dialog.ignore.setPlainText("*.tmp\n!keep.tmp")
    arguments = dialog.arguments()

    window.set_ui_mode("advanced")
    QApplication.processEvents()
    assert dialog.isVisible()
    assert dialog.arguments() == arguments
    window.set_ui_mode("basic")
    QApplication.processEvents()
    assert dialog.isVisible()
    assert dialog.arguments() == arguments

    dialog.close()


def test_basic_advanced_switch_preserves_in_progress_forward_wizard_draft(window):
    dialog = SessionDialog("forward", window, ui_mode="advanced", executable="mutagen.exe")
    window.show()
    dialog.show()
    QApplication.processEvents()
    dialog.name.setText("draft-forward")
    dialog.a.setText("tcp:localhost:8080")
    dialog.b.setText("tcp:localhost:9000")
    dialog.socket_owner_source.setText("user-x")
    dialog.socket_permission_source.setText("600")
    arguments = dialog.arguments()

    window.set_ui_mode("basic")
    QApplication.processEvents()
    assert dialog.isVisible()
    assert dialog.arguments() == arguments
    window.set_ui_mode("advanced")
    QApplication.processEvents()
    assert dialog.isVisible()
    assert dialog.arguments() == arguments

    dialog.close()


def test_basic_advanced_switch_preserves_advanced_history_page_draft(window):
    logs_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "action-history"
    )
    window.set_ui_mode("advanced")
    window.set_page(logs_page)
    window.tail_filter.setText("SSH connection timed out")
    QApplication.processEvents()

    window.set_ui_mode("basic")
    assert window.pages.currentIndex() == 0
    assert window.nav[logs_page].isHidden()
    assert window.tail_filter.text() == "SSH connection timed out"

    window.set_ui_mode("advanced")
    assert not window.nav[logs_page].isHidden()
    window.set_page(logs_page)
    assert window.tail_filter.text() == "SSH connection timed out"


def test_basic_advanced_switch_preserves_alert_and_recovery_drafts(window):
    alerts_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "alerts"
    )
    window.set_ui_mode("advanced")
    window.set_page(alerts_page)
    window.cpu_alert_on.setChecked(True)
    window.cpu_alert_limit.setValue(135)
    window.ram_alert_limit.setValue(3072)
    window.health_mode.setCurrentIndex(window.health_mode.findData("assisted"))
    window.health_failure_count.setValue(6)
    draft = (
        window.cpu_alert_on.isChecked(),
        window.cpu_alert_limit.value(),
        window.ram_alert_limit.value(),
        window.health_mode.currentData(),
        window.health_failure_count.value(),
    )
    settings_before_switch = dict(window.conf)

    window.set_ui_mode("basic")
    assert window.pages.currentIndex() == 0
    assert window.nav[alerts_page].isHidden()
    assert window.conf == settings_before_switch
    assert (
        window.cpu_alert_on.isChecked(),
        window.cpu_alert_limit.value(),
        window.ram_alert_limit.value(),
        window.health_mode.currentData(),
        window.health_failure_count.value(),
    ) == draft

    window.set_ui_mode("advanced")
    assert not window.nav[alerts_page].isHidden()
    window.set_page(alerts_page)
    assert (
        window.cpu_alert_on.isChecked(),
        window.cpu_alert_limit.value(),
        window.ram_alert_limit.value(),
        window.health_mode.currentData(),
        window.health_failure_count.value(),
    ) == draft


def test_basic_advanced_switch_preserves_monitoring_period_draft(window):
    monitoring_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "monitoring"
    )
    window.set_ui_mode("advanced")
    window.set_page(monitoring_page)
    selected_period = window.monitor_range.findData(48)
    assert selected_period >= 0
    window.monitor_range.setCurrentIndex(selected_period)

    window.set_ui_mode("basic")
    assert window.pages.currentIndex() == 0
    assert window.nav[monitoring_page].isHidden()
    assert window.monitor_range.currentData() == 48

    window.set_ui_mode("advanced")
    assert not window.nav[monitoring_page].isHidden()
    window.set_page(monitoring_page)
    assert window.monitor_range.currentData() == 48


def test_basic_advanced_switch_preserves_endpoint_search_draft(window):
    endpoints_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "endpoints"
    )
    window.set_ui_mode("advanced")
    window.set_page(endpoints_page)
    window.endpoint_combo.setEditText("remote endpoint search")

    window.set_ui_mode("basic")
    assert window.pages.currentIndex() == 0
    assert window.nav[endpoints_page].isHidden()
    assert window.endpoint_combo.currentText() == "remote endpoint search"

    window.set_ui_mode("advanced")
    assert not window.nav[endpoints_page].isHidden()
    window.set_page(endpoints_page)
    assert window.endpoint_combo.currentText() == "remote endpoint search"


def test_basic_advanced_switch_preserves_server_scope_selection(window):
    servers_page = next(
        index for index, route in enumerate(_app_PAGE_ROUTES) if route.route_id == "servers"
    )
    window.set_ui_mode("advanced")
    window.set_page(servers_page)
    session = {
        "identifier": "sync-server",
        "alpha": {"protocol": 0, "path": "C:/local"},
        "beta": {"protocol": 1, "host": "prod.example.com", "port": 0, "path": "/src"},
        "paused": False,
        "status": 6,
    }
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=[session]))
    server_index = window.server_selector.findData("ssh:prod.example.com:default")
    assert server_index >= 0
    window.server_selector.setCurrentIndex(server_index)

    window.set_ui_mode("basic")
    assert window.pages.currentIndex() == 0
    assert window.nav[servers_page].isHidden()
    assert window.server_selector.currentData() == "ssh:prod.example.com:default"

    window.set_ui_mode("advanced")
    assert not window.nav[servers_page].isHidden()
    window.set_page(servers_page)
    assert window.server_selector.currentData() == "ssh:prod.example.com:default"


@pytest.mark.parametrize("ambiguous", [{"port": None}, {"protocol": "01"}])
def test_sync_filter_signature_tracks_group_membership_even_when_address_is_unchanged(
    window, ambiguous
):
    from mutaui.adapters.mutagen_client import endpoint_text, parse_sessions_checked

    first = {
        "identifier": "first", "name": "First", "status": 6,
        "alpha": {"protocol": 0, "path": "/local"},
        "beta": {"protocol": 1, "host": "synthetic.test", "path": "/remote"},
    }
    second = {**first, "identifier": "second", "name": "Second"}
    changed = {**first, "beta": {**first["beta"], **ambiguous}}
    assert endpoint_text(first["beta"]) == endpoint_text(changed["beta"])

    def apply(rows):
        parsed = parse_sessions_checked(json.dumps(rows))
        assert not parsed.incomplete
        now = datetime.now(_app_UTC)
        window.apply_snapshot(replace(
            window.snapshot, daemon=True, sync=parsed.sessions, forward=[],
            sync_observed_at=now, forward_observed_at=now,
        ))

    window.set_page(1)
    apply([first, second])
    key = "ssh:synthetic.test:default"
    index = window.sync_server_filter.findData(key)
    assert index >= 0
    window.sync_server_filter.setCurrentIndex(index)
    table = window.sync_table

    def hidden(identifier):
        row = table.model().row_for_identifier(identifier)
        assert row >= 0
        return table.isRowHidden(row)

    assert not hidden("first") and not hidden("second")
    dashboard_signature = window._table_signatures["dashboard"]
    forward_signature = window._table_signatures["forward"]
    apply([changed, second])
    # The other row keeps the exact server option present: no combo rebuild
    # can accidentally hide a stale model/filter membership cache.
    assert window.sync_server_filter.currentData() == key
    assert hidden("first") and not hidden("second")
    assert window._table_signatures["dashboard"] == dashboard_signature
    assert window._table_signatures["forward"] == forward_signature
    apply([first, second])
    assert not hidden("first") and not hidden("second")


def test_basic_mode_hides_empty_advanced_navigation_sections(window):
    window.set_ui_mode("basic")

    assert window.nav_section_labels["endpoints"].isHidden()
    assert window.nav[10].isHidden()
    assert not window.nav_section_labels["action-history"].isHidden()

    window.set_ui_mode("advanced")
    assert not window.nav_section_labels["endpoints"].isHidden()
    assert not window.nav[10].isHidden()


@pytest.mark.parametrize(("event_count", "capped"), [(500, False), (501, True)])
def test_safe_support_report_exports_metadata_and_event_counts_without_event_text(
    tmp_path, monkeypatch, window, event_count, capped
):
    output = tmp_path / "safe-report.json"
    sensitive = "private-host.example"
    window.snapshot = _app_Snapshot(
        binary=r"C:\\private\\mutagen.exe",
        daemon=True,
        version="Mutagen version 0.18.1",
        error=f"connection to {sensitive} failed",
    )
    window._safe_problem_codes = ("ssh_host_trust",)
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(output), "JSON (*.json)"),
    )
    observed = {}

    def events(limit):
        observed["limit"] = limit
        return [(float(i), "error", f"secret log text {sensitive}") for i in range(event_count)]

    monkeypatch.setattr(window.history, "events", events)
    monkeypatch.setattr(window.history, "statistics", lambda **_kwargs: {"samples": 0})
    monkeypatch.setattr(window, "add_log", lambda _message: None)
    monkeypatch.setenv("GITHUB_RUN_ID", "123456")

    window.export_safe_report()

    payload = output.read_text(encoding="utf-8")
    data = json.loads(payload)
    assert data["application_version"] == _app_APP_VERSION
    assert data["problem_codes"] == ["ssh_host_trust"]
    assert observed["limit"] == 501
    assert data["event_counts"] == {"recent_events": min(event_count, 500), "capped": capped}
    assert data["ci_build_id"] == "123456"
    assert sensitive not in payload
    assert "secret log text" not in payload
    assert "C:\\\\private" not in payload


def test_sync_session_settings_show_native_and_proposed_config_read_only(monkeypatch, window):
    session = {
        "identifier": "exact-session-id",
        "name": "Example",
        "watch": {"mode": 1, "pollingInterval": 20},
        "scanMode": 2,
    }
    _select_preferences_session(window, monkeypatch, session)
    observed = {}

    def inspect_dialog(dialog):
        table = dialog.findChild(QTableWidget)
        observed["rows"] = table.rowCount()
        observed["headers"] = [
            table.horizontalHeaderItem(i).text() for i in range(table.columnCount())
        ]
        observed["native_watch"] = next(
            table.item(row, 1).text()
            for row in range(table.rowCount())
            if table.item(row, 0).text() == "Watch mode"
        )
        observed["buttons"] = QDialog.DialogCode.Rejected
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect_dialog)
    window.open_session_preferences("sync")

    assert observed["rows"] >= 40
    assert observed["headers"][-1] == "Proposed value"
    assert observed["native_watch"] == "1"
    assert window.conf.get("session_prefs", {}).get("exact-session-id") is None


def test_forward_session_settings_save_socket_proposal_only(monkeypatch, window):
    session = {
        "identifier": "exact-forward-id",
        "name": "Local Socket",
        "destination": {"socket": {"overwriteMode": "leave"}},
    }
    _select_preferences_session(window, monkeypatch, session, "forward")
    monkeypatch.setattr(window, "refresh_detail", lambda _kind: None)

    def propose_overwrite(dialog):
        table = dialog.findChild(QTableWidget)
        row = next(
            index
            for index in range(table.rowCount())
            if table.item(index, 0).text() == "Destination overwrite mode"
        )
        assert table.item(row, 1).text() == '"leave"'
        table.item(row, 5).setText("overwrite")
        dialog.findChild(QDialogButtonBox).accepted.emit()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", propose_overwrite)
    window.open_session_preferences("forward")

    assert window.conf["session_prefs"]["exact-forward-id"]["forward_configuration_proposal"] == {
        "destination.socket.overwriteMode": "overwrite"
    }
    assert session["destination"]["socket"]["overwriteMode"] == "leave"


def test_ui_mode_switch_is_ephemeral_and_filters_advanced_navigation(window):
    settings_file = _app_settings_path()
    assert not settings_file.exists()
    window.set_ui_mode("advanced")
    assert window.mode_selector.currentData() == "advanced"
    assert all(
        not button.isHidden() for route, button in zip(_app_PAGE_ROUTES, window.nav, strict=True)
    )

    window.mode_selector.setCurrentIndex(window.mode_selector.findData("basic"))
    assert window.ui_mode == "basic"
    for route, button in zip(_app_PAGE_ROUTES, window.nav, strict=True):
        assert button.isHidden() is (route.route_id in ADVANCED_ROUTE_IDS)
    assert not settings_file.exists()


def test_language_switch_updates_navigation_page_header_and_returns_to_english(
    window, tmp_path, monkeypatch
):
    profile_dialog = _app_ConnectionProfilesDialog(
        window, _app_ConnectionProfileStore(tmp_path / "connection-profiles.json")
    )
    window.apply_snapshot(window.snapshot)
    window.update_server_groups()
    window.apply_ui_language("cs")
    window.set_page(10)
    window.update_server_details()

    tables = [
        *window.findChildren(_app_QTableView),
        *window.findChildren(QTableWidget),
    ]
    assert tables
    missing_accessibility = [
        (type(table).__name__, table.objectName(), table.accessibleName())
        for table in tables
        if table.focusPolicy() != _app_Qt.FocusPolicy.StrongFocus or not table.accessibleName()
    ]
    assert not missing_accessibility, missing_accessibility
    sync_table = next(
        table
        for table in tables
        if table.property("mutauiSourceAccessibleName") == "Sync sessions table"
    )
    assert sync_table.accessibleName() == "Tabulka synchronizačních relací"
    forwarding_model = window.forward_table.model()
    assert forwarding_model.headerData(0, _app_Qt.Orientation.Horizontal) == "NÁZEV"
    assert forwarding_model.data(forwarding_model.index(0, 1)) == "Přesměrování aktivní"
    assert window.forward_summary.text() == "Načtené relace: 1 · Simulovaná data"
    favorite_button = next(
        button
        for button in window.findChildren(_app_QPushButton)
        if button.property("mutauiSourceText") == "☆ Add to Favorites"
    )
    assert favorite_button.text() == "☆ Přidat k oblíbeným"

    window.set_page(0)
    assert window.windowTitle() == f"Mutagen Control {_app_APP_VERSION} · Správce serverů"
    assert window.footer.text() == "DEMO • Akce relací jsou vypnuté"
    assert window.daemon_title.text() == "Demo režim"
    assert window.daemon_desc.text().startswith("Démon není připojen.")
    assert window.server_overview.horizontalHeaderItem(1).text() == "SYNCHRONIZACE"
    assert window.server_selector.itemText(0) == "Všechny relace"
    assert window.server_scope_label.text().startswith("Všechny relace ·")
    assert window.page_name.text() == "Přehled"
    assert window.page_caption.text() == "Aktuální stav synchronizace a využití prostředků systému"
    assert window.nav[5].text().endswith("Nastavení")
    expected_nav_shortcut = _app_QKeySequence("Ctrl+6").toString(
        _app_QKeySequence.SequenceFormat.NativeText
    )
    assert window.nav[5].toolTip() == f"{expected_nav_shortcut} · Nastavení aplikace"
    assert window.mode_selector.itemText(0) == "Základní"
    assert window.nav_section_labels["overview"].text() == "Pracovní prostor"
    assert window.side_state.text() == "Demo režim"
    assert window.side_sub.text() == "Simulovaná data"
    file_dialog_args = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args: file_dialog_args.append(args) or ("", ""),
    )
    window.choose_onboarding_cli()
    assert file_dialog_args[0][1] == "Vyberte spustitelný soubor Mutagenu"
    assert file_dialog_args[0][3] == "Všechny soubory (*)"
    window.set_page(5)
    settings_labels = {
        widget.property("mutauiSourceText"): widget.text()
        for widget in window.findChildren(_app_QLabel)
        if isinstance(widget.property("mutauiSourceText"), str)
    }
    assert settings_labels["Display and Language"] == "Zobrazení a jazyk"
    assert settings_labels["Connection Profiles"] == "Profily připojení"
    assert settings_labels["Session Refresh"] == "Obnovování relací"
    assert window.binary_edit.placeholderText().endswith("(nebo prázdné = PATH)")
    checkbox_texts = {
        widget.property("mutauiSourceText"): widget.text()
        for widget in window.findChildren(_app_QCheckBox)
        if isinstance(widget.property("mutauiSourceText"), str)
    }
    assert checkbox_texts["Minimize on close"] == "Při zavření minimalizovat"
    assert checkbox_texts["Enable power-saving mode"] == "Zapnout úsporný režim"
    assert all(
        widget.wordWrap()
        for widget in window.findChildren(_app_QLabel)
        if isinstance(widget.property("mutauiSourceText"), str)
        and len(widget.property("mutauiSourceText")) >= 72
    )
    actions = {
        widget.property("mutauiSourceText"): widget.text()
        for widget in window.findChildren(_app_QAction)
        if isinstance(widget.property("mutauiSourceText"), str)
    }
    assert actions["Open Mutagen Control"] == "Otevřít Mutagen Control"
    assert profile_dialog.kind_filter.itemText(0) == "Všechny typy"

    window.apply_ui_language("en")
    assert sync_table.accessibleName() == "Sync sessions table"
    assert forwarding_model.headerData(0, _app_Qt.Orientation.Horizontal) == "NAME"
    assert forwarding_model.data(forwarding_model.index(0, 1)) == "Forwarding active"
    assert favorite_button.text() == "☆ Add to Favorites"
    assert window.windowTitle() == f"Mutagen Control {_app_APP_VERSION} · Server Manager"
    assert window.footer.text() == "DEMO • Session actions are disabled"
    assert window.page_name.text() == "Settings"
    assert window.server_overview.horizontalHeaderItem(1).text() == "SYNC"
    assert window.server_selector.itemText(0) == "All Sessions"
    assert window.server_scope_label.text().startswith("All Sessions ·")
    assert window.nav[5].text().endswith("Settings")
    assert window.binary_edit.placeholderText().endswith("(or blank = PATH)")
    assert profile_dialog.kind_filter.itemText(0) == "All types"
    assert (
        next(
            widget.text()
            for widget in window.findChildren(_app_QCheckBox)
            if widget.property("mutauiSourceText") == "Minimize on close"
        )
        == "Minimize on close"
    )
    assert (
        next(
            widget.text()
            for widget in window.findChildren(_app_QCheckBox)
            if widget.property("mutauiSourceText") == "Enable power-saving mode"
        )
        == "Enable power-saving mode"
    )
    assert _czech_plural(1, ("jedna", "několik", "mnoho")) == "jedna"
    assert _czech_plural(3, ("jedna", "několik", "mnoho")) == "několik"
    assert _czech_plural(12, ("jedna", "několik", "mnoho")) == "mnoho"
    profile_dialog.close()


def test_settings_page_does_not_require_horizontal_scrolling(window, qapp):
    window.resize(1380, 900)
    window.show()
    window.set_ui_mode("advanced")
    window.set_page(5)
    qapp.processEvents()

    settings = window.pages.widget(5)
    assert settings.horizontalScrollBar().maximum() == 0


def test_onboarding_wizard_is_explicit_and_finish_persists_only_local_completion(window):
    from PySide6.QtWidgets import QScrollArea, QWizard

    settings_file = _app_settings_path()
    assert not settings_file.exists()

    window.open_onboarding()
    wizard = window.onboarding_wizard
    assert len(wizard.pageIds()) == 3
    assert all(wizard.page(page_id).findChild(QScrollArea) for page_id in wizard.pageIds())
    for role in (QWizard.WizardButton.NextButton, QWizard.WizardButton.FinishButton):
        assert wizard.button(role).property("mutauiPrimaryAction") is True
    assert not settings_file.exists()

    wizard.accept()
    assert _app_read_settings()["onboarding_completed"] is True
    wizard.close()


@pytest.mark.parametrize("language", ["en", "cs"])
def test_settings_reopens_setup_and_offers_help_where_a_missing_cli_is_reported(
    window, monkeypatch, language
):
    window.conf["onboarding_completed"] = True
    window.client.binary = ""
    window.apply_ui_language(language)
    window.demo = False
    window.set_page(5)
    monkeypatch.setattr(window, "submit", lambda *_a, **_kw: pytest.fail("Unexpected CLI work"))
    launch = window.findChild(QPushButton, "cli.openSetup")
    assert launch is not None and launch.isEnabled()
    assert launch.text() == _app_translate_text("Open Mutagen setup", language)
    QTest.keyClick(launch, Qt.Key.Key_Space)
    wizard = window.onboarding_wizard
    assert wizard is not None and wizard.isVisible()
    wizard.next()
    page = wizard.currentPage()
    assert window.onboarding_cli_status.text() == _app_translate_text(
        "Mutagen CLI was not found. Select its executable or open the official installation guide.",
        language,
    )
    guide = page.findChild(QPushButton, "cli.installGuide")
    assert guide is not None and guide.isVisible()
    assert guide.text() == _app_translate_text("Open official Mutagen installation guide", language)
    check = window.onboarding_cli_check_button
    assert not check.isEnabled()
    monkeypatch.setattr(
        onboarding_controller_module.QFileDialog,
        "getOpenFileName",
        lambda *_a: ("synthetic-mutagen.exe", ""),
    )
    monkeypatch.setattr(
        onboarding_controller_module,
        "MutagenClient",
        lambda *_a, **_kw: SimpleNamespace(binary="synthetic-mutagen.exe"),
    )
    window.choose_onboarding_cli()
    assert check.isEnabled()
    wizard.reject()
    assert not _app_settings_path().exists()


def test_live_setup_is_not_launchable_from_demo_settings(window):
    window.set_page(5)
    launch = window.findChild(QPushButton, "cli.openSetup")
    assert launch is not None and not launch.isEnabled()
    assert launch.accessibleDescription() == _app_translate_text(
        "This action is unavailable in demo mode.", window.ui_language
    )
    launch.click()
    assert window.onboarding_wizard is None


@pytest.mark.parametrize("language", ["en", "cs"])
def test_onboarding_failed_save_keeps_wizard_and_selected_settings_for_retry(
    window, monkeypatch, qapp, language
):
    from PySide6.QtWidgets import QWizard

    window.open_onboarding()
    wizard = window.onboarding_wizard
    wizard.next()
    wizard.next()
    candidate = SimpleNamespace(binary="selected-test-mutagen.exe")
    window._onboarding_pending_client = candidate
    window.onboarding_update_check.setChecked(True)
    original = window.client
    written = []

    def save(conf):
        written.append(dict(conf))
        if len(written) == 1:
            raise OSError("read-only settings")

    monkeypatch.setattr(onboarding_controller_module, "write_settings", save)
    monkeypatch.setattr(onboarding_controller_module, "active_language", lambda: language)
    wizard.button(QWizard.WizardButton.FinishButton).click()
    qapp.processEvents()
    assert wizard.isVisible()
    assert window._onboarding_pending_client is candidate
    assert window.client is original
    assert window.onboarding_update_check.isChecked()
    assert not window.conf.get("onboarding_completed", False)
    assert "read-only settings" in window.onboarding_save_error.text()
    assert preferences_module.translate_text(
        "Fix the settings location and choose Finish again.", language
    ) in window.onboarding_save_error.text()
    assert window.onboarding_save_error.isVisible()

    wizard.button(QWizard.WizardButton.FinishButton).click()
    qapp.processEvents()
    assert not wizard.isVisible()
    assert window.client is candidate
    assert window.conf["onboarding_completed"] is True
    assert window.conf["check_updates_on_startup"] is True
    assert written[0] == written[1]


def test_onboarding_release_check_requires_explicit_opt_in(window):
    page = window.alerts_page()
    assert page is not None and not window.check_updates_on_startup.isChecked()
    window.open_onboarding()
    wizard = window.onboarding_wizard

    assert window.onboarding_update_check.isChecked() is False
    window.onboarding_update_check.setChecked(True)
    wizard.accept()

    settings = _app_read_settings()
    assert settings["onboarding_completed"] is True
    assert settings["check_updates_on_startup"] is True
    assert window.check_updates_on_startup.isChecked()
    wizard.close()


def test_window_state_change_refreshes_polling_mode(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, "update_polling_mode", lambda: calls.append(True))

    window.changeEvent(QEvent(QEvent.Type.WindowStateChange))

    assert calls == [True]


def test_manual_release_check_is_one_time_consent_and_uses_public_metadata(window, monkeypatch):
    from mutaui.services.update_checker import UpdateCheckResult

    window.demo = False
    page = window.alerts_page()
    assert page is not None
    requests = []

    def fake_check_for_update(*, current_version, enabled):
        requests.append((current_version, enabled))
        return UpdateCheckResult(
            latest_version="8.3.0",
            available=True,
            release_url="https://github.com/Harfusha/MutaUI/releases/tag/v8.3.0",
        )

    def inline_submit(func, on_result, on_error=None, on_done=None):
        try:
            on_result(func())
        except Exception as exc:
            if on_error is not None:
                on_error(str(exc))
        finally:
            if on_done is not None:
                on_done()

    monkeypatch.setattr(onboarding_controller_module, "check_for_update", fake_check_for_update)
    monkeypatch.setattr(window, "submit", inline_submit)

    window.check_for_release_update()
    assert requests == [(_app_APP_VERSION, True)]
    assert window.update_check_button.isEnabled() is True

    window.check_updates_on_startup.setChecked(True)
    assert window.update_check_button.isEnabled() is True
    window.check_for_release_update()

    assert requests == [(_app_APP_VERSION, True), (_app_APP_VERSION, True)]
    assert window.update_status_label.text() == "A newer release is available: v8.3.0."


def test_startup_release_check_requires_saved_opt_in_and_can_run_without_alerts_page(
    window, monkeypatch
):
    submitted = []

    def collect_submit(func, _on_result, _on_error=None, _on_done=None):
        submitted.append(func)

    monkeypatch.setattr(window, "submit", collect_submit)
    window.check_for_release_update_on_startup()
    assert submitted == []

    window.demo = False
    window.conf.update(onboarding_completed=True, check_updates_on_startup=False)
    window.check_for_release_update_on_startup()
    assert submitted == []

    window.conf["check_updates_on_startup"] = True
    window.check_for_release_update_on_startup()
    assert len(submitted) == 1
    assert window._release_check_running is True

    window.check_for_release_update(startup=True)
    assert len(submitted) == 1
    window._release_check_finished()
    assert window._release_check_running is False


def test_release_check_status_covers_pending_error_and_latest_states(window):
    from mutaui.services.update_checker import UpdateCheckResult

    window.refresh_release_check_status()
    page = window.alerts_page()
    assert page is not None
    assert window.update_status_label.text() == "Update status has not been checked."

    window._release_check_running = True
    window.refresh_release_check_status()
    assert window.update_status_label.text() == "Checking for releases…"
    window._release_check_running = False

    window._release_check_error = True
    window.refresh_release_check_status()
    assert window.update_status_label.text() == "Release check failed. See GitHub Releases."
    window._release_check_error = False

    window._release_check_result = UpdateCheckResult(None, False, None)
    window.refresh_release_check_status()
    assert window.update_status_label.text() == "Update status has not been checked."

    window._release_check_result = UpdateCheckResult("8.3.0", False, None)
    window.refresh_release_check_status()
    assert window.update_status_label.text() == "Latest published release: v8.3.0."

    window.open_release_button = None
    window.refresh_release_check_status()


def test_release_check_preference_save_persists_onboarding_choice(window, monkeypatch):
    page = window.alerts_page()
    assert page is not None
    errors = []
    monkeypatch.setattr(window, "report_error", errors.append)
    window.check_updates_on_startup.setChecked(True)

    window.save_release_check_preference()

    assert errors == []
    assert _app_read_settings()["check_updates_on_startup"] is True

    def fail_write(_settings):
        raise OSError("settings are read-only")

    monkeypatch.setattr(onboarding_controller_module, "write_settings", fail_write)
    window.check_updates_on_startup.setChecked(False)
    window.save_release_check_preference()
    assert errors == ["settings are read-only"]
    assert window.conf["check_updates_on_startup"] is True


def test_alert_rule_disk_failure_preserves_active_policy(window, monkeypatch):
    window.alerts_page()
    previous = dict(window.conf)
    previous_policy = window.health_tracker.policy
    previous_engine = window.alert_engine
    errors = []
    window.cpu_alert_limit.setValue(window.cpu_alert_limit.value() + 1)
    monkeypatch.setattr(window, "report_error", errors.append)

    def fail(_settings):
        raise OSError("alert settings are read-only")

    monkeypatch.setattr(pages_controller_module, "write_settings", fail)
    window.save_alert_rules()
    assert errors == ["alert settings are read-only"]
    assert window.conf == previous
    assert window.health_tracker.policy == previous_policy
    assert window.alert_engine is previous_engine


def test_release_check_handles_missing_optional_alert_widgets(window, monkeypatch):
    submitted = []
    window.demo = False
    window.conf["check_updates_on_startup"] = True
    window.update_check_button = None
    window.check_updates_on_startup = None
    del window.update_status_label
    monkeypatch.setattr(window, "submit", lambda *args: submitted.append(args))

    window.check_for_release_update(startup=True)
    assert len(submitted) == 1
    window._release_check_finished()
    window.refresh_release_check_status()


def test_session_dialog_validation_blocks_missing_and_risky_inputs(window, monkeypatch):
    warnings = []
    warning_text = []

    def reject_warning(*args):
        warnings.append(args[1])
        warning_text.append(args[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(
        QMessageBox,
        "warning",
        reject_warning,
    )
    dialog = SessionDialog("sync", window, ui_mode="advanced")
    dialog.validate()
    assert warnings == ["Invalid Endpoint"]
    assert dialog.result() == 0

    dialog.a.setText("C:/source")
    dialog.b.setText("user@host:/target")
    dialog.mode.setCurrentText("two-way-resolved")
    dialog.validate()
    assert warnings[-1] == "Risky Mode"
    assert "ALPHA" in warning_text[-1]
    assert dialog.result() == 0

    dialog.mode.setCurrentText("one-way-replica")
    assert dialog.backup_choice is None
    dialog.validate()
    assert warnings[-1] == "Risky Mode"
    assert "delete" in warning_text[-1].lower()
    assert dialog.result() == 0

    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: QMessageBox.StandardButton.Yes,
    )
    dialog.validate()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.backup_choice is None
    dialog.close()


def test_message_dialog_static_copy_uses_active_language(window, monkeypatch):
    seen = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: seen.append(args) or QMessageBox.StandardButton.No,
    )
    window.apply_ui_language("cs")
    dialog = SessionDialog("sync", window, ui_mode="advanced")
    dialog.validate()

    assert seen[0][1] == "Neplatný koncový bod"
    assert seen[0][2] == "Zadejte oba koncové body."
    dialog.close()
    window.apply_ui_language("en")


def test_session_dialog_arguments_drop_blank_ignores(window):
    dialog = SessionDialog("sync", window, settings_file=_app_settings_path())
    dialog.name.setText(" nightly ")
    dialog.pause.setChecked(True)
    dialog.ignore_vcs.setChecked(True)
    dialog.ignore.setPlainText(" *.tmp \n\n cache \n")
    dialog.a.setText(" C:/source ")
    dialog.b.setText(" user@host:/target ")

    arguments = dialog.arguments()
    assert "--name=nightly" in arguments
    assert "--paused" in arguments
    assert "--ignore-vcs" in arguments
    assert "--ignore=*.tmp" in arguments
    assert "--ignore=cache" in arguments
    assert "--ignore=" not in arguments
    assert arguments[-2:] == ["C:/source", "user@host:/target"]
    dialog.close()


def test_advanced_forward_dialog_builds_endpoint_specific_socket_options(window):
    dialog = SessionDialog("forward", window, ui_mode="advanced")
    dialog.a.setText("unix:/tmp/source.sock")
    dialog.b.setText("unix:/tmp/destination.sock")
    dialog.socket_overwrite_source.setCurrentIndex(1)
    dialog.socket_owner_source.setText("service")
    dialog.socket_group_destination.setText("operators")
    dialog.socket_permission_destination.setText("0660")

    arguments = dialog.arguments()

    assert "--socket-overwrite-mode-source=overwrite" in arguments
    assert "--socket-owner-source=service" in arguments
    assert "--socket-group-destination=operators" in arguments
    assert "--socket-permission-mode-destination=0660" in arguments
    assert arguments[-2:] == ["unix:/tmp/source.sock", "unix:/tmp/destination.sock"]
    dialog.close()


def test_forward_socket_options_require_matching_unix_endpoint(window):
    dialog = SessionDialog("forward", window, ui_mode="advanced")
    dialog.a.setText("tcp:localhost:8080")
    dialog.b.setText("tcp:localhost:8081")
    dialog.socket_owner_source.setText("service")

    error = dialog.forward_socket_error()

    assert error == _app_translate_text(
        "Socket settings for {side} require a Unix socket endpoint.",
        _app_active_language(),
    ).format(side="Source")
    dialog.close()


def test_basic_forward_dialog_defaults_unix_socket_overwrite_to_leave(window):
    dialog = SessionDialog("forward", window)
    dialog.a.setText("unix:/tmp/source.sock")
    dialog.b.setText("tcp:localhost:8080")

    assert "--socket-overwrite-mode=leave" in dialog.arguments()
    dialog.close()


def test_forward_overwrite_blocks_local_directory_before_action_plan(window, tmp_path):
    directory = tmp_path / "keep-this-directory"
    directory.mkdir()
    dialog = SessionDialog("forward", window, ui_mode="advanced")
    dialog.a.setText(f"unix:{directory}")
    dialog.b.setText("tcp:localhost:8080")
    dialog.socket_overwrite_source.setCurrentIndex(1)

    error = dialog.forward_socket_error()

    assert error == _app_translate_text(
        "A directory already exists at the local socket path; overwrite is blocked.",
        _app_active_language(),
    )
    assert directory.is_dir()
    dialog.close()


def test_sync_dialog_inherits_global_vcs_and_can_override_it(window):
    dialog = SessionDialog("sync", window, settings_file=_app_settings_path())

    assert dialog.ignore_vcs.checkState() == _app_Qt.CheckState.PartiallyChecked
    assert "--ignore-vcs" not in dialog.arguments()
    assert "--no-ignore-vcs" not in dialog.arguments()

    dialog.ignore_vcs.setCheckState(_app_Qt.CheckState.Unchecked)
    assert "--no-ignore-vcs" in dialog.arguments()
    dialog.ignore_vcs.setCheckState(_app_Qt.CheckState.Checked)
    assert "--ignore-vcs" in dialog.arguments()
    assert "--no-ignore-vcs" not in dialog.arguments()
    dialog.close()


def test_effective_sync_preview_shows_global_values_and_appended_cli_ignores(
    window, tmp_path, monkeypatch
):
    (tmp_path / ".mutagen.yml").write_text(
        "sync:\n  defaults:\n    mode: one-way-safe\n    ignore:\n      paths:\n        - '*.log'\n      vcs: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_app_Path, "home", lambda: tmp_path)
    seen = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *args: seen.append(args[2]),
    )
    dialog = SessionDialog("sync", window)
    dialog.ignore.setPlainText("*.tmp")

    dialog.preview_effective_session_configuration()

    assert any(
        line.startswith('mode = "two-way-safe"') and line.endswith("[command line]")
        for line in seen[0].splitlines()
    )
    assert any('ignore.paths = ["*.log", "*.tmp"]' in line for line in seen[0].splitlines())
    assert "[global config + command line (appended)]" in seen[0]
    assert any(
        line.startswith("ignore.vcs = true") and line.endswith("[global config]")
        for line in seen[0].splitlines()
    )
    assert "New standalone sync only" in seen[0]
    dialog.close()


def test_effective_forward_preview_shows_global_socket_defaults(window, tmp_path, monkeypatch):
    (tmp_path / ".mutagen.yml").write_text(
        "forward:\n  defaults:\n    socket:\n      overwriteMode: overwrite\n      owner: operator\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_app_Path, "home", lambda: tmp_path)
    seen = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: seen.append(args[2]))
    dialog = SessionDialog("forward", window)

    dialog.preview_effective_session_configuration()

    assert 'socket.overwriteMode = "overwrite"' in seen[0]
    assert 'socket.owner = "operator"' in seen[0]
    assert "New standalone forward only" in seen[0]
    dialog.close()


def test_creation_wizard_mode_preview_and_ignore_presets(window):
    basic = SessionDialog("sync", window, ui_mode="basic", executable="mutagen.exe")
    assert [basic.mode.itemText(i) for i in range(basic.mode.count())] == [
        "two-way-safe",
        "one-way-safe",
    ]
    basic.a.setText("C:/source")
    basic.b.setText("user@host:/target")
    basic.name.setText("  sample  ")
    basic.profile.setCurrentIndex(basic.profile.findData("fast_poll"))
    basic.apply_ignore_preset(basic.ignore_preset.findText("Node.js"))
    preview = json.loads(basic.command_preview.toPlainText())
    assert preview[:4] == ["mutagen.exe", "sync", "create", "--name=sample"]
    assert "--watch-mode=force-poll" in preview
    assert "--ignore=node_modules/" in preview
    basic.close()

    advanced = SessionDialog("sync", window, ui_mode="advanced")
    assert "one-way-replica" in [advanced.mode.itemText(i) for i in range(advanced.mode.count())]
    advanced.close()


def test_quick_ignore_explains_when_no_local_sync_root_is_available(window, monkeypatch):
    session = {
        "identifier": "sync-remote-only",
        "name": "Remote only",
        "alpha": None,
        "beta": {"protocol": 1, "host": "remote.example", "path": "/srv/data"},
    }
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=[session]))
    row = window.sync_table.model().row_for_identifier(session["identifier"])
    window.sync_table.selectRow(row)
    window.sync_table.setCurrentIndex(window.sync_table.model().index(row, 0))
    dialogs = []
    messages = []
    monkeypatch.setattr(_app_QDialog, "exec", lambda dialog: dialogs.append(dialog) or 0)
    monkeypatch.setattr(
        QMessageBox, "information", lambda *args: messages.append((args[1], args[2]))
    )

    window.open_session_preferences("sync")
    quick_ignore = next(
        button
        for button in dialogs[-1].findChildren(QPushButton)
        if "Quick Ignore" in button.text()
    )
    quick_ignore.click()

    assert messages[0][0] == "Quick Ignore unavailable"
    assert "No local sync endpoint" in messages[0][1]


@pytest.mark.parametrize("existing_rules", [[], ["nested/data file.txt"]])
def test_quick_ignore_drafts_root_relative_rule_without_writing_config(
    tmp_path, window, monkeypatch, existing_rules
):
    root = tmp_path / "sync-root"
    root.mkdir()
    target = root / "nested" / "data file.txt"
    target.parent.mkdir()
    target.write_text("private data", encoding="utf-8")
    session = {
        "identifier": "sync-local-source",
        "name": "Local source",
        "alpha": {"protocol": 0, "path": str(root)},
        "beta": {"protocol": 1, "host": "remote.example", "path": "/srv/data"},
        "ignore": {"paths": existing_rules},
    }
    window.apply_snapshot(_app_Snapshot(binary=window.client.binary, sync=[session]))
    row = window.sync_table.model().row_for_identifier(session["identifier"])
    window.sync_table.selectRow(row)
    window.sync_table.setCurrentIndex(window.sync_table.model().index(row, 0))
    dialogs = []
    monkeypatch.setattr(_app_QDialog, "exec", lambda dialog: dialogs.append(dialog) or 0)
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(target), "All files (*)"),
    )

    window.open_session_preferences("sync")
    dialog = dialogs[-1]
    quick_ignore = next(
        button for button in dialog.findChildren(QPushButton) if "Quick Ignore" in button.text()
    )
    quick_ignore.click()

    config_table = next(
        table
        for table in dialog.findChildren(QTableWidget)
        if any(
            table.item(row_index, 0) and "ignore" in table.item(row_index, 0).text().casefold()
            for row_index in range(table.rowCount())
        )
    )
    ignore_row = next(
        row_index
        for row_index in range(config_table.rowCount())
        if config_table.item(row_index, 0)
        and "ignore" in config_table.item(row_index, 0).text().casefold()
    )
    assert json.loads(config_table.item(ignore_row, 5).text()) == ["nested/data file.txt"]
    assert not (_app_settings_path().with_name("mutagen.yml")).exists()


def test_creation_wizard_loads_custom_ignore_presets_and_discloses_store_warning(tmp_path, window):
    from mutaui.services.ignore_presets import IgnorePresetStore

    preset_path = _app_settings_path().with_name("ignore-presets.json")
    IgnorePresetStore(preset_path).create("Node.js", ("custom-build/",))
    dialog = SessionDialog("sync", window, settings_file=_app_settings_path())
    assert dialog.ignore_presets["Node.js (custom)"] == ("custom-build/",)
    dialog.close()

    preset_path.write_text("{ invalid", encoding="utf-8")
    warning_dialog = SessionDialog("sync", window, settings_file=_app_settings_path())
    assert warning_dialog.ignore_store_warning
    warning_dialog.close()


def test_apply_snapshot_updates_optional_diagnostics_and_missing_version(window, monkeypatch):
    observed = []
    window.diagnostics_view = object()
    window.pages.setCurrentIndex(7)
    monkeypatch.setattr(
        window, "update_diagnostics", lambda snapshot, **_kwargs: observed.append(snapshot)
    )
    snapshot = _app_Snapshot(binary=window.client.binary)

    window.apply_snapshot(snapshot)

    assert observed == [snapshot]
    assert window._version_label_text == "Version: unavailable"


def test_existing_profile_marks_onboarding_complete(tmp_path, monkeypatch, qapp):
    import mutaui.ui.main_window as main_window_module
    from mutaui.adapters.settings import DEFAULT_SETTINGS

    monkeypatch.setattr(main_window_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(main_window_module.QTimer, "singleShot", lambda *_args: None)
    monkeypatch.setattr(
        main_window_module.MainWindow, "_attach_health_network_monitor", lambda _self: None
    )
    monkeypatch.setattr(
        main_window_module,
        "load_settings",
        lambda _path: SimpleNamespace(
            values={**DEFAULT_SETTINGS, "binary": "mutagen.exe", "onboarding_completed": False},
            warnings=[],
        ),
    )

    window = main_window_module.MainWindow(demo=False, history_path=":memory:")
    try:
        assert window.conf["onboarding_completed"]
    finally:
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()
        window._allow_exit = True
        window.close()
        window.history.close()


@pytest.mark.parametrize("show_startup_onboarding", [False, True])
def test_fresh_profile_schedules_onboarding_only_when_allowed(
    tmp_path, monkeypatch, qapp, show_startup_onboarding
):
    import mutaui.ui.main_window as main_window_module
    from mutaui.adapters.settings import DEFAULT_SETTINGS, SettingsLoad

    callbacks = []
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        main_window_module.QTimer, "singleShot", lambda *args: callbacks.append(args[-1])
    )
    monkeypatch.setattr(
        main_window_module.MainWindow, "_attach_health_network_monitor", lambda _self: None
    )
    settings = SettingsLoad(
        values={**DEFAULT_SETTINGS, "binary": "", "onboarding_completed": False}
    )
    window = main_window_module.MainWindow(
        history_path=":memory:",
        initial_settings=settings,
        show_startup_onboarding=show_startup_onboarding,
    )
    try:
        assert (window.open_onboarding in callbacks) is show_startup_onboarding
        assert window.conf["onboarding_completed"] is False
    finally:
        callbacks.clear()
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()
        window._allow_exit = True
        window.close()
        window.history.close()
        window.deleteLater()
        qapp.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def test_creation_wizard_rejects_invalid_forward_endpoint_and_warns_on_public_bind(
    window, monkeypatch
):
    warnings = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: warnings.append(args[1]) or QMessageBox.StandardButton.No,
    )
    dialog = SessionDialog("forward", window, executable="mutagen.exe")
    dialog.a.setText("tcp:localhost:70000")
    dialog.b.setText("tcp:localhost:9000")
    dialog.validate()
    assert warnings == ["Invalid Endpoint"]
    assert dialog.result() == 0

    dialog.a.setText("tcp:0.0.0.0:8080")
    dialog.validate()
    assert warnings[-1] == "Public Forwarding Listener"
    assert dialog.result() == 0
    dialog.close()


@pytest.mark.parametrize(
    ("response", "expected_result"),
    [
        (QMessageBox.StandardButton.No, 0),
        (QMessageBox.StandardButton.Yes, QDialog.DialogCode.Accepted),
    ],
)
def test_public_forwarding_listener_requires_explicit_confirmation(
    window, monkeypatch, response, expected_result
):
    warnings = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: warnings.append(args[1]) or response,
    )
    dialog = SessionDialog("forward", window, executable="mutagen.exe")
    dialog.a.setText("tcp:0.0.0.0:8080")
    dialog.b.setText("tcp:localhost:9000")

    dialog.validate()

    assert warnings == ["Public Forwarding Listener"]
    assert dialog.result() == expected_result
    dialog.close()


def test_connection_profile_manager_filters_and_session_wizard_applies_profile(tmp_path, window):
    store = _app_ConnectionProfileStore(tmp_path / "connection-profiles.json")
    work = store.create(
        "Python service",
        "C:/source",
        "dev@example:/srv/app",
        kind="sync",
        tags=("work", "python"),
        favorite=True,
        defaults={
            "watch.mode": "force-poll",
            "watch.pollingInterval": 20,
            "ignore.paths": ["__pycache__/"],
        },
    )
    store.create("Forward profile", "tcp:localhost:8000", "tcp:localhost:80", kind="forward")

    manager = _app_ConnectionProfilesDialog(window, store)
    assert manager.table.rowCount() == 2
    manager.search_input.setText("python")
    assert manager.table.rowCount() == 1
    assert manager.table.item(0, 0).data(_app_Qt.ItemDataRole.UserRole).id == work.id
    manager.close()

    wizard = SessionDialog("sync", window, saved_profiles=(work,))
    wizard.connection_profile.setCurrentIndex(1)
    assert wizard.name.text() == "Python service"
    assert wizard.a.text() == "C:/source"
    assert wizard.b.text() == "dev@example:/srv/app"
    assert wizard.ignore.toPlainText() == "__pycache__/"
    assert wizard.profile.currentData() == "balanced_poll"
    wizard.close()


@pytest.mark.parametrize(
    ("watch", "interval", "expected_profile"),
    [
        ("portable", None, "events"),
        ("force-poll", 5, "fast_poll"),
        ("force-poll", 60, "eco_poll"),
        ("no-watch", None, "manual"),
        ("unrecognized", 12, "default"),
        (["unhashable"], None, "default"),
    ],
)
def test_sync_connection_profile_maps_supported_watch_defaults(
    tmp_path, window, watch, interval, expected_profile
):
    defaults = {"watch.mode": watch}
    if interval is not None:
        defaults["watch.pollingInterval"] = interval
    profile = _app_ConnectionProfile(
        id="profile-id",
        name="Profile",
        kind="sync",
        endpoint_a="./alpha",
        endpoint_b="./beta",
        defaults=defaults,
    )
    wizard = SessionDialog("sync", window, saved_profiles=(profile,))

    wizard.connection_profile.setCurrentIndex(1)

    assert wizard.profile.currentData() == expected_profile
    wizard.close()


def test_sync_connection_profile_ignores_malformed_optional_defaults(window):
    profile = _app_ConnectionProfile(
        id="malformed-profile-id",
        name="Profile",
        kind="sync",
        endpoint_a="./alpha",
        endpoint_b="./beta",
        defaults={
            "mode": "unknown-mode",
            "ignore.paths": "not-a-list",
            "ignore.vcs": "true",
            "watch.mode": "force-poll",
            "watch.pollingInterval": 20,
        },
    )
    wizard = SessionDialog("sync", window, saved_profiles=(profile,))
    original_mode = wizard.mode.currentText()
    original_ignore = wizard.ignore.toPlainText()
    original_ignore_vcs = wizard.ignore_vcs.isChecked()

    wizard.connection_profile.setCurrentIndex(1)

    assert wizard.name.text() == "Profile"
    assert wizard.a.text() == "./alpha"
    assert wizard.b.text() == "./beta"
    assert wizard.mode.currentText() == original_mode
    assert wizard.ignore.toPlainText() == original_ignore
    assert wizard.ignore_vcs.isChecked() is original_ignore_vcs
    assert wizard.profile.currentData() == "balanced_poll"
    wizard.close()


def test_sync_connection_profile_applies_valid_defaults_and_skips_missing_profile_choice(
    window, monkeypatch
):
    profile = _app_ConnectionProfile(
        id="valid-profile-id",
        name="Profile",
        kind="sync",
        endpoint_a="./alpha",
        endpoint_b="./beta",
        defaults={
            "mode": "two-way-safe",
            "ignore.paths": [".git", "build"],
            "ignore.vcs": True,
            "watch.mode": "force-poll",
            "watch.pollingInterval": 20,
        },
    )
    wizard = SessionDialog("sync", window, saved_profiles=(profile,))
    monkeypatch.setattr(wizard.profile, "findData", lambda _code: -1)

    wizard.connection_profile.setCurrentIndex(1)

    assert wizard.mode.currentText() == "two-way-safe"
    assert wizard.ignore.toPlainText() == ".git\nbuild"
    assert wizard.ignore_vcs.isChecked()
    wizard.close()


def test_session_wizard_browse_alpha_applies_selected_directory(window, monkeypatch, tmp_path):
    selected = str(tmp_path / "new-source")
    monkeypatch.setattr(_app_QFileDialog, "getExistingDirectory", lambda *_args: selected)
    wizard = SessionDialog("sync", window)

    wizard.browse_alpha()

    expected = selected.replace("/", "\\") if os.name == "nt" else selected
    assert wizard.a.text() == expected
    wizard.close()


def test_forward_connection_profile_does_not_apply_sync_defaults(tmp_path, window):
    profile = _app_ConnectionProfile(
        id="forward-profile-id",
        name="Forward",
        kind="forward",
        endpoint_a="tcp:localhost:8000",
        endpoint_b="tcp:localhost:80",
        defaults={},
    )
    wizard = SessionDialog("forward", window, saved_profiles=(profile,))

    wizard.connection_profile.setCurrentIndex(1)

    assert wizard.name.text() == "Forward"
    assert wizard.a.text() == "tcp:localhost:8000"
    assert wizard.b.text() == "tcp:localhost:80"
    wizard.close()


def test_session_wizard_ignores_missing_or_malformed_selected_profile(window):
    wizard = SessionDialog("sync", window)
    original = (wizard.name.text(), wizard.a.text(), wizard.b.text())

    wizard.connection_profile = None
    wizard.apply_connection_profile()
    wizard.connection_profile = _app_QComboBox()
    wizard.connection_profile.addItem("Malformed", {"name": "not a profile"})
    wizard.connection_profile.setCurrentIndex(0)
    wizard.apply_connection_profile()

    assert (wizard.name.text(), wizard.a.text(), wizard.b.text()) == original
    wizard.close()


def test_connection_profile_manager_creates_and_selects_profile(window, monkeypatch, tmp_path):
    store = _app_ConnectionProfileStore(tmp_path / "profiles.json")
    manager = _app_ConnectionProfilesDialog(window, store)

    def accept(dialog):
        name, endpoint_a, endpoint_b, tags = dialog.findChildren(_app_QLineEdit)
        name.setText("Created profile")
        endpoint_a.setText("./alpha")
        endpoint_b.setText("./beta")
        tags.setText("work, python")
        dialog.findChild(_app_QPlainTextEdit).setPlainText('{"mode":"two-way-safe"}')
        dialog.findChild(_app_QComboBox).setCurrentIndex(0)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        return dialog.result()

    monkeypatch.setattr(_app_QDialog, "exec", accept)

    manager.new_profile()

    assert manager.table.rowCount() == 1
    created = manager.table.item(0, 0).data(_app_Qt.ItemDataRole.UserRole)
    assert created.name == "Created profile"
    assert created.tags == ("work", "python")
    assert manager.table.selectionModel().hasSelection()
    manager.close()


@pytest.mark.parametrize("raw_defaults", ["not-json", "[]"])
def test_connection_profile_manager_rejects_invalid_defaults(
    window, monkeypatch, tmp_path, raw_defaults
):
    store = _app_ConnectionProfileStore(tmp_path / "profiles.json")
    manager = _app_ConnectionProfilesDialog(window, store)

    def accept_invalid(dialog):
        name, endpoint_a, endpoint_b, _tags = dialog.findChildren(_app_QLineEdit)
        name.setText("Invalid profile")
        endpoint_a.setText("./alpha")
        endpoint_b.setText("./beta")
        dialog.findChild(_app_QPlainTextEdit).setPlainText(raw_defaults)
        dialog.show()
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        assert dialog.isVisible()
        assert any("JSON" in label.text() for label in dialog.findChildren(_app_QLabel))
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(_app_QDialog, "exec", accept_invalid)

    manager.new_profile()

    assert store.profiles == []
    manager.close()


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_open_group_session_selects_exact_session_and_resets_kind_filters(kind):
    events = []

    class Item:
        def __init__(self, identifier):
            self.identifier = identifier

        def data(self, _role):
            return self.identifier

    class Listing:
        def item(self, _row, _column):
            return Item("exact-group-id")

    class Table:
        rows = [None, Item("other-id"), Item("exact-group-id")]

        def rowCount(self):
            return len(self.rows)

        def item(self, row, _column):
            return self.rows[row]

        def selectRow(self, row):
            events.append(("select", row))

        def scrollToItem(self, item):
            events.append(("scroll", item.identifier))

    class Filter:
        def setCurrentIndex(self, index):
            events.append(("filter", index))

        def clear(self):
            events.append(("clear",))

        def setChecked(self, value):
            events.append(("checked", value))

    fake = SimpleNamespace(
        server_sync_table=Listing(),
        server_forward_table=Listing(),
        sync_table=Table(),
        forward_table=Table(),
        sync_server_filter=Filter(),
        sync_search=Filter(),
        sync_state_filter=Filter(),
        sync_favorites_only=Filter(),
        forward_search=Filter(),
        forward_state_filter=Filter(),
        forward_favorites_only=Filter(),
        set_page=lambda page: events.append(("page", page)),
    )

    app_module.MainWindow.open_group_session(fake, kind, 0)

    assert ("page", 1 if kind == "sync" else 2) in events
    assert ("select", 2) in events
    assert ("scroll", "exact-group-id") in events


def test_open_group_session_ignores_empty_group_row():
    events = []

    class Listing:
        def item(self, _row, _column):
            return None

    fake = SimpleNamespace(
        server_sync_table=Listing(),
        server_forward_table=Listing(),
        set_page=lambda page: events.append(page),
    )

    app_module.MainWindow.open_group_session(fake, "sync", 0)

    assert events == []


@pytest.mark.parametrize("match_by", ["identifier", "user_role", "missing"])
def test_open_group_session_finds_or_reports_plain_table_row(monkeypatch, match_by):
    identifier = "exact-forward-id"
    events = []

    class GroupItem:
        def data(self, _role):
            return identifier

    class SessionItem:
        def __init__(self):
            self.identifier = identifier if match_by == "identifier" else "another-session"

        def data(self, _role):
            return identifier if match_by == "user_role" else "another-session"

    class Listing:
        def item(self, _row, _column):
            return GroupItem()

    class Table:
        def model(self):
            return None

        def rowCount(self):
            return 2

        def item(self, row, _column):
            return None if row == 0 else SessionItem()

        def selectRow(self, row):
            events.append(("select", row))

    fake = SimpleNamespace(
        server_sync_table=Listing(),
        server_forward_table=Listing(),
        forward_table=Table(),
        set_page=lambda page: events.append(("page", page)),
        forward_search=SimpleNamespace(clear=lambda: None),
        forward_state_filter=SimpleNamespace(setCurrentIndex=lambda _index: None),
        forward_favorites_only=SimpleNamespace(setChecked=lambda _checked: None),
    )
    messages = []
    monkeypatch.setattr(_app_QMessageBox, "information", lambda *_args: messages.append(_args[-1]))

    app_module.MainWindow.open_group_session(fake, "forward", 0)

    assert (("select", 1) in events) is (match_by != "missing")
    assert len(messages) == (1 if match_by == "missing" else 0)


def test_session_dialog_sync_endpoint_validation_matrix(window):
    wizard = SessionDialog("sync", window, ui_mode="basic", executable="mutagen")
    invalid = {
        "  ": "Enter both endpoints",
        "-all": "option-like value",
        "bad\x00endpoint": "invalid NUL",
        "ssh://host/path": "native SSH form",
        "docker://": "container name or path",
        "user@example.org": "path after the host",
    }

    for endpoint, message in invalid.items():
        assert message in wizard.endpoint_error(endpoint)
    assert wizard.endpoint_error("./local") is None
    assert wizard.endpoint_error("user@example.org:/srv/app") is None
    assert wizard.endpoint_error("docker://container/app") is None
    wizard.close()


def test_session_dialog_forward_endpoint_validation_matrix(window, monkeypatch):
    wizard = SessionDialog("forward", window, executable="mutagen")
    monkeypatch.setattr(
        SessionDialog,
        "local_unix_socket_supported",
        staticmethod(lambda: False),
    )
    monkeypatch.setattr(session_dialog_module, "os", SimpleNamespace(name="posix"))

    invalid = {
        "tcp:localhost": "host and port",
        "tcp:localhost:nope": "host and a port",
        "tcp::80": "host and a port",
        "tcp:localhost:0": "host and a port",
        "unix:": "needs a path",
        "unix:/tmp/socket": "unavailable on this local platform",
        "npipe:////./pipe/name": "only on Windows endpoints",
        "docker://": "container and address",
    }
    for endpoint, message in invalid.items():
        assert message in wizard.endpoint_error(endpoint)

    assert wizard.endpoint_error("tcp:localhost:8080") is None
    assert wizard.endpoint_error("tcp6:::1:8080") is None
    wizard.close()


@pytest.mark.parametrize(
    ("os_name", "platform", "build", "expected"),
    [
        ("posix", "linux", None, True),
        ("nt", "win32", 17063, True),
        ("nt", "win32", 17062, False),
        ("nt", "win32", None, False),
        ("nt", "linux", None, False),
    ],
)
def test_session_dialog_local_unix_socket_capability_is_platform_gated(
    monkeypatch, os_name, platform, build, expected
):
    win = SimpleNamespace(build=build) if build is not None else None
    system = SimpleNamespace(platform=platform)
    if win is not None:
        system.getwindowsversion = lambda: win
    monkeypatch.setattr(session_dialog_module, "os", SimpleNamespace(name=os_name))
    monkeypatch.setattr(session_dialog_module, "sys", system)

    assert SessionDialog.local_unix_socket_supported() is expected


@pytest.mark.parametrize(
    ("demo", "pending", "session", "expected_questions"),
    [
        (True, False, {"identifier": "sync-1"}, 0),
        (False, True, {"identifier": "sync-1"}, 0),
        (False, False, None, 0),
        (False, False, {"identifier": ""}, 0),
    ],
)
def test_sync_startup_toggle_ignores_unavailable_targets(
    monkeypatch, demo, pending, session, expected_questions
):
    controller = SimpleNamespace(
        demo=demo,
        pending_action=pending,
        selected_session=lambda _kind: session,
        snapshot=SimpleNamespace(registration="registered"),
    )
    questions = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *args: questions.append(args) or _app_QMessageBox.StandardButton.No,
    )

    app_module.MainWindow.toggle_sync_startup(controller)

    assert len(questions) == expected_questions


@pytest.mark.parametrize(
    ("paused", "registration", "answer", "expected_call"),
    [
        (False, "unregistered", "No", None),
        (False, "unregistered", "Yes", ("daemon", "register", {})),
        (False, "registered", "No", None),
        (False, "registered", "Yes", ("sync", "pause", {"target": "sync-1"})),
        (True, "unregistered", "No", None),
        (
            True,
            "unregistered",
            "Yes",
            ("sync", "resume", {"target": "sync-1", "register_before": True}),
        ),
        (
            True,
            "registered",
            None,
            ("sync", "resume", {"target": "sync-1", "register_before": False}),
        ),
    ],
)
def test_sync_startup_toggle_confirms_native_lifecycle_semantics(
    monkeypatch, paused, registration, answer, expected_call
):
    calls = []
    session = {"identifier": "sync-1", "paused": paused}
    client = SimpleNamespace(binary="mutagen")
    controller = SimpleNamespace(
        demo=False,
        pending_action=False,
        client=client,
        action_planner=object(),
        selected_session=lambda _kind: session,
        _reviewed_session=lambda *_args: session,
        _session_review_changed=lambda: None,
        snapshot=SimpleNamespace(registration=registration, binary="mutagen"),
        run_command=lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    response = {
        "Yes": _app_QMessageBox.StandardButton.Yes,
        "No": _app_QMessageBox.StandardButton.No,
        None: _app_QMessageBox.StandardButton.No,
    }[answer]
    monkeypatch.setattr(_app_QMessageBox, "question", lambda *_args: response)

    app_module.MainWindow.toggle_sync_startup(controller)

    if expected_call is None:
        assert calls == []
    else:
        action, subcommand, kwargs = expected_call
        assert calls == [((action, subcommand), kwargs)]


def test_ignore_import_is_cancel_safe_and_merges_previewed_rules(window, tmp_path, monkeypatch):
    path = tmp_path / ".dockerignore"
    path.write_bytes(b"ignored/\n")
    wizard = SessionDialog("sync", window, executable="mutagen")
    wizard.ignore.setPlainText("cache/\nexisting/")
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: ("", ""))
    wizard.import_ignore_file()
    assert wizard.ignore.toPlainText() == "cache/\nexisting/"

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(path), ""),
    )
    formats = []
    monkeypatch.setattr(
        session_dialog_module,
        "load_ignore_file",
        lambda source, *, source_format: formats.append((Path(source).read_bytes(), source_format))
        or object(),
    )

    class AcceptedPreview:
        def __init__(self, preview, _parent):
            self.preview = preview

        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_patterns(self):
            return ["existing/", "new/", "!new/keep"]

    monkeypatch.setattr(session_dialog_module, "IgnoreConversionDialog", AcceptedPreview)
    wizard.import_ignore_file()

    assert formats == [(b"ignored/\n", "dockerignore")]
    assert wizard.ignore.toPlainText() == "cache/\nexisting/\nexisting/\nnew/\n!new/keep"
    wizard.close()


def test_ignore_import_reports_oversized_source_and_cancelled_conversion(
    window, tmp_path, monkeypatch
):
    path = tmp_path / ".gitignore"
    path.write_bytes(b"x" * (1024 * 1024 + 1))
    wizard = SessionDialog("sync", window, executable="mutagen")
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(path), ""),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda *_args: warnings.append(_args[2]),
    )
    wizard.import_ignore_file()
    assert "1 MiB size limit" in warnings[0]

    path.write_text("new/\n", encoding="utf-8")
    monkeypatch.setattr(
        session_dialog_module,
        "load_ignore_file",
        lambda *_args, **_kwargs: object(),
    )

    class RejectedPreview:
        def __init__(self, _preview, _parent):
            pass

        def exec(self):
            return _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(session_dialog_module, "IgnoreConversionDialog", RejectedPreview)
    wizard.ignore.setPlainText("existing/")
    wizard.import_ignore_file()
    assert wizard.ignore.toPlainText() == "existing/"
    wizard.close()


def test_explain_ignore_dialog_cancel_does_not_read_configuration(window, monkeypatch):
    wizard = SessionDialog("sync", window, executable="mutagen")
    monkeypatch.setattr(_app_QInputDialog, "getText", lambda *_args: ("", False))
    monkeypatch.setattr(
        session_dialog_module,
        "load_effective_sync_configuration",
        lambda *_args: pytest.fail("cancel must not read configuration"),
    )

    wizard.explain_ignore()

    wizard.close()


@pytest.mark.parametrize(
    ("vcs_origin", "vcs_active", "expect_global_vcs", "expect_session_vcs"),
    [
        ("global config", True, True, False),
        ("command line", True, False, True),
        ("built-in", True, False, False),
        ("global config", False, False, False),
    ],
)
def test_explain_ignore_respects_known_global_and_session_provenance(
    window,
    monkeypatch,
    vcs_origin,
    vcs_active,
    expect_global_vcs,
    expect_session_vcs,
):
    wizard = SessionDialog("sync", window, executable="mutagen")
    wizard.ignore.setPlainText("local/")
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda *_args: ("build/cache", True),
    )

    class Preview:
        valid = True
        error = ""

        def __init__(self, values, origin=""):
            self.values = values
            self.origin = origin

        def as_mapping(self):
            return self.values

        def origin_for(self, _key):
            return self.origin

    previews = iter(
        [
            Preview({"ignore.paths": ("cache/",)}),
            Preview({"ignore.vcs": vcs_active}, vcs_origin),
        ]
    )
    monkeypatch.setattr(
        session_dialog_module,
        "load_effective_sync_configuration",
        lambda *_args: next(previews),
    )
    calls = []
    monkeypatch.setattr(
        session_dialog_module,
        "explain_ignore_path",
        lambda path, **layers: (
            calls.append((path, layers))
            or SimpleNamespace(ignored=True, matched_rule="cache/", scope="global", note="known")
        ),
    )
    monkeypatch.setattr(
        session_dialog_module, "format_ignore_layers", lambda **_layers: "layer preview"
    )
    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda *args: messages.append(args[2]),
    )

    wizard.explain_ignore()

    assert len(calls) == 1
    assert calls[0][0] == "build/cache"
    global_rules = calls[0][1]["global_rules"]
    session_rules = calls[0][1]["session_rules"]
    assert (".git/" in global_rules) is expect_global_vcs
    assert (".git/" in session_rules) is expect_session_vcs
    assert "cache/" in global_rules
    assert "local/" in session_rules
    assert messages and "layer preview" in messages[0]
    wizard.close()


def test_explain_ignore_shows_warning_when_effective_configuration_is_invalid(window, monkeypatch):
    wizard = SessionDialog("sync", window, executable="mutagen")
    monkeypatch.setattr(_app_QInputDialog, "getText", lambda *_args: ("build", True))
    invalid = SimpleNamespace(valid=False, error="invalid yaml")
    valid = SimpleNamespace(valid=True, error="", as_mapping=lambda: {}, origin_for=lambda _key: "")
    previews = iter([invalid, valid])
    monkeypatch.setattr(
        session_dialog_module,
        "load_effective_sync_configuration",
        lambda *_args: next(previews),
    )
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda *args: warnings.append(args[2]),
    )

    wizard.explain_ignore()

    assert len(warnings) == 1
    assert warnings[0].endswith("invalid yaml")
    wizard.close()


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_effective_session_preview_explains_empty_configuration(window, monkeypatch, kind):
    wizard = SessionDialog(kind, window, executable="mutagen")
    preview = SimpleNamespace(valid=True, source_path="C:/config/mutagen.yml", values=())
    calls = []

    def load(*args):
        calls.append(args)
        return preview

    loader = (
        "load_effective_sync_configuration"
        if kind == "sync"
        else "load_effective_forward_configuration"
    )
    monkeypatch.setattr(session_dialog_module, loader, load)
    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda *args: messages.append(args[2]),
    )

    wizard.preview_effective_session_configuration()

    assert len(calls) == 1
    assert calls[0][0].name == ".mutagen.yml"
    assert calls[0][1] == wizard.arguments()[:-2]
    assert "No explicit global or CLI configuration values." in messages[0]
    assert "C:/config/mutagen.yml" in messages[0]
    wizard.close()


def test_effective_session_preview_warns_when_native_configuration_is_invalid(window, monkeypatch):
    wizard = SessionDialog("sync", window, executable="mutagen")
    monkeypatch.setattr(
        session_dialog_module,
        "load_effective_sync_configuration",
        lambda *_args: SimpleNamespace(
            valid=False,
            source_path="C:/config/mutagen.yml",
            values=(),
            error="invalid source yaml",
        ),
    )
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda *args: warnings.append(args[2]),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda *_args: pytest.fail("invalid preview must not show values"),
    )

    wizard.preview_effective_session_configuration()

    assert warnings == ["invalid source yaml"]
    wizard.close()


def test_settings_save_persists_and_refreshes(window, monkeypatch):
    window.set_page(5)
    saved = []
    refreshes = []
    target = settings_bundle_controller_module.settings_path()
    _, revision = session_actions_controller_module.load_settings_with_revision(target)

    def save(path, value, *, expected_sha256):
        assert path == target
        assert expected_sha256 == revision
        saved.append(value.copy())

    monkeypatch.setattr(settings_bundle_controller_module, "write_settings_if_unchanged", save)
    monkeypatch.setattr(window, "refresh", lambda **kwargs: refreshes.append(kwargs))
    window.interval_input.setValue(9)
    window.metric_interval_input.setCurrentIndex(window.metric_interval_input.findData(5))
    window.adaptive_input.setChecked(False)

    window.save_settings()

    assert saved[-1]["interval"] == 9
    assert saved[-1]["metric_interval"] == 5
    assert saved[-1]["adaptive_poll"] is False
    assert refreshes == [{"force": True}]


def test_invalid_binary_does_not_save_settings(window, monkeypatch):
    window.set_page(5)
    warnings = []
    writes = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[1]))
    monkeypatch.setattr(
        settings_bundle_controller_module, "write_settings_if_unchanged",
        lambda *args, **kwargs: writes.append((args, kwargs)),
    )
    window.binary_edit.setText("missing-mutagen.exe")

    window.save_settings()

    assert warnings == ["Invalid File"]
    assert writes == []


def test_quick_theme_toggle_uses_live_theme_instead_of_saved_draft(window, monkeypatch):
    window.conf["theme"] = "light"
    window.apply_theme("light")
    window.set_page(5)
    window.theme_input.setCurrentIndex(window.theme_input.findData("dark"))
    saved = []
    target = main_window_module.settings_path()
    revision = "reviewed-theme-revision"

    def review(path, conf, *, demo):
        assert path == target
        assert conf is window.conf and demo is window.demo
        return conf.copy(), revision

    def save(path, value, *, expected_sha256):
        assert path == target and expected_sha256 == revision
        saved.append(value.copy())

    monkeypatch.setattr(main_window_module, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(main_window_module, "write_settings_if_unchanged", save)

    window.toggle_theme_quick()

    assert window.property("mutauiResolvedTheme") == "light"
    assert window.theme_input.currentData() == "light"
    assert window.conf["theme"] == "light"
    assert saved[-1]["theme"] == "light"


def test_quick_theme_toggle_flips_displayed_system_theme(window, monkeypatch):
    window.conf["theme"] = "system"
    window.apply_theme("system")
    displayed = window.property("mutauiResolvedTheme")
    saved = []
    target = main_window_module.settings_path()
    revision = "reviewed-theme-revision"

    def review(path, conf, *, demo):
        assert path == target
        assert conf is window.conf and demo is window.demo
        return conf.copy(), revision

    def save(path, value, *, expected_sha256):
        assert path == target and expected_sha256 == revision
        saved.append(value.copy())

    monkeypatch.setattr(main_window_module, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(main_window_module, "write_settings_if_unchanged", save)

    window.toggle_theme_quick()

    expected = "dark" if displayed == "light" else "light"
    assert window.property("mutauiResolvedTheme") == expected
    assert saved[-1]["theme"] == window.property("mutauiResolvedTheme")


def test_quick_theme_toggle_preserves_display_when_save_fails(window, monkeypatch):
    window.conf["theme"] = "light"
    window.apply_theme("light")
    window.set_page(5)
    window.theme_input.setCurrentIndex(window.theme_input.findData("dark"))
    errors = []

    target = main_window_module.settings_path()
    revision = "reviewed-theme-revision"

    def review(path, conf, *, demo):
        assert path == target
        assert conf is window.conf and demo is window.demo
        return conf.copy(), revision

    def fail_write(path, _value, *, expected_sha256):
        assert path == target and expected_sha256 == revision
        raise OSError("disk full")

    monkeypatch.setattr(main_window_module, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(main_window_module, "write_settings_if_unchanged", fail_write)
    monkeypatch.setattr(window, "report_error", errors.append)

    window.toggle_theme_quick()

    assert errors == ["disk full"]
    assert window.property("mutauiResolvedTheme") == "dark"
    assert window.conf["theme"] == "light"


def test_failed_daemon_refresh_retains_last_successful_sessions(window):
    previous = window.snapshot
    previous.daemon = True
    window.demo = False

    window.apply_snapshot(_app_Snapshot(binary=previous.binary, error="daemon stopped"))

    assert window.snapshot.sync == previous.sync
    assert window.snapshot.forward == previous.forward
    assert window.snapshot.sessions_stale is True
    assert "last successful sessions" in window.updated.text().lower()


def test_refresh_ignores_result_from_obsolete_generation(window, monkeypatch):
    callbacks = {}
    window.demo = False
    window.poll_backoff.can_retry = lambda _force: True
    monkeypatch.setattr(
        snapshot_controller_module,
        "MutagenClient",
        lambda binary, **_kwargs: SimpleNamespace(binary=binary),
    )
    monkeypatch.setattr(
        snapshot_controller_module, "read_registration", lambda _binary: ("registered", "")
    )

    def capture_submit(work, on_result, on_error=None, on_done=None):
        callbacks.update(work=work, result=on_result, error=on_error, done=on_done)

    monkeypatch.setattr(window, "submit", capture_submit)
    window.refresh(force=True)
    before = window.snapshot
    window._refresh_generation += 1

    callbacks["result"](_app_Snapshot(binary=window.client.binary, daemon=True))

    assert window.snapshot is before


def test_apply_snapshot_ignores_explicit_stale_generation(window):
    before = window.snapshot
    window._refresh_generation = 4

    window.apply_snapshot(_app_Snapshot(binary="new"), generation=3)

    assert window.snapshot is before


def test_apply_snapshot_marks_offline_and_partial_sessions_without_dropping_known_rows(
    window, monkeypatch
):
    window.demo = False
    monkeypatch.setattr(window.poll_backoff, "remaining", lambda: 4.0)
    previous = window.snapshot
    previous.daemon = True
    previous.sync = [{"identifier": "known-sync"}]
    previous.forward = [{"identifier": "known-forward"}]
    previous.sync_observed_at = datetime.now().astimezone()
    previous.forward_observed_at = datetime.now().astimezone()

    offline = _app_Snapshot(binary=previous.binary)
    window.apply_snapshot(offline)
    assert window.snapshot.sync == previous.sync
    assert window.snapshot.forward == previous.forward
    assert window.snapshot.sessions_stale
    assert "showing last successful sessions" in window.updated.text().lower()

    partial = _app_Snapshot(
        binary=previous.binary,
        daemon=True,
        sessions_stale=True,
        sync=[{"identifier": "fresh-sync"}],
        forward=[],
        error="forward list failed",
    )
    window.apply_snapshot(partial)
    assert window.snapshot.sync == [{"identifier": "fresh-sync"}]
    assert window.snapshot.forward == previous.forward
    assert window.snapshot.forward_observed_at == previous.forward_observed_at
    assert window.snapshot.sessions_stale
    assert "forward list failed" in window.updated.text()


def test_apply_snapshot_refreshes_version_cache_on_expiry(window, monkeypatch):
    window.demo = False
    monkeypatch.setattr(_app_time, "monotonic", lambda: 1000.0)
    window._version_cache = ("0.17.0", 100.0, window.snapshot.binary)
    snapshot = _app_Snapshot(
        binary=window.snapshot.binary,
        daemon=False,
        version="0.18.1",
        registration="unregistered",
    )

    window.apply_snapshot(snapshot)

    assert window._version_cache == ("0.18.1", 1000.0, snapshot.binary)


def test_apply_snapshot_fresh_daemon_updates_status_and_traffic(window, monkeypatch):
    window.demo = False
    monkeypatch.setattr(window.client, "binary", "synthetic-cli")
    window.snapshot.binary = "synthetic-cli"
    alerts = []
    samples = []
    monkeypatch.setattr(window, "check_alerts", lambda snapshot: alerts.append(snapshot))
    observed = []
    monkeypatch.setattr(window.traffic_meter, "update",
        lambda rows, *, now: (observed.append(now) or (12.0, 8.0)))
    monkeypatch.setattr(window.poll_backoff, "observe", lambda alive: samples.append(alive))
    snapshot = _app_Snapshot(
        binary=window.snapshot.binary,
        daemon=True,
        sessions_stale=False,
        version="0.18.1",
        registration="registered",
        sync=[{"identifier": "fresh-sync"}],
        forward=[{"identifier": "fresh-forward"}],
        forward_observed_monotonic=123.0,
    )

    window.apply_snapshot(snapshot)

    assert window.snapshot is snapshot
    assert window.traffic_rates == (12.0, 8.0)
    assert observed == [123.0]
    assert window._traffic_sample_pending
    assert alerts == [snapshot]
    assert samples == [True]
    assert "Daemon online" in window.side_state.text()
    assert "Refreshed" in window.updated.text()


def test_apply_snapshot_requires_running_daemon_for_live_metrics(window):
    window.demo = False
    window.traffic_rates = (12.0, 8.0)
    window._traffic_sample_pending = True

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=False,
            sync_status="fresh",
            forward_status="fresh",
            sync=[],
            forward=[],
        )
    )

    assert window.session_counts == (None, None)
    assert window.traffic_rates == (None, None)
    assert not window._traffic_sample_pending


def test_apply_snapshot_clears_previous_partial_status_notice(window, monkeypatch):
    window.demo = False
    logged = []
    monkeypatch.setattr(window, "add_log", logged.append)

    partial = _app_Snapshot(
        binary=window.snapshot.binary,
        daemon=True,
        sync_status="incomplete",
        sync_error="temporary list failure",
    )
    window.apply_snapshot(partial)
    assert window._last_snapshot_notice == "temporary list failure"
    assert logged == ["temporary list failure"]

    window.apply_snapshot(_app_Snapshot(binary=window.snapshot.binary, daemon=True))

    assert window._last_snapshot_notice == ""
    assert logged == ["temporary list failure"]


def test_apply_snapshot_offline_without_previous_sessions_shows_retry(window, monkeypatch):
    window.demo = False
    monkeypatch.setattr(window.poll_backoff, "remaining", lambda: 4.0)
    snapshot = _app_Snapshot(binary="", daemon=False, sessions_stale=False)

    window.apply_snapshot(snapshot)

    assert "Daemon offline · retrying in 4 s" in window.updated.text()
    assert "Mutagen CLI not found" in window.side_state.text()


def test_history_does_not_repeat_old_forward_rates(window, monkeypatch):
    samples = []
    monkeypatch.setattr(window.history, "add", samples.append)
    window.demo = False
    window.recorder = None
    window.traffic_rates = (120.0, 75.0)
    window._traffic_sample_pending = True
    data = {
        "cpu": 1.0,
        "memory": 2048,
        "processes": 1,
        "read_rate": 0.0,
        "write_rate": 0.0,
        "gui_cpu": 0.0,
        "gui_memory": 4096,
    }

    window.apply_resource_metrics(data)
    window.apply_resource_metrics(data)

    assert (samples[0].forward_out_rate, samples[0].forward_in_rate) == (120.0, 75.0)
    assert samples[1].forward_out_rate is None
    assert samples[1].forward_in_rate is None


def test_stale_session_and_forward_metrics_stay_unknown_until_fresh(window, monkeypatch):
    samples = []
    monkeypatch.setattr(window.history, "add", samples.append)
    ticks = iter((100.0, 101.0, 102.0, 103.0, 104.0, 105.0))
    window.demo = False
    monkeypatch.setattr(window.client, "binary", "synthetic-cli")
    window.snapshot.binary = "synthetic-cli"
    window.recorder = None
    data = {
        "cpu": 1.0,
        "memory": 2048,
        "processes": 1,
        "read_rate": 0.0,
        "write_rate": 0.0,
        "gui_cpu": 0.0,
        "gui_memory": 4096,
    }

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            sync=[],
            forward=[],
        )
    )
    assert window.session_counts == (0, 0)
    assert window.traffic_rates == (0.0, 0.0)

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="unavailable",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            forward=[],
        )
    )
    assert window.snapshot.sync_status == "stale"
    assert window.session_counts == (None, None)
    window.apply_resource_metrics(data)
    assert (samples[-1].active_sessions, samples[-1].problem_sessions) == (None, None)

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="incomplete",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            sync=[{"identifier": "partial"}],
            forward=[],
        )
    )
    assert window.session_counts == (None, None)
    window.apply_resource_metrics(data)
    assert (samples[-1].active_sessions, samples[-1].problem_sessions) == (None, None)

    row = {"identifier": "f", "totalOutboundData": 1000, "totalInboundData": 500}
    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            sync=[],
            forward=[row],
        )
    )
    assert window._traffic_sample_pending

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="unavailable",
            sync=[],
        )
    )
    assert not window._traffic_sample_pending
    assert window.traffic_rates == (None, None)
    window.apply_resource_metrics(data)
    assert (samples[-1].forward_out_rate, samples[-1].forward_in_rate) == (None, None)
    assert "—" in window.monitor_labels["traffic"].text()

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="incomplete",
            sync=[],
            forward=[row],
        )
    )
    assert not window._traffic_sample_pending
    assert window.traffic_rates == (None, None)
    window.apply_resource_metrics(data)
    assert (samples[-1].forward_out_rate, samples[-1].forward_in_rate) == (None, None)

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            sync=[],
            forward=[row],
        )
    )
    assert window.traffic_rates == (None, None)
    window.apply_resource_metrics(data)
    assert (samples[-1].forward_out_rate, samples[-1].forward_in_rate) == (None, None)

    window.apply_snapshot(
        _app_Snapshot(
            binary=window.snapshot.binary,
            daemon=True,
            sync_status="fresh",
            forward_status="fresh",
            forward_observed_monotonic=next(ticks),
            sync=[],
            forward=[{**row, "totalOutboundData": 1100, "totalInboundData": 550}],
        )
    )
    assert all(rate is not None and rate > 0 for rate in window.traffic_rates), (
        window.traffic_rates,
        window.traffic_meter.previous,
        window.snapshot.forward_status,
    )
    window.apply_resource_metrics(data)
    assert all(
        rate is not None and rate > 0
        for rate in (samples[-1].forward_out_rate, samples[-1].forward_in_rate)
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Actions are disabled in demo mode."),
        ("cs", "V demo režimu jsou akce vypnuté."),
    ],
)
def test_demo_bulk_action_explains_disabled_state_without_submitting(
    window, monkeypatch, language, expected
):
    calls = []
    messages = []
    window.apply_ui_language(language)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: calls.append("prompt"))
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: calls.append("submit"))

    window.bulk_action("sync", "pause")

    assert messages == [expected]
    assert calls == []


def test_bulk_action_with_no_eligible_sessions_reports_empty_selection(window, monkeypatch):
    messages = []
    submissions = []
    window.demo = False
    window.snapshot.sync = [{"identifier": "paused-sync", "paused": True}]
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[1]))
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.bulk_action("sync", "flush", "all")

    assert messages == ["No Sessions"]
    assert submissions == []


def test_bulk_action_deduplicates_ids_and_honors_cancel(window, monkeypatch):
    prompts = []
    submissions = []
    window.demo = False
    window.client.binary = "synthetic-bulk-cli"
    window.snapshot.binary = "synthetic-bulk-cli"
    window.snapshot.sync = [
        {"identifier": "sync-1", "paused": False},
        {"identifier": "sync-1", "paused": False},
        {"identifier": "", "paused": False},
    ]
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.bulk_action("sync", "pause", "all")

    assert "Sessions affected: 1" in prompts[0]
    assert submissions == []


def test_terminate_requires_typed_second_confirmation(window, monkeypatch):
    window.demo = False
    window.client.binary = "synthetic-bulk-cli"
    window.snapshot.binary = "synthetic-bulk-cli"
    window.snapshot.sync = [{"identifier": "sync-1", "paused": False}]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(_app_QInputDialog, "getText", lambda *args: ("terminate", True))
    submissions = []
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.bulk_action("sync", "terminate", "all")

    assert submissions == []
    assert window.pending_action is False


def test_bulk_pause_submits_only_explicit_unique_ids(window, monkeypatch):
    calls = []
    window.demo = False
    window.client.binary = "synthetic-bulk-cli"
    window.snapshot.binary = "synthetic-bulk-cli"
    window.snapshot.sync = [
        {"identifier": "sync-1", "paused": False},
        {"identifier": "sync-1", "paused": False},
    ]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)

    class FakeClient:
        def __init__(self, binary, *, action_planner=None):
            self.binary = binary

        def execute_many(self, kind, action, ids, **kwargs):
            calls.append((kind, action, ids, kwargs))
            return "accepted"

    monkeypatch.setattr(session_actions_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window, "refresh", lambda **kwargs: calls.append(("refresh", kwargs)))

    def run_worker(func, on_result, on_error=None, on_done=None):
        result = func()
        on_result(result)
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", run_worker)
    window.bulk_action("sync", "pause", "all")

    assert calls[0][:3] == ("sync", "pause", ["sync-1"])
    assert calls[0][3]["operator_consent"] is True
    assert calls[0][3]["expected_preflight_fingerprint"] == (
        _app_session_preflight_fingerprint([window.snapshot.sync[0]])
    )
    assert calls[-1] == ("refresh", {"force": True})
    assert window.pending_action is False


def test_single_mutation_shows_exact_plan_before_execution(window, monkeypatch):
    window.demo = False
    native_row = {
        "identifier": "sync-exact-7",
        "configuration": {"mode": "two-way-safe"},
        "status": 6,
        "files": 17,
    }
    window.snapshot.sync = [native_row]
    prompts = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.No,
    )
    submissions = []
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.run_command("sync", "pause", target="sync-exact-7")

    assert "Pause one synchronization session · R1" in prompts[0]
    assert "Exact session identifier: sync-exact-7" in prompts[0]
    assert "mutagen sync pause sync-exact-7" in prompts[0]
    assert submissions == []
    assert window.pending_action is False


def test_run_command_is_a_noop_in_demo(window, monkeypatch):
    prompts = []
    submissions = []
    window.demo = True
    monkeypatch.setattr(QMessageBox, "question", lambda *args: prompts.append(args))
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.run_command("sync", "pause", target="sync-exact")

    assert prompts == []
    assert submissions == []


def test_run_command_requires_exact_session_in_current_snapshot(window, monkeypatch):
    messages = []
    submissions = []
    window.demo = False
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[1]))
    monkeypatch.setattr(window, "submit", lambda *args, **kwargs: submissions.append(args))

    window.run_command("sync", "pause", target="missing-exact-id")

    assert messages == ["Refresh Required"]
    assert submissions == []


def test_run_command_rejects_actions_without_a_risk_policy(window, monkeypatch):
    errors = []
    window.demo = False
    window.snapshot.sync = [{"identifier": "sync-known"}]
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)

    window.run_command("sync", "unregistered-action", target="sync-known")

    assert errors == ["This session action has no registered risk policy."]


@pytest.mark.parametrize("scenario", ["prepare_error", "preview_cancel", "typed_cancel"])
def test_daemon_stop_requires_successful_preview_and_typed_confirmation(
    window, monkeypatch, scenario
):
    errors = []
    cancellations = []
    submissions = []
    window.demo = False
    plan = SimpleNamespace(
        plan_id="daemon-stop-plan",
        description="Stop the Mutagen daemon",
        risk="R2",
        argv=("daemon", "stop"),
        requires_typed_confirmation=scenario == "typed_cancel",
        typed_confirmation="STOP",
    )

    class FakeClient:
        def __init__(self, _binary, *, action_planner):
            self.action_planner = action_planner

        def preflight_daemon_request(self, _action):
            if scenario == "prepare_error":
                raise ValueError("daemon plan unavailable")
            return _daemon_preflight_request(_action)

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window.action_planner, "prepare", lambda _request: plan)
    monkeypatch.setattr(window.action_planner, "cancel", cancellations.append)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: (
            QMessageBox.StandardButton.Yes
            if scenario == "typed_cancel"
            else QMessageBox.StandardButton.No
        ),
    )
    monkeypatch.setattr(_app_QInputDialog, "getText", lambda *_args: ("STOP", False))

    def preflight_only(work, result, error, done):
        submissions.append(work)
        try:
            result(work())
        except Exception as exc:
            error(str(exc))
        finally:
            done()

    monkeypatch.setattr(window, "submit", preflight_only)

    window.run_command("daemon", "stop")

    assert len(submissions) == 1
    if scenario == "prepare_error":
        assert errors == ["daemon plan unavailable"]
        assert cancellations == []
    else:
        assert errors == []
        assert cancellations == ["daemon-stop-plan"]


@pytest.mark.parametrize(
    "action,requires_typed_confirmation,typed_confirmation",
    [("start", False, None), ("stop", True, "STOP")],
)
def test_daemon_actions_use_preview_and_required_confirmation(
    window, monkeypatch, action, requires_typed_confirmation, typed_confirmation
):
    calls = []
    previews = []
    window.demo = False
    plan = SimpleNamespace(
        plan_id="daemon-start-plan",
        description=f"{action.title()} the Mutagen daemon",
        risk="R1" if action == "start" else "R2",
        argv=("daemon", action),
        requires_typed_confirmation=requires_typed_confirmation,
        typed_confirmation=typed_confirmation,
    )

    class FakeClient:
        last_created_session = None

        def __init__(self, _binary, *, action_planner):
            pass

        def preflight_daemon_request(self, action):
            calls.append(("prepare", action))
            return _daemon_preflight_request(action)

        def consent_action_plan(self, candidate, **kwargs):
            calls.append(("consent", kwargs))
            return candidate

        def execute(self, kind, action, target, options, **kwargs):
            calls.append(("execute", kind, action, target, options, kwargs))
            return "daemon started"

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window.action_planner, "prepare", lambda _request: plan)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: previews.append(_args[2]) or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda *_args: (
            ("STOP", True)
            if action == "stop"
            else pytest.fail("R1 daemon start must not request typed confirmation")
        ),
    )
    monkeypatch.setattr(window, "refresh", lambda **_kwargs: None)

    def submit(func, on_result, on_error=None, on_done=None):
        on_result(func())
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", submit)
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)
    window.run_command("daemon", action)

    assert f"mutagen daemon {action}" in previews[0]
    assert calls[0] == ("prepare", action)
    assert calls[1] == (
        "consent",
        {"consent": True, "typed_confirmation": typed_confirmation},
    )
    assert calls[2][1:3] == ("daemon", action)


@pytest.mark.parametrize("registration_approved", [False, True])
def test_create_obeys_daemon_registration_confirmation(window, monkeypatch, registration_approved):
    calls = []
    prompts = []
    cancellations = []
    answers = iter(
        [
            QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Yes
            if registration_approved
            else QMessageBox.StandardButton.No,
        ]
    )
    window.demo = False
    create_plan = SimpleNamespace(
        plan_id="sync-create-plan",
        description="Create one sync",
        risk="R1",
        argv=("sync", "create", "/alpha", "/beta"),
        backup_required=False,
        requires_typed_confirmation=False,
        typed_confirmation=None,
    )
    register_plan = SimpleNamespace(
        plan_id="daemon-register-plan",
        description="Register daemon",
        risk="R1",
        argv=("daemon", "register"),
    )

    class FakeClient:
        last_created_session = None

        def __init__(self, _binary, *, action_planner):
            pass

        def preflight_create_request(self, _kind, _options, *, backup_choice=None):
            return _app_MutagenClient("").preflight_create_request(
                _kind, _options, backup_choice=backup_choice
            )

        def preflight_daemon_request(self, action):
            assert action == "register"
            return _daemon_preflight_request(action)

        def consent_action_plan(self, plan, **kwargs):
            calls.append(("consent", plan.plan_id, kwargs))
            return plan

        def execute(self, kind, action, *_args, **_kwargs):
            calls.append(("execute", kind, action))
            return f"{kind} {action} completed"

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(
        window.action_planner,
        "prepare",
        lambda request: register_plan if request.action == "daemon_register" else create_plan,
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: prompts.append(_args[2]) or next(answers),
    )
    monkeypatch.setattr(window.action_planner, "cancel", cancellations.append)

    def submit(func, on_result, _on_error=None, on_done=None):
        result = func()
        on_result(result)
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", submit)
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)

    window.run_command("sync", "create", options=["/alpha", "/beta"], register_before=True)

    assert len(prompts) == 2
    assert "Registration affects every unpaused Mutagen session" in prompts[1]
    create_consent = (
        (
            "consent",
            "sync-create-plan",
            {"consent": True, "typed_confirmation": None, "backup_choice": None},
        ),
    )
    if registration_approved:
        assert calls[:1] == list(create_consent)
        assert calls[1] == (
            "consent",
            "daemon-register-plan",
            {"consent": True},
        )
        assert calls[2:] == [
            ("execute", "daemon", "register"),
            ("execute", "sync", "create"),
        ]
        assert cancellations == []
    else:
        assert calls == list(create_consent)
        assert cancellations == ["daemon-register-plan", "sync-create-plan"]


def test_create_session_demo_mode_never_opens_the_wizard(window, monkeypatch):
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(
        command_controller_module,
        "SessionDialog",
        lambda *_args, **_kwargs: pytest.fail("demo opened a wizard"),
    )

    window.create_session("sync")

    assert messages == ["Actions are disabled in demo mode."]


def test_create_session_missing_cli_routes_to_settings(window, monkeypatch):
    window.demo = False
    window.client.binary = ""
    warnings = []
    pages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(window, "set_page", pages.append)

    window.create_session("sync")

    executable_label = "mutagen.exe" if os.name == "nt" else "Mutagen CLI"
    assert warnings == [f"First, configure {executable_label} in Settings."]
    assert pages == [5]


def test_create_session_warns_and_ignores_invalid_saved_profiles(window, monkeypatch):
    window.demo = False
    window.client.binary = "mutagen"
    warnings = []
    captured = []
    monkeypatch.setattr(
        command_controller_module,
        "load_profile_store",
        lambda _path: SimpleNamespace(valid=False, profiles=(), warnings=("invalid JSON",)),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    class Wizard:
        def __init__(self, _kind, _parent, **kwargs):
            captured.append(kwargs["saved_profiles"])

        def exec(self):
            return _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(command_controller_module, "SessionDialog", Wizard)

    window.create_session("sync")

    assert "Local profiles were left unchanged" in warnings[0]
    assert captured == [()]


@pytest.mark.parametrize("accepted", [False, True])
def test_create_session_runs_only_an_accepted_validated_wizard(window, monkeypatch, accepted):
    window.demo = False
    window.client.binary = "mutagen"
    captured = {}
    calls = []
    monkeypatch.setattr(
        command_controller_module,
        "load_profile_store",
        lambda _path: SimpleNamespace(valid=True, profiles=()),
    )

    class Wizard:
        backup_choice = "verified-backup"

        def __init__(self, kind, _parent, **kwargs):
            captured.update(kind=kind, **kwargs)

        def exec(self):
            return (
                _app_QDialog.DialogCode.Accepted if accepted else _app_QDialog.DialogCode.Rejected
            )

        def arguments(self):
            return ["--name=reviewed"]

    monkeypatch.setattr(command_controller_module, "SessionDialog", Wizard)
    monkeypatch.setattr(window, "run_command", lambda *args, **kwargs: calls.append((args, kwargs)))

    window.create_session("sync")

    assert captured["kind"] == "sync"
    assert captured["saved_profiles"] == ()
    assert captured["settings_file"] == command_controller_module.settings_path()
    assert len(calls) == int(accepted)
    if accepted:
        assert calls == [
            (
                ("sync", "create"),
                {"options": ["--name=reviewed"], "backup_choice": "verified-backup"},
            )
        ]


def test_single_mutation_passes_confirmed_snapshot_to_planned_client(window, monkeypatch):
    window.demo = False
    native_row = {
        "identifier": "sync-exact-8",
        "configuration": {"mode": "two-way-safe"},
        "status": 6,
        "files": 17,
    }
    window.snapshot.sync = [native_row]
    calls = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)

    class FakeClient:
        def __init__(self, _binary, *, action_planner=None):
            assert action_planner is window.action_planner

        def execute(self, *args, **kwargs):
            calls.append((args, kwargs))
            return "accepted"

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)

    def run_worker(func, on_result, on_error=None, on_done=None):
        on_result(func())
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", run_worker)
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)

    window.run_command("sync", "pause", target="sync-exact-8")

    assert calls[0][0] == ("sync", "pause", "sync-exact-8", None)
    assert calls[0][1]["operator_consent"] is True
    assert calls[0][1]["expected_preflight_fingerprint"] == (
        _app_session_preflight_fingerprint([native_row])
    )
    assert window.pending_action is False


@pytest.mark.parametrize(
    ("kind", "requested", "native"),
    [
        ("forward", "tcp4:localhost:80", {"protocol": 0, "endpoint": "tcp4:localhost:80"}),
        ("forward", "tcp6:[::1]:80", {"protocol": 0, "endpoint": "tcp6:[::1]:80"}),
        ("forward", r"npipe:\\.\pipe\audit", {"protocol": 0, "endpoint": r"npipe:\\.\pipe\audit"}),
        (
            "sync",
            "docker://container/beta@two",
            {"protocol": 11, "host": "container", "path": "/beta@two"},
        ),
        (
            "sync",
            r"docker://container/C:\beta",
            {"protocol": 11, "host": "container", "path": r"C:\beta"},
        ),
        ("forward", "unix:socket.sock", None),
        ("sync", "~/beta", None),
    ],
)
def test_create_controller_verifies_endpoint_and_saves_provenance(
    window, tmp_path, monkeypatch, kind, requested, native
):
    from mutaui.adapters.mutagen_client import MutagenClient
    from mutaui.services.session_provenance import SessionProvenanceStore

    window.demo = False
    window.pending_action = False
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    if requested == "unix:socket.sock":
        native = {"protocol": 0, "endpoint": f"unix:{os.path.abspath('socket.sock')}"}
    elif requested == "~/beta":
        native = {"protocol": 0, "path": str(tmp_path / "beta")}
    other = "tcp:localhost:81" if kind == "forward" else str(tmp_path / "other")
    other_native = (
        {"protocol": 0, "endpoint": other} if kind == "forward" else {"protocol": 0, "path": other}
    )
    first, second = ("source", "destination") if kind == "forward" else ("alpha", "beta")
    identifier = f"{kind}-created-exact"
    created = {"identifier": identifier, first: native, second: other_native}
    commands = []

    class BoundaryClient(MutagenClient):
        def __init__(self, _binary, *, action_planner=None):
            super().__init__("", action_planner=action_planner)
            self.batches = iter(([], [created]))

        def list_sessions(self, _kind):
            return next(self.batches)

        def command(self, arguments, *, timeout):
            commands.append((arguments, timeout))
            return "created"

    monkeypatch.setattr(command_controller_module, "MutagenClient", BoundaryClient)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)
    monkeypatch.setattr(window, "report_error", lambda message: pytest.fail(message))
    monkeypatch.setattr(
        window,
        "submit",
        lambda work, success, _error, done: (success(work()), done()),
    )
    window.session_provenance = SessionProvenanceStore(tmp_path / "provenance.json")
    options = [requested, other]

    window.run_command(kind, "create", options=options)

    assert commands == [([kind, "create", *options], 120)]
    saved = window.session_provenance.get(identifier)
    assert saved is not None
    assert saved.create_arguments == (kind, "create", *options)
    assert not window.pending_action


def test_create_action_uses_action_plan_and_explicit_preview(window, monkeypatch):
    from types import SimpleNamespace

    window.demo = False
    options = ["--name=reviewed", "--mode=two-way-safe", "/alpha", "/beta"]
    plan = SimpleNamespace(
        plan_id="create-plan",
        description="Create one synchronization session",
        risk="R2",
        argv=("sync", "create", *options),
        backup_required=False,
        requires_typed_confirmation=False,
        typed_confirmation=None,
    )
    prompts = []
    calls = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Yes,
    )

    class FakeClient:
        def __init__(self, _binary, *, action_planner=None):
            assert action_planner is window.action_planner

        def preflight_create_request(self, kind, actual_options, *, backup_choice):
            assert kind == "sync"
            assert actual_options == options
            assert backup_choice is None
            return _app_MutagenClient("").preflight_create_request(
                kind, actual_options, backup_choice=backup_choice
            )

        def consent_action_plan(self, actual_plan, **kwargs):
            assert actual_plan is plan
            assert kwargs == {
                "consent": True,
                "typed_confirmation": None,
                "backup_choice": None,
            }
            return plan

        def execute(self, *args, **kwargs):
            calls.append((args, kwargs))
            return "created"

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window.action_planner, "prepare", lambda _request: plan)

    def run_worker(func, on_result, on_error=None, on_done=None):
        on_result(func())
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", run_worker)
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)

    window.run_command("sync", "create", options=options)

    assert "Create one synchronization session · R2" in prompts[0]
    assert "mutagen sync create " + " ".join(options) in prompts[0]
    assert calls[0][0] == ("sync", "create", "", options)
    assert calls[0][1]["operator_consent"] is True
    assert calls[0][1]["action_plan"] is plan
    assert window.pending_action is False


def test_replica_create_shows_risk_and_typed_phrase_in_same_prompt(window, monkeypatch):
    from types import SimpleNamespace

    window.demo = False
    backup_choice = "operator-confirmed-recoverable-beta-backup"
    expected = "APPLY create:exact-hash"
    options = ["--mode=one-way-replica", "/alpha", "/beta"]
    plan = SimpleNamespace(
        plan_id="replica-plan",
        description="Create a potentially destructive replica session",
        risk="R3",
        argv=("sync", "create", *options),
        backup_required=True,
        requires_typed_confirmation=True,
        typed_confirmation=expected,
    )
    prompts = []
    typed_prompts = []
    consents = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda *args: typed_prompts.append(args[2]) or (expected, True),
    )

    class FakeClient:
        def __init__(self, _binary, *, action_planner=None):
            pass

        def preflight_create_request(self, _kind, _options, *, backup_choice):
            assert backup_choice == backup_choice_value
            return _app_MutagenClient("").preflight_create_request(
                _kind, _options, backup_choice=backup_choice
            )

        def consent_action_plan(self, _plan, **kwargs):
            consents.append(kwargs)
            return plan

        def execute(self, *_args, **_kwargs):
            return "created"

    backup_choice_value = backup_choice
    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window.action_planner, "prepare", lambda _request: plan)
    monkeypatch.setattr(
        window,
        "submit",
        lambda func, on_result, _on_error=None, on_done=None: (
            on_result(func()),
            on_done() if on_done else None,
        ),
    )
    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)

    window.run_command("sync", "create", options=options, backup_choice=backup_choice)

    assert not prompts
    assert "R3" in typed_prompts[0]
    assert expected in typed_prompts[0]
    assert consents == [
        {
            "consent": True,
            "typed_confirmation": expected,
            "backup_choice": backup_choice,
        }
    ]


@pytest.mark.parametrize(
    ("typed_text", "accepted"),
    [("", False), ("APPLY wrong-id", True)],
)
def test_replica_create_cancellation_never_executes(window, monkeypatch, typed_text, accepted):
    from types import SimpleNamespace

    window.demo = False
    options = ["--mode=one-way-replica", "/alpha", "/beta"]
    plan = SimpleNamespace(
        plan_id="replica-cancel-plan",
        description="Create a destructive replica session",
        risk="R3",
        argv=("sync", "create", *options),
        backup_required=True,
        requires_typed_confirmation=True,
        typed_confirmation="APPLY create:exact-hash",
    )
    executions = []
    cancelled_plans = []
    monkeypatch.setattr(window.action_planner, "cancel", cancelled_plans.append)

    class FakeClient:
        def __init__(self, _binary, *, action_planner=None):
            pass

        def preflight_create_request(self, _kind, _options, *, backup_choice):
            assert backup_choice == "verified-backup"
            return _app_MutagenClient("").preflight_create_request(
                _kind, _options, backup_choice=backup_choice
            )

        def consent_action_plan(self, *_args, **_kwargs):
            raise AssertionError("cancelled replica plan must not be consented")

        def execute(self, *_args, **_kwargs):
            executions.append(True)

    monkeypatch.setattr(command_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(window.action_planner, "prepare", lambda _request: plan)
    typed_prompts = []
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda *_args: typed_prompts.append(True) or (typed_text, accepted),
    )
    submissions = []

    def preflight_only(work, result, error, done):
        submissions.append(work)
        result(work())
        done()

    monkeypatch.setattr(window, "submit", preflight_only)

    window.run_command("sync", "create", options=options, backup_choice="verified-backup")

    assert executions == []
    assert len(submissions) == 1
    assert cancelled_plans == [plan.plan_id]
    assert not window.pending_action
    assert typed_prompts == [True]


@pytest.mark.parametrize(
    ("paused", "registration", "answer", "expected_call"),
    [
        (False, "unregistered", QMessageBox.StandardButton.Yes, ("daemon", "register", {})),
        (
            False,
            "registered",
            QMessageBox.StandardButton.Yes,
            ("sync", "pause", {"target": "sync-1"}),
        ),
        (
            True,
            "unregistered",
            QMessageBox.StandardButton.Yes,
            ("sync", "resume", {"target": "sync-1", "register_before": True}),
        ),
        (
            True,
            "registered",
            None,
            ("sync", "resume", {"target": "sync-1", "register_before": False}),
        ),
    ],
)
def test_sync_startup_actions_respect_pause_and_registration(
    window, monkeypatch, paused, registration, answer, expected_call
):
    calls = []
    window.demo = False
    window.client.binary = "mutagen.exe"
    window.snapshot.registration = registration
    window.snapshot.binary = window.client.binary
    session = {"identifier": "sync-1", "paused": paused}
    monkeypatch.setattr(window, "_reviewed_session", lambda *_args: session)
    monkeypatch.setattr(window, "_session_review_changed", lambda: None)
    monkeypatch.setattr(window, "selected_session", lambda _kind: session)
    monkeypatch.setattr(
        window, "run_command", lambda *args, **kwargs: calls.append((args[0], args[1], kwargs))
    )
    if answer is not None:
        monkeypatch.setattr(QMessageBox, "question", lambda *args: answer)

    window.toggle_sync_startup()

    assert calls == [expected_call]


def test_logs_are_recorded_cleared_and_exported(window, monkeypatch, tmp_path):
    target = tmp_path / "history.txt"
    window.add_log("ERROR transfer failed\r\n")
    assert "ERROR transfer failed" in window.logs[-1]
    assert "\r" not in window.logs[-1]

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), "Text (*.txt)"))
    window.export_logs()
    assert "ERROR transfer failed" in target.read_text(encoding="utf-8")


def test_live_event_log_preserves_manual_scroll_and_text_selection(window):
    view = window.log_view
    view.resize(480, 100)
    view.setPlainText("\n".join(f"event {index}" for index in range(80)))
    view.show()
    QApplication.processEvents()
    scrollbar = view.verticalScrollBar()
    scrollbar.setValue(0)
    cursor = view.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)

    window.add_log("new event")

    assert scrollbar.value() == 0
    assert view.textCursor().selectedText() == "event"


def test_full_snapshot_export_requires_privacy_confirmation(window, monkeypatch, tmp_path):
    target = tmp_path / "snapshot.json"
    events = []

    def choose_save_path(*_args):
        events.append("save_dialog")
        return str(target), "JSON (*.json)"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_save_path)
    monkeypatch.setattr(diagnostics_controller_module, "active_language", lambda: "cs")
    confirmations = []

    def decline_confirmation(dialog):
        events.append("consent")
        confirmations.append(dialog.text())
        assert dialog.button(QMessageBox.StandardButton.Yes).text() == "Ano"
        assert dialog.button(QMessageBox.StandardButton.No).text() == "Ne"
        assert dialog.defaultButton() is dialog.button(QMessageBox.StandardButton.No)
        assert dialog.escapeButton() is dialog.button(QMessageBox.StandardButton.No)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "exec", decline_confirmation)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: pytest.fail("Use localized consent dialog")
    )

    window.export_snapshot()

    assert events == ["consent"]
    assert not target.exists()
    # Native macOS alerts can omit windowTitle(); the disclosure copy is the contract.
    assert confirmations == [
        "Tento úplný snímek může obsahovat místní cesty, SSH hostitele, uživatelská jména a názvy relací. Uložte jej nebo sdílejte pouze s důvěryhodnými osobami. Pokračovat?"
    ]

    def accept_confirmation(*_args):
        events.append("consent")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "exec", accept_confirmation)
    window.export_snapshot()
    assert events == ["consent", "consent", "save_dialog"]
    assert "sync" in target.read_text(encoding="utf-8")

    window.clear_logs()
    assert not window.logs
    assert not window.log_view.toPlainText()


@pytest.mark.parametrize(
    ("stage", "expected_error", "expected_version"),
    [
        (
            "missing_binary",
            "mutagen.exe is not configured. Open Settings."
            if os.name == "nt"
            else "Mutagen CLI is not configured. Open Settings.",
            "",
        ),
        ("sync_error", "Sync: sync unavailable", "3.2.1"),
        ("forward_error", "Forwarding: forward unavailable", "3.2.1"),
        ("cached_version", "", "cached 3.2.1"),
        ("version_error", "", "cached 3.2.1"),
    ],
)
def test_refresh_builds_snapshot_for_cli_failures_and_version_cache(
    window, monkeypatch, stage, expected_error, expected_version
):
    from mutaui.adapters.mutagen_client import validate_session_rows

    class FakeClient:
        def __init__(self, binary, **_kwargs):
            self.binary = binary

        def list_sessions_checked(self, kind):
            if stage == "sync_error" and kind == "sync":
                raise _app_MutagenError("sync unavailable")
            if stage == "forward_error" and kind == "forward":
                raise _app_MutagenError("forward unavailable")
            return validate_session_rows([{"identifier": kind}])

        def get_version(self):
            if stage == "version_error":
                raise _app_MutagenError("version unavailable")
            return "3.2.1\nextra"

    binary = "" if stage == "missing_binary" else "mutagen.exe"
    cache_time = _app_time.monotonic()
    if stage == "version_error":
        cache_time -= 601
    cached_version = "cached 3.2.1" if stage in {"cached_version", "version_error"} else ""
    cache_binary = binary if cached_version else ""
    window.demo = False
    window.client = SimpleNamespace(binary=binary)
    window._version_cache = (cached_version, cache_time, cache_binary)
    monkeypatch.setattr(snapshot_controller_module, "MutagenClient", FakeClient)
    monkeypatch.setattr(
        snapshot_controller_module, "read_registration", lambda _binary: ("registered", "status")
    )
    captured = []

    def run_worker(func, on_result, on_error=None, on_done=None):
        captured.append(func())
        if on_done:
            on_done()

    monkeypatch.setattr(window, "submit", run_worker)
    window.refresh(force=True)

    snapshot = captured[0]
    assert snapshot.error == expected_error
    assert snapshot.version == expected_version
    assert window.pending_poll is False
    if stage == "forward_error":
        assert snapshot.daemon is True
        assert snapshot.sync == [{"identifier": "sync"}]
    if stage == "sync_error":
        assert snapshot.daemon is True
        assert snapshot.forward == [{"identifier": "forward"}]


def test_settings_recovery_warning_does_not_claim_safe_defaults(window, monkeypatch):
    monkeypatch.setattr(preferences_module, "active_language", lambda: "en")

    recovered = _app_settings_warning_message(
        ("Settings restored from the last valid settings backup.",)
    )
    invalid = _app_settings_warning_message(("Settings file is unreadable; safe defaults loaded.",))

    assert recovered == "Settings were restored from the last valid backup. Review Settings."
    assert "Safe defaults are active" in invalid


def test_settings_recovery_warning_is_czech_when_czech_is_active(window, monkeypatch):
    monkeypatch.setattr(formatters_module, "active_language", lambda: "cs")

    warning = _app_settings_warning_message(
        ("Settings restored from the last valid settings backup.",)
    )

    assert warning == "Nastavení byla obnovena z poslední platné zálohy. Zkontrolujte Nastavení."


def test_mainwindow_warns_about_corrupt_settings_on_startup(tmp_path, monkeypatch, qapp):
    from mutaui.adapters.settings import DEFAULT_SETTINGS, write_settings

    monkeypatch.setattr(_app_QTimer, "singleShot", lambda *_args: None)
    path = tmp_path / "settings.json"
    write_settings(path, {**DEFAULT_SETTINGS, "theme": "dark"})
    path.write_bytes(b"{")
    monkeypatch.setattr(formatters_module, "settings_path", lambda: path)

    recovered_window = app_module.MainWindow(demo=True)
    try:
        message = recovered_window.statusBar().currentMessage()
        assert "without a backup" in message.lower()
        assert "safe defaults are active" in message.lower()
        assert path.read_bytes() == b"{"
    finally:
        recovered_window.timer.stop()
        recovered_window.metric_timer.stop()
        recovered_window.tail_timer.stop()
        recovered_window._allow_exit = True
        recovered_window.close()
        recovered_window.history.close()
        _app_QThreadPool.globalInstance().waitForDone(5000)
        qapp.processEvents()
        recovered_window.deleteLater()
        qapp.processEvents()


def test_slow_refresh_coalesces_periodic_and_forced_requests(window, monkeypatch):
    submissions = []
    applied = []
    window.demo = False
    window.client = SimpleNamespace(binary="mutagen.exe")
    window.pending_action = False
    window.pending_poll = False
    window._refresh_again = False
    window._version_cache = ("3.2.1", _app_time.monotonic(), "mutagen.exe")
    window.poll_backoff.can_retry = lambda force=False: True
    monkeypatch.setattr(
        window,
        "submit",
        lambda work, on_result, on_error=None, on_done=None: submissions.append(
            (work, on_result, on_error, on_done)
        ),
    )
    monkeypatch.setattr(
        window, "apply_snapshot", lambda snapshot, **_kwargs: applied.append(snapshot)
    )

    window.refresh()
    window.refresh()
    window.refresh(force=True)
    window.refresh(force=True)

    assert len(submissions) == 1
    assert window.pending_poll is True
    assert window._refresh_again is True

    stale_snapshot = object()
    submissions[0][1](stale_snapshot)
    assert applied == []

    submissions[0][3]()

    assert len(submissions) == 2
    assert window.pending_poll is True
    assert window._refresh_again is False

    current_snapshot = object()
    submissions[1][1](current_snapshot)
    assert applied == [current_snapshot]


def test_blocked_cli_refresh_never_overlaps_and_forces_one_retry(window, monkeypatch):
    from mutaui.adapters.mutagen_client import validate_session_rows

    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    calls = []
    active_calls = 0
    peak_calls = 0

    class SlowClient:
        def __init__(self, binary, **_kwargs):
            self.binary = binary

        def list_sessions_checked(self, kind):
            nonlocal active_calls, peak_calls
            with lock:
                calls.append(kind)
                active_calls += 1
                peak_calls = max(peak_calls, active_calls)
                first_call = len(calls) == 1
            if first_call:
                started.set()
                release.wait(timeout=5)
            with lock:
                active_calls -= 1
            return validate_session_rows([])

        def get_version(self):
            return "3.2.1"

    window.demo = False
    window.client = SimpleNamespace(binary="mutagen.exe")
    window._version_cache = ("3.2.1", _app_time.monotonic(), "mutagen.exe")
    window.poll_backoff.can_retry = lambda force=False: True
    monkeypatch.setattr(snapshot_controller_module, "MutagenClient", SlowClient)
    monkeypatch.setattr(
        snapshot_controller_module, "read_registration", lambda _binary: ("registered", "status")
    )

    window.refresh()
    assert started.wait(timeout=2)
    window.refresh()
    window.refresh(force=True)
    window.refresh(force=True)

    assert calls == ["sync"]
    assert peak_calls == 1

    release.set()
    deadline = _app_time.monotonic() + 5
    while window.pending_poll and _app_time.monotonic() < deadline:
        QApplication.processEvents()
        _app_time.sleep(0.005)
    QApplication.processEvents()

    assert window.pending_poll is False
    assert calls == ["sync", "forward", "sync", "forward"]
    assert peak_calls == 1


def test_close_event_keeps_window_open_during_command(qapp, monkeypatch):
    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    event = SimpleNamespace(
        ignored=False, accepted=False, ignore=lambda: setattr(event, "ignored", True)
    )
    fake_window = SimpleNamespace(
        pending_action=True, _allow_exit=True, _refresh_cancel_event=threading.Event()
    )

    app_module.MainWindow.closeEvent(fake_window, event)

    assert event.ignored
    assert not event.accepted
    assert not fake_window._refresh_cancel_event.is_set()
    assert messages == ["Wait for the current command to finish first."]


def test_close_event_hides_to_tray_when_enabled(qapp, monkeypatch):
    hidden = []
    monkeypatch.setattr(_app_QSystemTrayIcon, "isSystemTrayAvailable", lambda: True)
    event = SimpleNamespace(ignored=False, ignore=lambda: setattr(event, "ignored", True))
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        conf={"tray": True},
        _allow_exit=False,
        tray=SimpleNamespace(isVisible=lambda: True),
        _refresh_cancel_event=threading.Event(),
        hide=lambda: hidden.append(True),
    )

    app_module.MainWindow.closeEvent(fake_window, event)

    assert hidden == [True]
    assert event.ignored
    assert not fake_window._refresh_cancel_event.is_set()


def test_demo_close_event_closes_instead_of_hiding_to_tray(qapp, monkeypatch):
    class Timer:
        def stop(self):
            pass

    monkeypatch.setattr(_app_QSystemTrayIcon, "isSystemTrayAvailable", lambda: True)
    monkeypatch.setattr(_app_QApplication, "instance", lambda: None)
    event = QCloseEvent()
    fake_window = SimpleNamespace(
        demo=True,
        pending_action=False,
        conf={"tray": True},
        _allow_exit=False,
        tail_timer=Timer(),
        metric_timer=Timer(),
        timer=Timer(),
        workers=set(),
        recorder=None,
        history=SimpleNamespace(close=lambda: None),
    )

    app_module.MainWindow.closeEvent(fake_window, event)

    assert event.isAccepted()


def test_close_event_waits_for_workers_then_closes_history(qapp, monkeypatch):
    class Timer:
        def __init__(self):
            self.stopped = False

        def stop(self):
            self.stopped = True

    class Event:
        ignored = False
        accepted = False

        def ignore(self):
            self.ignored = True

        def accept(self):
            self.accepted = True

    tail, metric, timer = Timer(), Timer(), Timer()
    shown = []
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        conf={"tray": False},
        _allow_exit=False,
        tail_timer=tail,
        metric_timer=metric,
        timer=timer,
        workers={object()},
        statusBar=lambda: SimpleNamespace(showMessage=shown.append),
        _shutdown_pending=False,
    )
    waiting = Event()

    app_module.MainWindow.closeEvent(fake_window, waiting)

    assert waiting.ignored
    assert not waiting.accepted
    assert fake_window._shutdown_pending
    assert shown
    assert tail.stopped and metric.stopped and timer.stopped

    fake_window.workers.clear()
    recorder_calls = []
    fake_window.recorder = SimpleNamespace(
        request_close=lambda: None,
        finished=True,
        close=lambda timeout: recorder_calls.append(timeout) or True,
    )
    fake_window.history = SimpleNamespace(
        close=lambda: (_ for _ in ()).throw(_app_sqlite3.Error("closed"))
    )
    fake_window._shutdown_pending = True
    app_quit = []
    monkeypatch.setattr(
        _app_QApplication,
        "instance",
        lambda: SimpleNamespace(quit=lambda: app_quit.append(True)),
    )
    done = Event()

    app_module.MainWindow.closeEvent(fake_window, done)

    assert done.accepted
    assert not fake_window._shutdown_pending
    assert recorder_calls == [0]
    assert app_quit == [True]


@pytest.mark.parametrize(("page", "expected_kind"), [(0, None), (1, "sync"), (2, "forward")])
def test_new_current_session_routes_only_sync_and_forward_pages(page, expected_kind):
    created = []
    fake_window = SimpleNamespace(
        pages=SimpleNamespace(currentIndex=lambda: page),
        create_session=created.append,
    )

    app_module.MainWindow.new_current_session(fake_window)

    assert created == ([expected_kind] if expected_kind else [])


@pytest.mark.parametrize("session", [None, {}])
def test_toggle_favorite_ignores_missing_selection_or_identifier(monkeypatch, session):
    writes = []
    monkeypatch.setattr(
        session_actions_controller_module, "write_settings_if_unchanged",
        lambda *args, **kwargs: writes.append((args, kwargs)),
    )
    monkeypatch.setattr(
        session_actions_controller_module, "_load_reviewed_session_settings",
        lambda *args, **kwargs: pytest.fail("Missing session must not review settings"),
    )
    fake_window = SimpleNamespace(selected_session=lambda _kind: session)

    app_module.MainWindow.toggle_favorite(fake_window, "sync")

    assert writes == []


@pytest.mark.parametrize(("already_favorite", "expected_favorite"), [(False, True), (True, False)])
def test_toggle_favorite_adds_or_removes_exact_id_and_refreshes_views(
    monkeypatch, already_favorite, expected_favorite
):
    events = []
    favorites = {"sync": {"sync-1"} if already_favorite else set(), "forward": set()}
    sync_table = object()
    snapshot = SimpleNamespace(sync=("sync-row",), forward=("forward-row",))
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "sync-1"},
        favorites=favorites,
        conf={"favorites": {key: sorted(ids) for key, ids in favorites.items()}},
        demo=False,
        _table_signatures={"sync": "old", "dashboard": "old"},
        sync_table=sync_table,
        forward_table=object(),
        snapshot=snapshot,
        fill_table=lambda *args: events.append(("fill", args)),
        filter_table=lambda kind: events.append(("filter", kind)),
        refresh_detail=lambda kind: events.append(("detail", kind)),
    )
    writes = []
    target, revision = Path("synthetic-settings.json"), "a" * 64
    monkeypatch.setattr(session_actions_controller_module, "settings_path", lambda: target)

    def review(path, conf, *, demo):
        assert path == target and conf is fake_window.conf and demo is False
        return conf.copy(), revision

    def save(path, conf, *, expected_sha256):
        assert path == target and expected_sha256 == revision
        writes.append(conf.copy())

    monkeypatch.setattr(session_actions_controller_module, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(session_actions_controller_module, "write_settings_if_unchanged", save)

    app_module.MainWindow.toggle_favorite(fake_window, "sync")

    assert ("sync-1" in favorites["sync"]) is expected_favorite
    assert fake_window.conf["favorites"] == {
        "sync": ["sync-1"] if expected_favorite else [],
        "forward": [],
    }
    assert writes == [fake_window.conf]
    assert "sync" not in fake_window._table_signatures
    assert "dashboard" not in fake_window._table_signatures
    assert [event[0] for event in events] == ["fill", "filter", "detail"]
    assert events[0][1] == (sync_table, snapshot.sync, "sync")


def test_toggle_favorite_preserves_view_on_settings_write_failure(monkeypatch):
    errors = []
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "sync-1"},
        favorites={"sync": set(), "forward": set()},
        conf={"favorites": {"sync": [], "forward": []}},
        demo=False,
        report_error=errors.append,
    )
    target, revision = Path("synthetic-settings.json"), "a" * 64
    monkeypatch.setattr(session_actions_controller_module, "settings_path", lambda: target)

    def review(path, conf, *, demo):
        assert path == target and conf is fake_window.conf and demo is False
        return conf.copy(), revision

    def fail_write(path, _conf, *, expected_sha256):
        assert path == target and expected_sha256 == revision
        raise OSError("disk full")

    monkeypatch.setattr(session_actions_controller_module, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(session_actions_controller_module, "write_settings_if_unchanged", fail_write)

    app_module.MainWindow.toggle_favorite(fake_window, "sync")

    assert errors == ["disk full"]
    assert fake_window.favorites["sync"] == set()
    assert fake_window.conf == {"favorites": {"sync": [], "forward": []}}


@pytest.fixture
def favorite_settings(tmp_path, monkeypatch):
    from mutaui.adapters.settings import write_settings

    path = tmp_path / "settings.json"
    monkeypatch.setattr(session_actions_controller_module, "settings_path", lambda: path)

    def initialize(sync_ids):
        write_settings(path, {"favorites": {"sync": sync_ids, "forward": []}})
        return _app_load_settings(path).values

    return path, initialize


@pytest.mark.parametrize(("already_favorite", "expected_favorite"), [(False, True), (True, False)])
def test_persisted_toggle_favorite_adds_or_removes_exact_id_and_refreshes_views(
    favorite_settings, already_favorite, expected_favorite
):
    events = []
    path, initialize = favorite_settings
    favorites = {"sync": {"sync-1"} if already_favorite else set(), "forward": set()}
    sync_table = object()
    snapshot = SimpleNamespace(sync=("sync-row",), forward=("forward-row",))
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "sync-1"},
        favorites=favorites,
        demo=False,
        conf=initialize(sorted(favorites["sync"])),
        _table_signatures={"sync": "old", "dashboard": "old"},
        sync_table=sync_table,
        forward_table=object(),
        snapshot=snapshot,
        fill_table=lambda *args: events.append(("fill", args)),
        filter_table=lambda kind: events.append(("filter", kind)),
        refresh_detail=lambda kind: events.append(("detail", kind)),
    )

    app_module.MainWindow.toggle_favorite(fake_window, "sync")

    assert ("sync-1" in favorites["sync"]) is expected_favorite
    assert fake_window.conf["favorites"] == {
        "sync": ["sync-1"] if expected_favorite else [],
        "forward": [],
    }
    assert _app_load_settings(path).values == fake_window.conf
    assert "sync" not in fake_window._table_signatures
    assert "dashboard" not in fake_window._table_signatures
    assert [event[0] for event in events] == ["fill", "filter", "detail"]
    assert events[0][1] == (sync_table, snapshot.sync, "sync")


def test_persisted_toggle_favorite_preserves_view_on_settings_write_failure(monkeypatch, favorite_settings):
    path, initialize = favorite_settings
    conf = initialize([])
    before = _app_load_settings(path).values
    errors = []
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "sync-1"},
        favorites={"sync": set(), "forward": set()},
        demo=False,
        conf=conf,
        report_error=errors.append,
    )

    def fail_write(_path, _conf, *, expected_sha256):
        raise OSError("disk full")

    monkeypatch.setattr(session_actions_controller_module, "write_settings_if_unchanged", fail_write)

    app_module.MainWindow.toggle_favorite(fake_window, "sync")

    assert errors == ["disk full"]
    assert fake_window.favorites["sync"] == set()
    assert fake_window.conf == before
    assert _app_load_settings(path).values == before


def test_copy_session_id_copies_only_a_selected_session(monkeypatch):
    copied = []
    logs = []
    monkeypatch.setattr(
        _app_QApplication,
        "clipboard",
        lambda: SimpleNamespace(setText=copied.append),
    )
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "exact-sync-id"}, add_log=logs.append
    )

    app_module.MainWindow.copy_session_id(fake_window, "sync")

    assert copied == ["exact-sync-id"]
    assert logs == ["Session identifier copied to clipboard"]

    copied.clear()
    fake_window.selected_session = lambda _kind: None
    app_module.MainWindow.copy_session_id(fake_window, "sync")
    assert copied == []


def test_export_session_json_handles_cancel_success_and_write_failure(monkeypatch, tmp_path):
    logs = []
    errors = []
    fake_window = SimpleNamespace(
        selected_session=lambda _kind: {"identifier": "sync-1", "secret_endpoint": "example"},
        add_log=logs.append,
        report_error=errors.append,
        history=SimpleNamespace(path=tmp_path / "history.sqlite"),
    )
    monkeypatch.setattr(_app_QFileDialog, "getSaveFileName", lambda *_args: ("", ""))

    app_module.MainWindow.export_session_json(fake_window, "sync")
    assert logs == []

    destination = tmp_path / "session.json"
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    app_module.MainWindow.export_session_json(fake_window, "sync")
    assert json.loads(destination.read_text(encoding="utf-8")) == {
        "identifier": "sync-1",
        "secret_endpoint": "example",
    }
    assert logs == ["Session JSON export complete"]

    monkeypatch.setattr(
        session_actions_controller_module,
        "write_text_export",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("read-only")),
    )
    app_module.MainWindow.export_session_json(fake_window, "sync")
    assert errors == ["read-only"]


@pytest.mark.parametrize(
    ("kind", "demo", "paused", "favorite", "registration", "session_actions", "startup_action"),
    [
        ("sync", True, False, True, "registered", [], None),
        (
            "sync",
            False,
            True,
            False,
            "registered",
            ["Resume", "Sync Now"],
            "Enable Start at Sign-In",
        ),
        (
            "sync",
            False,
            False,
            False,
            "registered",
            ["Pause", "Sync Now"],
            "Disable Start at Sign-In (Pause)",
        ),
        (
            "sync",
            False,
            False,
            False,
            "unregistered",
            ["Pause", "Sync Now"],
            "Enable Start at Sign-In",
        ),
        ("sync", False, False, False, "unsupported", ["Pause", "Sync Now"], None),
        ("sync", False, True, False, "unknown", ["Resume", "Sync Now"], None),
        ("forward", False, False, False, "registered", ["Pause"], None),
    ],
)
@pytest.mark.parametrize("pending_action", [False, True])
def test_session_context_menu_lists_kind_and_state_actions(
    qapp, monkeypatch, kind, demo, paused, favorite, registration, session_actions, startup_action, pending_action
):
    class Action:
        def __init__(self, text, callback):
            self.text = text
            self.callback = callback

    class Menu:
        instance = None

        def __init__(self, _parent):
            self.actions = []
            Menu.instance = self

        def addAction(self, text, callback):
            action = Action(text, callback)
            self.actions.append(action)
            return action

        def addSeparator(self):
            self.actions.append(None)

        def exec(self, position):
            self.position = position

    events = []
    row = SimpleNamespace(row=lambda: 2)
    table = SimpleNamespace(
        itemAt=lambda _point: row,
        selectRow=lambda index: events.append(("select", index)),
        currentIndex=lambda: SimpleNamespace(isValid=lambda: True, row=lambda: 2),
        isRowHidden=lambda _row: False,
        selectionModel=lambda: SimpleNamespace(hasSelection=lambda: True),
        viewport=lambda: SimpleNamespace(mapToGlobal=lambda point: ("global", point)),
    )
    identifier = "session-1"
    session = {"identifier": identifier, "paused": paused}
    fake_window = SimpleNamespace(
        sync_table=table,
        forward_table=table,
        selected_session=lambda _kind: session,
        favorites={kind: {identifier} if favorite else set()},
        demo=demo,
        pending_action=pending_action,
        client=SimpleNamespace(binary="mutagen.exe"),
        action_planner=object(),
        _reviewed_session=lambda *_args: session,
        _session_review_changed=lambda: None,
        snapshot=SimpleNamespace(registration=registration, binary="mutagen.exe"),
        toggle_favorite=lambda selected_kind: events.append(("favorite", selected_kind)),
        copy_session_id=lambda selected_kind: events.append(("copy", selected_kind)),
        export_session_json=lambda selected_kind: events.append(("export", selected_kind)),
        session_action=lambda selected_kind, action: events.append(
            ("action", selected_kind, action)
        ),
        toggle_sync_startup=lambda: events.append(("startup",)),
    )
    monkeypatch.setattr(session_actions_controller_module, "QMenu", Menu)

    app_module.MainWindow.session_context_menu(fake_window, kind, "point")

    menu = Menu.instance
    favorite_label = "★ Remove from Favorites" if favorite else "☆ Add to Favorites"
    expected_labels = [favorite_label, "Copy ID", "Export JSON…"]
    if not pending_action:
        expected_labels.extend(session_actions)
    if startup_action and not pending_action:
        expected_labels.append(startup_action)
    assert [action.text for action in menu.actions if action is not None] == expected_labels
    assert menu.position == ("global", "point")
    assert events[0] == ("select", 2)
    for action in menu.actions:
        if action is not None:
            action.callback()
    expected_events = [("favorite", kind), ("copy", kind), ("export", kind)]
    if not demo and not pending_action:
        expected_events.append(("action", kind, "resume" if paused else "pause"))
        if kind == "sync":
            expected_events.append(("action", kind, "flush"))
    if startup_action and not pending_action:
        expected_events.append(("startup",))
    assert events[1:] == expected_events


def test_session_context_menu_troubleshoot_action(monkeypatch):
    class Menu:
        instance = None

        def __init__(self, _parent):
            self.actions = []
            Menu.instance = self

        def addAction(self, text, callback=None):
            self.actions.append(SimpleNamespace(text=text, callback=callback))

        def addSeparator(self):
            pass

        def exec(self, pos):
            pass

    monkeypatch.setattr(session_actions_controller_module, "QMenu", Menu)
    events = []
    fake_window = SimpleNamespace(
        sync_table=SimpleNamespace(
            itemAt=lambda p: SimpleNamespace(row=lambda: 0),
            selectRow=lambda r: None,
            currentIndex=lambda: SimpleNamespace(isValid=lambda: True, row=lambda: 0),
            isRowHidden=lambda _row: False,
            selectionModel=lambda: SimpleNamespace(hasSelection=lambda: True),
            viewport=lambda: SimpleNamespace(mapToGlobal=lambda p: p),
        ),
        selected_session=lambda k: {"identifier": "sess-xyz"},
        favorites={"sync": set()},
        demo=False,
        pending_action=False,
        client=SimpleNamespace(binary="mutagen.exe"),
        action_planner=object(),
        _reviewed_session=lambda *_args: {"identifier": "sess-xyz"},
        _session_review_changed=lambda: None,
        snapshot=SimpleNamespace(registration="unsupported", binary="mutagen.exe"),
        toggle_favorite=lambda k: None,
        copy_session_id=lambda k: None,
        export_session_json=lambda k: None,
        open_troubleshooter=lambda sid: events.append(("troubleshoot", sid)),
        session_action=lambda k, a: None,
        toggle_sync_startup=lambda: None,
    )
    app_module.MainWindow.session_context_menu(fake_window, "sync", "point")
    troubleshoot_act = [
        a for a in Menu.instance.actions if "Troubleshoot" in a.text or "Řešení potíží" in a.text
    ]
    assert len(troubleshoot_act) == 1
    troubleshoot_act[0].callback()
    assert events == [("troubleshoot", "sess-xyz")]


def test_open_session_requires_one_exact_latest_snapshot_match(monkeypatch):
    messages = []
    events = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    selected = []

    class Table:
        def model(self):
            return SimpleNamespace(
                row_for_identifier=lambda _identifier: 2, index=lambda row, column: (row, column)
            )

        def selectRow(self, row):
            selected.append(row)

        def scrollTo(self, index):
            assert index == (2, 0)

        def setFocus(self, reason):
            assert reason == Qt.FocusReason.ShortcutFocusReason

    sync_table, forward_table = Table(), Table()
    fake_window = SimpleNamespace(
        showNormal=lambda: None,
        raise_=lambda: None,
        activateWindow=lambda: None,
        demo=False,
        _launch_request_authoritative=lambda _message: not fake_window.snapshot.sessions_stale,
        _pending_launch_requests=[],
        pending_poll=False,
        _initial_refresh_pending=False,
        refresh=lambda **kwargs: None,
        _has_authoritative_session_lists=lambda _command=None: True,
        snapshot=SimpleNamespace(
            sync=({"identifier": "sync-1"},),
            forward=({"identifier": "forward-1"},),
            daemon=True,
            sessions_stale=False,
            sync_observed_at=datetime.now(_app_UTC),
            forward_observed_at=datetime.now(_app_UTC),
        ),
        set_page=lambda page: events.append(("page", page)),
        sync_table=sync_table,
        forward_table=forward_table,
        refresh_detail=lambda kind: events.append(("detail", kind)),
        reset_session_filters=lambda kind: None,
    )
    fake_window.focus_session_from_navigator = lambda kind, identifier: (
        app_module.MainWindow.focus_session_from_navigator(fake_window, kind, identifier)
    )

    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_session", "session_id": "missing"}
    )
    assert messages == ["Exact session ID is unavailable or ambiguous in the latest snapshot."]
    assert events == []

    fake_window.snapshot.forward = ({"identifier": "sync-1"},)
    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_session", "session_id": "sync-1"}
    )
    assert messages[-1] == "Exact session ID is unavailable or ambiguous in the latest snapshot."
    assert events == []

    fake_window.snapshot.forward = ({"identifier": "forward-1"},)
    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_session", "session_id": "forward-1"}
    )
    assert fake_window.current_kind == "forward"
    assert fake_window.current_id == "forward-1"
    assert events == [("page", 2), ("detail", "forward")]
    assert selected == [2]


@pytest.mark.parametrize(
    "launch_message",
    [
        {"command": "open_session", "session_id": "exact-startup-id"},
        {"command": "open_folder", "path": "C:/sync"},
    ],
)
def test_session_launch_route_waits_for_first_authoritative_snapshot(monkeypatch, launch_message):
    from mutaui.services import path_lookup

    messages = []
    refreshes = []
    selected = []
    events = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    monkeypatch.setattr(
        path_lookup,
        "find_local_sessions_for_path",
        lambda _sessions, _path: ["exact-startup-id"],
    )
    monkeypatch.setattr(
        session_table_controller_module,
        "from_session_dict",
        lambda kind, raw, **_kwargs: (kind, raw["identifier"]),
    )

    class Table:
        def model(self):
            return SimpleNamespace(
                row_for_identifier=lambda _identifier: 0, index=lambda row, column: (row, column)
            )

        def selectRow(self, row):
            selected.append(row)

        def scrollTo(self, index):
            assert index == (0, 0)

        def setFocus(self, reason):
            assert reason == Qt.FocusReason.ShortcutFocusReason

    fake_window = SimpleNamespace(
        showNormal=lambda: None,
        raise_=lambda: None,
        activateWindow=lambda: None,
        demo=False,
        client=SimpleNamespace(binary="synthetic-cli"),
        _launch_request_authoritative=lambda _message: not fake_window.snapshot.sessions_stale,
        pending_poll=False,
        _initial_refresh_pending=False,
        _pending_launch_requests=[],
        refresh=lambda **kwargs: refreshes.append(kwargs),
        snapshot=SimpleNamespace(
            binary="synthetic-cli",
            sync=(),
            forward=(),
            daemon=False,
            sessions_stale=True,
            sync_status="unknown",
            forward_status="unknown",
            sync_observed_at=None,
            forward_observed_at=None,
            error="",
        ),
        sync_table=Table(),
        forward_table=Table(),
        set_page=lambda page: events.append(("page", page)),
        refresh_detail=lambda kind: events.append(("detail", kind)),
        reset_session_filters=lambda kind: None,
    )
    fake_window.focus_session_from_navigator = lambda kind, identifier: (
        app_module.MainWindow.focus_session_from_navigator(fake_window, kind, identifier)
    )
    request = launch_message
    fake_window._has_authoritative_session_lists = lambda command=None: (
        app_module.MainWindow._has_authoritative_session_lists(fake_window, command)
    )
    fake_window._complete_pending_launch_requests = lambda: (
        app_module.MainWindow._complete_pending_launch_requests(fake_window)
    )
    fake_window.handle_launch_request = lambda message: app_module.MainWindow.handle_launch_request(
        fake_window, message
    )

    app_module.MainWindow.handle_launch_request(fake_window, request)

    assert messages == []
    assert fake_window._pending_launch_requests == [request]
    assert refreshes == [{"force": True}]

    fake_window.snapshot = SimpleNamespace(
        binary="synthetic-cli",
        sync=({"identifier": "exact-startup-id"},),
        forward=(),
        daemon=True,
        sessions_stale=False,
        sync_status="fresh",
        forward_status="fresh",
        sync_observed_at=datetime.now(_app_UTC),
        forward_observed_at=datetime.now(_app_UTC),
        error="",
    )
    app_module.MainWindow._complete_pending_launch_requests(fake_window)

    assert messages == []
    assert fake_window._pending_launch_requests == []
    assert fake_window.current_kind == "sync"
    assert fake_window.current_id == "exact-startup-id"
    assert events == [("page", 1), ("detail", "sync")]
    assert selected == [0]


def test_pending_session_route_reports_refresh_failure_and_clears(monkeypatch):
    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    request = {"command": "open_session", "session_id": "exact-startup-id"}
    fake_window = SimpleNamespace(
        demo=False,
        _launch_request_authoritative=lambda _message: False,
        _pending_launch_requests=[request],
        snapshot=SimpleNamespace(
            sync=(),
            forward=(),
            daemon=False,
            sessions_stale=True,
            sync_observed_at=None,
            forward_observed_at=None,
            error="Mutagen daemon is offline.",
        ),
    )
    fake_window._has_authoritative_session_lists = lambda command=None: (
        app_module.MainWindow._has_authoritative_session_lists(fake_window, command)
    )

    app_module.MainWindow._complete_pending_launch_requests(fake_window)

    assert fake_window._pending_launch_requests == []
    assert messages == ["A current session list is unavailable. Refresh status and retry."]


@pytest.mark.parametrize(
    ("matches", "expected_message"),
    [
        ((), "No current local sync root contains this path."),
        (
            ("sync-1", "sync-2"),
            "Path belongs to multiple sync sessions; choose an exact session ID:\nsync-1\nsync-2",
        ),
    ],
)
def test_open_folder_rejects_missing_or_ambiguous_sync_root(monkeypatch, matches, expected_message):
    from mutaui.services import path_lookup

    messages = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    monkeypatch.setattr(
        path_lookup,
        "find_local_sessions_for_path",
        lambda snapshots, path: list(matches),
    )
    monkeypatch.setattr(
        session_table_controller_module,
        "from_session_dict",
        lambda kind, raw, **_kwargs: (kind, raw["identifier"]),
    )
    fake_window = SimpleNamespace(
        showNormal=lambda: None,
        raise_=lambda: None,
        activateWindow=lambda: None,
        demo=False,
        _launch_request_authoritative=lambda _message: True,
        pending_poll=False,
        _initial_refresh_pending=False,
        _pending_launch_requests=[],
        refresh=lambda **_kwargs: None,
        snapshot=SimpleNamespace(
            sync=({"identifier": "sync-1"}, None, {"identifier": 5}),
            sync_status="fresh",
            sync_observed_at=datetime.now(_app_UTC),
            forward_observed_at=datetime.now(_app_UTC),
            daemon=True,
            sessions_stale=False,
        ),
    )
    fake_window._has_authoritative_session_lists = lambda _command=None: True

    app_module.MainWindow.handle_launch_request(
        fake_window, {"command": "open_folder", "path": "C:/sync/subfolder"}
    )

    assert messages == [expected_message]


def test_update_diagnostics_handles_fresh_partial_and_stale_native_rows(window):
    snapshot = _app_example_snapshot()
    observed_at = datetime.now().astimezone()
    snapshot.binary = "mutagen"
    snapshot.daemon = True
    snapshot.sync_observed_at = observed_at
    snapshot.forward_observed_at = observed_at
    snapshot.command_durations = {"sync list": 0.25, "forward list": 0.5}
    snapshot.sync.extend([None, {"identifier": 17}, {"name": "missing-id"}])

    window.update_diagnostics(snapshot)

    assert "Mutagen: mutagen" in window.diag_summary.text()
    assert "latest list command=0.25s" in window.diagnostics_view.toPlainText()

    stale = _app_Snapshot(binary="mutagen", daemon=False, error="daemon offline")
    stale.sync = [{"identifier": "stale-session", "name": "Stale"}]
    window.update_diagnostics(stale)
    assert "CLI error: daemon offline" in window.diag_summary.text()
    assert "Trend: unavailable" in window.diagnostics_view.toPlainText()


@pytest.mark.parametrize(
    ("language", "session_label", "show_label", "hide_label"),
    [
        ("en", "Session:", "Show technical details", "Hide technical details"),
        ("cs", "Relace:", "Zobrazit technické podrobnosti", "Skrýt technické podrobnosti"),
    ],
)
def test_diagnostics_default_to_named_summary_and_expand_technical_details(
    window, monkeypatch, language, session_label, show_label, hide_label
):
    previous_language = preferences_module.active_language()
    window.apply_ui_language(language)
    now = datetime.now().astimezone()
    issue = SimpleNamespace(
        severity="warning",
        certainty="confirmed",
        session_identifier="private-session-id",
        observed_at=now,
        code="private-diagnostic-code",
        explanation="A test finding.",
        technical_detail="Private technical context.",
        suggested_actions=("Refresh status",),
        article_url="",
    )
    report = SimpleNamespace(
        authoritative=True,
        session_count=1,
        issue_count=1,
        issues=(issue,),
    )
    monkeypatch.setattr(diagnostics_controller_module, "diagnose_sessions", lambda _context: report)
    snapshot = _app_Snapshot(
        binary="mutagen",
        daemon=True,
        sync=[
            {
                "identifier": issue.session_identifier,
                "name": "Readable project name",
                "status": 1,
                "alpha": {"path": "C:/project"},
                "beta": {"path": "/srv/project"},
            }
        ],
        sync_observed_at=now,
        forward_observed_at=now,
    )

    try:
        window.update_diagnostics(snapshot)

        summary = window.diagnostics_summary_view.toPlainText()
        assert not window.diagnostics_summary_view.isHidden()
        assert "Readable project name" in summary
        assert session_label in summary
        assert "private-session-id" not in summary
        assert "private-diagnostic-code" not in summary
        assert "Private technical context." not in summary
        assert window.diagnostics_view.isHidden()
        assert window.diagnostics_technical_button.text() == show_label

        window.diagnostics_technical_button.click()
        details = window.diagnostics_view.toPlainText()
        assert not window.diagnostics_view.isHidden()
        assert "private-session-id" in details
        assert "private-diagnostic-code" in details
        assert "Private technical context." in details
        assert window.diagnostics_technical_button.text() == hide_label
    finally:
        window.apply_ui_language(previous_language)


def test_update_diagnostics_auto_safe_recovery_gate(window):
    from datetime import timedelta

    from mutaui.services.health_tracker import HealthPolicy

    window.health_tracker.policy = HealthPolicy(mode="auto_safe", failure_elapsed_seconds=0)
    snapshot = _app_example_snapshot()
    snapshot.binary = "mutagen"
    snapshot.daemon = True
    snapshot.sync = [
        {
            "identifier": "auto-safe-sync",
            "name": "Auto Safe Sync",
            "status": 1,
            "lastError": "Halted: empty root",
            "alpha": {"path": "C:\\repo", "connected": True},
            "beta": {"path": "/var/www", "connected": True},
        }
    ]
    refreshed = []
    window.refresh = lambda **_kwargs: refreshed.append(True)
    now = datetime.now().astimezone()
    for second in (0, 1, 2):
        ts = now - timedelta(seconds=2 - second)
        snapshot.sync_observed_at = ts
        snapshot.forward_observed_at = ts
        window.update_diagnostics(snapshot)
    assert "[AUTO-SAFE]" in window.diagnostics_view.toPlainText()
    assert refreshed == [True]


def test_update_diagnostics_marks_authoritative_empty_snapshot_as_healthy(window, monkeypatch):
    observed_at = datetime.now().astimezone()
    report = SimpleNamespace(authoritative=True, session_count=0, issue_count=0, issues=())
    monkeypatch.setattr(diagnostics_controller_module, "diagnose_sessions", lambda _context: report)
    snapshot = _app_Snapshot(
        binary="mutagen",
        daemon=True,
        sync_observed_at=observed_at,
        forward_observed_at=observed_at,
    )

    window.update_diagnostics(snapshot)

    assert "Complete current snapshot: yes" in window.diagnostics_view.toPlainText()
    assert "Trend: baseline" in window.diagnostics_view.toPlainText()
    assert "no findings in recent snapshot" in window.diag_problem_count.text()
    assert window.diagnostics_summary_view.isHidden()


def test_update_diagnostics_compares_successive_authoritative_issue_counts(window, monkeypatch):
    issue = SimpleNamespace(
        severity="warning",
        session_identifier="sync-one",
        observed_at=None,
        certainty="possible",
        code="test-warning",
        explanation="A test finding.",
        technical_detail="",
        suggested_actions=(),
        article_url="",
    )
    first = SimpleNamespace(authoritative=True, session_count=1, issue_count=1, issues=(issue,))
    second = SimpleNamespace(
        authoritative=True, session_count=2, issue_count=2, issues=(issue, issue)
    )
    reports = iter((first, second))
    monkeypatch.setattr(
        diagnostics_controller_module, "diagnose_sessions", lambda _context: next(reports)
    )
    window._doctor_observation_key = None
    window._doctor_previous_issue_count = None
    window._doctor_current_issue_count = 0
    observed_at = datetime.now().astimezone()

    window.update_diagnostics(
        _app_Snapshot(
            binary="mutagen",
            daemon=True,
            sync_observed_at=observed_at,
            forward_observed_at=observed_at,
        )
    )
    next_observed_at = observed_at + timedelta(seconds=1)
    window.update_diagnostics(
        _app_Snapshot(
            binary="mutagen",
            daemon=True,
            sync_observed_at=next_observed_at,
            forward_observed_at=next_observed_at,
        )
    )

    assert "Trend: increased (1 → 2)" in window.diagnostics_view.toPlainText()
    assert "1 affected session" in window.diag_problem_count.text()


def test_update_diagnostics_keeps_empty_stale_snapshot_unknown(window, monkeypatch):
    report = SimpleNamespace(authoritative=False, session_count=0, issue_count=0, issues=())
    monkeypatch.setattr(diagnostics_controller_module, "diagnose_sessions", lambda _context: report)

    window.update_diagnostics(_app_Snapshot(binary="mutagen", daemon=False))

    assert "Trend: unavailable" in window.diagnostics_view.toPlainText()
    assert "snapshot unknown or stale" in window.diag_problem_count.text()


def test_safe_diagnostics_export_redacts_machine_identifiers(tmp_path, window, monkeypatch):
    destination = tmp_path / "safe-report.json"
    window.snapshot = _app_Snapshot(
        binary="C:/Users/private/mutagen.exe",
        daemon=True,
        sync=[
            {
                "identifier": "private-session-id",
                "name": "Secret project name",
                "alpha": {"protocol": 0, "path": "C:/Users/private/secret-project"},
                "beta": {"protocol": 1, "host": "alice@secret.example", "path": "/srv/private"},
            }
        ],
    )
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(window.history, "events", lambda **_kwargs: [])
    monkeypatch.setattr(window.history, "statistics", lambda **_kwargs: {})
    logs = []
    monkeypatch.setattr(window, "add_log", logs.append)

    window.export_safe_report()

    exported = destination.read_text(encoding="utf-8")
    assert "private-session-id" not in exported
    assert "Secret project name" not in exported
    assert "C:/Users/private" not in exported
    assert "secret.example" not in exported
    assert logs == ["Safe diagnostics report saved (no paths or addresses)"]


def test_support_bundle_dialog_previews_export_and_defaults_sensitive_logs_off(qapp):
    dialog = SupportBundleDialog(
        snapshot_preview='{"sync": [{"alpha": {"path": "C:/private"}}]}',
        event_count=4,
        monitored_line_count=2,
    )

    assert dialog.mode.currentData() == "safe"
    assert not dialog.include_event_messages.isChecked()
    assert not dialog.include_monitored_log_lines.isChecked()
    assert not dialog.include_event_messages.isEnabled()
    assert "C:/private" not in dialog.preview.toPlainText()

    dialog.mode.setCurrentIndex(dialog.mode.findData("full"))
    assert "C:/private" in dialog.preview.toPlainText()

    long_preview = SupportBundleDialog(
        snapshot_preview="x" * 2501,
        event_count=0,
        monitored_line_count=0,
    )
    long_preview.mode.setCurrentIndex(long_preview.mode.findData("full"))
    assert "Preview truncated" in long_preview.preview.toPlainText()

    dialog.mode.setCurrentIndex(dialog.mode.findData("logs"))
    assert dialog.include_event_messages.isEnabled()
    assert dialog.include_monitored_log_lines.isEnabled()
    assert "4" in dialog.preview.toPlainText()
    assert "2" in dialog.preview.toPlainText()
    assert "omits raw text" in dialog.preview.toPlainText()
    dialog.include_event_messages.setChecked(True)
    assert "includes event text" in dialog.preview.toPlainText()
    assert "monitored log lines" not in dialog.preview.toPlainText()
    dialog.include_monitored_log_lines.setChecked(True)
    assert "includes monitored log lines" in dialog.preview.toPlainText()
    dialog.mode.setCurrentIndex(dialog.mode.findData("self_check"))
    assert "Checks local paths" in dialog.preview.toPlainText()


def test_support_bundle_dialog_localizes_czech_copy(qapp, monkeypatch):
    monkeypatch.setattr(formatters_module, "active_language", lambda: "cs")
    dialog = SupportBundleDialog(
        snapshot_preview="{}",
        event_count=0,
        monitored_line_count=0,
    )

    assert "Nástroje podpory" in dialog.windowTitle()
    assert "Bezpečný diagnostický report" in dialog.mode.itemText(0)
    dialog.mode.setCurrentIndex(dialog.mode.findData("logs"))
    assert "Místní export" in dialog.preview.toPlainText()


def test_support_bundle_routes_full_snapshot_using_previewed_payload(window, monkeypatch):
    captured = {}

    class AcceptedFullSnapshot:
        mode = SimpleNamespace(currentData=lambda: "full")

        def __init__(self, **kwargs):
            captured["preview"] = kwargs["snapshot_preview"]

        def exec(self):
            return _app_QDialog.DialogCode.Accepted

    window.snapshot = _app_Snapshot(binary="C:/private/mutagen.exe", sync=[])
    monkeypatch.setattr(window.history, "events", lambda **_kwargs: [])
    monkeypatch.setattr(diagnostics_controller_module, "SupportBundleDialog", AcceptedFullSnapshot)
    monkeypatch.setattr(
        window,
        "export_snapshot",
        lambda **kwargs: captured.update(kwargs),
    )

    window.open_support_bundle()

    assert captured["snapshot_payload"]["binary"] == "C:/private/mutagen.exe"
    assert "C:/private/mutagen.exe" in captured["preview"]


def test_full_snapshot_payload_marks_stale_session_state(window):
    window.snapshot = SimpleNamespace(
        daemon=False,
        version="",
        binary="",
        error=None,
        registration="unknown",
        sync=[],
        forward=[],
        sessions_stale=True,
        sync_status="stale",
        forward_status="unavailable",
    )

    payload = window._full_snapshot_payload()

    assert payload["freshness"] == {
        "sessions_stale": True,
        "sync_status": "stale",
        "forward_status": "unavailable",
    }


def test_support_bundle_routes_local_self_check(window, monkeypatch):
    calls = []

    class AcceptedSelfCheck:
        mode = SimpleNamespace(currentData=lambda: "self_check")

        def __init__(self, **_kwargs):
            pass

        def exec(self):
            return _app_QDialog.DialogCode.Accepted

    monkeypatch.setattr(window.history, "events", lambda **_kwargs: [])
    monkeypatch.setattr(diagnostics_controller_module, "SupportBundleDialog", AcceptedSelfCheck)
    monkeypatch.setattr(window, "run_local_self_check", lambda: calls.append("run"))

    window.open_support_bundle()

    assert calls == ["run"]


def test_session_log_snapshot_detects_events_beyond_export_cap(window, tmp_path, monkeypatch):
    output = tmp_path / "session-logs.json"
    observed = {}

    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(output), ""),
    )
    monkeypatch.setattr(
        window.history,
        "events",
        lambda **kwargs: (
            observed.update(limit=kwargs["limit"])
            or [(float(i), "info", f"event-{i}") for i in range(kwargs["limit"])]
        ),
    )
    monkeypatch.setattr(window, "add_log", lambda *_args, **_kwargs: None)

    window.export_session_log_snapshot()

    report = json.loads(output.read_text(encoding="utf-8"))
    assert observed["limit"] == 501
    assert report["event_count"] == 501
    assert report["event_count_capped"] is True
    assert len(report["events"]) == 500


def test_advanced_sync_settings_exposes_optional_performance_assistant(
    window, tmp_path, monkeypatch
):
    session = {
        "identifier": "sync-exact-id",
        "name": "workspace",
        "watch": {"mode": "force-poll", "pollingInterval": 5},
        "alpha": {"protocol": 0, "path": str(tmp_path)},
        "beta": {"protocol": "ssh", "path": "/remote/workspace"},
    }
    captured = {}
    window.demo = False
    window.ui_mode = "advanced"
    window.snapshot.sessions_stale = False
    _select_preferences_session(window, monkeypatch, session)
    monkeypatch.setattr(window, "refresh_detail", lambda _kind: None)
    monkeypatch.setattr(window, "add_log", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        _app_QDialog,
        "exec",
        lambda dialog: captured.setdefault("dialog", dialog) and _app_QDialog.DialogCode.Accepted,
    )

    def run_assistant(*args, **kwargs):
        captured["assistant_args"] = args
        captured["assistant_kwargs"] = kwargs

    monkeypatch.setattr(
        session_actions_controller_module, "apply_performance_assistant", run_assistant
    )

    window.open_session_preferences("sync")
    dialog = captured["dialog"]
    button = dialog.findChild(QPushButton, "performanceTuningAssistant")
    assert button and button.isEnabled()
    button.click()

    assert captured["assistant_args"][0] is session
    assert captured["assistant_kwargs"]["stale"] is False
    assert captured["assistant_kwargs"]["parent"] is dialog
    dialog.close()


def test_full_snapshot_cancel_does_not_write_sensitive_data(tmp_path, window, monkeypatch):
    destination = tmp_path / "full-snapshot.json"
    window.snapshot = _app_Snapshot(binary="C:/private/mutagen.exe", sync=[])
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    prompts = []

    def decline(dialog):
        prompts.append((dialog.windowTitle(), dialog.text()))
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(_app_QMessageBox, "exec", decline)
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: pytest.fail("Full snapshot must use the localized consent dialog"),
    )

    window.export_snapshot()

    assert len(prompts) == 1
    # Native macOS alerts can omit windowTitle(); verify that the consent text exists.
    assert prompts[0][1]
    assert not destination.exists()


def test_session_log_snapshot_omits_raw_text_by_default(tmp_path, window, monkeypatch):
    destination = tmp_path / "session-logs.json"
    window.history.events = lambda **_kwargs: [(10.5, "warning", "private host /srv/private")]
    window.tail_lines.extend(["ssh private.example: token-secret"])
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    confirmations = []
    monkeypatch.setattr(_app_QMessageBox, "question", lambda *args: confirmations.append(args))

    window.export_session_log_snapshot()

    exported = json.loads(destination.read_text(encoding="utf-8"))
    payload = json.dumps(exported)
    assert exported["event_count"] == 1
    assert exported["monitored_line_count"] == 1
    assert "private host" not in payload
    assert "private.example" not in payload
    assert "token-secret" not in payload
    assert confirmations == []


def test_session_log_snapshot_requires_consent_for_selected_raw_text(tmp_path, window, monkeypatch):
    destination = tmp_path / "session-logs.json"
    window.history.events = lambda **_kwargs: [(10.5, "warning", "private host /srv/private")]
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    prompts = []

    def decline(*args):
        prompts.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(_app_QMessageBox, "question", decline)

    window.export_session_log_snapshot(include_event_messages=True)

    assert len(prompts) == 1
    assert "Sensitive Log Details" in str(prompts[0][1])
    assert not destination.exists()


@pytest.mark.parametrize(
    ("notifications", "alerts", "visible", "quiet", "expected"),
    [
        (True, True, True, False, 1),
        (False, True, True, False, 0),
        (True, False, True, False, 0),
        (True, True, False, False, 0),
        (True, True, True, True, 0),
    ],
)
def test_check_alerts_requires_session_and_tray_preferences(
    monkeypatch, notifications, alerts, visible, quiet, expected
):
    from mutaui.services import insights

    ticks = iter((100.0, 130.0))
    monkeypatch.setattr(_app_time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(
        snapshot_controller_module, "quiet_hours_active", lambda *_args, **_kwargs: quiet
    )
    messages = []
    logs = []

    class Tray:
        def isVisible(self):
            return visible

        def showMessage(self, *_args):
            messages.append("alert")

    fake = SimpleNamespace(
        previous_daemon=False,
        previous_states={("sync", "exact-id"): "watching"},
        conf={
            "alerts": alerts,
            "session_prefs": {"exact-id": {"notifications": notifications}},
        },
        tray=Tray(),
        add_log=logs.append,
    )
    snapshot = _app_Snapshot(
        daemon=True,
        sync=[{"identifier": "exact-id", "name": "Exact session"}],
    )
    snapshot.daemon_state = "running"
    monkeypatch.setattr(snapshot_controller_module, "classify", lambda *_args: ("error", "Failed"))
    monkeypatch.setattr(
        insights,
        "state_transitions",
        lambda *_args: [("sync", "exact-id", "watching", "error")],
    )

    app_module.MainWindow.check_alerts(fake, snapshot)
    app_module.MainWindow.check_alerts(fake, snapshot)

    assert len(messages) == expected
    assert "Daemon is responding again" in logs[0]
    assert "needs attention" in logs[1]


def test_grouped_session_notification_localizes_interpolated_count(monkeypatch):
    from mutaui.services.session_notification_gate import SessionNotificationGate
    from mutaui.ui import session_alerts

    monkeypatch.setattr(session_alerts, "active_language", lambda: "cs")
    ticks = iter((0.0, 10.0, 11.0))
    monkeypatch.setattr(session_alerts.time, "monotonic", lambda: next(ticks))
    messages = []
    tray = SimpleNamespace(isVisible=lambda: True, showMessage=lambda *args: messages.append(args))
    window = SimpleNamespace(
        previous_daemon=True,
        previous_states=None,
        conf={"alerts": True, "session_prefs": {}},
        tray=tray,
        session_notification_gate=SessionNotificationGate(),
        add_log=lambda _message: None,
    )
    snapshot = _app_Snapshot(
        daemon=True,
        daemon_state="running",
        sync_status="fresh",
        forward_status="fresh",
        sync=[
            {"identifier": "session-a", "name": "Alpha"},
            {"identifier": "session-b", "name": "Beta"},
        ],
    )

    for _ in range(2):
        session_alerts.check_alerts(
            window,
            snapshot,
            classify_session=lambda _session, _kind: ("error", "error"),
            quiet_hours=lambda *_args, **_kwargs: False,
        )
    session_alerts.check_alerts(
        window,
        _app_Snapshot(daemon=True, sync=[]),
        classify_session=lambda _session, _kind: ("error", "error"),
        quiet_hours=lambda *_args, **_kwargs: False,
    )

    assert messages[0][1] == "Počet relací vyžadujících pozornost: 2"
    assert len(messages) == 1


@pytest.mark.parametrize(
    ("previous", "state", "expected"),
    [
        ("watching", "paused", "was paused"),
        ("paused", "watching", "resumed"),
        ("error", "watching", "status changed; verify it is healthy"),
        ("watching", "active", "watching → active"),
    ],
)
def test_check_alerts_logs_non_error_state_transitions(monkeypatch, previous, state, expected):
    from mutaui.services import insights

    messages = []
    monkeypatch.setattr(snapshot_controller_module, "classify", lambda *_args: (state, "state"))
    monkeypatch.setattr(
        insights,
        "state_transitions",
        lambda *_args: [("sync", "state-id", previous, state)],
    )
    fake = SimpleNamespace(
        previous_daemon=True,
        previous_states={("sync", "state-id"): previous},
        conf={"alerts": False},
        tray=SimpleNamespace(isVisible=lambda: False),
        add_log=messages.append,
    )

    app_module.MainWindow.check_alerts(
        fake,
        _app_Snapshot(
            daemon=True,
            daemon_state="running",
            sync_status="fresh",
            forward_status="fresh",
            sync=[{"identifier": "state-id", "name": "State"}],
        ),
    )

    assert any(expected in message for message in messages)


def test_check_alerts_logs_daemon_outage_without_changing_session_states():
    messages = []
    previous_states = {("sync", "state-id"): "watching"}
    fake = SimpleNamespace(
        previous_daemon=True,
        previous_states=previous_states,
        conf={},
        tray=SimpleNamespace(isVisible=lambda: False),
        add_log=messages.append,
    )

    app_module.MainWindow.check_alerts(
        fake, _app_Snapshot(daemon=False, daemon_state="stopped")
    )

    assert messages == ["WARNING: Daemon is not responding"]
    assert fake.previous_states is previous_states


def test_clicked_session_notification_opens_its_exact_session():
    requests = []
    client = SimpleNamespace(binary="mutagen.exe")
    fake = SimpleNamespace(
        _last_notification_session_keys=(("sync", "native-exact-id"),),
        _last_notification_scope=(client, "mutagen.exe"),
        client=client,
        show_window=lambda: None,
        handle_launch_request=requests.append,
    )

    app_module.MainWindow.open_notified_issue(fake)

    assert requests == [
        {
            "command": "open_notification_session",
            "session_kind": "sync",
            "session_id": "native-exact-id",
            "notification_scope": (client, "mutagen.exe"),
        }
    ]


def test_clicked_grouped_notification_asks_for_exact_session(monkeypatch):
    requests = []
    client = SimpleNamespace(binary="mutagen.exe")
    fake = SimpleNamespace(
        _last_notification_session_keys=(("sync", "sync-id"), ("forward", "forward-id")),
        _last_notification_scope=(client, "mutagen.exe"),
        client=client,
        show_window=lambda: None,
        snapshot=SimpleNamespace(
            sync=({"identifier": "sync-id", "name": "Sync"},),
            forward=({"identifier": "forward-id", "name": "Forward"},),
        ),
        handle_launch_request=requests.append,
    )
    monkeypatch.setattr(
        _app_QInputDialog,
        "getItem",
        lambda *_args, **_kwargs: (_args[3][-1], True),
    )

    app_module.MainWindow.open_notified_issue(fake)

    assert requests == [
        {
            "command": "open_notification_session",
            "session_kind": "forward",
            "session_id": "forward-id",
            "notification_scope": (client, "mutagen.exe"),
        }
    ]


def test_tray_status_updates_icon_and_localized_tooltip(monkeypatch):
    tooltip = []
    icons = []
    fake = SimpleNamespace(
        demo=False,
        tray=SimpleNamespace(setIcon=icons.append),
        _tray_status_icon=lambda status: f"icon:{status}",
    )
    monkeypatch.setattr(
        tray_status_module, "set_localized_tooltip", lambda _tray, text: tooltip.append(text)
    )

    app_module.MainWindow.update_tray_status(
        fake,
        SimpleNamespace(daemon=True, sessions_stale=False),
        {("sync", "healthy-id"): "watching", ("forward", "paused-id"): "paused"},
    )

    assert tooltip == ["Status: session paused"]
    assert icons == ["icon:paused"]


def test_demo_tray_tooltip_is_truthful_in_english_and_czech(qapp):
    from PySide6.QtGui import QIcon

    previous_language = _app_active_language()
    icons = []
    tray = _app_QSystemTrayIcon()
    fake = SimpleNamespace(
        demo=True,
        tray=tray,
        _tray_status_icon=lambda status: icons.append(status) or QIcon(),
    )
    snapshot = SimpleNamespace(daemon=True, sessions_stale=False)
    states = {("sync", "simulated-id"): "watching"}

    try:
        for language, expected in (
            ("en", "Demo mode — simulated data"),
            ("cs", "Demo režim — simulovaná data"),
        ):
            _app_set_active_language(language)
            app_module.MainWindow.update_tray_status(fake, snapshot, states)
            assert tray.toolTip() == expected
            assert icons == []

        fake.demo = False
        for language, expected in (
            ("en", "Status: sessions active"),
            ("cs", "Stav: relace aktivní"),
        ):
            _app_set_active_language(language)
            app_module.MainWindow.update_tray_status(fake, snapshot, states)
            assert tray.toolTip() == expected
        assert icons == ["healthy", "healthy"]
    finally:
        tray.hide()
        _app_set_active_language(previous_language)


def test_session_preferences_invalid_proposal_is_rejected_then_valid_draft_saves(
    monkeypatch, window
):
    session = {
        "identifier": "prefs-exact-id",
        "name": "Preferences session",
        "alpha": {"protocol": 0, "path": "C:/missing-alpha"},
        "beta": {"protocol": 0, "path": "C:/missing-beta"},
    }
    _select_preferences_session(window, monkeypatch, session)
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    with monkeypatch.context() as mismatch:
        errors = []
        mismatch.setattr(window, "report_error", errors.append)
        mismatch.setitem(window.conf, "session_prefs", {
            "prefs-exact-id": {"configuration_proposal": "malformed"}
        })
        mismatch.setattr(_app_QDialog, "exec", lambda _: pytest.fail("Unexpected dialog"))
        window.open_session_preferences("sync")
        assert len(errors) == 1

    def invalid_draft(dialog):
        table = dialog.findChild(QTableWidget)
        row = next(
            i for i in range(table.rowCount()) if table.item(i, 0).text() == "Polling interval"
        )
        table.item(row, 5).setText("not-an-integer")
        dialog.findChild(QDialogButtonBox).accepted.emit()
        return dialog.result()

    monkeypatch.setattr(_app_QDialog, "exec", invalid_draft)
    window.open_session_preferences("sync")
    assert warnings and "not-an-integer" in warnings[0]
    assert "prefs-exact-id" not in window.conf["session_prefs"]
    assert "prefs-exact-id" not in _app_read_settings()["session_prefs"]

    def valid_draft(dialog):
        table = dialog.findChild(QTableWidget)
        rows = {table.item(i, 0).text(): i for i in range(table.rowCount())}
        table.item(rows["Polling interval"], 5).setText("10")
        table.item(rows["Ignore paths"], 5).setText('["*.log"]')
        table.item(rows["Ignore VCS metadata"], 5).setText("true")
        dialog.findChild(QDialogButtonBox).accepted.emit()
        return dialog.result()

    monkeypatch.setattr(_app_QDialog, "exec", valid_draft)
    window.open_session_preferences("sync")

    saved = window.conf["session_prefs"]["prefs-exact-id"]["configuration_proposal"]
    assert _app_read_settings()["session_prefs"]["prefs-exact-id"]["configuration_proposal"] == saved
    assert saved["watch.pollingInterval"] == 10
    assert saved["ignore.paths"] == ["*.log"]
    assert saved["ignore.vcs"] is True


def test_session_quick_ignore_requires_local_root_and_adds_path_aware_draft(
    monkeypatch, tmp_path, window
):
    root = tmp_path / "sync"
    root.mkdir()
    selected = root / "nested" / "private file.txt"
    selected.parent.mkdir()
    selected.write_text("content", encoding="utf-8")
    session = {
        "identifier": "quick-ignore-id",
        "name": "Quick Ignore",
        "alpha": {"protocol": "local", "path": str(root)},
        "beta": {"protocol": "ssh", "path": "/remote"},
        "ignore": {"paths": ["existing/"]},
    }
    _select_preferences_session(window, monkeypatch, session)
    messages = []
    logs = []
    monkeypatch.setattr(window, "add_log", logs.append)
    monkeypatch.setattr(
        _app_QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )

    def click_quick_ignore(dialog):
        button = next(
            item
            for item in dialog.findChildren(QPushButton)
            if item.text() == "Quick Ignore a Local File…"
        )
        button.click()
        return _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(_app_QDialog, "exec", click_quick_ignore)
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: ("", ""))
    window.open_session_preferences("sync")
    assert messages == []
    assert logs == []

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(selected), ""),
    )
    window.open_session_preferences("sync")
    assert logs and "Quick Ignore drafted for ALPHA" in logs[0]

    session["beta"] = {"protocol": 0, "path": str(root)}
    choices = []
    monkeypatch.setattr(
        _app_QInputDialog,
        "getItem",
        lambda *_args: choices.append(True) or ("", False),
    )
    window.open_session_preferences("sync")
    assert choices == [True]

    session["alpha"] = {"protocol": "ssh", "path": "/remote-a"}
    session["beta"] = {"protocol": "ssh", "path": "/remote-b"}
    window.open_session_preferences("sync")
    assert any("No local sync endpoint" in message for message in messages)

    second_root = tmp_path / "second-sync"
    second_root.mkdir()
    second_file = second_root / "nested" / "other.txt"
    second_file.parent.mkdir()
    second_file.write_text("content", encoding="utf-8")
    session["alpha"] = {"protocol": "local", "path": str(root)}
    session["beta"] = {"protocol": "local", "path": str(second_root)}
    monkeypatch.setattr(
        _app_QInputDialog,
        "getItem",
        lambda _dialog, _title, _label, choices, *_args: (choices[1], True),
    )
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(second_file), ""),
    )
    window.open_session_preferences("sync")
    assert logs[-1].startswith("Quick Ignore drafted for BETA:")


@pytest.mark.parametrize(
    ("language", "registration", "paused", "note"),
    [
        (
            "en",
            "unsupported",
            False,
            "MutaUI cannot set up start at sign-in on this platform. You can still pause or resume this sync.",
        ),
        (
            "cs",
            "unsupported",
            True,
            "Na této platformě MutaUI nenastaví spouštění při přihlášení. Relaci můžete pozastavit nebo obnovit.",
        ),
        (
            "en",
            "unknown",
            True,
            "MutaUI could not verify start at sign-in. Refresh the status to check again.",
        ),
        (
            "cs",
            "unknown",
            False,
            "Spouštění při přihlášení se nepodařilo ověřit. Obnovte stav a zkuste to znovu.",
        ),
    ],
)
def test_sync_detail_only_offers_start_at_sign_in_when_available(
    window, monkeypatch, request, language, registration, paused, note
):
    previous_language = _app_active_language()
    request.addfinalizer(lambda: _app_set_active_language(previous_language))
    window.demo = False
    window.apply_ui_language(language)
    monkeypatch.setattr(
        window, "selected_session", lambda _kind: {"identifier": "sync-1", "paused": paused}
    )
    monkeypatch.setattr(
        _app_QMessageBox, "question", lambda *_args: pytest.fail("Unexpected prompt")
    )
    monkeypatch.setattr(
        window, "run_command", lambda *_args, **_kwargs: pytest.fail("Unexpected command")
    )
    window.snapshot.registration = registration

    window.refresh_detail("sync")
    window.toggle_sync_startup()

    assert window.sync_autostart_button.isHidden()
    assert not window.sync_autostart_button.isEnabled()
    assert window.sync_autostart_note.text() == note
    assert window.sync_controls["resume" if paused else "pause"].isEnabled()

    window.snapshot.registration = "registered"
    window.refresh_detail("sync")

    assert not window.sync_autostart_button.isHidden()
    assert window.sync_autostart_button.isEnabled()
    assert window.sync_autostart_note.text() != note


def test_refresh_detail_renders_sync_transfer_issues_and_forwarding_totals(window, monkeypatch):
    sync = {
        "identifier": "detail-sync-id",
        "name": "Build tree",
        "status": 7,
        "paused": False,
        "alpha": {
            "protocol": 0,
            "path": "C:/alpha",
            "files": 3,
            "totalFileSize": 1024,
            "stagingProgress": {"expectedSize": 100, "receivedSize": 50, "path": "file.bin"},
            "scanProblems": [{"path": "alpha.txt", "error": "read failed"}],
        },
        "beta": {
            "protocol": 1,
            "host": "example",
            "path": "/beta",
            "files": 4,
            "stagingProgress": {"expectedSize": 0, "receivedSize": 0},
            "transitionProblems": [{"path": "beta.txt", "error": "write failed"}],
        },
        "successfulCycles": 2,
        "conflicts": [{"root": "conflict.txt"}],
        "lastError": "native detail",
    }
    forward = {
        "identifier": "detail-forward-id",
        "status": 3,
        "source": {"protocol": 0, "path": "C:/source.sock"},
        "destination": {"protocol": 1, "host": "example", "path": "/dest.sock"},
        "openConnections": 2,
        "totalConnections": 5,
        "totalOutboundData": 2048,
        "totalInboundData": 4096,
    }
    window.conf.setdefault("session_prefs", {})["detail-sync-id"] = {"note": "Reviewed"}
    window.favorites["sync"].add("detail-sync-id")
    monkeypatch.setattr(
        window, "selected_session", lambda kind: sync if kind == "sync" else forward
    )
    window.snapshot.registration = "registered"

    window.refresh_detail("sync")

    sync_document = QTextDocument()
    sync_document.setHtml(window.sync_details.text())
    sync_text = sync_document.toPlainText()
    assert "Transfer to ALPHA" in sync_text
    assert "RECENT CONFLICTS" in sync_text
    assert "RECENT ISSUES" in sync_text
    assert "native detail" in sync_text
    assert "Reviewed" in sync_text
    assert window.sync_progress.value() == 50
    assert window.sync_favorite_button.text().startswith("★")
    assert "Start at sign-in: on" in window.sync_autostart_button.text()

    window.refresh_detail("forward")

    forward_document = QTextDocument()
    forward_document.setHtml(window.forward_details.text())
    forward_text = forward_document.toPlainText()
    assert "CONNECTION OVERVIEW" in forward_text
    assert "Open connections: 2" in forward_text
    assert "Total: 5" in forward_text
    assert "Data out:" in forward_text
    assert "Data in:" in forward_text

    monkeypatch.setattr(preferences_module, "_ACTIVE_LANGUAGE", "cs")
    window.refresh_detail("sync")
    sync_document.setHtml(window.sync_details.text())
    sync_text = sync_document.toPlainText()
    assert window.sync_progress.format() == "Přenos do ALPHA: %p %"
    assert "Přenos do ALPHA: file.bin" in sync_text
    assert "Konflikt 1" in sync_text
    assert "Problém 2" in sync_text
    assert "POSLEDNÍ CHYBA: native detail" in sync_text
    assert "POZNÁMKA: Reviewed" in sync_text

    window.refresh_detail("forward")
    forward_document.setHtml(window.forward_details.text())
    assert "Otevřená spojení: 2" in forward_document.toPlainText()


def test_main_version_prints_without_initializing_qt(monkeypatch, capsys):
    monkeypatch.setattr(_app_sys, "argv", ["mutaui", "--version"])
    monkeypatch.setattr(
        app_module,
        "_QApplication",
        lambda *_args: pytest.fail("version must exit before Qt initialization"),
    )

    assert app_module.main() == 0
    assert capsys.readouterr().out.strip() == _app_APP_VERSION


@pytest.mark.parametrize(
    ("window_fails", "expected_code", "expected_log", "with_env"),
    [
        (False, 0, "Project hook consent verified.", False),
        (True, 1, "self-test window failed", False),
        (False, 0, "Settings recovery and file-backed history reopened.", True),
    ],
)
def test_main_self_test_writes_result_and_returns_explicit_status(
    tmp_path, monkeypatch, window_fails, expected_code, expected_log, with_env
):
    class FakeApplication:
        def __init__(self, _args):
            pass

        def setApplicationName(self, _name):
            pass

        def setOrganizationName(self, _name):
            pass

        def setQuitOnLastWindowClosed(self, _value):
            pass

        def processEvents(self):
            pass

    class Rows:
        def rowCount(self):
            return 0

    class Selector:
        def count(self):
            return 1

        def setCurrentIndex(self, _index):
            pass

    class Pages:
        def count(self):
            return 2

    class FakeWindow:
        def __init__(self, *, demo, history_path=None, initial_settings=None):
            if window_fails:
                raise RuntimeError("self-test window failed")
            assert demo is True
            self.snapshot = object()
            self.pages = Pages()
            self.server_selector = Selector()
            self.server_sync_table = Rows()
            self.server_forward_table = Rows()
            self.cpu_chart = object()
            self.mem_chart = object()
            self.register_message = object()
            self.pending_action = True
            self._allow_exit = False
            self.settings_load = SimpleNamespace(
                warnings=["restored from the last valid settings backup"]
            )
            self.conf = {"theme": "dark"}
            self.history = SimpleNamespace(path=str(Path(history_path)) if history_path else "")

        def show(self):
            pass

        def apply_snapshot(self, _snapshot):
            pass

        def set_page(self, _index):
            pass

        def server_targets(self, _kind, _scope):
            return []

        def close(self):
            pass

    log_path = tmp_path / "self-test.log"
    if with_env:
        hist_path = tmp_path / "history.sqlite3"
        monkeypatch.setenv("MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME", "dark")
        monkeypatch.setenv("MUTAUI_SELF_TEST_HISTORY_PATH", str(hist_path))
    monkeypatch.setenv("MUTAUI_SELF_TEST_LOG", str(log_path))
    monkeypatch.setattr(_app_sys, "argv", ["mutaui", "--self-test"])
    monkeypatch.setattr(app_module, "_QApplication", FakeApplication)
    monkeypatch.setattr(app_module, "MainWindow", FakeWindow)
    monkeypatch.setitem(
        _app_sys.modules,
        "shiboken6",
        SimpleNamespace(isValid=lambda _widget: True),
    )
    monkeypatch.setattr(
        _app_os, "_exit", lambda _code: pytest.fail("ordinary self-test must shut down cleanly")
    )

    assert app_module.main() == expected_code
    assert expected_log in log_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("primary", [False, True])
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--open-session", "exact-id"], {"command": "open_session", "session_id": "exact-id"}),
        (["--open-folder", "chosen folder"], {"command": "open_folder", "path": "chosen folder"}),
        (["--open-project", "mutagen.yml"], {"command": "open_project", "path": "mutagen.yml"}),
        (["--doctor"], {"command": "doctor"}),
    ],
)
def test_main_forwards_launch_request_or_opens_primary_window(
    monkeypatch, primary, tmp_path, arguments, message
):
    events = []
    if "path" in message:
        path = str(tmp_path / message["path"])
        arguments = [arguments[0], path]
        message = {**message, "path": path}
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{}", encoding="utf-8")

    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeApplication:
        def __init__(self, _args):
            events.append("application")
            self.aboutToQuit = FakeSignal()

        def setApplicationName(self, name):
            pass

        def setOrganizationName(self, name):
            pass

        def setQuitOnLastWindowClosed(self, value):
            pass

        def exec(self):
            return 7

    class FakeBroker:
        def __init__(self):
            self.request_received = FakeSignal()

        def close(self):
            pass

        def start_or_forward(self, message):
            events.append(("broker", message))
            return primary

    class FakeWindow:
        def __init__(self, demo, **_kwargs):
            self.demo = demo
            events.append(("window", demo, _kwargs.get("show_startup_onboarding", True)))

        def show(self):
            events.append("show")

        def handle_launch_request(self, message):
            events.append(("launch", message))

    monkeypatch.setattr(_app_sys, "argv", ["mutaui", *arguments])
    monkeypatch.setattr(app_module, "_QApplication", FakeApplication)
    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", FakeBroker)
    monkeypatch.setattr(app_module, "MainWindow", FakeWindow)
    monkeypatch.setattr(_app_sys, "platform", "linux")
    monkeypatch.setattr(app_module, "_settings_path", lambda: settings_file)
    monkeypatch.setattr(app_module, "_migrate_legacy_profile", lambda: events.append("profile"))
    monkeypatch.setattr(
        app_module, "_migrate_settings_file", lambda _path: events.append("settings")
    )
    monkeypatch.setattr(
        app_module, "_migrate_history_database", lambda _path: events.append("history")
    )

    assert app_module.main() == (7 if primary else 0)
    assert ("broker", message) in events
    migrations = [
        event
        for event in events
        if isinstance(event, str) and event in {"profile", "settings", "history"}
    ]
    assert migrations == (["profile", "settings", "history"] if primary else [])
    assert (
        ("window", False, False) in events
        if primary
        else not any(isinstance(event, tuple) and event[0] == "window" for event in events)
    )
    if primary:
        assert "show" in events
        assert ("launch", message) in events


@pytest.mark.parametrize("monitor_state", ["none", "without_stop", "stoppable"])
def test_main_focus_command_does_not_forward_launch_request_and_hooks_power_monitor(
    monkeypatch, monitor_state
):
    events = []

    class FakeSignal:
        def __init__(self, name):
            self.name = name

        def connect(self, callback):
            events.append(("connected", self.name, callback))

    class FakeApplication:
        def __init__(self, _args):
            self.aboutToQuit = FakeSignal("quit")

        def setApplicationName(self, _name):
            pass

        def setOrganizationName(self, _name):
            pass

        def setQuitOnLastWindowClosed(self, _value):
            pass

        def exec(self):
            return 0

    class FakeBroker:
        def __init__(self):
            self.request_received = FakeSignal("request")

        def close(self):
            pass

        def start_or_forward(self, message):
            return True

    class FakeWindow:
        def __init__(self, demo, **_kwargs):
            self.demo = demo
            events.append(("startup-onboarding", _kwargs.get("show_startup_onboarding", True)))
            self.health_tracker = SimpleNamespace(
                note_environment_event=lambda *_args, **_kwargs: None
            )
            self._power_event_monitor = SimpleNamespace(stop=lambda: events.append("stopped"))

        def show(self):
            events.append("show")

        def handle_launch_request(self, message):
            events.append(("launch", message))

    monkeypatch.setattr(_app_sys, "argv", ["mutaui"])
    monkeypatch.setattr(app_module, "_QApplication", FakeApplication)
    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", FakeBroker)
    monkeypatch.setattr(app_module, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_module, "_settings_path", lambda: Path("missing-settings.json"))
    monkeypatch.setattr(app_module, "_migrate_legacy_profile", lambda: ())
    monkeypatch.setattr(app_module, "_migrate_history_database", lambda _path: None)
    monitor = {
        "none": None,
        "without_stop": SimpleNamespace(),
        "stoppable": SimpleNamespace(stop=lambda: events.append("stopped")),
    }[monitor_state]
    monkeypatch.setattr(
        "mutaui.services.power_events.install_platform_power_event_monitor",
        lambda app, cb: monitor,
    )

    assert app_module.main() == 0
    assert "show" in events
    assert ("startup-onboarding", True) in events
    assert not any(event[0] == "launch" for event in events if isinstance(event, tuple))
    assert any(event[:2] == ("connected", "quit") for event in events) is (
        monitor_state == "stoppable"
    )


@pytest.mark.parametrize(
    ("argv", "shows_dialog"),
    [
        (["mutaui"], True),
        (["mutaui", "--open-session", "sync-123"], True),
        (["mutaui", "--open-folder", str(Path.cwd())], True),
        (["mutaui", "--open-project", str(Path.cwd() / "project.yaml")], True),
        (["mutaui", "--doctor"], False),
        (["mutaui", "--demo"], False),
    ],
)
def test_main_reports_single_instance_failure(monkeypatch, capsys, argv, shows_dialog):
    dialogs = []

    class FakeApplication:
        current = None

        def __init__(self, _args):
            type(self).current = self

        @classmethod
        def instance(cls):
            return cls.current

        def setApplicationName(self, _name):
            pass

        def setOrganizationName(self, _name):
            pass

        def setQuitOnLastWindowClosed(self, _value):
            pass

    class FailedBroker:
        def close(self):
            pass

        def start_or_forward(self, _message):
            raise instance_lifecycle.InstanceLifecycleError("another instance unavailable")

    monkeypatch.setattr(_app_sys, "argv", argv)
    monkeypatch.setattr(app_module, "_QApplication", FakeApplication)
    monkeypatch.setattr(app_module._QMessageBox, "critical", lambda *args: dialogs.append(args))
    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", FailedBroker)

    assert app_module.main() == 2
    assert "another instance unavailable" in capsys.readouterr().err
    if shows_dialog:
        assert len(dialogs) == 1
        assert dialogs[0][1] in {
            "Mutagen Control could not start",
            "Mutagen Control se nepodařilo spustit",
        }
        assert (
            "single-instance coordination" in dialogs[0][2]
            or "koordinaci jediné instance" in dialogs[0][2]
        )
    else:
        assert not dialogs


def test_portable_import_rejects_invalid_bundle_without_writing(tmp_path, window, monkeypatch):
    invalid_bundle = tmp_path / "invalid.json"
    invalid_bundle.write_text("not a bundle", encoding="utf-8")
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(invalid_bundle), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.import_portable_bundle()

    assert len(warnings) == 1
    assert "Bundle was not changed or imported" in warnings[0]


def test_portable_import_warns_on_oversized_bundle_without_crashing(tmp_path, window, monkeypatch):
    oversized = tmp_path / "oversized.json"
    with oversized.open("wb") as stream:
        stream.truncate(5 * 1024 * 1024 + 1)
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(oversized), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.import_portable_bundle()

    assert len(warnings) == 1
    assert "Portable bundle exceeds the 5 MiB size limit." in warnings[0]


@pytest.mark.parametrize("invalid_file", ["connection-profiles.json", "ignore-presets.json"])
def test_portable_import_stops_when_existing_local_store_is_invalid(
    tmp_path, window, monkeypatch, invalid_file
):
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(build_bundle([], {}, app_version="8.2").text, encoding="utf-8")
    store_path = _app_settings_path().with_name(invalid_file)
    store_path.write_text("{ invalid", encoding="utf-8")
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(bundle_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append((args[1], args[2])))

    window.import_portable_bundle()

    assert len(warnings) == 1
    assert warnings[0][0] == "Portable Import Unavailable"
    assert "was left unchanged" in warnings[0][1]


def test_portable_import_cancelled_preview_makes_no_changes(tmp_path, window, monkeypatch):
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(build_bundle([], {}, app_version="8.2").text, encoding="utf-8")
    messages = []

    class Preview:
        def exec(self):
            return _app_QDialog.DialogCode.Rejected

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(bundle_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        settings_bundle_controller_module, "PortableImportPreviewDialog", lambda *_args: Preview()
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args))

    window.import_portable_bundle()

    assert messages == []


def test_portable_import_reports_empty_selection_without_writing(tmp_path, window, monkeypatch):
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(build_bundle([], {}, app_version="8.2").text, encoding="utf-8")
    messages = []

    class Preview:
        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return set()

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

        def profile_choices(self):
            return {}

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(bundle_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        settings_bundle_controller_module, "PortableImportPreviewDialog", lambda *_args: Preview()
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))

    window.import_portable_bundle()

    assert messages == ["Nothing selected; no files changed."]


def test_portable_import_aborts_when_existing_settings_backup_fails(tmp_path, window, monkeypatch):
    from pathlib import Path

    from mutaui.adapters.settings import DEFAULT_SETTINGS, write_settings
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(
        build_bundle([], {"theme": "light"}, app_version="8.2").text, encoding="utf-8"
    )
    settings_file = _app_settings_path()
    write_settings(settings_file, {**DEFAULT_SETTINGS, "theme": "dark"})
    original = settings_file.read_bytes()
    warnings = []

    class Preview:
        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return {"theme"}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

        def profile_choices(self):
            return {}

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(bundle_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        settings_bundle_controller_module, "PortableImportPreviewDialog", lambda *_args: Preview()
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    from mutaui.services import portable_import

    read_bytes = Path.read_bytes
    real_read = portable_import._read

    def fail_settings_backup(path):
        if path == settings_file:
            raise OSError("injected backup read failure")
        return real_read(path)

    monkeypatch.setattr(portable_import, "_read", fail_settings_backup)
    window.import_portable_bundle()

    assert read_bytes(settings_file) == original
    assert warnings and "injected backup read failure" in warnings[0]


@pytest.mark.parametrize("invalid", [False, True])
def test_portable_import_stops_if_profiles_change_after_preview(
    tmp_path, window, monkeypatch, invalid
):
    from mutaui.services.connection_profiles import ConnectionProfileStore
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(
        build_bundle([], {"theme": "dark"}, app_version="8.2").text,
        encoding="utf-8",
    )
    profile_path = _app_settings_path().with_name("connection-profiles.json")
    warnings = []
    concurrent = []

    class Preview:
        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return {"theme"}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

        def profile_choices(self):
            return {}

    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(bundle_path), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        settings_bundle_controller_module, "PortableImportPreviewDialog", lambda *_args: Preview()
    )

    def change_profiles_then_confirm(*_args, **_kwargs):
        if invalid:
            profile_path.write_text("{ invalid", encoding="utf-8")
        else:
            ConnectionProfileStore(profile_path).create(
                "Concurrent profile", "./source", "host:/destination", kind="sync"
            )
        concurrent.append(profile_path.read_bytes())
        return QMessageBox.StandardButton.Yes

    def accept_with_concurrent_change(_preview):
        change_profiles_then_confirm()
        return _app_QDialog.DialogCode.Accepted

    monkeypatch.setattr(Preview, "exec", accept_with_concurrent_change)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.import_portable_bundle()

    assert len(warnings) == 1
    assert "profiles changed after preview" in warnings[0]
    assert profile_path.read_bytes() == concurrent[0]


@pytest.mark.parametrize("invalid", [False, True])
def test_portable_import_preserves_ignore_presets_changed_after_preview(
    tmp_path, window, monkeypatch, invalid
):
    from mutaui.services.ignore_presets import IgnorePresetStore
    from mutaui.services.portable_bundle import build_bundle

    bundle_path = tmp_path / "valid.json"
    bundle_path.write_text(
        build_bundle([], {"theme": "dark"}, app_version="8.2").text, encoding="utf-8"
    )
    ignore_path = _app_settings_path().with_name("ignore-presets.json")
    warnings = []
    concurrent = []

    class Preview:
        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return {"theme"}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

        def profile_choices(self):
            return {}

    monkeypatch.setattr(
        _app_QFileDialog, "getOpenFileName", lambda *_args: (str(bundle_path), "JSON (*.json)")
    )
    monkeypatch.setattr(
        settings_bundle_controller_module, "PortableImportPreviewDialog", lambda *_args: Preview()
    )

    def change_presets_then_confirm(*_args, **_kwargs):
        if invalid:
            ignore_path.write_text("{ invalid", encoding="utf-8")
        else:
            IgnorePresetStore(ignore_path).create("Concurrent preset", ("*.tmp",))
        concurrent.append(ignore_path.read_bytes())
        return QMessageBox.StandardButton.Yes

    def accept_with_concurrent_change(_preview):
        change_presets_then_confirm()
        return _app_QDialog.DialogCode.Accepted

    monkeypatch.setattr(Preview, "exec", accept_with_concurrent_change)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    window.import_portable_bundle()

    assert len(warnings) == 1
    assert "ignore presets changed after preview" in warnings[0]
    assert ignore_path.read_bytes() == concurrent[0]


def test_portable_export_does_not_replace_existing_file_without_confirmation(
    tmp_path, window, monkeypatch
):
    destination = tmp_path / "existing.json"
    original = b"keep this bundle unchanged"
    destination.write_bytes(original)
    questions = []
    messages = []
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Cancel])
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: questions.append(True) or next(answers),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args))

    window.export_portable_bundle()

    assert questions == [True, True]
    assert destination.read_bytes() == original
    assert messages == []


def test_portable_import_preview_returns_choices_bound_to_profile_id(tmp_path, window):
    from mutaui.services.connection_profiles import ConnectionProfileStore
    from mutaui.services.portable_bundle import build_bundle, load_bundle

    profile = ConnectionProfileStore(tmp_path / "profiles.json").create(
        "Incoming profile", "./source", "host:/destination", kind="sync"
    )
    bundle = load_bundle(build_bundle([profile], {"theme": "dark"}, app_version="8.2").text)
    dialog = PortableImportPreviewDialog(window, bundle, existing_profiles=(), existing_ignores=())
    selector = dialog.table.cellWidget(0, 3)
    selector.setCurrentIndex(selector.findData("skip"))

    assert dialog.profile_choices() == {profile.id: "skip"}
    dialog.close()


def test_portable_export_stops_when_save_dialog_is_cancelled(window, monkeypatch):
    questions = []
    monkeypatch.setattr(_app_QFileDialog, "getSaveFileName", lambda *_args: ("", ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: questions.append(True))

    window.export_portable_bundle()

    assert questions == []


def test_portable_export_rejects_invalid_profile_store_before_file_dialog(window, monkeypatch):
    profile_path = _app_settings_path().with_name("connection-profiles.json")
    profile_path.write_text("{ invalid", encoding="utf-8")
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: pytest.fail("invalid profile store must stop before file selection"),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.export_portable_bundle()

    assert len(warnings) == 1
    assert "left unchanged" in warnings[0]


def test_portable_export_privacy_cancel_keeps_destination_absent(tmp_path, window, monkeypatch):
    destination = tmp_path / "export.json"
    answers = iter([QMessageBox.StandardButton.Cancel])
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(answers))
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)

    window.export_portable_bundle()

    assert not destination.exists()


def test_portable_export_reports_bundle_validation_failure(tmp_path, window, monkeypatch):
    destination = tmp_path / "export.json"
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    monkeypatch.setattr(
        settings_bundle_controller_module,
        "build_bundle",
        lambda *_args, **_kwargs: SimpleNamespace(valid=False, warnings=("invalid data",)),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.export_portable_bundle()

    assert warnings == ["invalid data"]
    assert not destination.exists()


def test_portable_export_reports_invalid_ignore_store_without_writing(
    tmp_path, window, monkeypatch
):
    ignore_path = _app_settings_path().with_name("ignore-presets.json")
    ignore_path.write_text("{ invalid", encoding="utf-8")
    destination = tmp_path / "export.json"
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append((args[1], args[2])))

    window.export_portable_bundle()

    assert len(warnings) == 1
    assert warnings[0][0] == "Portable Export Unavailable"
    assert "left unchanged" in warnings[0][1]
    assert not destination.exists()


def test_portable_export_cleans_temporary_file_when_atomic_replace_fails(
    tmp_path, window, monkeypatch
):
    destination = tmp_path / "export.json"
    destination.write_bytes(b"old bundle")
    warnings = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)

    def fail_replace(source, target):
        assert Path(target) == destination
        raise OSError("disk full")

    monkeypatch.setattr(_app_os, "replace", fail_replace)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: pytest.fail(args[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.export_portable_bundle()

    assert warnings == ["Could not save bundle: disk full"]
    assert destination.read_bytes() == b"old bundle"
    assert list(tmp_path.glob(".*.tmp")) == []


def test_portable_export_includes_paths_and_replaces_only_after_two_confirmations(
    tmp_path, window, monkeypatch
):
    from mutaui.services.connection_profiles import ConnectionProfileStore
    from mutaui.services.portable_bundle import load_bundle

    profile_path = _app_settings_path().with_name("connection-profiles.json")
    ConnectionProfileStore(profile_path).create(
        "Local source", "C:/workspace/source", "host:/destination", kind="sync"
    )
    destination = tmp_path / "existing.json"
    destination.write_text("old bundle", encoding="utf-8")
    answers = iter([QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes])
    messages = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(answers))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))

    window.export_portable_bundle()

    bundle = load_bundle(destination.read_bytes())
    assert bundle.valid
    assert bundle.data["items"]["connection_profiles"][0]["endpoint_a"] == "C:/workspace/source"
    assert any("Bundle saved:" in message for message in messages)


def test_diagnostics_escape_untrusted_finding_text_and_render_help_link(window, monkeypatch):
    issue = SimpleNamespace(
        code="unsafe <finding>",
        severity="warning",
        certainty="possible",
        session_identifier="session<1>",
        observed_at=datetime(2026, 11, 13, tzinfo=_app_UTC),
        explanation="<img src=x onerror=alert(1)>",
        technical_detail="<script>alert(1)</script>",
        suggested_actions=("Review <mode>",),
        article_url="https://docs.example/help?a=1&b=2",
    )
    report = SimpleNamespace(
        authoritative=True,
        session_count=1,
        issue_count=1,
        issues=(issue,),
    )
    snapshot = SimpleNamespace(
        binary="mutagen",
        version="0.18.1",
        daemon=True,
        processes=1,
        cpu=0.0,
        memory=1024,
        sync=[],
        forward=[],
        registration="registered",
        error=None,
        sync_observed_at=None,
        forward_observed_at=None,
        sessions_stale=False,
        command_durations={},
        resource_observed_at=None,
    )
    monkeypatch.setattr(diagnostics_controller_module, "diagnose_sessions", lambda _context: report)

    window.update_diagnostics(snapshot)

    rendered = window.diagnostics_view.toHtml()
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert 'href="https://docs.example/help?a=1&amp;b=2"' in rendered
    assert window.diag_problem_count.text().startswith("⚠  1 finding ·")
    assert window._doctor_current_issue_count == 1


@pytest.mark.parametrize(
    ("language", "environment_event", "expected_environment"),
    [
        ("en", "resume grace", "Environment grace: resume grace"),
        ("cs", "sleep", "Ochranná lhůta: uspávání zařízení"),
        ("cs", "wake", "Ochranná lhůta: probuzení zařízení"),
        ("cs", "network_change", "Ochranná lhůta: změna sítě"),
        ("cs", "future_event", "Ochranná lhůta: future_event"),
    ],
)
def test_diagnostics_render_fresh_session_health_transitions(
    window, monkeypatch, language, environment_event, expected_environment
):
    monkeypatch.setattr(diagnostics_controller_module, "active_language", lambda: language)
    observed_at = datetime.now().astimezone()
    session = SimpleNamespace(
        identity=SimpleNamespace(kind="sync", identifier="sync-1"),
        stale_reason=None,
        native_config={"status": 7, "paused": True},
        state="Paused",
        measured_at=observed_at,
    )
    transition = SimpleNamespace(
        from_state=None,
        to_state="healthy",
        observed_at=observed_at,
    )
    health = SimpleNamespace(
        session_identifier="sync-1",
        state="healthy",
        error_streak=0,
        reconnect_count=2,
        last_success_at=_app_time.monotonic() - 60,
        last_command_duration_seconds=1.75,
        incident_id="incident-1",
        transitions=(transition,),
        environment_event=environment_event,
        recommend_manual_action=True,
    )
    report = SimpleNamespace(
        authoritative=True,
        session_count=1,
        issue_count=0,
        issues=(),
    )
    snapshot = SimpleNamespace(
        binary="mutagen",
        version="0.18.1",
        daemon=True,
        processes=1,
        cpu=0.0,
        memory=1024,
        sync=[{"identifier": "sync-1"}],
        forward=[],
        registration="registered",
        error=None,
        sync_observed_at=observed_at,
        forward_observed_at=None,
        sessions_stale=False,
        command_durations={"sync list": 1.75},
        resource_observed_at=observed_at,
    )
    observations = []
    monkeypatch.setattr(
        diagnostics_controller_module, "from_session_dict", lambda *_args, **_kwargs: session
    )
    monkeypatch.setattr(diagnostics_controller_module, "diagnose_sessions", lambda _context: report)
    monkeypatch.setattr(
        window.health_tracker,
        "observe",
        lambda observation, now: observations.append((observation, now)) or health,
    )

    window.update_diagnostics(snapshot)

    assert len(observations) == 1
    observation = observations[0][0]
    assert observation.confirmed_failure is False
    assert observation.intentional_pause is True
    assert observation.scan_in_progress is True
    rendered = window.diagnostics_view.toPlainText()
    assert "Incident: incident-1" in rendered
    assert ("Změna stavu: počáteční → healthy" if language == "cs" else "Transition: initial → healthy") in rendered
    assert expected_environment in rendered
    assert ("Doporučení asistovaného režimu je připravené" if language == "cs" else "Assisted recommendation is ready") in rendered
    assert "✓" in window.diag_problem_count.text()


def test_portable_import_cancel_and_preview_rejection_leave_files_untouched(
    tmp_path, window, monkeypatch
):
    source = tmp_path / "bundle.json"
    source.write_text("unchanged", encoding="utf-8")
    warnings = []
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: ("", "JSON"))
    window.import_portable_bundle()
    assert warnings == []

    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (str(source), "JSON"))
    monkeypatch.setattr(
        settings_bundle_controller_module,
        "load_bundle",
        lambda _payload: SimpleNamespace(valid=True, data={"items": {}}),
    )
    monkeypatch.setattr(
        settings_bundle_controller_module,
        "PortableImportPreviewDialog",
        lambda *_args: SimpleNamespace(exec=lambda: 0),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append((args[1], args[2])))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: warnings.append(args[2]))

    window.import_portable_bundle()

    assert warnings == []
    assert source.read_text(encoding="utf-8") == "unchanged"
    assert not _app_settings_path().with_name("connection-profiles.json").exists()


def test_portable_import_with_no_selections_does_not_write_any_files(tmp_path, window, monkeypatch):
    source = tmp_path / "bundle.json"
    source.write_text("bundle", encoding="utf-8")
    messages = []

    class Preview:
        def __init__(self, *_args):
            pass

        def exec(self):
            return _app_QDialog.DialogCode.Accepted

        def selected_preferences(self):
            return set()

        def profile_choices(self):
            return {}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (str(source), "JSON"))
    monkeypatch.setattr(
        settings_bundle_controller_module,
        "load_bundle",
        lambda _payload: SimpleNamespace(
            valid=True,
            data={"items": {"preferences": {}, "connection_profiles": [], "ignore_presets": []}},
        ),
    )
    monkeypatch.setattr(settings_bundle_controller_module, "PortableImportPreviewDialog", Preview)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[2]))

    window.import_portable_bundle()

    assert messages == ["Nothing selected; no files changed."]
    assert source.read_text(encoding="utf-8") == "bundle"
    assert not _app_settings_path().with_name("connection-profiles.json").exists()
    assert not _app_settings_path().with_name("ignore-presets.json").exists()


def test_portable_import_confirmation_cancel_keeps_preferences_unchanged(
    tmp_path, window, monkeypatch
):
    source = tmp_path / "bundle.json"
    source.write_text("bundle", encoding="utf-8")
    previews = []

    class Preview:
        def __init__(self, *_args):
            pass

        def exec(self):
            previews.append(True)
            return _app_QDialog.DialogCode.Rejected

        def selected_preferences(self):
            return {"theme"}

        def profile_choices(self):
            return {}

        def project_choices(self):
            return {}

        def project_paths(self):
            return {}

        def ignore_choices(self):
            return {}

    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (str(source), "JSON"))
    monkeypatch.setattr(
        settings_bundle_controller_module,
        "load_bundle",
        lambda _payload: SimpleNamespace(
            valid=True,
            data={
                "items": {
                    "preferences": {"theme": "dark"},
                    "connection_profiles": [],
                    "ignore_presets": [],
                }
            },
        ),
    )
    monkeypatch.setattr(settings_bundle_controller_module, "PortableImportPreviewDialog", Preview)
    monkeypatch.setattr(
        settings_bundle_controller_module, "selected_preferences", lambda *_args: {"theme": "dark"}
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: pytest.fail("A cancelled preview must stop import"),
    )

    settings_file = _app_settings_path()
    before = settings_file.read_bytes() if settings_file.exists() else None
    window.import_portable_bundle()

    after = settings_file.read_bytes() if settings_file.exists() else None
    assert previews == [True]
    assert after == before
    assert not _app_settings_path().with_name("connection-profiles.json").exists()
    assert not _app_settings_path().with_name("ignore-presets.json").exists()


@pytest.mark.parametrize(
    ("has_provenance", "proposal", "native_configuration"),
    [
        (False, {"watch_mode": "portable"}, {"watch_mode": "portable"}),
        (True, {}, {"watch_mode": "portable"}),
        (True, {"watch_mode": "portable"}, {}),
    ],
)
def test_sync_replacement_blocks_without_verified_change_inputs(
    window, monkeypatch, has_provenance, proposal, native_configuration
):
    session_id = "sync-exact-1"
    window.demo = False
    window.pending_action = False
    window.snapshot = SimpleNamespace(
        sessions_stale=False,
        sync_observed_at=datetime.now(_app_UTC),
        sync=[{"identifier": session_id, "labels": {}}],
    )
    window.conf = {"session_prefs": {session_id: {"configuration_proposal": proposal}}}
    provenance = (
        SimpleNamespace(create_arguments=("sync", "create", "--watch-mode=portable"))
        if has_provenance
        else None
    )
    monkeypatch.setattr(window.session_provenance, "get", lambda _identifier: provenance)
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_sync_configuration",
        lambda _session: native_configuration,
    )
    errors = []
    monkeypatch.setattr(window, "report_error", errors.append)

    window.review_sync_replacement(session_id)

    assert len(errors) == 1
    assert window.pending_action is False


@pytest.mark.parametrize(
    ("preview_answer", "typed_confirmation", "accepted"),
    [
        (QMessageBox.StandardButton.No, False, False),
        (QMessageBox.StandardButton.Yes, True, False),
    ],
)
def test_daemon_stop_never_runs_without_both_confirmations(
    window, monkeypatch, preview_answer, typed_confirmation, accepted
):
    window.demo = False
    window.pending_action = False
    cancelled = []
    plan = SimpleNamespace(
        description="Stop the daemon",
        risk="high",
        argv=("daemon", "stop"),
        requires_typed_confirmation=typed_confirmation,
        typed_confirmation="STOP",
        plan_id="stop-plan",
    )
    planner = SimpleNamespace(cancel=cancelled.append, prepare=lambda _request: plan)
    window.action_planner = planner

    class Client:
        binary = "mutagen"
        action_planner = planner

        @staticmethod
        def preflight_daemon_request(_action):
            return _daemon_preflight_request(_action)

        @staticmethod
        def consent_action_plan(*_args, **_kwargs):
            pytest.fail("Rejected confirmation must not consent to the stop plan")

    preview_texts = []
    monkeypatch.setattr(
        command_controller_module, "MutagenClient", lambda *_args, **_kwargs: Client()
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *_args: preview_texts.append(text) or preview_answer,
    )
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda *_args: ("STOP", accepted),
    )

    window.run_command("daemon", "stop")
    assert window.pool.waitForDone(5000)
    QApplication.instance().processEvents()

    assert "interrupts all sync and forwarding sessions" in preview_texts[0]
    assert cancelled == ["stop-plan"]
    assert window.pending_action is False


def test_bulk_action_registration_prompt_scopes_impact_and_honors_cancel(window, monkeypatch):
    window.demo = False
    window.pending_action = False
    cancelled = []
    register_plan = SimpleNamespace(
        description="Register daemon",
        risk="high",
        argv=("daemon", "register"),
        plan_id="register-plan",
    )
    planner = SimpleNamespace(cancel=cancelled.append, prepare=lambda _request: register_plan)
    window.action_planner = planner

    class Client:
        binary = "mutagen"
        action_planner = planner

        @staticmethod
        def preflight_daemon_request(action):
            assert action == "register"
            return _daemon_preflight_request(action)

        @staticmethod
        def consent_action_plan(*_args, **_kwargs):
            pytest.fail("Registration must not be consented after Cancel")

    questions = []
    monkeypatch.setattr(
        command_controller_module, "MutagenClient", lambda *_args, **_kwargs: Client()
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *_args: (
            questions.append(text) or QMessageBox.StandardButton.No
        ),
    )

    window.run_command("sync", "flush", register_before=True)
    assert window.pool.waitForDone(5000)
    QApplication.instance().processEvents()

    assert "Registration affects every unpaused Mutagen session" in questions[0]
    assert cancelled == ["register-plan"]
    assert window.pending_action is False


@pytest.mark.parametrize(
    ("daemon_running", "forward_status", "expected_status"),
    [
        (False, "unavailable", "local Mutagen daemon is unavailable"),
        (True, "fresh", "Mutagen daemon returned no sessions"),
        (True, "incomplete", "The session list could not be verified."),
    ],
)
def test_endpoint_details_explain_empty_snapshot(
    window, daemon_running, forward_status, expected_status
):
    window.demo = False
    window.endpoint_combo.setCurrentIndex(-1)
    window.snapshot = _app_Snapshot(
        binary="mutagen",
        daemon=daemon_running,
        daemon_state="running" if daemon_running else "unavailable",
        sync_status="fresh",
        forward_status=forward_status,
        sync_observed_at=_app_datetime.now(_app_UTC),
        forward_observed_at=_app_datetime.now(_app_UTC),
    )

    window.update_endpoint_details()

    assert expected_status in window.endpoint_status.text()
    assert window.endpoint_session_info.text() == "—"


def test_endpoint_details_distinguish_last_known_status_per_session_kind(window):
    window.demo = False
    previous = window.snapshot
    window.snapshot = _app_Snapshot(
        binary="mutagen",
        daemon=True,
        sync=previous.sync,
        forward=previous.forward,
        sync_status="stale",
        forward_status="fresh",
        sync_observed_at=_app_datetime.now(_app_UTC),
        forward_observed_at=_app_datetime.now(_app_UTC),
    )
    window.update_endpoint_sessions(window.snapshot)
    window.endpoint_combo.setCurrentIndex(0)
    window.update_endpoint_details()
    assert "Unverified status" in window.endpoint_status.text()
    assert "Last known" in window.endpoint_status.text()
    assert {card_widgets["conn"].text() for card_widgets in window.endpoint_cards.values()} == {
        "Connection unverified"
    }

    window.endpoint_combo.setCurrentIndex(len(previous.sync))
    assert window.endpoint_status.text().endswith("status from the local daemon")
    assert all(
        card_widgets["conn"].text() != "Connection unverified"
        for card_widgets in window.endpoint_cards.values()
    )


def test_endpoint_refresh_does_not_switch_to_another_session_when_selection_disappears(window):
    window.set_page(9)
    combo = window.endpoint_combo
    combo.setCurrentIndex(1)
    _, identifier = combo.currentData()
    window.snapshot = replace(
        window.snapshot,
        sync=[session for session in window.snapshot.sync if session["identifier"] != identifier],
    )
    window.update_endpoint_sessions(window.snapshot)

    assert combo.currentIndex() == -1
    assert window.endpoint_status.text() == "Select a session to compare its endpoints."
    assert window.endpoint_cards["left"]["address"].text() == "—"

    window.apply_ui_language("cs")
    assert combo.currentIndex() == -1
    combo.setCurrentIndex(0)
    assert combo.currentData()[1] != identifier


def test_endpoint_details_ignore_calls_before_endpoint_page_exists(window, monkeypatch):
    monkeypatch.delattr(window, "endpoint_combo")

    window.update_endpoint_details()


def test_endpoint_details_render_forwarding_capability_and_last_error(window, monkeypatch):
    session = {"identifier": "forward-exact-1"}
    left = SimpleNamespace(side="Source", address="127.0.0.1:5100", connected=True)
    right = SimpleNamespace(side="Destination", address="host.example:6100", connected=False)
    data = {
        "name": "Forward test",
        "state_text": "Forwarding",
        "left": left,
        "right": right,
        "open_connections": 2,
        "total_connections": 4,
        "total_outbound_data": 4096,
        "total_inbound_data": 2048,
        "last_error": "remote listener closed",
    }
    window.snapshot = SimpleNamespace(daemon=True, sync=[], forward=[session])
    window.endpoint_combo.addItem("Forward test", ("forward", "forward-exact-1"))
    window.endpoint_combo.setCurrentIndex(window.endpoint_combo.count() - 1)
    def inspect_demo(_session, _kind, *, demo):
        assert demo is True
        return data

    monkeypatch.setattr(servers_endpoints_controller_module, "inspect_session", inspect_demo)

    window.update_endpoint_details()

    assert "Forward test · Forwarding" in window.endpoint_status.text()
    assert "Simulated data" in window.endpoint_status.text()
    assert "Port forwarding" in window.endpoint_cards["left"]["stats"].text()
    assert window.endpoint_cards["left"]["conn"].text() == "● Connected"
    assert window.endpoint_cards["right"]["conn"].text() == "● Disconnected"
    assert "Open connections: 2" in window.endpoint_session_info.text()
    assert "Last error: remote listener closed" in window.endpoint_session_info.text()


def test_bulk_flush_preview_uses_exact_unpaused_ids_and_skip_wait(window, monkeypatch):
    window.demo = False
    window.client.binary = "synthetic-bulk-cli"
    window.snapshot.binary = "synthetic-bulk-cli"
    window.pending_action = False
    candidates = [
        {"identifier": "sync-exact-1", "paused": False},
        {"identifier": "sync-exact-1", "paused": False},
        {"identifier": "sync-paused", "paused": True},
    ]
    monkeypatch.setattr(window, "server_targets", lambda kind, scope: candidates)
    prompts = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *_args: prompts.append(text) or QMessageBox.StandardButton.No,
    )

    window.bulk_action("sync", "flush")

    assert len(prompts) == 1
    assert "mutagen sync flush --skip-wait sync-exact-1" in prompts[0]
    assert "sync-paused" not in prompts[0]
    assert window.pending_action is False


@pytest.mark.parametrize("action", ["reset", "terminate"])
@pytest.mark.parametrize(
    ("typed_value", "accepted"),
    [("", False), ("wrong", True)],
)
def test_bulk_destructive_action_requires_exact_second_confirmation(
    window, monkeypatch, action, typed_value, accepted
):
    window.demo = False
    window.client.binary = "synthetic-bulk-cli"
    window.snapshot.binary = "synthetic-bulk-cli"
    window.pending_action = False
    monkeypatch.setattr(
        window,
        "server_targets",
        lambda _kind, _scope: [{"identifier": "session-exact-1", "paused": False}],
    )
    prompts = []
    second_prompts = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *_args: (
            prompts.append(text) or QMessageBox.StandardButton.Yes
        ),
    )
    monkeypatch.setattr(
        _app_QInputDialog,
        "getText",
        lambda _parent, _title, text: second_prompts.append(text) or (typed_value, accepted),
    )

    window.bulk_action("sync", action)

    expected = "RESET" if action == "reset" else "TERMINATE"
    assert not prompts
    assert f"mutagen sync {action} session-exact-1" in second_prompts[0]
    assert len(second_prompts) == 1
    assert expected in second_prompts[0]
    assert window.pending_action is False


def test_graph_hover_handles_empty_outside_duplicate_and_both_series_modes(qapp, monkeypatch):
    tooltips = []
    monkeypatch.setattr(_app_QToolTip, "hideText", lambda: None)
    monkeypatch.setattr(
        _app_QToolTip,
        "showText",
        lambda _position, text, *_args: tooltips.append(text),
    )

    class MousePosition:
        def __init__(self, x, y):
            self._x = x
            self._y = y

        def x(self):
            return self._x

        def toPoint(self):
            return QPoint(round(self._x), round(self._y))

    def event_at(x, y):
        position = MousePosition(x, y)
        return SimpleNamespace(position=lambda: position, globalPosition=lambda: position)

    graph = _app_Graph("#ffffff", unit="number", secondary="#00ff00")
    graph.resize(400, 200)
    updates = []
    monkeypatch.setattr(graph, "update", lambda: updates.append(True))
    graph.mouseMoveEvent(event_at(0, 0))
    assert graph.hover_index == -1
    assert updates == []  # No repaint when the empty graph has no selected sample.

    graph.set_data([(1000, 1, 2), (1010, 3, 4)])
    area = graph._plot_rect()
    graph.mouseMoveEvent(event_at(0, 0))
    assert graph.hover_index == -1
    assert tooltips == []

    inside = event_at(area.center().x(), area.center().y())
    graph.mouseMoveEvent(inside)
    assert graph.hover_index >= 0
    assert " / " in tooltips[-1]
    tooltip_count = len(tooltips)
    update_count = len(updates)
    graph.mouseMoveEvent(inside)
    assert len(tooltips) == tooltip_count
    assert len(updates) == update_count

    single = _app_Graph("#ffffff", unit="number")
    single.resize(400, 200)
    single.set_data([(2000, 7, None)])
    single_area = single._plot_rect()
    monkeypatch.setattr(single, "update", lambda: None)
    single.mouseMoveEvent(event_at(single_area.center().x(), single_area.center().y()))
    assert " / " not in tooltips[-1]


def test_apply_ui_language_updates_dynamic_widget_text_and_accessibility(window, monkeypatch):
    group = QGroupBox("Source group", window)
    group.setProperty("mutauiSourceTitle", "Source group")
    group.setProperty("mutauiCzechTitle", "Skupina")
    group.setProperty("mutauiTitleKind", "page")
    dialog = _app_QWidget(window)
    dialog.setProperty("mutauiSourceTitle", "Source dialog")
    dialog.setProperty("mutauiCzechTitle", "Dialog")
    button = QPushButton("Source button", window)
    button.setProperty("mutauiSourceText", "Source button")
    button.setProperty("mutauiCzechText", "Tlačítko")
    button.setProperty("mutauiSourceAccessibleName", "Source action")
    button.setProperty("mutauiCzechAccessibleName", "Akce")
    field = QLineEdit(window)
    field.setProperty("mutauiSourcePlaceholder", "Source placeholder")
    field.setProperty("mutauiCzechPlaceholder", "Zástupný text")
    combo = _app_QComboBox(window)
    combo.addItem("Original item")
    combo.setItemData(0, "Endpoints", _app_LOCALIZED_ITEM_ROLE)
    table = QTableWidget(0, 1, window)
    header = QTableWidgetItem("Original header")
    header.setData(_app_LOCALIZED_ITEM_ROLE, "Status")
    table.setHorizontalHeaderItem(0, header)
    missing_header = QTableWidget(0, 1, window)
    window.theme_input = _app_QComboBox(window)
    window.theme_input.addItems(["System", "Light", "Dark"])
    window.language_input = _app_QComboBox(window)
    window.language_input.addItems(["English", "Czech"])
    window.last_metrics = {
        "cpu": 0.0,
        "memory": 0,
        "processes": 0,
        "gui_cpu": 12.5,
        "gui_memory": 1024,
    }
    if hasattr(window, "_last_monitor_stats"):
        del window._last_monitor_stats
    endpoint_updates = []
    monkeypatch.setattr(window, "update_endpoint_sessions", endpoint_updates.append)

    window.apply_ui_language("cs")

    assert window.tray.toolTip() == "Demo režim — simulovaná data"
    assert group.title() == "Skupina"
    assert dialog.windowTitle() == "Dialog"
    assert button.text() == "Tlačítko"
    assert button.accessibleName() == "Akce"
    assert field.placeholderText() == "Zástupný text"
    assert combo.itemText(0) == _app_translate_text("Endpoints", "cs")
    assert header.text() == _app_translate_text("Status", "cs")
    assert missing_header.columnCount() == 1
    assert window.mode_selector.itemText(0) == _app_translate("mode.basic", "cs")
    assert window.theme_input.itemText(2) == _app_translate("appearance.dark", "cs")
    assert window.language_input.itemText(0) == _app_translate("appearance.english", "cs")
    assert endpoint_updates == [window.snapshot]

    window.apply_ui_language("en")

    assert window.tray.toolTip() == "Demo mode — simulated data"
    assert group.title() == "Source group"
    assert dialog.windowTitle() == "Source dialog"
    assert button.text() == "Source button"
    assert button.accessibleName() == "Source action"
    assert field.placeholderText() == "Source placeholder"
    assert endpoint_updates == [window.snapshot, window.snapshot]

    window.demo = False
    window.snapshot = _app_Snapshot(
        binary="mutagen",
        daemon=True,
        daemon_state="running",
        sync=[{"identifier": "fixture"}],
        sync_status="fresh",
    )
    window.previous_states = {("sync", "fixture"): "paused"}
    window.apply_ui_language("cs")
    assert window.tray.toolTip() == "Stav: relace pozastavena"
    window.apply_ui_language("en")
    assert window.tray.toolTip() == "Status: session paused"


def test_render_tail_rebuilds_filtered_lines_then_appends_without_losing_scroll(window):
    window.tail_lines.extend(["info ready", "error first"])
    window.tail_filter.setText("error")
    window.follow_tail.setChecked(False)
    scrollbar = window.tail_view.verticalScrollBar()
    scrollbar.setValue(0)

    window.render_tail()

    assert window.tail_view.toPlainText() == "error first"
    assert scrollbar.value() == 0
    assert window.tail_count_label.text() == "Log lines: 1"

    window.tail_lines.extend(["info skipped", "error second"])
    window.render_tail()

    assert window.tail_view.toPlainText().splitlines() == ["error first", "error second"]
    assert scrollbar.value() == 0

    window.follow_tail.setChecked(True)
    window.tail_lines.append("error third")
    window.render_tail()

    assert window.tail_view.toPlainText().splitlines()[-1] == "error third"
    assert scrollbar.value() == scrollbar.maximum()


def test_dynamic_event_count_survives_language_switch(window):
    window.logs.clear()
    window.log_view.clear()
    window.add_log("One retained event")
    window.apply_ui_language("cs")
    assert window.log_count_label.text() == "1 položka"
    window.apply_ui_language("en")
    assert window.log_count_label.text() == "1 entry"


def test_history_localizes_known_messages_but_exports_original(window, monkeypatch, tmp_path):
    from mutaui.ui.controllers import logging_controller
    from mutaui.ui.preferences import active_language

    original_language = active_language()
    window.logs.clear()
    window.log_view.clear()
    try:
        window.add_log("Application started")
        window.add_log("Application started (DEMO mode)")
        raw_entries = tuple(window.logs)
        window.apply_ui_language("cs")
        localized_lines = window.log_view.toPlainText().splitlines()
        assert localized_lines[-2].endswith("Aplikace spuštěna")
        assert localized_lines[-1].endswith("Aplikace spuštěna (demo režim)")
        assert tuple(window.logs) == raw_entries
        window.event_search.setText("Application started (DEMO mode)")
        window.find_next_event()
        assert window.log_view.textCursor().selectedText() == "Aplikace spuštěna (demo režim)"

        export = tmp_path / "history.txt"
        monkeypatch.setattr(
            logging_controller.QFileDialog,
            "getSaveFileName",
            lambda *_args: (str(export), ""),
        )
        window.export_logs()
        assert export.read_text(encoding="utf-8") == "\n".join(raw_entries) + "\n"

        window.apply_ui_language("en")
        assert all(entry in window.log_view.toPlainText() for entry in raw_entries)
    finally:
        window.apply_ui_language(original_language)


def test_demo_mutagen_version_label_tracks_language_switch(window):
    window.set_page(5)
    window.apply_snapshot(_app_example_snapshot())
    window.hero_badge.setToolTip("CLI version details")
    window.apply_ui_language("cs")
    assert window.version_label.text() == "Verze Mutagenu 0.18.1 (ukázková data)"
    assert window.hero_badge.text() == "Verze Mutagenu 0.18.1 (ukázková data)"
    assert window.hero_badge.toolTip() == "CLI version details"
    window.apply_ui_language("en")
    assert window.version_label.text() == "Mutagen version 0.18.1 (demo data)"
    assert window.hero_badge.text() == "Mutagen version 0.18.1 (demo data)"

    window.snapshot.version = "Mutagen version 0.18.2-custom (custom build)"
    window.apply_snapshot(window.snapshot)
    window.apply_ui_language("cs")
    assert window.hero_badge.text() == "Mutagen version 0.18.2-custom (custom build)"
    assert window.hero_badge.toolTip() == "CLI version details"


def test_demo_freshness_stays_consistent_across_overview_diagnostics_and_refresh(window):
    from mutaui.services.session_doctor import FRESHNESS_SECONDS

    window.apply_ui_language("en")
    window.apply_snapshot(window.snapshot)
    assert window.overview_scope_label.text().count("Current") == 2
    assert "snapshot_stale" not in window._safe_problem_codes

    expired_at = _app_datetime.now().astimezone() - timedelta(seconds=FRESHNESS_SECONDS + 1)
    window.snapshot.sync_observed_at = expired_at
    window.snapshot.forward_observed_at = expired_at
    window.apply_snapshot(window.snapshot)
    assert window.overview_scope_label.text().count("Last known") == 2
    assert "snapshot_stale" in window._safe_problem_codes

    window.refresh(force=True)
    assert window.overview_scope_label.text().count("Current") == 2
    assert "snapshot_stale" not in window._safe_problem_codes
    assert window.snapshot.sync_observed_at > expired_at
    assert window.snapshot.forward_observed_at > expired_at


def test_initial_history_count_matches_loaded_events(window):
    window.apply_ui_language("cs")
    window.set_page(3)
    assert window.logs
    assert len(window.log_view.toPlainText().splitlines()) == len(window.logs)
    assert window.logs[-1].endswith("Application started (DEMO mode)")
    assert window.log_view.toPlainText().splitlines()[-1].endswith("Aplikace spuštěna (demo režim)")
    count = len(window.logs)
    window.apply_ui_language("en")
    assert window.log_count_label.text() == f"{count} {'entry' if count == 1 else 'entries'}"


def test_unknown_session_counts_stay_unknown_after_language_change(window):
    window.session_counts = (None, None)
    window.traffic_rates = (None, None)
    window.last_metrics = {
        "cpu": 0.0,
        "memory": 0,
        "processes": 0,
        "gui_cpu": 0.0,
        "gui_memory": 0,
    }
    for language in ("cs", "en"):
        window.apply_ui_language(language)
        text = window.monitor_labels["sessions"].text()
        assert text.count("—") == 2
        assert "None" not in text
        traffic = window.monitor_labels["traffic"].text()
        assert traffic.count("—") == 2
        assert "None" not in traffic


def test_memory_csv_read_error_reports_without_starting_export(window, tmp_path, monkeypatch):
    errors = []
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(tmp_path / "metrics.csv"), "CSV"),
    )

    def fail(*_args, **_kwargs):
        raise _app_sqlite3.DatabaseError("memory database closed")

    monkeypatch.setattr(window.history, "csv_rows", fail)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        window, "submit", lambda *_args, **_kwargs: pytest.fail("Unexpected worker")
    )
    window.export_metrics()
    assert errors == ["CSV export failed: memory database closed"]
    assert not (tmp_path / "metrics.csv").exists()


def test_render_tail_preserves_selection_and_pauses_follow_after_manual_scroll(window):
    view = window.tail_view
    view.resize(480, 100)
    window.tail_lines.extend(f"event {index}" for index in range(80))
    window.render_tail()
    view.show()
    QApplication.processEvents()
    scrollbar = view.verticalScrollBar()
    scrollbar.setValue(0)
    cursor = view.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)

    window.tail_lines.append("new event")
    window.render_tail()

    assert view.textCursor().selectedText() == "event"
    assert scrollbar.value() == 0
    assert window.follow_tail.isChecked() is False


def test_render_tail_returns_for_uninitialized_window():
    app_module.MainWindow.render_tail(SimpleNamespace())


def test_graph_paint_splits_series_at_missing_values_and_large_time_gaps(qapp):
    graph = _app_Graph("#ffffff", unit="number", secondary="#00ff00")
    graph.resize(420, 220)
    graph.set_data(
        [
            (1_000, 1, 2),
            (1_010, None, 3),
            (1_020, 4, None),
            (2_000, 5, 6),
        ]
    )

    graph.show()
    qapp.processEvents()

    assert graph._geometry_cache is not None
    assert graph._geometry_cache[1]
    assert graph._geometry_cache[2]
    graph.close()


def test_graph_paint_handles_empty_single_point_hover_and_tiny_plot_area(qapp):
    empty = _app_Graph("#ffffff", unit="number")
    empty.resize(420, 220)
    empty.show()
    qapp.processEvents()
    assert len(empty.points) == 0
    empty.close()

    single = _app_Graph("#ffffff", unit="number")
    single.resize(420, 220)
    single.set_data([(1_000, 7, None)])
    single.hover_index = 0
    single.show()
    qapp.processEvents()
    assert single._geometry_cache is not None
    assert len(single._geometry_cache[2]) == 1
    single.close()

    tiny = _app_Graph("#ffffff", unit="number")
    tiny.setMinimumSize(0, 0)
    tiny.resize(1, 1)
    tiny.show()
    qapp.processEvents()
    assert tiny.width() <= 1
    tiny.close()


def test_graph_paint_handles_secondary_series_without_primary_points(qapp):
    graph = _app_Graph("#ffffff", unit="number", secondary="#00ff00")
    graph.resize(420, 220)
    graph.set_data([(1_000, None, 2), (1_010, None, 3)])
    graph.show()
    qapp.processEvents()

    assert graph._geometry_cache is not None
    assert graph._geometry_cache[2] == []
    assert graph._geometry_cache[3]
    graph.close()


def test_graph_add_amounts_and_health_ring_cover_empty_and_scaled_states(qapp):
    graph = _app_Graph("#ffffff", unit="bytes_s", secondary="#00ff00")
    graph.add(12_000, ts=100)
    graph.add(0, second=None, ts=101)
    assert len(graph.points) == 2
    assert graph.amount(None) == "—"
    assert graph.amount(1_024) == "1.0 KB/s"
    graph.unit = "percent"
    assert graph.amount(12.5) == "12.5 %"
    graph.unit = "number"
    assert graph.amount(3.5) == "3.5"
    assert graph.amount(12.5) == "12"

    ring = _app_HealthRing()
    ring.resize(120, 120)
    ring.show()
    qapp.processEvents()
    ring.set_health(10, 0)
    qapp.processEvents()
    ring.set_health(10, 3)
    qapp.processEvents()
    ring.close()


def test_worker_emits_result_error_and_finished(qapp):
    success = _app_Worker(lambda: "ready")
    success_events = []
    success.signals.result.connect(lambda value: success_events.append(("result", value)))
    success.signals.finished.connect(lambda: success_events.append(("finished", None)))
    success.run()

    failure = _app_Worker(lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    failure_events = []
    failure.signals.error.connect(lambda value: failure_events.append(("error", value)))
    failure.signals.finished.connect(lambda: failure_events.append(("finished", None)))
    failure.run()

    assert success_events == [("result", "ready"), ("finished", None)]
    assert failure_events == [("error", "offline"), ("finished", None)]


@pytest.mark.parametrize(
    ("valid", "identifier", "expected"),
    [
        (False, "sync-ignored", []),
        (True, "sync-exact", [("sync", "sync-exact")]),
        (True, None, [("sync", "")]),
    ],
)
def test_dashboard_select_routes_only_valid_exact_session_rows(valid, identifier, expected):
    events = []
    index = SimpleNamespace(
        isValid=lambda: valid,
        siblingAtColumn=lambda _column: SimpleNamespace(data=lambda _role: identifier),
    )
    fake_window = SimpleNamespace(
        focus_session_from_navigator=lambda kind, session_id: events.append((kind, session_id))
    )

    app_module.MainWindow.dashboard_select(fake_window, index)

    assert events == expected


@pytest.mark.parametrize(
    ("valid", "current_kind", "kind", "expected_id", "expected_kind"),
    [
        (False, "sync", "sync", "", "sync"),
        (False, "forward", "sync", "existing", "forward"),
        (True, "forward", "sync", "selected-exact", "sync"),
    ],
)
def test_on_select_preserves_or_updates_exact_selection_state(
    valid, current_kind, kind, expected_id, expected_kind
):
    index = SimpleNamespace(
        isValid=lambda: valid,
        siblingAtColumn=lambda _column: SimpleNamespace(data=lambda _role: "selected-exact"),
    )
    fake_window = SimpleNamespace(
        sync_table=SimpleNamespace(currentIndex=lambda: index),
        forward_table=SimpleNamespace(currentIndex=lambda: index),
        current_kind=current_kind,
        current_id="existing",
        selected_session=lambda _kind: {"identifier": "selected-exact"} if valid else None,
        refresh_detail=lambda _kind: None,
    )

    app_module.MainWindow.on_select(fake_window, kind)

    assert fake_window.current_id == expected_id
    assert fake_window.current_kind == expected_kind


def test_export_monitor_png_handles_cancel_failure_and_success(window, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    events = []
    destinations = iter([("", ""), ("failed.png", ""), ("saved.png", "")])
    monkeypatch.setattr(
        _app_QFileDialog,
        "getSaveFileName",
        lambda *_args: next(destinations),
    )

    class Body:
        def size(self):
            return (640, 480)

        def render(self, _image):
            events.append("render")

    class Scroll:
        def widget(self):
            return Body()

    monkeypatch.setattr(window.pages, "widget", lambda _index: Scroll())
    save_results = iter([False, True])

    class Image:
        def __init__(self, _size):
            pass

        def fill(self, _color):
            events.append("fill")

        def save(self, _path, _format):
            return next(save_results)

    monkeypatch.setattr(monitoring_controller_module, "QPixmap", Image)
    errors = []
    logs = []
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(window, "add_log", logs.append)

    window.export_monitor_png()
    assert events == []
    assert errors == [] and logs == []

    window.export_monitor_png()
    assert errors == ["Could not save PNG image."]
    assert events == ["fill", "render"]

    window.export_monitor_png()
    assert logs == ["Monitoring saved as PNG"]
    assert events == ["fill", "render", "fill", "render"]


def test_poll_tail_handles_missing_empty_new_data_and_read_error():
    events = []

    def submit(work, loaded, *, on_error, on_done):
        try:
            loaded(work())
        except OSError as exc:
            on_error(str(exc))
        finally:
            on_done()

    fake_window = SimpleNamespace(
        tail_file=None,
        stop_tail_file=lambda: events.append("stopped"),
        tail_info=SimpleNamespace(
            setProperty=lambda *_args: None,
            setText=lambda text: events.append(text),
        ),
        tail_lines=SimpleNamespace(epoch=0, extend=lambda lines: events.append(tuple(lines))),
        schedule_tail_render=lambda: events.append("scheduled"),
        submit=submit,
    )

    app_module.MainWindow.poll_tail(fake_window)
    assert events == []

    fake_window.tail_file = SimpleNamespace(
        path="fixture.log",
        last_poll_status="readable",
        last_omitted_lines=0,
        poll=lambda: [],
    )
    app_module.MainWindow.poll_tail(fake_window)
    assert events == ["Monitoring read-only: fixture.log"]

    fake_window.tail_file = SimpleNamespace(
        path="fixture.log",
        last_poll_status="readable",
        last_omitted_lines=0,
        poll=lambda: ["line one", "line two"],
    )
    app_module.MainWindow.poll_tail(fake_window)
    assert events[-3:] == ["Monitoring read-only: fixture.log", ("line one", "line two"), "scheduled"]

    def fail_read():
        raise OSError("permission denied" * 40)

    fake_window.tail_file = SimpleNamespace(path="fixture.log", poll=fail_read)
    app_module.MainWindow.poll_tail(fake_window)
    assert events[-2] == "stopped"
    assert events[-1].startswith("Could not read log: ")
    assert len(events[-1]) == len("Could not read log: ") + 200


@pytest.mark.parametrize(
    ("item", "selector_index", "expected_selection"),
    [
        (None, 1, []),
        (SimpleNamespace(data=lambda _role: "server-exact"), -1, []),
        (SimpleNamespace(data=lambda _role: "server-exact"), 2, [2]),
    ],
)
def test_pick_server_row_selects_only_an_existing_exact_group(
    item, selector_index, expected_selection
):
    selected = []
    fake_window = SimpleNamespace(
        server_overview=SimpleNamespace(item=lambda _row, _column: item),
        server_selector=SimpleNamespace(
            findData=lambda _identifier: selector_index,
            setCurrentIndex=selected.append,
        ),
    )

    app_module.MainWindow.pick_server_row(fake_window, 0, 0)

    assert selected == expected_selection


@pytest.mark.parametrize("reject_replacement", [False, True])
def test_forward_controller_real_planner_and_backend_verify_or_restore(
    tmp_path, monkeypatch, reject_replacement
):
    from mutaui.adapters.mutagen_client import MutagenClient
    from mutaui.services.session_provenance import SessionProvenanceStore

    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    identifier = "forward-original"
    targets = {"source": "tcp:localhost:8080", "destination": "tcp:localhost:80"}
    endpoints = {side: {"endpoint": value} for side, value in targets.items()}
    original = {"identifier": identifier, "socket": {"permissionMode": "0600"}, **endpoints}
    rows = {identifier: original}
    resumed = []
    commands = []
    help_text = (
        "--socket-permission-mode-source --socket-permission-mode-destination "
        "--no-global-configuration --paused"
    )

    class BoundaryClient(MutagenClient):
        def __init__(self, _binary="", *, action_planner=None):
            super().__init__("", action_planner=action_planner)

        def list_sessions(self, _kind):
            return list(rows.values())

        def command(self, arguments, *, timeout, readonly=False):
            if arguments[-1] == "--help":
                return help_text
            commands.append(tuple(arguments))
            if arguments[1] == "terminate":
                del rows[arguments[2]]
                return "terminated"
            is_replacement = "--socket-permission-mode-source=0660" in arguments
            new_id = "forward-new" if is_replacement else "forward-restored"
            row = {"identifier": new_id, "paused": "--paused" in arguments}
            for side, endpoint in endpoints.items():
                prefix = f"--socket-permission-mode-{side}="
                mode = next(arg.removeprefix(prefix) for arg in arguments if arg.startswith(prefix))
                if is_replacement and reject_replacement and side == "source":
                    mode = "0644"
                row[side] = {**endpoint, "socket": {"permissionMode": mode}}
            rows[new_id] = row
            return f"Created session {new_id}"

        def execute_many(self, _kind, _action, identifiers, *, operator_consent):
            assert operator_consent
            resumed.extend(identifiers)

    client = BoundaryClient()
    store = SessionProvenanceStore(tmp_path / "session-provenance.json")
    store.record(identifier, ("forward", "create", *targets.values()))
    logs = []
    window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False, forward_observed_at=datetime.now(_app_UTC), forward=[original]
        ),
        client=client,
        session_provenance=store,
        conf={
            "session_prefs": {
                identifier: {
                    "forward_configuration_proposal": {"source.socket.permissionMode": "0660"}
                }
            }
        },
        favorites={"sync": set(), "forward": set()},
        add_log=logs.append,
        report_error=lambda message: pytest.fail(message),
        refresh=lambda **_kwargs: None,
    )
    window.submit = lambda work, success, _error, done: (success(work()), done())
    monkeypatch.setattr(session_actions_controller_module, "MutagenClient", BoundaryClient)
    monkeypatch.setattr(
        session_actions_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    monkeypatch.setattr(
        _app_QMessageBox, "question", lambda *_args: _app_QMessageBox.StandardButton.Yes
    )
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, title, message: warnings.append((title, message)),
    )

    app_module.MainWindow.review_forward_replacement(window, identifier)

    expected = "forward-restored" if reject_replacement else "forward-new"
    assert list(rows) == resumed == [expected]
    assert not window.pending_action
    assert (store.get("forward-new") is None) is reject_replacement
    assert len(commands) == (4 if reject_replacement else 2)
    if reject_replacement:
        assert warnings == [
            (
                "Replacement not verified",
                "Replacement was not verified.\n\nRestore operation returned session ID: "
                "forward-restored.\n\nNo recovery uncertainty was recorded.\n\n"
                "Technical details were recorded in Action History.",
            )
        ]
    else:
        assert warnings == []


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_type",
        "missing_backend",
        "backend_disabled",
        "missing_instance",
        "unsupported",
        "connected",
    ],
)
def test_health_network_monitor_handles_optional_backend_states(monkeypatch, scenario):
    import sys
    from types import ModuleType

    module = ModuleType("PySide6.QtNetwork")
    connects = []

    if scenario != "missing_type":

        class Information:
            Feature = SimpleNamespace(Reachability="reachability")

            @staticmethod
            def loadDefaultBackend():
                return scenario != "backend_disabled"

            @staticmethod
            def instance():
                if scenario == "missing_instance":
                    return None
                return Information()

            def supports(self, feature):
                return scenario == "connected" and feature == "reachability"

            def reachability(self):
                return "online"

            reachabilityChanged = SimpleNamespace(connect=connects.append)

        if scenario != "missing_backend":
            module.QNetworkInformation = Information
    monkeypatch.setitem(sys.modules, "PySide6.QtNetwork", module)
    fake_window = SimpleNamespace()
    fake_window._health_network_changed = lambda *_args: None

    app_module.MainWindow._attach_health_network_monitor(fake_window)

    if scenario == "connected":
        assert fake_window._health_network_information is not None
        assert fake_window._health_network_reachability == "online"
        assert connects == [fake_window._health_network_changed]
    else:
        assert fake_window._health_network_information is None
        assert fake_window._health_network_reachability is None


@pytest.mark.parametrize("verified", [True, False])
def test_sync_replacement_migrates_verified_provenance_preferences_and_favorite(
    window, tmp_path, monkeypatch, verified
):
    from mutaui.adapters.settings import write_settings

    identifier = "sync-exact-1"
    window.demo = False
    window.pending_action = False
    window.snapshot = SimpleNamespace(
        sessions_stale=False,
        sync_observed_at=datetime.now(_app_UTC),
        sync=[{"identifier": identifier, "labels": {}}],
    )
    window.conf = {
        "session_prefs": {
            identifier: {"configuration_proposal": {"mode": "one-way-safe"}, "note": "retain"}
        }
    }
    window.favorites = {"sync": {identifier}, "forward": set()}
    provenance = []
    monkeypatch.setattr(
        window.session_provenance,
        "get",
        lambda _identifier: SimpleNamespace(
            create_arguments=("sync", "create", "--mode=two-way-safe", "source", "target")
        ),
    )
    monkeypatch.setattr(
        window.session_provenance, "record", lambda new_id, args: provenance.append((new_id, args))
    )
    monkeypatch.setattr(window.client, "command", lambda *_args, **_kwargs: "--mode string")
    finishes = []
    plan = SimpleNamespace(plan_id="plan-replace", target_ids=(identifier,))
    monkeypatch.setattr(window.client.action_planner, "prepare", lambda _request: plan)
    monkeypatch.setattr(window.client, "consent_action_plan", lambda _plan, *, consent: _plan)
    monkeypatch.setattr(
        window.client.action_planner,
        "finish",
        lambda *args, **kwargs: finishes.append((args, kwargs)),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_sync_configuration",
        lambda _session: {"mode": "two-way-safe"},
    )
    new_arguments = ("sync", "create", "--mode=one-way-safe", "source", "target")
    monkeypatch.setattr(
        session_actions_controller_module,
        "render_sync_replacement_arguments",
        lambda *_args: new_arguments,
    )
    monkeypatch.setattr(
        session_actions_controller_module, "from_session_dict", lambda *_args, **_kwargs: object()
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "validate_native_command_snapshot",
        lambda *_args, **_kwargs: SimpleNamespace(snapshot_inputs_complete=True),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "build_reconfiguration_preview",
        lambda *_args, **_kwargs: SimpleNamespace(
            source_sha256="source-hash",
            changes=(
                SimpleNamespace(path="mode", current="two-way-safe", proposed="one-way-safe"),
            ),
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )
    receipt = SimpleNamespace(
        verified=verified,
        new_session_identifier="sync-new" if verified else None,
        restored_session_identifier="sync-restored",
        recovery_uncertain=not verified,
        error="" if verified else "native verification failure",
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "replace_non_project_mutagen_session",
        lambda *_args, **_kwargs: receipt,
    )
    logs = []
    settings_file = tmp_path / "settings.json"
    write_settings(
        settings_file,
        {
            "session_prefs": {"sync-new": {"note": "newer committed note"}},
            "favorites": {"sync": ["sync-new"], "forward": []},
        },
    )
    committed = _app_load_settings(settings_file).values
    monkeypatch.setattr(session_actions_controller_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(
        session_actions_controller_module,
        "write_settings_if_unchanged",
        lambda *_args, **_kwargs: pytest.fail("unexpected second settings write"),
    )
    monkeypatch.setattr(window, "add_log", logs.append)
    errors = []
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(_app_QMessageBox, "critical", lambda *_args: errors.append(_args[-1]))
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, title, message: warnings.append((title, message)),
    )
    if not verified:
        monkeypatch.setattr(session_actions_controller_module, "active_language", lambda: "cs")
    refreshes = []
    monkeypatch.setattr(window, "refresh", lambda **kwargs: refreshes.append(kwargs))
    monkeypatch.setattr(
        window,
        "submit",
        lambda work, on_result, _on_error, on_done: (on_result(work()), on_done()),
    )

    window.review_sync_replacement(identifier)

    # The service owns the durable commit. UI mirrors current disk values and
    # never writes its stale snapshot or creates a second provenance record.
    assert provenance == []
    assert _app_load_settings(settings_file).values == committed
    assert finishes == [], "the service owns execution completion, including failures"
    if verified:
        assert window.conf["session_prefs"] == committed["session_prefs"]
        assert window.favorites["sync"] == {"sync-new"}
        assert any("Replaced exact session" in message for message in logs)
    else:
        assert window.conf["session_prefs"][identifier]["configuration_proposal"]
        assert window.favorites["sync"] == {identifier}
        assert any("Restore session: sync-restored" in message for message in logs)
        assert any("native verification failure" in message for message in logs)
        assert warnings == [
            (
                "Náhrada nebyla ověřena",
                "Náhradu se nepodařilo ověřit.\n\nOperace obnovy vrátila ID relace sync-restored.\n\n"
                "Stav obnovy je nejistý; před pokračováním zkontrolujte Diagnostiku.\n\n"
                "Technické podrobnosti jsou zaznamenány v Historii akcí.",
            )
        ]
    if verified:
        assert warnings == []
    assert refreshes == [{"force": True}]
    assert errors == []
    assert window.pending_action is False


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("demo", "Refresh current native sessions first."),
        ("pending", "Refresh current native sessions first."),
        ("stale_snapshot", "Refresh current native sessions first."),
        ("missing_observation", "Session status is stale. Refresh and review again."),
        ("old_observation", "Session status is stale. Refresh and review again."),
        ("missing_session", "The exact session is no longer loaded."),
        (
            "bad_labels",
            "Project-owned sessions must be changed through their native project workflow.",
        ),
        (
            "project",
            "Project-owned sessions must be changed through their native project workflow.",
        ),
    ],
)
def test_forward_replacement_rejects_stale_or_unsupported_scope(qapp, monkeypatch, mode, expected):
    identifier = "forward-exact-1"
    session = {"identifier": identifier, "labels": {}}
    observed = datetime.now(_app_UTC)
    fake_window = SimpleNamespace(
        demo=mode == "demo",
        pending_action=mode == "pending",
        snapshot=SimpleNamespace(
            sessions_stale=mode == "stale_snapshot",
            forward_observed_at=None if mode == "missing_observation" else observed,
            forward=[] if mode == "missing_session" else [session],
        ),
    )
    if mode == "old_observation":
        fake_window.snapshot.forward_observed_at = datetime(2000, 1, 1, tzinfo=_app_UTC)
    if mode == "bad_labels":
        session["labels"] = ["malformed"]
    if mode == "project":
        session["labels"] = {"io.mutagen.project": "project-1"}
    warnings = []
    monkeypatch.setattr(
        _app_QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )

    app_module.MainWindow.review_forward_replacement(fake_window, identifier)

    assert warnings == [expected]


@pytest.mark.parametrize(
    ("verified", "favorite", "metadata_error", "error"),
    [
        (True, True, False, "replacement warning"),
        (True, False, True, ""),
        (False, True, False, ""),
    ],
)
def test_forward_replacement_applies_proposal_and_migrates_verified_metadata(
    tmp_path, monkeypatch, verified, favorite, metadata_error, error
):
    from mutaui.adapters.settings import write_settings
    from mutaui.services.replacement import ReplacementAuditEvent

    identifier = "forward-exact-1"
    new_identifier = "forward-new-1"
    native_configuration = {"source": {"socket": {"overwriteMode": "leave"}}}
    session = {
        "identifier": identifier,
        "labels": {},
        "paused": True,
        "source": {"socket": {"overwriteMode": "leave"}},
    }
    proposal = {"source.socket.overwriteMode": "overwrite"}
    new_arguments = (
        "forward",
        "create",
        "--socket-overwrite-mode-source=overwrite",
        "source",
        "destination",
    )
    plan = SimpleNamespace(plan_id="forward-plan", target_ids=(identifier,))
    finish_calls = []
    plan_requests = []
    provenance = []
    saved_settings = []
    logs = []
    refreshes = []
    warnings = []
    receipt = SimpleNamespace(
        verified=verified,
        new_session_identifier=new_identifier if verified else None,
        restored_session_identifier="forward-restored",
        recovery_uncertain=not verified,
        error=error,
    )

    class FakeMutagenClient:
        def __init__(self, binary, *, action_planner=None):
            self.binary = binary
            self.action_planner = action_planner

    planner = SimpleNamespace(
        prepare=lambda request: plan_requests.append(request) or plan,
        finish=lambda *args, **kwargs: finish_calls.append((args, kwargs)),
    )

    def submit(work, on_result, _on_error, on_done):
        result = work()
        on_result(result)
        on_done()

    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False,
            forward_observed_at=datetime.now(_app_UTC),
            forward=[session],
        ),
        session_provenance=SimpleNamespace(
            get=lambda _identifier: SimpleNamespace(
                create_arguments=("forward", "create", "source", "destination")
            ),
            record=lambda new_id, args: provenance.append((new_id, args)),
        ),
        conf={
            "session_prefs": {
                identifier: {"forward_configuration_proposal": proposal, "note": "retain"}
            }
        },
        favorites={"sync": set(), "forward": {identifier} if favorite else set()},
        client=SimpleNamespace(
            binary="mutagen",
            action_planner=planner,
            command=lambda *_args, **_kwargs: "forward creation options",
            consent_action_plan=lambda action_plan, *, consent: action_plan,
        ),
        add_log=logs.append,
        report_error=lambda message: pytest.fail(message),
        refresh=lambda **kwargs: refreshes.append(kwargs),
        submit=submit,
    )
    monkeypatch.setattr(session_actions_controller_module, "MutagenClient", FakeMutagenClient)
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_forward_configuration",
        lambda _session: native_configuration,
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "render_forward_replacement_arguments",
        lambda *_args: new_arguments,
    )
    monkeypatch.setattr(
        session_actions_controller_module, "from_session_dict", lambda *_args, **_kwargs: object()
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "validate_native_command_snapshot",
        lambda *_args, **_kwargs: SimpleNamespace(snapshot_inputs_complete=True),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "build_reconfiguration_preview",
        lambda *_args, **_kwargs: SimpleNamespace(
            source_sha256="forward-source-hash",
            changes=(
                SimpleNamespace(
                    path="source.socket.overwriteMode", current="leave", proposed="overwrite"
                ),
            ),
        ),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "replace_non_project_mutagen_session",
        lambda request, _client, *, consent, audit, kind: (
            audit(
                ReplacementAuditEvent(
                    plan_id=plan.plan_id,
                    session_identifier=identifier,
                    phase="replacement",
                    outcome="verified" if verified else "restored",
                    argv_fingerprint="argv-hash",
                    note="test receipt",
                )
            ),
            receipt,
        )[1],
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "settings_path",
        lambda: tmp_path / "settings.json",
    )
    settings_file = tmp_path / "settings.json"
    write_settings(
        settings_file,
        {
            "session_prefs": {new_identifier: {"note": "newer committed note"}},
            "favorites": {"sync": [], "forward": [new_identifier] if favorite else []},
        },
    )
    committed = _app_load_settings(settings_file).values
    if metadata_error:
        settings_file.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(
        session_actions_controller_module,
        "write_settings_if_unchanged",
        lambda _path, data, *, expected_sha256: saved_settings.append(data),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_args: _app_QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "warning",
        lambda _parent, title, message: warnings.append((title, message)),
    )

    app_module.MainWindow.review_forward_replacement(fake_window, identifier)

    assert plan_requests[0].action == "forward_reconfigure"
    assert plan_requests[0].argv == new_arguments
    assert finish_calls == [], "the service owns execution completion, including failures"
    assert refreshes == [{"force": True}]
    assert fake_window.pending_action is False
    assert provenance == []
    assert saved_settings == []
    if verified:
        assert warnings == []
    else:
        assert len(warnings) == 1
        assert warnings[0][0] == "Replacement not verified"
        assert "forward-restored" in warnings[0][1]
        assert "Recovery is uncertain; review Diagnostics" in warnings[0][1]
        assert "Action History" not in warnings[0][1]
    if verified and not metadata_error:
        assert fake_window.conf["session_prefs"] == committed["session_prefs"]
        assert bool(fake_window.favorites["forward"]) is favorite
        assert fake_window.favorites["forward"] == ({new_identifier} if favorite else set())
        assert (
            any(error in message for message in logs)
            if error
            else not any("replacement warning" in message for message in logs)
        )
    else:
        assert fake_window.conf["session_prefs"][identifier]["forward_configuration_proposal"]
        assert fake_window.favorites["forward"] == ({identifier} if favorite else set())
        if metadata_error:
            assert any("local metadata could not be reloaded" in message for message in logs)
            assert settings_file.read_text(encoding="utf-8") == "{broken"
        else:
            assert any("forward-restored" in message for message in logs)


@pytest.mark.parametrize(
    "mode",
    [
        "missing_provenance",
        "missing_proposal",
        "missing_native_configuration",
        "incomplete_inputs",
        "no_changes",
        "cancel_review",
        "recreate_nested_configuration",
    ],
)
def test_forward_replacement_rejects_unreproducible_or_cancelled_plans(tmp_path, monkeypatch, mode):
    identifier = "forward-exact-1"
    session = {
        "identifier": identifier,
        "labels": {},
        "source": {"socket": {"overwriteMode": "leave"}},
    }
    native_configuration = (
        {"source": "invalid"}
        if mode == "recreate_nested_configuration"
        else {"source": {"socket": {"overwriteMode": "leave"}}}
    )
    proposals = {} if mode == "missing_proposal" else {"source.socket.overwriteMode": "overwrite"}
    cancelled = []
    errors = []
    planner = SimpleNamespace(
        prepare=lambda _request: SimpleNamespace(plan_id="forward-plan"),
        cancel=cancelled.append,
    )
    fake_window = SimpleNamespace(
        demo=False,
        pending_action=False,
        snapshot=SimpleNamespace(
            sessions_stale=False,
            forward_observed_at=datetime.now(_app_UTC),
            forward=[session],
        ),
        session_provenance=SimpleNamespace(
            get=lambda _identifier: (
                None
                if mode == "missing_provenance"
                else SimpleNamespace(
                    create_arguments=("forward", "create", "source", "destination")
                )
            )
        ),
        conf={"session_prefs": {identifier: {"forward_configuration_proposal": proposals}}},
        client=SimpleNamespace(
            binary="mutagen",
            action_planner=planner,
            command=lambda *_args, **_kwargs: "forward create help",
            consent_action_plan=lambda plan, *, consent: plan,
        ),
        report_error=errors.append,
        submit=lambda _work, _on_result, _on_error, on_done: on_done(),
    )
    monkeypatch.setattr(session_actions_controller_module, "MutagenClient", lambda *_a, **_k: None)
    monkeypatch.setattr(
        session_actions_controller_module, "settings_path", lambda: tmp_path / "settings.json"
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "extract_forward_configuration",
        lambda _session: {} if mode == "missing_native_configuration" else native_configuration,
    )
    monkeypatch.setattr(
        session_actions_controller_module, "render_forward_replacement_arguments", lambda *_a: ()
    )
    monkeypatch.setattr(
        session_actions_controller_module, "from_session_dict", lambda *_a, **_k: object()
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "validate_native_command_snapshot",
        lambda *_a, **_k: SimpleNamespace(snapshot_inputs_complete=mode != "incomplete_inputs"),
    )
    monkeypatch.setattr(
        session_actions_controller_module,
        "build_reconfiguration_preview",
        lambda *_a, **_k: SimpleNamespace(
            source_sha256="source-hash",
            changes=(
                ()
                if mode == "no_changes"
                else (
                    SimpleNamespace(
                        path="source.socket.overwriteMode", current="leave", proposed="overwrite"
                    ),
                )
            ),
        ),
    )
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *_a, **_k: (
            _app_QMessageBox.StandardButton.No
            if mode == "cancel_review"
            else _app_QMessageBox.StandardButton.Yes
        ),
    )

    app_module.MainWindow._review_forward_replacement(
        fake_window, identifier, help_text="forward create help"
    )

    if mode == "cancel_review":
        assert cancelled == ["forward-plan"]
        assert errors == []
    elif mode == "recreate_nested_configuration":
        assert errors == []
        assert fake_window.pending_action is False
    else:
        assert len(errors) == 1
        assert cancelled == []


@pytest.mark.parametrize("language", ["en", "cs"])
def test_navigator_commands_are_localized_and_searchable_in_both_languages(
    window, monkeypatch, language
):
    cases = (
        (("doctor", None, None), "Open Doctor", "Otevřít diagnostiku relací"),
        (("open_project", None, None), "Open native project…", "Otevřít projekt Mutagenu…"),
        (
            ("focus_session", "sync", "sync_demo_alpha"),
            "Focus sync: web-project",
            "Přejít na synchronizaci: web-project",
        ),
        (
            ("focus_session", "forward", "fwrd_demo"),
            "Focus forward: database-tunnel",
            "Přejít na přesměrování: database-tunnel",
        ),
        (
            ("flush_session", "sync", "sync_demo_alpha"),
            "Flush sync: web-project",
            "Synchronizovat nyní: web-project",
        ),
    )

    class Navigator(QuickNavigator):
        def exec(self):
            for command, english, czech in cases:
                expected = czech if language == "cs" else english
                for query in (english, czech):
                    self.filter(query)
                    results = {}
                    for row in range(self.list.count()):
                        item = self.list.item(row)
                        payload = item.data(Qt.ItemDataRole.UserRole)
                        if isinstance(payload, tuple):
                            results[payload[1:]] = item.text()
                    assert results.get(command) == expected
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(pages_controller_module, "QuickNavigator", Navigator)
    previous_language = _app_active_language()
    try:
        window.apply_ui_language(language)
        with monkeypatch.context() as scoped:
            scoped.setattr(window, "demo", False)
            window.open_navigator()
    finally:
        _app_set_active_language(previous_language)
