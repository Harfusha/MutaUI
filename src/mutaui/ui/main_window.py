"""Main window for MutaUI application."""

from __future__ import annotations

import os
import sqlite3
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Event
from typing import Any

from PySide6.QtCore import QEvent, Qt, QThreadPool, QTimer
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QGuiApplication,
    QHideEvent,
    QKeySequence,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWizard,
)

from mutaui import __version__
from mutaui.adapters.log_stream import FileTail, TrackedLogLines
from mutaui.adapters.mutagen_client import MutagenClient, ProcessSampler, Snapshot, example_snapshot
from mutaui.adapters.settings import (
    ConcurrentSettingsChange,
    SettingsLoad,
    load_settings,
    write_settings_if_unchanged,
)
from mutaui.services.alert_engine import AlertEngine
from mutaui.services.async_recorder import AsyncRecorder
from mutaui.services.health_tracker import HealthTracker
from mutaui.services.monitoring import ForwardTrafficMeter, HistoryStore
from mutaui.services.performance import PollBackoff, RefreshGate
from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.services.session_provenance import SessionProvenanceStore
from mutaui.services.sync_profiles import AdaptivePolling
from mutaui.services.update_checker import UpdateCheckResult
from mutaui.ui.controllers import (
    CommandExecutionMixin,
    DiagnosticsMixin,
    GlobalConfigMixin,
    LoggingMixin,
    MonitoringMixin,
    OnboardingMixin,
    PagesMixin,
    ServersEndpointsMixin,
    SessionActionsMixin,
    SessionTableMixin,
    SettingsBundleMixin,
    SnapshotLifecycleMixin,
    TrayMixin,
)
from mutaui.ui.controllers.session_actions_controller import _load_reviewed_session_settings
from mutaui.ui.formatters import get_settings_path as settings_path
from mutaui.ui.formatters import settings_warning_message
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.page_shell import PAGE_ROUTES, LazyStackedWidget
from mutaui.ui.preferences import (
    resolve_theme,
    set_active_language,
    translate,
    translate_route,
    translate_text,
)
from mutaui.ui.preferences_controller import PreferencesController
from mutaui.ui.styles import CSS
from mutaui.ui.widgets.basic import button, label
from mutaui.ui.widgets.stroke_icons import set_stroke_icon, stroke_icon


