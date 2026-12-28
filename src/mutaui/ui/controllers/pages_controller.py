"""Main navigation pages and logging mixin for MainWindow."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, QTime, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QBoxLayout,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from mutaui.adapters.log_stream import FileTail
from mutaui.adapters.mutagen_client import classify
from mutaui.services.alert_engine import AlertEngine
from mutaui.services.event_log_view import EVENT_VIEW_BLOCK_LIMIT
from mutaui.services.snapshot_status import daemon_connection_failed
from mutaui.ui.formatters import write_settings
from mutaui.ui.localization import (
    _LOCALIZED_ITEM_ROLE,
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.text_export import write_text_export
from mutaui.ui.quick_navigator import QuickNavigator
from mutaui.ui.settings_registry import setting_tooltip
from mutaui.ui.theme_constants import AMBER, BLUE, BORDER, RED, TEAL, TEXT
from mutaui.ui.widgets.basic import (
    add_localized_item,
    add_localized_items,
    add_localized_row,
    add_localized_tab,
    append_plain_text_preserving_view,
    button,
    card,
    label,
    localized_button,
    localized_checkbox,
    localized_label,
    scroll_page,
    set_themed_style,
)
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.widgets.graph import Graph
from mutaui.ui.widgets.health_ring import HealthRing
from mutaui.ui.widgets.session_table import SessionStatusDelegate, SessionTableModel
from mutaui.ui.widgets.stroke_icons import set_stroke_icon


class PagesMixin:
    tail_file: FileTail | None = None

    def recover_daemon(self: Any) -> None:
        if self.demo:
            return
        state = self.snapshot.daemon_state
        if state == "unconfigured":
            self.set_page(5)
        elif self.start_button.isEnabled() and not self.pending_action:
            self.daemon_action("start")
        elif state == "unavailable" and not daemon_connection_failed(self.snapshot):
            self.set_page(7)

    def dashboard_page(self: Any) -> QScrollArea:
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setMaximumWidth(1800)
        body.setObjectName("scrollbody")
        l = QVBoxLayout(body)
        l.setContentsMargins(0, 3, 2, 12)
        l.setSpacing(15)
        hero, hl = card()
        hero.setObjectName("overviewLead")
        hl.setContentsMargins(21, 14, 21, 14)
        htop = self.overview_hero_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        textblock = QVBoxLayout()
        textblock.setSpacing(6)
        eyebrow = FlowLayout()
        eyebrow.setSpacing(10)
        eyebrow.addWidget(label("Mutagen service", size=12, bold=True))
        self.hero_badge = label("", muted=True, size=11)
        self.hero_badge.setWordWrap(True)
        eyebrow.addWidget(self.hero_badge)
        textblock.addLayout(eyebrow)
        self.hero_title = label("Checking connection…", size=26, bold=True)
        self.hero_title.setWordWrap(True)
        textblock.addWidget(self.hero_title)
        self.hero_sub = label("Checking daemon and active session status", muted=True)
        self.hero_sub.setWordWrap(True)
        textblock.addWidget(self.hero_sub)
        htop.addLayout(textblock, 1)
        quick_actions = FlowLayout()
        create_sync = button("New sync", lambda: self.create_session("sync"), kind="primary")
        set_stroke_icon(create_sync, "plus")
        create_sync.setProperty("mutauiActionId", "overviewCreateSync")
        create_forward = button("New forward", lambda: self.create_session("forward"))
        set_stroke_icon(create_forward, "forwarding")
        self._command_static_buttons.extend((create_sync, create_forward))
        create_forward.setObjectName("overviewCreateForward")
        if self.demo:
            set_localized_tooltip(create_sync, "Actions are disabled in demo mode.")
            set_localized_tooltip(create_forward, "Actions are disabled in demo mode.")
        daemon_btn = button("Manage Daemon  →", partial(self.set_page, 4), kind="quiet")
        set_localized_tooltip(daemon_btn, "Go to the Daemon page to start, stop, or register it")
        self.overview_recovery = button("Start Mutagen daemon", self.recover_daemon, kind="primary")
        self.overview_recovery.hide()
        quick_actions.addWidget(self.overview_recovery)
        quick_actions.addWidget(create_sync)
        quick_actions.addWidget(create_forward)
        quick_actions.addWidget(daemon_btn)
        textblock.addLayout(quick_actions)
        self.health_ring = HealthRing(hero)
        set_localized_tooltip(self.health_ring, "Share of sessions without errors")
        htop.addWidget(self.health_ring)
        hl.addLayout(htop)
        l.addWidget(hero)
        metric_card, metric_box = card()
        metric_box.setContentsMargins(8, 8, 8, 10)
        metric_box.setSpacing(6)
        metrics = self.overview_metrics = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        metrics.setSpacing(0)
        self.metric_widgets = {}
        self.overview_metric_dividers = []
        for key, title, color in [
            ("all", "Total Sessions", TEXT),
            ("running", "Active", TEAL),
            ("paused", "Paused", AMBER),
            ("errors", "Issues", RED),
        ]:
            if key != "all":
                divider = QFrame()
                divider.setObjectName("metricDivider")
                divider.setFixedWidth(1)
                metrics.addWidget(divider)
                self.overview_metric_dividers.append(divider)
            f = QWidget()
            c = QVBoxLayout(f)
            c.setContentsMargins(12, 4, 12, 2)
            c.setSpacing(0)
            c.addWidget(label(title, muted=True, size=12, bold=True))
            val = localized_button("—")
            val.setObjectName("metricValue")
            val.setCursor(Qt.CursorShape.PointingHandCursor)
            set_localized_accessible_name(val, f"{title}. Open matching sessions")
            set_localized_tooltip(val, "Choose Sync or Forwarding sessions")
            val.setStyleSheet(
                f"QPushButton#metricValue {{ color:{color}; font-size:30px; font-weight:700; "
                "background:transparent; border:1px solid transparent; border-radius:7px; padding:2px 0; text-align:left; }"
                f"QPushButton#metricValue:hover {{ background:#303F56; border-color:{BORDER}; }}"
                f"QPushButton#metricValue:focus {{ border-color:{BLUE}; }}"
            )
            val.setProperty("mutauiBaseStyleSheet", val.styleSheet())
            val.clicked.connect(lambda _checked=False, k=key: self.show_metric_menu(k))
            c.addWidget(val)
            self.metric_widgets[key] = val
            metrics.addWidget(f, 1)
        metric_box.addLayout(metrics)
        self.overview_scope_label = label(
            "Scope · checking sync and forwarding freshness…",
            muted=True,
            size=11,
        )
        self.overview_scope_label.setWordWrap(True)
        self.overview_scope_label.setContentsMargins(12, 0, 12, 0)
        metric_box.addWidget(self.overview_scope_label)
        l.addWidget(metric_card)
        graphs = self.overview_charts = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        graphs.setSpacing(14)
        cpu_card, self.cpu_chart, self.cpu_value = self.graph_card("CPU", "%", BLUE)
        mem_card, self.mem_chart, self.mem_value = self.graph_card("RAM", "MB", TEAL)
        # Keep the C++ owner (QFrame) alive until Qt takes ownership via addWidget.
        # Fetching graph.parentWidget() from a discarded Python frame caused
        # libshiboken: Internal C++ object (Graph) already deleted on Windows.
        graphs.addWidget(cpu_card, 1)
        graphs.addWidget(mem_card, 1)
        recent, rr = card()
        titlebar = self.overview_titlebar = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        recent_title = label("Sessions", size=16, bold=True)
        recent_title.setWordWrap(True)
        titlebar.addWidget(recent_title, 1)
        self.dashboard_sync_all_button = button(
            "All Sync Sessions →", partial(self.set_page, 1), kind="quiet"
        )
        set_stroke_icon(self.dashboard_sync_all_button, "sync")
        set_localized_accessible_name(self.dashboard_sync_all_button, "All Sync Sessions →")
        set_localized_tooltip(self.dashboard_sync_all_button, "All Sync Sessions →")
        titlebar.addWidget(self.dashboard_sync_all_button)
        rr.addLayout(titlebar)
        self.dashboard_table = self.make_session_table(
            ["NAME", "STATUS", "ALPHA", "BETA"],
            height=178,
            stretch_columns=(0, 2, 3),
            dashboard=True,
        )
        set_localized_tooltip(
            self.dashboard_table, "Press Enter or double-click to view sync details"
        )
        self.dashboard_forward_table = self.make_session_table(
            ["NAME", "STATUS", "SOURCE", "DESTINATION"],
            height=178,
            stretch_columns=(0, 2, 3),
            kind="forward",
            dashboard=True,
        )
        set_localized_tooltip(
            self.dashboard_forward_table, "Press Enter or double-click to view forwarding details"
        )
        self.dashboard_forward_summary = label("—", size=11)
        self.dashboard_forward_summary.setWordWrap(True)
        self.dashboard_forward_all_button = button(
            "All Forwarding Sessions →", partial(self.set_page, 2), kind="quiet"
        )
        set_stroke_icon(self.dashboard_forward_all_button, "forwarding")
        set_localized_accessible_name(
            self.dashboard_forward_all_button, "All Forwarding Sessions →"
        )
        set_localized_tooltip(self.dashboard_forward_all_button, "All Forwarding Sessions →")
        titlebar.addWidget(self.dashboard_forward_all_button)
        self.dashboard_forward_all_button.hide()
        self.overview_session_tabs = tabs = QTabWidget()
        add_localized_tab(tabs, self.dashboard_table, "Sync")
        forward_page = QWidget()
        forward_layout = QVBoxLayout(forward_page)
        forward_layout.setContentsMargins(0, 0, 0, 0)
        forward_layout.addWidget(self.dashboard_forward_table)
        forward_layout.addWidget(self.dashboard_forward_summary)
        forward_layout.addStretch(1)
        add_localized_tab(tabs, forward_page, "Forwarding")
        tabs.currentChanged.connect(self._show_overview_session_action)
        rr.addWidget(tabs)
        for kind, table in (
            ("sync", self.dashboard_table),
            ("forward", self.dashboard_forward_table),
        ):
            table.doubleClicked.connect(lambda index, k=kind: self.dashboard_select(index, k))
            for key in ("Return", "Enter"):
                shortcut = QShortcut(
                    QKeySequence(key), table, context=Qt.ShortcutContext.WidgetShortcut
                )
                shortcut.activated.connect(
                    lambda t=table, k=kind: self.dashboard_select(t.currentIndex(), k)
                )
        overview_body = self.overview_body = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        overview_body.setSpacing(16)
        overview_body.addWidget(recent, 2, Qt.AlignmentFlag.AlignTop)
        resources = QWidget()
        resource_layout = QVBoxLayout(resources)
        resource_layout.setContentsMargins(0, 0, 0, 0)
        resource_layout.setSpacing(8)
        activity = self.overview_activity = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        activity.addWidget(label("Resource usage", size=18, bold=True))
        activity.addStretch()
        self.dashboard_monitoring_button = button(
            "Open monitoring", partial(self.set_page, 6), kind="quiet"
        )
        set_stroke_icon(self.dashboard_monitoring_button, "monitoring")
        set_localized_accessible_name(self.dashboard_monitoring_button, "Open monitoring")
        set_localized_tooltip(self.dashboard_monitoring_button, "Open monitoring")
        activity.addWidget(self.dashboard_monitoring_button)
        resource_layout.addLayout(activity)
        resource_layout.addLayout(graphs)
        self.overview_history_warning = localized_label("")
        self.overview_history_warning.setObjectName("overviewHistoryWarning")
        self.overview_history_warning.setWordWrap(True)
        self.overview_history_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.overview_history_warning.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.overview_history_warning.hide()
        resource_layout.addWidget(self.overview_history_warning)
        history_label = label("History since launch · current value", muted=True, size=11)
        history_label.setWordWrap(True)
        resource_layout.addWidget(history_label)
        overview_body.addWidget(resources, 1, Qt.AlignmentFlag.AlignTop)
        l.addLayout(overview_body)
        l.addStretch()
        page.setWidget(body)
        return page

    def _show_overview_session_action(self: Any, index: int) -> None:
        self.dashboard_sync_all_button.setVisible(index == 0)
        self.dashboard_forward_all_button.setVisible(index == 1)

    def show_metric_menu(self: Any, metric_key: str) -> None:
        sessions_by_kind = {"sync": self.snapshot.sync, "forward": self.snapshot.forward}
        metric_titles = {
            "all": "All Sessions",
            "running": "Active / Working",
            "paused": "Paused",
            "errors": "Issues",
        }
        state_sets = {"running": {"active", "busy"}, "paused": {"paused"}, "errors": {"error"}}
        menu = QMenu(self)
        for kind, title in (("sync", "Sync"), ("forward", "Forwarding")):
            sessions = sessions_by_kind[kind]
            wanted = state_sets.get(metric_key)
            count = sum(not wanted or classify(session, kind)[0] in wanted for session in sessions)
            label = translate_text(title, active_language())
            metric = translate_text(metric_titles[metric_key], active_language())
            action = menu.addAction(f"{label} · {metric} ({count})")
            if action is not None:
                action.triggered.connect(
                    lambda _checked=False, k=kind, m=metric_key: self.open_metric_sessions(k, m)
                )
        button = self.metric_widgets[metric_key]
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def open_metric_sessions(self: Any, kind: str, metric_key: str) -> None:
        self.set_page(1 if kind == "sync" else 2)
        self.reset_session_filters(
            kind, {"all": 0, "running": 3, "paused": 4, "errors": 5}[metric_key]
        )

    def reset_session_filters(
        self: Any, kind: str, state_index: int = 0, *, focus_search: bool = False
    ) -> None:
        filters = self.sync_state_filter if kind == "sync" else self.forward_state_filter
        search = self.sync_search if kind == "sync" else self.forward_search
        favorites = self.sync_favorites_only if kind == "sync" else self.forward_favorites_only
        if kind == "sync":
            with QSignalBlocker(self.sync_server_filter):
                self.sync_server_filter.setCurrentIndex(0)
        with QSignalBlocker(search), QSignalBlocker(favorites), QSignalBlocker(filters):
            search.clear()
            favorites.setChecked(False)
            filters.setCurrentIndex(state_index)
        self.filter_table(kind)
        if focus_search:
            search.setFocus()

    def session_state_filter_changed(self: Any, kind: str) -> None:
        self.filter_table(kind)

    def graph_card(self: Any, title: str, suffix: str, color: str) -> tuple[QFrame, Graph, QLabel]:
        f, vl = card()
        vl.setContentsMargins(15, 11, 15, 10)
        vl.setSpacing(0)
        top = QHBoxLayout()
        graph_title = label("", muted=True, size=12)
        set_localized_text(
            graph_title, f"{title} · Mutagen processes", czech=f"{title} · Procesy Mutagenu"
        )
        graph_title.setWordWrap(True)
        top.addWidget(graph_title, 1)
        value = label("—", size=20, bold=True)
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        set_themed_style(value, f"color:{color};font-size:20px;font-weight:700")
        top.addWidget(value, 2)
        vl.addLayout(top)
        graph = Graph(color, f, unit="percent" if suffix == "%" else "memory")
        graph.set_accessible_name(
            f"{title} · Mutagen processes", czech=f"{title} · Procesy Mutagenu"
        )
        graph.setMinimumHeight(116)
        vl.addWidget(graph)
        return f, graph, value

    def make_table(
        self: Any, headers: Sequence[str], height: int = 370, *, stretch_columns: Iterable[int] = ()
    ) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        set_localized_accessible_name(table, "Data table")
        for column, source_header in enumerate(headers):
            header_item = QTableWidgetItem(translate_text(source_header, active_language()))
            header_item.setData(_LOCALIZED_ITEM_ROLE, source_header)
            table.setHorizontalHeaderItem(column, header_item)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(46)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        stretch_columns = set(stretch_columns)
        for column in range(len(headers)):
            mode = (
                QHeaderView.ResizeMode.Stretch
                if column in stretch_columns
                else QHeaderView.ResizeMode.ResizeToContents
            )
            header.setSectionResizeMode(column, mode)
        table.setMinimumHeight(height)
        table.setSortingEnabled(True)
        header.setMinimumSectionSize(85)
        table.setWordWrap(False)
        table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return table

    def make_session_table(
        self: Any,
        headers: Sequence[str],
        height: int = 370,
        *,
        stretch_columns: Iterable[int] = (),
        kind: str = "sync",
        dashboard: bool = False,
    ) -> QTableView:
        table = QTableView()
        table.setObjectName("sessionTable")
        set_localized_accessible_name(
            table,
            "Forwarding sessions table" if kind == "forward" else "Sync sessions table",
        )
        model = SessionTableModel(headers, kind, dashboard=dashboard, parent=table)
        table.setModel(model)
        table.setItemDelegateForColumn(1, SessionStatusDelegate(table))
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(46)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column in range(len(headers)):
            mode = (
                QHeaderView.ResizeMode.Stretch
                if column in set(stretch_columns)
                else QHeaderView.ResizeMode.ResizeToContents
            )
            header.setSectionResizeMode(column, mode)
        table.setMinimumHeight(height)
        table.setSortingEnabled(True)
        header.setMinimumSectionSize(52 if dashboard else 85)
        table.setWordWrap(False)
        table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return table

    def sessions_page(self: Any, kind: str) -> QScrollArea:
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        root = QWidget()
        root.setMaximumWidth(1800)
        root.setObjectName("scrollbody")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 3, 6, 12)
        layout.setSpacing(16)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        table_frame, table_l = card()
        row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        setattr(self, f"{kind}_session_header", row)
        summary_box = QVBoxLayout()
        summary_box.setSpacing(3)
        summary_box.addWidget(
            label("Sample Sessions" if self.demo else "Current Sessions", size=19, bold=True)
        )
        summary = label("No sessions loaded yet", muted=True)
        summary.setWordWrap(True)
        summary_box.addWidget(summary)
        setattr(self, f"{kind}_session_summary", summary)
        row.addLayout(summary_box, 1)
        new_btn = button(
            "New sync" if kind == "sync" else "New forward",
            partial(self.create_session, kind),
            kind="primary",
        )
        set_stroke_icon(new_btn, "plus")
        self._command_static_buttons.append(new_btn)
        set_localized_tooltip(new_btn, "Ctrl+N — Create a session with the wizard")
        row.addWidget(new_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        table_l.addLayout(row)
        bulk_row = FlowLayout()
        if kind == "sync":
            sync_now_btn = button(
                "Sync all now",
                partial(self.bulk_action, "sync", "flush", "all"),
            )
            set_localized_tooltip(
                sync_now_btn, "Starts a sync cycle for all active (unpaused) sessions"
            )
            bulk_row.addWidget(sync_now_btn)
            self._command_static_buttons.append(sync_now_btn)
        pause_btn = button("Pause all", partial(self.bulk_action, kind, "pause", "all"))
        set_localized_tooltip(pause_btn, "Pauses all active sessions of this type")
        bulk_row.addWidget(pause_btn)
        resume_btn = button("Resume all", partial(self.bulk_action, kind, "resume", "all"))
        set_localized_tooltip(resume_btn, "Resumes all paused or errored sessions")
        bulk_row.addWidget(resume_btn)
        self._command_static_buttons.extend((pause_btn, resume_btn))
        search = QLineEdit()
        search.setClearButtonEnabled(True)
        set_localized_placeholder(search, "Search sessions…")
        set_localized_accessible_name(search, "Search sessions by name, endpoint, or status…")
        search.setMinimumWidth(210)
        search.setMaximumWidth(340)
        set_localized_tooltip(search, "Searches session names, endpoints, and statuses")
        search.textChanged.connect(partial(self.filter_table, kind))
        filter_row = FlowLayout()
        filter_row.addWidget(search)
        if kind == "sync":
            self.sync_server_filter = QComboBox()
            add_localized_item(self.sync_server_filter, "All Servers", "__all__")
            self.sync_server_filter.setMinimumWidth(155)
            set_localized_tooltip(self.sync_server_filter, "Filter by remote host")
            set_localized_accessible_name(self.sync_server_filter, "Filter by remote host")
            self.sync_server_filter.currentIndexChanged.connect(
                lambda _=None: self.filter_table("sync")
            )
            filter_row.addWidget(self.sync_server_filter)
        states = QComboBox()
        add_localized_items(
            states,
            [
                "All Statuses",
                "Active",
                "Working",
                "Active / Working",
                "Paused",
                "Issue",
                "Disconnected",
            ],
        )
        states.setMinimumWidth(140)
        set_localized_tooltip(states, "Filter sessions by current status")
        set_localized_accessible_name(states, "Filter sessions by current status")
        states.currentIndexChanged.connect(
            lambda _=None, k=kind: self.session_state_filter_changed(k)
        )
        filter_row.addWidget(states)
        favorites_only = localized_checkbox("Favorites only")
        set_localized_tooltip(favorites_only, "Show only sessions marked as favorites")
        favorites_only.toggled.connect(lambda _checked, k=kind: self.filter_table(k))
        filter_row.addWidget(favorites_only)
        table_l.addLayout(filter_row)
        if kind == "sync":
            self.sync_favorites_only = favorites_only
        else:
            self.forward_favorites_only = favorites_only
        if kind == "sync":
            self.sync_state_filter = states
        else:
            self.forward_state_filter = states
        if kind == "sync":
            self.sync_search = search
        else:
            self.forward_search = search
        fields = (
            ["NAME", "STATUS", "ALPHA", "BETA", "CONFLICTS"]
            if kind == "sync"
            else ["NAME", "STATUS", "SOURCE", "DESTINATION", "CONNECTION"]
        )
        table = self.make_session_table(fields, 225, stretch_columns=(0, 2, 3), kind=kind)
        table.selectionModel().currentChanged.connect(lambda *_args, k=kind: self.on_select(k))
        table.selectionModel().selectionChanged.connect(lambda *_args, k=kind: self.on_select(k))
        table.doubleClicked.connect(lambda index, k=kind: self.session_double_click(k, index))
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(
            lambda point, k=kind: self.session_context_menu(k, point)
        )
        menu_shortcut = QShortcut(QKeySequence("Shift+F10"), table)
        menu_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        menu_shortcut.activated.connect(partial(self.open_current_session_menu, kind))
        table.setMinimumHeight(0)
        table.setMaximumHeight(16777215)
        filter_feedback_row = FlowLayout()
        filter_feedback = label("No sessions match these filters.", muted=True)
        filter_feedback.setObjectName(f"{kind}FilterFeedback")
        filter_feedback.hide()
        filter_feedback_row.addWidget(filter_feedback)
        clear_filters = button(
            "Clear filters", partial(self.reset_session_filters, kind, focus_search=True), kind="quiet"
        )
        clear_filters.setObjectName(f"{kind}ClearFilters")
        clear_filters.hide()
        filter_feedback_row.addWidget(clear_filters)
        details_button = button(
            "Show details · Alt+D", partial(self.go_to_session_details, kind), kind="quiet"
        )
        details_button.setEnabled(False)
        details_button.hide()
        table_l.addLayout(filter_feedback_row)
        selection_hint = label("Select a session to see its details and actions.", muted=True)
        selection_hint.setObjectName(f"{kind}SelectionHint")
        set_localized_accessible_name(
            selection_hint, "Select a session to see its details and actions."
        )
        selection_hint.setMinimumHeight(details_button.sizeHint().height())
        selection_hint.setWordWrap(True)
        selection_hint.hide()
        selection_row = QHBoxLayout()
        selection_row.addWidget(details_button)
        selection_row.addWidget(selection_hint)
        selection_row.addStretch(1)
        table_l.addLayout(selection_row)
        table_l.addWidget(table)
        details_shortcut = QShortcut(QKeySequence("Alt+D"), page)
        details_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        details_shortcut.activated.connect(details_button.click)

        empty_frame = QFrame()
        empty_frame.setObjectName(f"{kind}EmptyStateFrame")
        empty_l = QVBoxLayout(empty_frame)
        empty_l.setContentsMargins(24, 28, 24, 28)
        empty_l.setSpacing(10)
        empty_l.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        empty_icon = label("⇄" if kind == "sync" else "↗", size=26)
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_l.addWidget(empty_icon)

        heading_en = "No sync sessions yet" if kind == "sync" else "No port forwarding sessions yet"
        heading_cs = (
            "Zatím žádné synchronizace" if kind == "sync" else "Zatím žádná přesměrování portů"
        )
        empty_heading = label(heading_en, size=14, bold=True)
        empty_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_localized_text(empty_heading, heading_en, czech=heading_cs)
        empty_l.addWidget(empty_heading)

        desc_en = (
            "Create a sync session to start synchronizing files between endpoints.\nTip: You can also drag and drop any folder directly into this window."
            if kind == "sync"
            else "Create a forwarding session to forward network ports between endpoints."
        )
        desc_cs = (
            "Vytvořte synchronizaci pro přenos souborů mezi koncovými body.\nTip: Libovolnou složku můžete také přetáhnout přímo do tohoto okna."
            if kind == "sync"
            else "Vytvořte přesměrování pro spojení síťových portů mezi koncovými body."
        )
        empty_desc = label(desc_en, muted=True)
        empty_desc.setWordWrap(True)
        empty_desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_localized_text(empty_desc, desc_en, czech=desc_cs)
        empty_l.addWidget(empty_desc)

        btn_en = (
            "+ Create first sync session" if kind == "sync" else "+ Create first forwarding session"
        )
        btn_cs = (
            "+ Vytvořit první synchronizaci" if kind == "sync" else "+ Vytvořit první přesměrování"
        )
        empty_actions = QHBoxLayout()
        empty_actions.setSpacing(10)
        empty_actions.setAlignment(Qt.AlignmentFlag.AlignCenter)

        empty_create_btn = button(
            btn_en,
            partial(self.create_session, kind),
            kind="primary",
        )
        set_localized_text(empty_create_btn, btn_en, czech=btn_cs)
        empty_actions.addWidget(empty_create_btn)

        empty_diag_btn = button(
            "Troubleshoot…",
            self.open_troubleshooter,
        )
        set_localized_text(empty_diag_btn, "Troubleshoot…", czech="Řešení potíží…")
        set_localized_tooltip(
            empty_diag_btn, "Check Mutagen connection and diagnose issues (Ctrl+D)"
        )
        empty_actions.addWidget(empty_diag_btn)

        empty_l.addLayout(empty_actions)
        setattr(self, f"{kind}_empty_heading", empty_heading)
        setattr(self, f"{kind}_empty_description", empty_desc)
        setattr(self, f"{kind}_empty_create_button", empty_create_btn)
        setattr(self, f"{kind}_empty_default_text", (heading_en, heading_cs, desc_en, desc_cs))
        empty_frame.setVisible(False)
        table_l.addWidget(empty_frame)
        table_l.addSpacing(8)
        bulk_scope = label(
            "Bulk actions can also affect sessions hidden by filters.", muted=True, size=11
        )
        bulk_scope.setWordWrap(True)
        table_l.addWidget(bulk_scope)
        table_l.addLayout(bulk_row)

        workspace = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        workspace.setSpacing(14)
        workspace.addWidget(table_frame, 3, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(workspace)

        detail, dl = card()
        # Keep the card's minimum height in sync with wrapped detail content so
        # the outer page scroll area can expose the whole label on every platform.
        dl.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        hd = QHBoxLayout()
        detail_title = label("Select a session", size=17, bold=True)
        detail_title.setWordWrap(True)
        hd.addWidget(detail_title, 1)
        hd.addStretch()
        detail_tag = label("", muted=True)
        hd.addWidget(detail_tag)
        dl.addLayout(hd)
        details = localized_label("Session details and controls appear after you select a session.")
        details.setTextFormat(Qt.TextFormat.RichText)
        details.setWordWrap(True)
        details.setObjectName("sessionDetails")
        details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        details.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        detail_policy = details.sizePolicy()
        detail_policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        detail_policy.setHeightForWidth(True)
        details.setSizePolicy(detail_policy)
        progress = QProgressBar()
        progress.setRange(0, 100)
        progress.setTextVisible(True)
        progress.setVisible(False)
        dl.addWidget(progress)
        selection_actions = QWidget()
        selection_actions.hide()
        actions_layout = QVBoxLayout(selection_actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(9)
        dl.addWidget(selection_actions)
        utility_controls = FlowLayout()
        favorite_button = button("☆ Add to Favorites", partial(self.toggle_favorite, kind))
        favorite_button.setEnabled(False)
        if kind == "sync":
            self.sync_autostart_button = button(
                "Start at sign-in: checking…", self.toggle_sync_startup
            )
            set_localized_tooltip(
                self.sync_autostart_button,
                "Uses native pause/resume and daemon registration; turning this off pauses sync immediately.",
            )
            startup_line = QHBoxLayout()
            startup_line.addWidget(self.sync_autostart_button)
            startup_line.addStretch()
            self.sync_autostart_note = label("", muted=True, size=10)
            self.sync_autostart_note.setWordWrap(True)
        controls = QGridLayout()
        controls.setHorizontalSpacing(10)
        controls.setVerticalSpacing(10)
        destructive_controls = FlowLayout()
        control_buttons = {}
        actions = (
            [("pause", "Pause"), ("resume", "Resume"), ("flush", "Sync now")]
            if kind == "sync"
            else [("pause", "Pause"), ("resume", "Resume")]
        )
        for pos, (action, text) in enumerate(actions):
            b = button(
                text,
                partial(self.session_action, kind, action),
                kind="accent" if action == "flush" else "",
            )
            b.setEnabled(False)
            controls.addWidget(b, 0, pos)
            control_buttons[action] = b
        for action, text in (("reset", "Reset History"), ("terminate", "Terminate Session")):
            if action == "reset" and kind != "sync":
                continue
            b = button(text, partial(self.session_action, kind, action), kind="danger")
            b.setEnabled(False)
            destructive_controls.addWidget(b)
            control_buttons[action] = b
        actions_layout.addLayout(controls)
        if kind == "sync":
            actions_layout.addLayout(startup_line)
            actions_layout.addWidget(self.sync_autostart_note)
        dl.addWidget(details)
        dl.addLayout(utility_controls)
        session_prefs = button("Session settings", partial(self.open_session_preferences, kind))
        set_stroke_icon(session_prefs, "settings")
        utility_controls.addWidget(session_prefs)
        troubleshoot_btn = button(
            "⚠ Troubleshoot…", partial(self.open_troubleshooter_for_selected, kind), kind="accent"
        )
        troubleshoot_btn.setVisible(False)
        set_localized_tooltip(troubleshoot_btn, "Diagnose and resolve issues with this session.")
        utility_controls.addWidget(troubleshoot_btn)
        utility_controls.addWidget(favorite_button)
        utility_controls.addWidget(button("Copy ID", partial(self.copy_session_id, kind)))
        utility_controls.addWidget(button("Export JSON", partial(self.export_session_json, kind)))
        dl.addLayout(destructive_controls)
        workspace.addWidget(detail, 2, Qt.AlignmentFlag.AlignTop)
        layout.addStretch(1)
        if kind == "sync":
            self.sync_workspace = workspace
            self.sync_filter_feedback = filter_feedback
            self.sync_clear_filters = clear_filters
            self.sync_table, self.sync_summary = table, summary
            self.sync_empty_state = empty_frame
            self.sync_selection_hint = selection_hint
            self.sync_detail_card = detail
            self.sync_details, self.sync_title, self.sync_tag = details, detail_title, detail_tag
            self.sync_selection_actions = selection_actions
            self.sync_details_button = details_button
            self.sync_controls = control_buttons
            self.sync_progress = progress
            self.sync_favorite_button = favorite_button
            self.sync_preferences_button = session_prefs
            self.sync_troubleshoot_button = troubleshoot_btn
        else:
            self.forward_workspace = workspace
            self.forward_filter_feedback = filter_feedback
            self.forward_clear_filters = clear_filters
            self.forward_table, self.forward_summary = table, summary
            self.forward_empty_state = empty_frame
            self.forward_selection_hint = selection_hint
            self.forward_detail_card = detail
            self.forward_details, self.forward_title, self.forward_tag = (
                details,
                detail_title,
                detail_tag,
            )
            self.forward_selection_actions = selection_actions
            self.forward_details_button = details_button
            self.forward_controls = control_buttons
            self.forward_progress = progress
            self.forward_favorite_button = favorite_button
            self.forward_preferences_button = session_prefs
            self.forward_troubleshoot_button = troubleshoot_btn
        page.setWidget(root)
        return page

    def logs_page(self: Any) -> QScrollArea:
        root = QWidget()
        root.setObjectName("main")
        l = QVBoxLayout(root)
        l.setContentsMargins(0, 3, 0, 0)
        l.setSpacing(12)
        self.history_tabs = QTabWidget()
        l.addWidget(self.history_tabs, 1)
        f, c = card()
        c.addWidget(label("Session and application events", size=19, bold=True))
        row = FlowLayout()
        self.log_count_label = label("0 entries", muted=True, size=11)
        row.addWidget(self.log_count_label)
        export_logs_btn = button("Save .txt", self.export_logs)
        set_localized_tooltip(
            export_logs_btn,
            "Exports the original event text. It may include paths or error details; review before sharing.",
        )
        row.addWidget(export_logs_btn)
        copy_logs_btn = button("Copy visible", self.copy_visible_events)
        set_localized_tooltip(
            copy_logs_btn,
            "Copies displayed event entries. They may include paths or error details; review before sharing.",
        )
        row.addWidget(copy_logs_btn)
        clear_logs_btn = button("Clear View", self.clear_logs)
        set_localized_tooltip(
            clear_logs_btn, "Clears the current log view. Saved history remains unchanged."
        )
        row.addWidget(clear_logs_btn)
        purge_logs_btn = button("Delete saved history…", self.confirm_delete_history, kind="danger")
        purge_logs_btn.setEnabled(not self.demo)
        set_localized_tooltip(
            purge_logs_btn, "Permanently delete event history from the SQLite database"
        )
        row.addWidget(purge_logs_btn)
        c.addLayout(row)
        if self.demo:
            history_hint = label("Demo events are kept only in this window.", muted=True, size=11)
            history_hint.setWordWrap(True)
            c.addWidget(history_hint)
        event_find = FlowLayout()
        self.event_search = QLineEdit()
        self.event_search.setMinimumWidth(200)
        self.event_search.setClearButtonEnabled(True)
        self.event_search.returnPressed.connect(self.find_next_event)
        set_localized_placeholder(self.event_search, "Find text in events…")
        set_localized_accessible_name(self.event_search, "Find text in events…")
        event_find.addWidget(self.event_search)
        event_find.addWidget(button("Find next", self.find_next_event, kind="quiet"))
        c.addLayout(event_find)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(260)
        self.log_view.setMaximumBlockCount(EVENT_VIEW_BLOCK_LIMIT)
        self.render_log_view()
        set_themed_style(
            self.log_view,
            f"font-family: Consolas, monospace; font-size:12px; background:#0A1421; color:{TEXT};",
        )
        c.addWidget(self.log_view, 1)
        add_localized_tab(self.history_tabs, f, "Events")
        logbox, contents = card()
        contents.addWidget(label("Follow a local log file", size=19, bold=True))
        row = FlowLayout()
        choose_btn = button("Select Log…", self.choose_tail_file, kind="primary")
        set_localized_tooltip(
            choose_btn, "Select a local log file to monitor in real time (read-only)"
        )
        row.addWidget(choose_btn)
        stop_btn = button("Stop", self.stop_tail_file)
        set_localized_tooltip(stop_btn, "Stops monitoring the current file")
        row.addWidget(stop_btn)
        export_btn = button("Export", self.export_tail_file)
        set_localized_tooltip(export_btn, "Save the currently displayed live log lines")
        row.addWidget(export_btn)
        copy_tail_btn = button("Copy visible", self.copy_visible_tail)
        set_localized_tooltip(
            copy_tail_btn,
            "Copies displayed log lines. They may include paths or error details; review before sharing.",
        )
        row.addWidget(copy_tail_btn)
        contents.addLayout(row)
        self.tail_info = label("No log file selected.", muted=True, size=11)
        self.tail_info.setWordWrap(True)
        contents.addWidget(self.tail_info)
        filterline = FlowLayout()
        filter_caption = label("Filter:", muted=True)
        self.tail_filter = QLineEdit()
        self.tail_filter.setClearButtonEnabled(True)
        filter_caption.setBuddy(self.tail_filter)
        filterline.addWidget(filter_caption)
        set_localized_placeholder(self.tail_filter, "Text to display in the log…")
        set_localized_tooltip(
            self.tail_filter, "Shows only lines containing the entered text (case-insensitive)"
        )
        self.tail_filter.textChanged.connect(self.render_tail)
        filterline.addWidget(self.tail_filter)
        self.follow_tail = localized_checkbox("Follow log end")
        self.follow_tail.setChecked(True)
        set_localized_tooltip(
            self.follow_tail, "Turn off to read older entries without automatic scrolling"
        )
        filterline.addWidget(self.follow_tail)
        self.tail_count_label = label("0 lines", muted=True, size=11)
        filterline.addWidget(self.tail_count_label)
        clear_tail_btn = button("Clear View", self.clear_tail)
        set_localized_tooltip(clear_tail_btn, "Clears displayed lines (the file remains unchanged)")
        filterline.addWidget(clear_tail_btn)
        contents.addLayout(filterline)
        self.tail_view = QPlainTextEdit()
        self.tail_view.setReadOnly(True)
        self.tail_view.setMinimumHeight(260)
        self.tail_view.setMaximumBlockCount(1200)
        set_themed_style(
            self.tail_view,
            f"font-family: Consolas, monospace; font-size:12px; background:#0A1421; color:{TEXT};",
        )
        self.follow_tail.toggled.connect(self._set_tail_follow)
        contents.addWidget(self.tail_view, 1)
        add_localized_tab(self.history_tabs, logbox, "Live file")
        self.history_tabs.currentChanged.connect(self.refresh_log_view_if_needed)
        return scroll_page(root)

    def find_next_event(self: Any) -> None:
        query = self.event_search.text().strip()
        if not query:
            return
        queries = tuple(dict.fromkeys((query, translate_text(query, self.ui_language))))
        position = self.log_view.textCursor().selectionEnd()
        document = self.log_view.document()
        for start in ((position, 0) if position else (0,)):
            matches = [document.find(term, start) for term in queries]
            nearest = min(
                (match for match in matches if not match.isNull()),
                key=QTextCursor.selectionStart,
                default=None,
            )
            if nearest is not None:
                self.log_view.setTextCursor(nearest)
                self.log_view.ensureCursorVisible()
                return
        self.statusBar().showMessage(
            translate_text("No matching event", self.ui_language), 2500
        )

    def copy_visible_events(self: Any) -> None:
        text = self.log_view.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def copy_visible_tail(self: Any) -> None:
        text = self.tail_view.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def choose_tail_file(self: Any) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Select a Continuously Updated Log", active_language()),
            "",
            translate_text("Text Logs (*.log *.txt);;All Files (*)", active_language()),
        )
        if not filename:
            return
        self.tail_file = FileTail(
            filename, annotate_gaps=True, max_visible_lines=self.tail_lines.capacity
        )
        self.tail_timer.start(900)
        self.clear_tail()
        set_localized_text(
            self.tail_info, f"Checking log read-only: {filename}",
            czech=f"Ověřuji čtení protokolu: {filename}",
        )
        self.poll_tail()

    def stop_tail_file(self: Any) -> None:
        self.tail_file = None
        self.tail_timer.stop()
        set_localized_text(self.tail_info, "Log monitoring stopped.")

    def clear_tail(self: Any) -> None:
        self.tail_lines.clear()
        self.tail_view.clear()
        self.render_tail()

    def poll_tail(self: Any) -> None:
        if self.tail_file is None or getattr(self, "_tail_poll_pending", False):
            return
        tail = self.tail_file
        epoch = self.tail_lines.epoch
        self._tail_poll_pending = True

        def loaded(found: list[str]) -> None:
            if self.tail_file is not tail:
                return
            if tail.last_poll_status == "readable":
                omitted = tail.last_omitted_lines if self.tail_lines.epoch == epoch else 0
                en = f"Monitoring read-only: {tail.path}"
                cs = f"Sledování pouze ke čtení: {tail.path}"
                if omitted:
                    en += f" · Complete log lines omitted from this view in the latest read: {omitted}."
                    cs += f" · Úplné řádky protokolu vynechané ze zobrazení při posledním čtení: {omitted}."
                set_localized_text(self.tail_info, en, czech=cs)
            elif tail.last_poll_status == "unavailable":
                set_localized_text(
                    self.tail_info,
                    "Log temporarily unavailable; retaining last loaded lines and "
                    f"retrying: {tail.path}",
                    czech=(
                        "Protokol je dočasně nedostupný. Poslední řádky zůstávají; "
                        f"opakuji čtení: {tail.path}"
                    ),
                )
            if self.tail_lines.epoch == epoch and found:
                self.tail_lines.extend(found)
                self.schedule_tail_render()

        def failed(message: str) -> None:
            if self.tail_file is tail:
                self.stop_tail_file()
                detail = message[:200]
                set_localized_text(
                    self.tail_info, f"Could not read log: {detail}",
                    czech=translate_text("Could not read log: {message}", "cs").format(message=detail),
                )

        self.submit(
            tail.poll,
            loaded,
            on_error=failed,
            on_done=lambda: setattr(self, "_tail_poll_pending", False),
        )

    def schedule_tail_render(self: Any) -> None:
        """Merge bursts of debug output into one UI paint (~6 FPS at most)."""
        if not self._tail_render_pending:
            self._tail_render_pending = True
            QTimer.singleShot(160, self._render_pending_tail)

    def _render_pending_tail(self: Any) -> None:
        self._tail_render_pending = False
        self.render_tail()

    def _set_tail_follow(self: Any, enabled: bool) -> None:
        if enabled and hasattr(self, "tail_view"):
            scrollbar = self.tail_view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def render_tail(self: Any, *_: object) -> None:
        """Append only newly arrived matching lines; never reread Qt's full text.

        A filter change, explicit clear, or eviction of a displayed match performs
        one bounded rebuild. Following the end is optional.
        """
        if not hasattr(self, "tail_view"):
            return
        term = self.tail_filter.text().casefold().strip()
        scrollbar = self.tail_view.verticalScrollBar()
        old_position = scrollbar.value()
        cursor = self.tail_view.textCursor()
        if self.follow_tail.isChecked() and (
            old_position < scrollbar.maximum() or cursor.hasSelection()
        ):
            self.follow_tail.setChecked(False)
        auto_follow = self.follow_tail.isChecked()
        reset = self._tail_render_epoch != self.tail_lines.epoch or self._tail_render_filter != term
        first_retained = self.tail_lines.total - len(self.tail_lines)
        oldest_match = None if reset else getattr(self, "_tail_render_oldest_match", None)
        # A filtered view may contain fewer blocks than the raw ring's capacity.
        # Qt's block limit alone cannot retire a matching row when a nonmatching
        # row evicts it from the underlying ring.
        if term and oldest_match is not None and oldest_match < first_retained:
            reset = True
        if reset:
            oldest_match = None
            if term:
                matching = []
                for index, line in enumerate(self.tail_lines, first_retained):
                    if term in line.casefold():
                        if oldest_match is None:
                            oldest_match = index
                        matching.append(line)
                output = "\n".join(matching)
            else:
                output = "\n".join(self.tail_lines)
            self.tail_view.setPlainText(output)
        else:
            addition = self.tail_lines.since(self._tail_render_count)
            if term:
                matching = []
                first_new = self.tail_lines.total - len(addition)
                for index, line in enumerate(addition, first_new):
                    if term in line.casefold():
                        if oldest_match is None:
                            oldest_match = index
                        matching.append(line)
                addition = matching
            if addition:
                append_plain_text_preserving_view(
                    self.tail_view, "\n".join(addition), follow_end=auto_follow
                )
        self._tail_render_epoch = self.tail_lines.epoch
        self._tail_render_filter = term
        self._tail_render_count = self.tail_lines.total
        self._tail_render_oldest_match = oldest_match if term else None
        if reset:
            scrollbar.setValue(
                scrollbar.maximum() if auto_follow else min(old_position, scrollbar.maximum())
            )
        if hasattr(self, "tail_count_label"):
            document = self.tail_view.document()
            n = 0 if document.isEmpty() else document.blockCount()
            self.tail_count_label.setText(
                translate_text("Log lines: {count}", active_language()).format(count=n)
            )

    def export_tail_file(self: Any) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Export Currently Displayed Live Log", active_language()),
            "mutagen-live-log.txt",
            translate_text("Text (*.txt)", active_language()),
        )
        if not path:
            return
        try:
            write_text_export(
                path, self.tail_view.toPlainText() + "\n", history_path=self.history.path
            )
        except (OSError, ValueError) as exc:
            self.report_error(str(exc))

    def daemon_page(self: Any) -> QScrollArea:
        root = QWidget()
        root.setObjectName("main")
        l = QVBoxLayout(root)
        l.setContentsMargins(0, 3, 0, 0)
        l.setSpacing(18)
        stat, sl = card()
        sl.addWidget(label("Service status", size=15, bold=True))
        self.daemon_title = label("Checking daemon status…", size=25, bold=True)
        self.daemon_title.setWordWrap(True)
        sl.addWidget(self.daemon_title)
        self.daemon_desc = label(
            "Status is checked through the CLI without starting the daemon automatically.",
            muted=True,
        )
        self.daemon_desc.setWordWrap(True)
        sl.addWidget(self.daemon_desc)
        l.addWidget(stat)
        actions, al = card()
        al.addWidget(label("Start or stop the service", size=18, bold=True))
        r = FlowLayout()
        self.start_button = button(
            "Start Mutagen daemon", partial(self.daemon_action, "start"), kind="primary"
        )
        set_localized_tooltip(
            self.start_button,
            "Starts the Mutagen daemon in the background with 'mutagen daemon start'",
        )
        self.stop_button = button(
            "■  Stop daemon", partial(self.daemon_action, "stop"), kind="danger"
        )
        set_localized_tooltip(
            self.stop_button,
            "Stops the daemon and interrupts all active sync and forwarding sessions",
        )
        r.addWidget(self.start_button)
        r.addWidget(self.stop_button)
        self.daemon_diagnostics_button = button("Open Diagnostics →", partial(self.set_page, 7))
        set_localized_tooltip(
            self.daemon_diagnostics_button,
            "Open Diagnostics to investigate CLI errors, timeouts, or unknown daemon status",
        )
        r.addWidget(self.daemon_diagnostics_button)
        al.addLayout(r)
        self.daemon_action_hint = label(
            "Checking Mutagen daemon status before enabling controls.",
            muted=True,
            size=11,
        )
        self.daemon_action_hint.setWordWrap(True)
        al.addWidget(self.daemon_action_hint)
        warning_lbl = label(
            "⚠  Stopping the daemon interrupts all its sync and forwarding sessions until it is restarted.",
            muted=True,
        )
        warning_lbl.setWordWrap(True)
        al.addWidget(warning_lbl)
        l.addWidget(actions)
        registry, reg = card()
        autostart_titles = {"win32": "Start Automatically at Windows Sign-In"}
        reg.addWidget(
            label(
                autostart_titles.get(sys.platform, "Daemon Autostart Configuration"),
                size=16,
                bold=True,
            )
        )
        autostart_descriptions = {
            "win32": (
                "Native daemon registration through the Mutagen CLI (HKCU Run). "
                "After sign-in, only unpaused sessions resume; paused sessions remain paused.",
                "Nativní registrace služby přes Mutagen CLI (HKCU Run). "
                "Po přihlášení se obnoví jen nepozastavené relace; pozastavené zůstanou pozastavené.",
            ),
            "darwin": (
                "On macOS, Mutagen daemon can be launched via launchd user agents "
                "(~/Library/LaunchAgents). The Mutagen CLI registers this user agent.",
                "Na macOS lze službu Mutagen spouštět pomocí uživatelských agentů launchd "
                "(~/Library/LaunchAgents). CLI Mutagenu tohoto uživatelského agenta registruje.",
            ),
        }
        autostart_en, autostart_cs = autostart_descriptions.get(
            sys.platform,
            (
                "On Linux, Mutagen daemon can be managed via systemd user services "
                "or XDG autostart. Mutagen CLI's built-in register command supports Windows and macOS.",
                "Na Linuxu lze službu Mutagen spravovat pomocí systemd --user nebo XDG autostart. "
                "Vestavěný příkaz register v CLI podporuje Windows a macOS.",
            ),
        )
        autostart_note = label(autostart_en, muted=True)
        autostart_note.setWordWrap(True)
        set_localized_text(autostart_note, autostart_en, czech=autostart_cs)
        reg.addWidget(autostart_note)
        self.register_message = label("Registration: checking status…", muted=True)
        self.register_message.setWordWrap(True)
        reg.addWidget(self.register_message)
        row = FlowLayout()
        reg_btn = button("Register", partial(self.daemon_action, "register"), kind="primary")
        reg_tooltips = {
            "win32": "Adds the Mutagen daemon to Windows Run so it can start automatically at sign-in.",
            "darwin": "Registers the Mutagen daemon with the macOS user LaunchAgent.",
        }
        set_localized_tooltip(
            reg_btn,
            reg_tooltips.get(
                sys.platform, "Built-in daemon register command is not supported on this platform."
            ),
        )
        reg_btn.setEnabled(not self.demo and sys.platform in {"win32", "darwin"})
        row.addWidget(reg_btn)
        unreg_btn = button("Unregister", partial(self.daemon_action, "unregister"), kind="danger")
        unreg_tooltips = {
            "win32": "Removes daemon registration — the daemon will not start automatically at sign-in",
            "darwin": "Removes the Mutagen daemon macOS user LaunchAgent.",
        }
        set_localized_tooltip(
            unreg_btn,
            unreg_tooltips.get(
                sys.platform,
                "Built-in daemon unregister command is not supported on this platform.",
            ),
        )
        unreg_btn.setEnabled(not self.demo and sys.platform in {"win32", "darwin"})
        row.addWidget(unreg_btn)
        self._daemon_registration_buttons = (reg_btn, unreg_btn)
        reg.addLayout(row)
        # card() returns (QFrame, QVBoxLayout). Only the frame is a QWidget.
        # Passing reg (the QVBoxLayout) to addWidget() crashes on real PySide6.
        l.addWidget(registry)
        l.addStretch()
        return scroll_page(root)

    def alerts_page(self: Any) -> QScrollArea:
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setMaximumWidth(1800)
        body.setObjectName("scrollbody")
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 3, 3, 15)
        outer.setSpacing(15)
        links = FlowLayout()
        outer.addLayout(links)
        status, sl = card()
        sl.addWidget(label("Mutagen Resource Monitoring", size=17, bold=True))
        sl.addWidget(
            label(
                "An alert is triggered only after the threshold is exceeded continuously. "
                "Another alert is sent only after values fall below the limit and exceed it again.",
                muted=True,
            )
        )
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(15)
        self.cpu_alert_on = localized_checkbox("Alert on Sustained High CPU")
        self.cpu_alert_on.setChecked(bool(self.conf.get("cpu_alert_on", False)))
        self.cpu_alert_on.setToolTip(setting_tooltip("cpu_alert_on", self.ui_language))
        add_localized_row(form, "CPU", self.cpu_alert_on)
        self.cpu_alert_limit = QSpinBox()
        self.cpu_alert_limit.setRange(1, 1600)
        self.cpu_alert_limit.setSuffix(" %")
        self.cpu_alert_limit.setValue(int(self.conf.get("cpu_alert_limit", 90)))
        self.cpu_alert_limit.setToolTip(setting_tooltip("cpu_alert_limit", self.ui_language))
        add_localized_row(form, "CPU Limit (All Cores)", self.cpu_alert_limit)
        self.ram_alert_on = localized_checkbox("Alert on Sustained High RAM")
        self.ram_alert_on.setChecked(bool(self.conf.get("ram_alert_on", False)))
        self.ram_alert_on.setToolTip(setting_tooltip("ram_alert_on", self.ui_language))
        add_localized_row(form, "RAM", self.ram_alert_on)
        self.ram_alert_limit = QSpinBox()
        self.ram_alert_limit.setRange(64, 131072)
        self.ram_alert_limit.setSuffix(" MB")
        self.ram_alert_limit.setValue(int(self.conf.get("ram_alert_limit", 1024)))
        self.ram_alert_limit.setToolTip(setting_tooltip("ram_alert_limit", self.ui_language))
        add_localized_row(form, "RAM Limit", self.ram_alert_limit)
        self.alert_hold = QSpinBox()
        self.alert_hold.setRange(5, 600)
        self.alert_hold.setSuffix(" s")
        self.alert_hold.setValue(int(self.conf.get("alert_hold", 20)))
        self.alert_hold.setToolTip(setting_tooltip("alert_hold", self.ui_language))
        add_localized_row(form, "Threshold Duration", self.alert_hold)
        self.quiet_hours_enabled = localized_checkbox("Suppress notifications during quiet hours")
        self.quiet_hours_enabled.setChecked(bool(self.conf.get("quiet_hours_enabled", False)))
        add_localized_row(form, "Quiet Hours", self.quiet_hours_enabled)
        self.quiet_hours_start = QTimeEdit()
        self.quiet_hours_start.setDisplayFormat("HH:mm")
        self.quiet_hours_start.setTime(
            QTime.fromString(str(self.conf.get("quiet_hours_start", "22:00")), "HH:mm")
        )
        self.quiet_hours_start.setEnabled(self.quiet_hours_enabled.isChecked())
        self.quiet_hours_start.setToolTip(setting_tooltip("quiet_hours_start", self.ui_language))
        add_localized_row(form, "Quiet Hours Start", self.quiet_hours_start)
        self.quiet_hours_end = QTimeEdit()
        self.quiet_hours_end.setDisplayFormat("HH:mm")
        self.quiet_hours_end.setTime(
            QTime.fromString(str(self.conf.get("quiet_hours_end", "07:00")), "HH:mm")
        )
        self.quiet_hours_end.setEnabled(self.quiet_hours_enabled.isChecked())
        self.quiet_hours_end.setToolTip(setting_tooltip("quiet_hours_end", self.ui_language))
        add_localized_row(form, "Quiet Hours End", self.quiet_hours_end)
        self.quiet_hours_enabled.toggled.connect(self.quiet_hours_start.setEnabled)
        self.quiet_hours_enabled.toggled.connect(self.quiet_hours_end.setEnabled)
        sl.addLayout(form)
        sl.addWidget(button("Save Alert Rules", self.save_alert_rules, kind="primary"))
        outer.addWidget(status)
        health, hl = card()
        hl.addWidget(label("Session Health and Recovery Policy", size=17, bold=True))
        health_desc = label(
            "Monitor only is the default. Assisted can suggest a manual next step after sustained confirmed failures. "
            "Auto-safe only records whether a read-only status refresh is eligible; it does not run commands "
            "or change sessions or files.",
            muted=True,
        )
        health_desc.setWordWrap(True)
        hl.addWidget(health_desc)
        health_form = QFormLayout()
        health_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        health_form.setVerticalSpacing(12)
        self.health_mode = QComboBox()
        for title, value in (
            ("Monitor only", "monitor_only"),
            ("Assisted — manual recommendations", "assisted"),
            ("Auto-safe — status checks only", "auto_safe"),
        ):
            add_localized_item(self.health_mode, title, value)
        self.health_mode.setCurrentIndex(
            max(0, self.health_mode.findData(self.conf.get("health_mode", "monitor_only")))
        )
        self.health_mode.setToolTip(setting_tooltip("health_mode", self.ui_language))
        add_localized_row(health_form, "Mode", self.health_mode)
        self.health_failure_count = QSpinBox()
        self.health_failure_count.setRange(3, 10)
        self.health_failure_count.setValue(int(self.conf.get("health_failure_count", 3)))
        self.health_failure_count.setToolTip(
            setting_tooltip("health_failure_count", self.ui_language)
        )
        add_localized_row(health_form, "Confirmed failures", self.health_failure_count)
        self.health_failure_elapsed = QSpinBox()
        self.health_failure_elapsed.setRange(30, 900)
        self.health_failure_elapsed.setSuffix(" s")
        self.health_failure_elapsed.setValue(int(self.conf.get("health_failure_elapsed", 120)))
        self.health_failure_elapsed.setToolTip(
            setting_tooltip("health_failure_elapsed", self.ui_language)
        )
        add_localized_row(health_form, "Failure duration", self.health_failure_elapsed)
        self.health_cooldown = QSpinBox()
        self.health_cooldown.setRange(60, 3600)
        self.health_cooldown.setSuffix(" s")
        self.health_cooldown.setValue(int(self.conf.get("health_cooldown", 60)))
        self.health_cooldown.setToolTip(setting_tooltip("health_cooldown", self.ui_language))
        add_localized_row(health_form, "Recovery cooldown", self.health_cooldown)
        self.health_max_attempts = QSpinBox()
        self.health_max_attempts.setRange(1, 2)
        self.health_max_attempts.setValue(int(self.conf.get("health_max_attempts", 2)))
        self.health_max_attempts.setToolTip(
            setting_tooltip("health_max_attempts", self.ui_language)
        )
        add_localized_row(health_form, "Maximum attempts", self.health_max_attempts)
        self.health_attempt_window = QSpinBox()
        self.health_attempt_window.setRange(1800, 86400)
        self.health_attempt_window.setSuffix(" s")
        self.health_attempt_window.setValue(int(self.conf.get("health_attempt_window", 1800)))
        self.health_attempt_window.setToolTip(
            setting_tooltip("health_attempt_window", self.ui_language)
        )
        add_localized_row(health_form, "Attempt window", self.health_attempt_window)
        self.health_environment_grace = QSpinBox()
        self.health_environment_grace.setRange(30, 900)
        self.health_environment_grace.setSuffix(" s")
        self.health_environment_grace.setValue(int(self.conf.get("health_environment_grace", 120)))
        self.health_environment_grace.setToolTip(
            setting_tooltip("health_environment_grace", self.ui_language)
        )
        add_localized_row(health_form, "Sleep/network grace", self.health_environment_grace)
        hl.addLayout(health_form)
        hl.addWidget(button("Save Health Policy", self.save_alert_rules, kind="primary"))
        outer.addWidget(health)
        detail, dl = card()
        dl.addWidget(label("Current Values", size=16, bold=True))
        self.alert_runtime_label = label("Waiting for measurements…", muted=True)
        self.alert_runtime_label.setWordWrap(True)
        dl.addWidget(self.alert_runtime_label)
        self.alert_scope_note = label("", muted=True)
        set_localized_text(
            self.alert_scope_note,
            "Alerts are recorded in Action History and can also appear as desktop notifications "
            "when a system tray is available. "
            + (
                "Demo values are illustrative placeholders, not measurements of local Mutagen processes."
                if self.demo
                else "CPU/RAM values cover all local Mutagen processes."
            ),
            czech=(
                "Upozornění se zaznamenávají do Historie akcí a mohou se zobrazit také jako oznámení "
                "na ploše, pokud je k dispozici systémová oblast. Demo hodnoty jsou pouze ilustrativní "
                "ukázka, nejde o měření místních procesů Mutagenu."
                if self.demo
                else "Upozornění se zaznamenávají do Historie akcí a mohou se zobrazit také jako oznámení "
                "na ploše, pokud je k dispozici systémová oblast. Hodnoty CPU/RAM zahrnují všechny "
                "místní procesy Mutagenu."
            ),
        )
        self.alert_scope_note.setWordWrap(True)
        dl.addWidget(self.alert_scope_note)
        self.alert_test_button = button("Test notification", self.send_test_alert)
        set_localized_text(
            self.alert_test_button, "Test notification", czech="Vyzkoušet oznámení"
        )
        dl.addWidget(self.alert_test_button)
        self.alert_test_result = label("", muted=True)
        self.alert_test_result.setWordWrap(True)
        set_localized_text(
            self.alert_test_result,
            "The test uses saved notification settings and quiet hours; live values stay unchanged.",
            czech=(
                "Test používá uložené nastavení oznámení a klidové hodiny; "
                "naměřené hodnoty zůstávají beze změny."
            ),
        )
        dl.addWidget(self.alert_test_result)
        outer.insertWidget(1, detail)
        updates, ul = card()
        ul.addWidget(label("Release updates", size=16, bold=True))
        ul.addWidget(
            label(
                "Check once now without changing the startup preference. "
                "Save the setting to check once at each startup. Only public release metadata "
                "is requested; updates are never downloaded or installed.",
                muted=True,
            )
        )
        self.check_updates_on_startup = localized_checkbox("Check releases on startup")
        self.check_updates_on_startup.setChecked(
            bool(self.conf.get("check_updates_on_startup", False))
        )
        self.check_updates_on_startup.setToolTip(
            setting_tooltip("check_updates_on_startup", self.ui_language)
        )
        ul.addWidget(self.check_updates_on_startup)
        update_actions = FlowLayout()
        self.update_check_button = button("Check for updates now", self.check_for_release_update)
        self._refresh_release_check_button()
        self.save_update_preference_button = button(
            "Save release-check preference", self.save_release_check_preference
        )
        self.open_release_button = button("Open GitHub Releases", self.open_release_page)
        self.open_release_button.setVisible(False)
        update_actions.addWidget(self.save_update_preference_button)
        update_actions.addWidget(self.update_check_button)
        update_actions.addWidget(self.open_release_button)
        ul.addLayout(update_actions)
        self.update_status_label = label("Update status has not been checked.", muted=True)
        ul.addWidget(self.update_status_label)
        outer.addWidget(updates)
        for title, section in (
            ("Resource limits", status),
            ("Recovery policy", health),
            ("Release checks", updates),
        ):
            links.addWidget(
                button(
                    title,
                    lambda _checked=False, target=section: page.verticalScrollBar().setValue(
                        target.y() - 8
                    ),
                    kind="quiet",
                )
            )
        self.refresh_release_check_status()
        outer.addStretch()
        page.setWidget(body)
        return page

    def save_alert_rules(self: Any) -> None:
        candidate = dict(self.conf)
        candidate.update(
            cpu_alert_on=self.cpu_alert_on.isChecked(),
            cpu_alert_limit=self.cpu_alert_limit.value(),
            ram_alert_on=self.ram_alert_on.isChecked(),
            ram_alert_limit=self.ram_alert_limit.value(),
            alert_hold=self.alert_hold.value(),
            quiet_hours_enabled=self.quiet_hours_enabled.isChecked(),
            quiet_hours_start=self.quiet_hours_start.time().toString("HH:mm"),
            quiet_hours_end=self.quiet_hours_end.time().toString("HH:mm"),
            health_mode=self.health_mode.currentData(),
            health_failure_count=self.health_failure_count.value(),
            health_failure_elapsed=self.health_failure_elapsed.value(),
            health_cooldown=self.health_cooldown.value(),
            health_max_attempts=self.health_max_attempts.value(),
            health_attempt_window=self.health_attempt_window.value(),
            health_environment_grace=self.health_environment_grace.value(),
            check_updates_on_startup=self.check_updates_on_startup.isChecked(),
        )
        try:
            write_settings(candidate)
        except OSError as exc:
            self.report_error(str(exc))
            return
        self.conf.clear()
        self.conf.update(candidate)
        self.alert_engine = AlertEngine()  # Re-arm with new thresholds
        self.health_tracker.update_policy(self.health_policy_from_settings())
        self.add_log("Alert rules and health policy saved")

    def open_navigator(self: Any) -> None:
        language = active_language()
        commands: list[tuple[str, str | None, str | None, str, str]] = [
            ("doctor", None, None, "Open Doctor", "health diagnostics"),
            ("open_project", None, None, "Open native project…", "mutagen yaml project"),
        ]
        for kind, sessions in (("sync", self.snapshot.sync), ("forward", self.snapshot.forward)):
            for session in sessions:
                if not isinstance(session, dict) or not isinstance(session.get("identifier"), str):
                    continue
                identifier = session["identifier"]
                title = str(session.get("name") or identifier)
                search_terms = [identifier, title]
                for endpoint_key in ("alpha", "beta", "source", "destination"):
                    endpoint = session.get(endpoint_key)
                    if isinstance(endpoint, str):
                        search_terms.append(endpoint)
                    elif isinstance(endpoint, dict):
                        search_terms.extend(
                            str(endpoint[key])
                            for key in ("name", "path", "host", "address")
                            if endpoint.get(key)
                        )
                tags = session.get("tags")
                if isinstance(tags, (list, tuple, set)):
                    search_terms.extend(str(tag) for tag in tags)
                searchable = " ".join(search_terms)
                focus_template = "Focus sync: {name}" if kind == "sync" else "Focus forward: {name}"
                session_commands = [("focus_session", focus_template)]
                if (
                    kind == "sync"
                    and not session.get("paused")
                    and not self.demo
                    and not self.pending_action
                    and not self.snapshot.sessions_stale
                ):
                    session_commands.append(("flush_session", "Flush sync: {name}"))
                for action, template in session_commands:
                    english = template.format(name=title)
                    czech = translate_text(template, "cs").format(name=title)
                    commands.append(
                        (
                            action,
                            kind,
                            identifier,
                            czech if language == "cs" else english,
                            f"{searchable} {english} {czech}",
                        )
                    )
        dialog = QuickNavigator(self, commands=commands)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.command is not None:
            command, kind, identifier = dialog.command
            if command == "doctor":
                self.set_page(7)
            elif command == "open_project":
                path, _ = QFileDialog.getOpenFileName(
                    self,
                    translate_text("Open project", active_language()),
                    "",
                    translate_text(
                        "Mutagen projects (mutagen.yml mutagen.yaml)", active_language()
                    ),
                )
                if path:
                    self.handle_launch_request({"command": "open_project", "path": path})
            elif command in {"focus_session", "flush_session"}:
                found = self.focus_session_from_navigator(kind, identifier)
                if found and command == "flush_session":
                    self.session_action("sync", "flush")
        elif dialog.target is not None:
            self.set_page(dialog.target)

    def go_to_session_details(self: Any, kind: str) -> None:
        target = getattr(self, f"{kind}_details")
        if not self.selected_session(kind):
            return
        page = self.pages.widget(1 if kind == "sync" else 2)
        target.setFocus(Qt.FocusReason.ShortcutFocusReason)
        # The full details label may be taller than the viewport. Align its first
        # visible line rather than bringing the settings button or middle into view.
        QTimer.singleShot(
            0,
            page,
            lambda: (
                page.verticalScrollBar().setValue(target.mapTo(page.widget(), QPoint()).y() - 12)
                if target.hasFocus()
                else None
            ),
        )

    def focus_session_from_navigator(self: Any, kind: str, identifier: str) -> bool:
        if kind not in {"sync", "forward"} or not identifier:
            return False
        self.set_page(1 if kind == "sync" else 2)
        table = self.sync_table if kind == "sync" else self.forward_table
        self.reset_session_filters(kind)
        row = table.model().row_for_identifier(identifier)
        if row < 0:
            table.selectionModel().clear()
            self.on_select(kind)
            return False
        table.selectRow(row)
        table.scrollTo(table.model().index(row, 0))
        table.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True