class MainWindow(
    QMainWindow,
    DiagnosticsMixin,
    MonitoringMixin,
    ServersEndpointsMixin,
    SessionActionsMixin,
    PagesMixin,
    OnboardingMixin,
    SettingsBundleMixin,
    TrayMixin,
    SessionTableMixin,
    CommandExecutionMixin,
    SnapshotLifecycleMixin,
    GlobalConfigMixin,
    LoggingMixin,
):
    def __init__(
        self,
        demo: bool = False,
        *,
        history_path: str | Path | None = None,
        initial_settings: SettingsLoad | None = None,
        show_startup_onboarding: bool = True,
    ) -> None:
        super().__init__()
        self.preferences_controller = PreferencesController(self, stylesheet=CSS)
        self.demo = demo
        self.settings_load = initial_settings or load_settings(settings_path())
        self.conf = self.settings_load.values
        self.client = MutagenClient(self.conf.get("binary", ""))
        self.action_planner = self.client.action_planner
        self.session_provenance = SessionProvenanceStore(
            settings_path().with_name("session-provenance.json")
        )
        self.sampler = ProcessSampler()
        self.snapshot = example_snapshot() if demo else Snapshot.unobserved(self.client.binary)
        self.health_tracker = HealthTracker(self.health_policy_from_settings())
        self._power_event_filter: object | None = None
        self._last_snapshot_received_monotonic: float | None = None
        self._health_network_information = None
        self._health_network_reachability: object | None = None
        self.onboarding_wizard: QWizard | None = None
        if not demo:
            self._attach_health_network_monitor()
        self._doctor_observation_key: tuple[datetime | None, datetime | None] | None = None
        self._doctor_previous_issue_count: int | None = None
        self._doctor_current_issue_count: int | None = None
        self.cpu_series: deque[Any] = deque(maxlen=50)
        self.mem_series: deque[Any] = deque(maxlen=50)
        selected_history_path = history_path
        if selected_history_path is None:
            selected_history_path = (
                ":memory:" if demo else settings_path().parent / "metrics.sqlite3"
            )
        try:
            self.history = HistoryStore(selected_history_path)
        except (OSError, sqlite3.DatabaseError):
            self.history = HistoryStore()  # Still works without a writable user directory.
        # A dedicated writer connection batches commits outside the Qt event loop.
        # The demo uses in-memory SQLite and writes directly to its own connection.
        self.recorder = (
            None if demo or self.history.path == ":memory:" else AsyncRecorder(self.history.path)
        )
        if demo:
            self.seed_demo_history()
        self.traffic_meter = ForwardTrafficMeter()
        self.traffic_rates = (0.0, 0.0) if demo else (None, None)
        self._traffic_sample_pending = False
        self.last_metrics: dict[str, float | int | None] = {
            "cpu": None,
            "memory": None,
            "read_rate": None,
            "write_rate": None,
            "processes": None,
        }
        self.previous_states = None
        self.previous_daemon = None
        self.session_counts = (0, 0) if demo else (None, None)
        self.alert_engine = AlertEngine()
        self.session_notification_gate = SessionNotificationGate()
        self.chart_frozen = False
        self.tail_file: FileTail | None = None
        self.tail_lines = TrackedLogLines(maxlen=1200)
        self._tail_render_epoch = -1
        self._tail_render_count = 0
        self._tail_render_filter = ""
        self._stats_cache_at = 0.0
        self._stats_cache_range: float | None = None
        self._stats_pending = False
        self.favorites = {
            kind: set(str(x) for x in self.conf.get("favorites", {}).get(kind, []))
            for kind in ("sync", "forward")
        }
        self.logs = deque(
            (
                f"[{datetime.fromtimestamp(ts):%d.%m. %H:%M:%S}] {message}"
                for ts, severity, message in self.history.events(800)
            ),
            maxlen=800,
        )
        self.pending_poll = False
        self._pending_launch_requests: list[dict[str, Any]] = []
        self._initial_refresh_pending = True
        self._refresh_generation = 0
        self._refresh_again = False
        self.pending_action = False
        self.poll_backoff = PollBackoff(base=max(2, int(self.conf.get("interval", 4))))
        self.adaptive_policy = AdaptivePolling(
            fast=int(self.conf.get("adaptive_fast", 2)),
            idle=int(self.conf.get("adaptive_idle", 30)),
            quiet_after=int(self.conf.get("adaptive_quiet", 90)),
        )
        self._poll_started_at = 0.0
        self.current_kind = "sync"
        self.current_id = ""
        self._allow_exit = False
        self.workers: set[Any] = set()
        self._worker_dispatcher = None
        self._worker_dispatcher_connection = None
        self._worker_callbacks: dict[int, tuple[Any, Any, Any]] = {}
        self._shutdown_pending = False
        self._refresh_cancel_event = Event()
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(4)
        self._resource_pending = False
        self._resource_refresh_owner: object | None = None
        self._resource_error_tooltip: str | None = None
        self._version_cache = ("", 0.0, "")
        self._version_label_text = "Version: not detected"
        self._release_check_running = False
        self._release_check_result: UpdateCheckResult | None = None
        self._release_check_error = False
        self._chart_dashboard_gate = RefreshGate(2.8)
        self._chart_monitor_gate = RefreshGate(3.2)
        self._chart_query_pending = False
        self._chart_query_requested_scope = None
        self._table_signatures: dict[str, Any] = {}
        self._tail_render_pending = False
        self._eco_hidden = False
        self._tray_idle_mode = False
        self._tray_idle_started_at: float | None = None
        self._tray_idle_seconds_pending = 0.0
        self._last_recorded_cli_launch_count = 0
        # Mode stays in memory only; changing it never writes settings or Mutagen data.
        self.ui_mode = "basic"
        self.ui_language = self.conf.get("language", "en")
        set_active_language(self.ui_language)
        set_localized_title(self, f"Mutagen Control {__version__} · Server Manager")
        screen = self.screen()
        available = screen.availableGeometry() if screen else None
        width = min(1480, max(1, available.width() - 48)) if available else 1480
        height = min(940, max(1, available.height() - 72)) if available else 940
        self.setMinimumSize(min(720, width), min(520, height))
        self.resize(width, height)
        self.setStyleSheet(CSS)
        self.setWindowIcon(self.make_icon())
        self.create_ui()
        # The first asynchronous CLI observation has not arrived yet.
        self.update_daemon_action_controls(self.snapshot)
        self.apply_ui_language(self.ui_language)
        self.set_ui_mode(self.ui_mode)
        self.apply_theme(self.conf.get("theme", "system"))
        self.create_tray()
        self.setAcceptDrops(True)
        shortcut = QShortcut(QKeySequence("Ctrl+R"), self)
        shortcut.activated.connect(lambda: self.refresh(force=True))
        shortcut = QShortcut(QKeySequence("F5"), self)
        shortcut.activated.connect(lambda: self.refresh(force=True))
        shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        shortcut.activated.connect(self.new_current_session)
        shortcut = QShortcut(QKeySequence("Ctrl+M"), self)
        shortcut.activated.connect(partial(self.set_page, 6))
        shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        shortcut.activated.connect(self.open_navigator)
        shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        shortcut.activated.connect(self.focus_search)
        shortcut = QShortcut(QKeySequence("Ctrl+T"), self)
        shortcut.activated.connect(self.toggle_theme_quick)
        shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        shortcut.activated.connect(lambda: self.open_troubleshooter())
        shortcut = QShortcut(QKeySequence("F1"), self)
        shortcut.activated.connect(self.open_navigator)
        shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        shortcut.activated.connect(partial(self.set_page, 5))
        # Direct page shortcuts: Ctrl+1 through Ctrl+0 (pages 0–9) and Ctrl+Shift+1 for page 10
        for _i in range(10):
            _idx = _i  # capture
            shortcut = QShortcut(QKeySequence(f"Ctrl+{(_i + 1) % 10 if _i < 9 else 0}"), self)
            shortcut.activated.connect(partial(self.set_page, _idx))
        shortcut = QShortcut(QKeySequence("Ctrl+Shift+1"), self)
        shortcut.activated.connect(partial(self.set_page, 10))
        self.add_log("Application started" + (" (DEMO mode)" if demo else ""))
        settings_warning = settings_warning_message(self.settings_load.warnings)
        if settings_warning:
            self.statusBar().showMessage(settings_warning, 15000)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(self.poll_period_ms())
        self.metric_timer = QTimer(self)
        self.metric_timer.timeout.connect(self.refresh_resources)
        self.metric_timer.start(self.metric_period_ms())
        self.tail_timer = QTimer(self)
        self.tail_timer.timeout.connect(self.poll_tail)
        # Do not wake up the UI every 900 ms until a log file is selected.
        QTimer.singleShot(200, self, self._start_initial_refresh)
        QTimer.singleShot(300, self.refresh_resources)
        has_existing_profile = bool(self.conf.get("binary") or self.conf.get("mutagen_path"))
        if not demo and not self.conf.get("onboarding_completed", False):
            if has_existing_profile:
                # Existing valid profile from earlier version: mark completed to avoid repeated popups on upgrade (M92)
                self.conf["onboarding_completed"] = True
            elif show_startup_onboarding:
                QTimer.singleShot(500, self, self.open_onboarding)
        QTimer.singleShot(1500, self.check_for_release_update_on_startup)
        if not demo:
            QTimer.singleShot(0, self.refresh_replacement_recovery)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(url.isLocalFile() and Path(url.toLocalFile()).is_dir() for url in urls):
                event.acceptProposedAction()
                return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(url.isLocalFile() and Path(url.toLocalFile()).is_dir() for url in urls):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                local_path = url.toLocalFile()
                if Path(local_path).is_dir():
                    event.acceptProposedAction()
                    self.handle_dropped_folder(local_path)
                    return
        event.ignore()

    def handle_dropped_folder(self, folder_path: str) -> None:
        norm_path = os.path.normpath(folder_path)
        self.set_page(1)
        self.create_session("sync", initial_path=norm_path)

    def poll_period_ms(self) -> int:
        eco = self._eco_hidden and bool(self.conf.get("eco_tray", True))
        return (
            self.adaptive_policy.interval(
                enabled=bool(self.conf.get("adaptive_poll", True)),
                normal=int(self.conf.get("interval", 4)),
                eco=eco,
            )
            * 1000
        )

    def metric_period_ms(self) -> int:
        """User-selectable detail rate, with an optional low-impact tray mode."""
        seconds = max(1, min(10, int(self.conf.get("metric_interval", 2))))
        if self._eco_hidden and self.conf.get("eco_tray", True):
            seconds = max(6, seconds)
        return seconds * 1000

    def update_polling_mode(self) -> None:
        self._eco_hidden = not self.isVisible() or self.isMinimized()
        tray_idle = self._eco_hidden and bool(self.conf.get("eco_tray", True))
        now = time.monotonic()
        if tray_idle != self._tray_idle_mode:
            if self._tray_idle_mode and self._tray_idle_started_at is not None:
                self._tray_idle_seconds_pending += max(0.0, now - self._tray_idle_started_at)
            self._tray_idle_started_at = now if tray_idle else None
            self._tray_idle_mode = tray_idle
        if hasattr(self, "metric_timer"):
            self.metric_timer.setInterval(self.metric_period_ms())
        if hasattr(self, "timer"):
            self.timer.setInterval(self.poll_period_ms())

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.update_polling_mode()
        if getattr(self, "_event_view_dirty", False):
            QTimer.singleShot(0, self.refresh_log_view_if_needed)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.update_polling_mode()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.update_polling_mode()
            if getattr(self, "_event_view_dirty", False):
                QTimer.singleShot(0, self.refresh_log_view_if_needed)

    def focus_search(self) -> None:
        """Focus and select text in the search input matching current active page."""
        idx = self.pages.currentIndex()
        target: QLineEdit | None = None
        if idx == 1 and hasattr(self, "sync_search"):
            target = self.sync_search
        elif idx == 2 and hasattr(self, "forward_search"):
            target = self.forward_search
        elif idx == 3 and hasattr(self, "history_tabs"):
            target = (
                self.event_search if self.history_tabs.currentIndex() == 0 else self.tail_filter
            )
        if target is not None:
            target.setFocus()
            target.selectAll()

    def set_ui_mode(self, mode: str) -> None:
        self.preferences_controller.set_ui_mode(mode)

    def apply_theme(self, theme: str) -> None:
        self.preferences_controller.apply_theme(theme)
        self._update_theme_toggle_icon(self.property("mutauiResolvedTheme"))
        if hasattr(self, "pages") and self.pages.currentIndex() in (1, 2):
            self.refresh_detail("sync" if self.pages.currentIndex() == 1 else "forward")

    def _update_theme_toggle_icon(self, resolved: str | None = None) -> None:
        if not hasattr(self, "theme_toggle_btn"):
            return
        if resolved is None:
            try:
                system_is_light = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
            except (AttributeError, RuntimeError):
                system_is_light = False
            resolved = resolve_theme(
                self.conf.get("theme", "dark"), system_is_light=system_is_light
            )
        icon = "sun" if resolved == "dark" else "moon"
        self.theme_toggle_btn.setIcon(stroke_icon(icon, resolved))

    def toggle_theme_quick(self) -> None:
        resolved = self.property("mutauiResolvedTheme")
        if resolved not in {"light", "dark"}:
            theme = self.conf.get("theme", "dark")
            try:
                system_is_light = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
            except (AttributeError, RuntimeError):
                system_is_light = False
            resolved = resolve_theme(theme, system_is_light=system_is_light)
        new_theme = "light" if resolved == "dark" else "dark"
        try:
            path = settings_path()
            candidate, revision = _load_reviewed_session_settings(path, self.conf, demo=self.demo)
            candidate["theme"] = new_theme
            write_settings_if_unchanged(path, candidate, expected_sha256=revision)
        except ConcurrentSettingsChange:
            self.report_error(
                "Nastavení se změnilo. Motiv nebyl uložen; "
                "před dalším uložením načtěte nastavení znovu."
                if self.ui_language.startswith("cs")
                else "Settings changed. The theme was not saved; "
                "reload settings before saving again."
            )
            return
        except OSError as exc:
            self.report_error(str(exc))
            return
        self.conf = candidate
        self.apply_theme(new_theme)
        if hasattr(self, "theme_input"):
            idx = self.theme_input.findData(new_theme)
            if idx >= 0:
                self.theme_input.setCurrentIndex(idx)
        self._update_theme_toggle_icon()
        theme_label = translate(f"appearance.{new_theme}", self.ui_language).lower()
        msg = (
            f"Theme switched to {theme_label}"
            if self.ui_language == "en"
            else f"Motiv přepnut na {theme_label}"
        )
        if hasattr(self, "statusBar") and self.statusBar():
            self.statusBar().showMessage(msg, 3000)

    def apply_ui_language(self, language: str) -> None:
        self.preferences_controller.apply_ui_language(language)
        self.render_log_view()

    def create_ui(self) -> None:
        root = QWidget()
        root.setObjectName("main")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(218)
        self.sidebar = sidebar
        sidelay = QVBoxLayout(sidebar)
        sidelay.setContentsMargins(14, 22, 14, 16)
        sidelay.setSpacing(8)
        logorow = QHBoxLayout()
        logorow.setSpacing(10)
        logo = QLabel()
        self.sidebar_logo = logo
        logo.setPixmap(self.make_icon().pixmap(34, 34))
        logorow.addWidget(logo)
        brand = label("Mutagen Control", size=16, bold=True)
        self.sidebar_brand = brand
        brand.setWordWrap(True)
        logorow.addWidget(brand, 1)
        logorow.addStretch()
        self.theme_toggle_btn = QPushButton()
        self.theme_toggle_btn.setObjectName("themeToggle")
        self.theme_toggle_btn.setFixedSize(32, 32)
        self.theme_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_theme_toggle_icon()
        self.theme_toggle_btn.clicked.connect(self.toggle_theme_quick)
        set_localized_tooltip(self.theme_toggle_btn, "Toggle dark/light theme")
        set_localized_accessible_name(self.theme_toggle_btn, "Toggle dark/light theme")
        logorow.addWidget(self.theme_toggle_btn)
        sidelay.addLayout(logorow)
        sidelay.addSpacing(14)
        nav_scroller = self.nav_scroller = QScrollArea()
        nav_scroller.setObjectName("navscroll")
        nav_scroller.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroller.setWidgetResizable(True)
        nav_scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        nav_content = QWidget()
        nav_content.setObjectName("navcontent")
        nav_layout = QVBoxLayout(nav_content)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(2)
        self.nav = []
        self.nav_section_labels = {}
        for i, route in enumerate(PAGE_ROUTES):
            if route.section:
                nav_layout.addSpacing(12 if i else 1)
                section_label = label(route.section, muted=True, size=11, bold=True)
                section_label.setContentsMargins(9, 0, 0, 4)
                nav_layout.addWidget(section_label)
                self.nav_section_labels[route.route_id] = section_label
            nav_title = translate_route(route.route_id, "title", self.ui_language, route.title)
            b = button(nav_title, partial(self.set_page, i), kind="nav")
            b.setProperty("mutauiLabel", nav_title)
            b.setAccessibleName(nav_title)
            set_stroke_icon(b, route.route_id)
            b.setCheckable(True)
            b.setMinimumHeight(36)
            b.setToolTip(
                translate_route(route.route_id, "tooltip", self.ui_language, route.tooltip)
            )
            nav_layout.addWidget(b)
            self.nav.append(b)
        nav_layout.addStretch()
        nav_scroller.setWidget(nav_content)
        sidelay.addWidget(nav_scroller, 1)
        statecard = QFrame()
        self.sidebar_statecard = statecard
        statecard.setObjectName("inner")
        sc = QVBoxLayout(statecard)
        sc.setContentsMargins(12, 10, 12, 10)
        sc.setSpacing(4)
        self.side_state = label("●  Checking…", bold=True)
        self.side_state.setWordWrap(True)
        sc.addWidget(self.side_state)
        self.side_sub = label("Waiting for first update", muted=True, size=11)
        self.side_sub.setWordWrap(True)
        sc.addWidget(self.side_sub)
        sidelay.addWidget(statecard)
        version = label(f"v{__version__}", muted=True, size=11)
        self.sidebar_version = version
        version.setContentsMargins(4, 0, 0, 0)
        sidelay.addWidget(version)
        outer.addWidget(sidebar)
        content = QWidget()
        content.setObjectName("main")
        cr = self.content_layout = QVBoxLayout(content)
        cr.setContentsMargins(31, 26, 31, 18)
        cr.setSpacing(18)
        topline = self.page_header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        topline.setSpacing(10)
        titlearea = QVBoxLayout()
        titlearea.setSpacing(3)
        self.page_name = label("Overview", size=29, bold=True)
        self.page_caption = label("Manage Mutagen in one place", muted=True)
        self.page_caption.setWordWrap(True)
        titlearea.addWidget(self.page_name)
        titlearea.addWidget(self.page_caption)
        topline.addLayout(titlearea, 1)
        header_actions = QHBoxLayout()
        header_actions.setSpacing(6)
        header_actions.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.mode_selector = QComboBox()
        set_localized_accessible_name(self.mode_selector, "Interface mode")
        for mode in ("basic", "advanced"):
            self.mode_selector.addItem(translate(f"mode.{mode}", self.ui_language), mode)
        self.mode_selector.setCurrentIndex(0)
        self.mode_selector.currentIndexChanged.connect(
            lambda _index: self.set_ui_mode(self.mode_selector.currentData())
        )
        header_actions.addWidget(self.mode_selector)
        self.updated = label("Not updated", muted=True, size=11)
        self.updated.setTextFormat(Qt.TextFormat.PlainText)
        self.updated.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.updated.setVisible(not self.demo)
        nav_btn = button("Go to…", self.open_navigator)
        set_stroke_icon(nav_btn, "search")
        set_localized_tooltip(nav_btn, "Ctrl+K — Quick navigation: go to any page")
        header_actions.addWidget(nav_btn)
        self.refresh_btn = button("Refresh status", lambda: self.refresh(force=True))
        set_stroke_icon(self.refresh_btn, "refresh")
        set_localized_tooltip(
            self.refresh_btn, "Ctrl+R or F5 — Force immediate status refresh from Mutagen"
        )
        header_actions.addWidget(self.refresh_btn)
        topline.addLayout(header_actions)
        cr.addLayout(topline)
        self.command_progress = label("", bold=True)
        self.command_progress.setTextFormat(Qt.TextFormat.PlainText)
        self.command_progress.setWordWrap(True)
        self.command_progress.hide()
        cr.addWidget(self.command_progress)
        self._command_static_buttons: list[QPushButton] = []
        self.pages = LazyStackedWidget()
        cr.addWidget(self.pages, 1)
        page_builders: tuple[Callable[[], QWidget], ...] = (
            self.dashboard_page,
            partial(self.sessions_page, "sync"),
            partial(self.sessions_page, "forward"),
            self.logs_page,
            self.daemon_page,
            self.settings_page,
            self.monitoring_page,
            self.diagnostics_page,
            self.alerts_page,
            self.endpoints_page,
            self.servers_page,
        )
        for index, factory in enumerate(page_builders):
            if index == 5:
                self.pages.add_lazy_page(factory)
            else:
                self.pages.addWidget(factory())
        bottom = QHBoxLayout()
        self.footer = label("Mutagen CLI  /  local connection", muted=True, size=11)
        self.footer.setTextFormat(Qt.TextFormat.PlainText)
        self.footer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bottom.addWidget(self.footer, 1)
        bottom.addWidget(self.updated, 1)
        self.writer_status = label("History: waiting for samples", muted=True, size=10)
        bottom.addWidget(self.writer_status)
        cr.addLayout(bottom)
        outer.addWidget(content, 1)
        self.set_page(0)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if hasattr(self, "sidebar"):
            w = event.size().width() if hasattr(event, "size") else self.width()
            compact = w < 1100
            narrow = w < 640
            self.sidebar.setFixedWidth(64 if narrow else 190 if compact else 218)
            self.nav_compact = narrow
            self._update_compact_action_labels()
            self.sidebar.layout().setContentsMargins(
                *((8, 10, 8, 10) if narrow else (14, 22, 14, 16))
            )
            self.sidebar_logo.setVisible(not narrow)
            self.sidebar_brand.setVisible(not narrow)
            self.sidebar_statecard.setVisible(not narrow)
            self.sidebar_version.setVisible(not narrow)
            self.nav_scroller.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                if narrow
                else Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            for nav_button in self.nav:
                title = nav_button.property("mutauiLabel")
                nav_button.setText("" if narrow else title)
                nav_button.setAccessibleName(nav_button.property("mutauiLabel"))
            if hasattr(self, "preferences_controller") and hasattr(self, "pages"):
                current_route = PAGE_ROUTES[self.pages.currentIndex()].route_id
                self.preferences_controller.update_navigation(current_route)
            self.page_header.setDirection(
                QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
            )
            margins = (
                (10, 12, 10, 10) if narrow else (18, 18, 18, 14) if compact else (24, 20, 24, 14)
            )
            self.content_layout.setContentsMargins(*margins)
            self.content_layout.setSpacing(8 if narrow else 12 if compact else 14)
            wide_overview = w >= 1280
            horizontal = QBoxLayout.Direction.LeftToRight
            vertical = QBoxLayout.Direction.TopToBottom
            self.overview_body.setDirection(horizontal if wide_overview else vertical)
            self.overview_hero_layout.setDirection(vertical if narrow else horizontal)
            self.health_ring.setVisible(w >= 800)
            self.overview_metrics.setDirection(vertical if narrow else horizontal)
            for divider in self.overview_metric_dividers:
                divider.setVisible(not narrow)
            self.overview_titlebar.setDirection(vertical if w < 800 else horizontal)
            self.overview_activity.setDirection(vertical if narrow else horizontal)
            self.overview_hero_layout.parentWidget().layout().setContentsMargins(
                12 if narrow else 21, 14, 12 if narrow else 21, 14
            )
            self.overview_charts.setDirection(vertical if narrow or wide_overview else horizontal)
            for header in (self.sync_session_header, self.forward_session_header):
                header.setDirection(vertical if compact else horizontal)
            for workspace in (self.sync_workspace, self.forward_workspace):
                workspace.setDirection(horizontal if wide_overview else vertical)

    def _update_compact_action_labels(self) -> None:
        compact = getattr(self, "nav_compact", False)
        for action, source in (
            (self.dashboard_sync_all_button, "All Sync Sessions →"),
            (self.dashboard_forward_all_button, "All Forwarding Sessions →"),
            (self.dashboard_monitoring_button, "Open monitoring"),
        ):
            action.setText("" if compact else translate_text(source, self.ui_language))

    def closeEvent(self, event: Any) -> None:
        TrayMixin.closeEvent(self, event)

    def set_page(self, index: int) -> None:
        route = PAGE_ROUTES[index]
        self.pages.setCurrentIndex(index)
        if index == 3:
            self.refresh_log_view_if_needed()
        if self.ui_mode == "basic":
            self.preferences_controller.update_navigation(route.route_id)
        self.page_name.setText(
            translate_route(route.route_id, "title", self.ui_language, route.title)
        )
        self.page_caption.setText(
            translate_route(route.route_id, "caption", self.ui_language, route.caption)
        )
        for i, b in enumerate(self.nav):
            b.setChecked(i == index)
        self.nav_scroller.ensureWidgetVisible(self.nav[index], 0, 4)
        if index in (0, 6):
            self.refresh_charts(force=True)
        if index == 6 and hasattr(self, "process_table"):
            self.fill_processes(
                self.sampler.last_processes
                if not self.demo and self._resource_error_tooltip is None else []
            )
        if index == 9 and hasattr(self, "endpoint_combo"):
            self.update_endpoint_details()
        if index == 7 and hasattr(self, "diagnostics_view"):
            self.update_diagnostics(self.snapshot)
        if index == 10 and hasattr(self, "server_selector"):
            self.update_server_details()
        if index in (1, 2) and hasattr(self, "sync_details"):
            self.refresh_detail("sync" if index == 1 else "forward")


__all__ = ["MainWindow"]
