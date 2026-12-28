"""System tray and lifecycle controller mixin for MainWindow."""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
)

from mutaui.ui.formatters import localized_action
from mutaui.ui.localization import set_localized_tooltip
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.styles.main_stylesheet import TEAL
from mutaui.ui.tray_status import update_tray_status as update_tray_status_ui
from mutaui.ui.controllers.session_table_controller import _notification_scope_is_current


class TrayMixin:
    """Mixin providing system tray management, icon coloring, and window lifecycle."""

    @staticmethod
    def make_icon() -> QIcon:
        pix = QPixmap(64, 64)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(TEAL))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(3, 3, 58, 58), 17, 17)
        p.setBrush(QColor("#0C1B25"))
        p.drawRoundedRect(QRectF(16, 16, 11, 32), 5, 5)
        p.drawRoundedRect(QRectF(34, 16, 11, 32), 5, 5)
        p.end()
        return QIcon(pix)

    def create_tray(self: Any) -> None:
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self._last_notification_session_keys = ()
        self._last_notification_scope = None
        set_localized_tooltip(self.tray, "Mutagen Control")
        menu = QMenu(self)
        show_action = localized_action("Open Mutagen Control", self)
        show_action.triggered.connect(self.show_window)
        quit_action = localized_action("Quit", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(show_action)
        for title, index in (("Open synchronization", 1), ("Open diagnostics", 7)):
            action = localized_action(title, self)
            action.triggered.connect(
                lambda _checked=False, target=index: self.open_tray_page(target)
            )
            menu.addAction(action)
        refresh_action = localized_action("Refresh status", self)
        refresh_action.triggered.connect(lambda: self.refresh(force=True))
        menu.addAction(refresh_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: (
                self.show_window()
                if reason == QSystemTrayIcon.ActivationReason.DoubleClick
                else None
            )
        )
        self.tray.messageClicked.connect(self.open_notified_issue)
        if hasattr(self, "snapshot") and self.snapshot is not None:
            self.update_tray_status(self.snapshot, {})
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def open_tray_page(self: Any, index: int) -> None:
        self.show_window()
        self.set_page(index)

    def _tray_status_icon(self: Any, status: str) -> QIcon:
        pixmap = self.windowIcon().pixmap(64, 64)
        painter = QPainter(pixmap)
        colors = {
            "issue": "#EF4444",
            "paused": "#F59E0B",
            "busy": "#38BDF8",
            "healthy": "#22C55E",
            "disconnected": "#F59E0B",
            "idle": "#64748B",
            "offline": "#EF4444",
            "unknown": "#A78BFA",
        }
        border_color = "#FFFFFF" if getattr(self, "conf", {}).get("theme") == "light" else "#0B1019"
        painter.setPen(QPen(QColor(border_color), 2))
        painter.setBrush(QColor(colors.get(status, colors["unknown"])))
        painter.drawEllipse(43, 43, 18, 18)
        painter.end()
        return QIcon(pixmap)

    def update_tray_status(self: Any, snap: Any, states: Mapping[tuple[str, str], str]) -> None:
        if self.demo:
            set_localized_tooltip(self.tray, "Demo mode — simulated data")
            return
        update_tray_status_ui(self.tray, self._tray_status_icon, snap, states)

    def open_notified_issue(self: Any) -> None:
        keys = self._last_notification_session_keys
        scope = getattr(self, "_last_notification_scope", None)
        if not keys:
            self.show_window()
            return
        if not _notification_scope_is_current(self, scope):
            self.show_window()
            QMessageBox.information(
                self, translate_text("Open session", active_language()),
                translate_text(
                    "Exact session ID is unavailable or ambiguous in the latest snapshot.",
                    active_language(),
                ),
            )
            return
        if len(keys) == 1:
            kind, identifier = keys[0]
        else:
            snapshot = getattr(self, "snapshot", None)
            language = active_language()
            labels = []
            for kind, identifier in keys:
                sessions = (
                    (getattr(snapshot, kind, ()) or ()) if kind in ("sync", "forward") else ()
                )
                name = next(
                    (
                        str(session.get("name") or "").strip()
                        for session in sessions
                        if isinstance(session, Mapping) and session.get("identifier") == identifier
                    ),
                    "",
                )
                if name and name != identifier:
                    kind_label = translate_text("Sync" if kind == "sync" else "Forward", language)
                    labels.append(f"{kind_label}: {name} ({identifier})")
                else:
                    labels.append(f"{kind}: {identifier}")
            selected, accepted = QInputDialog.getItem(
                self,
                translate_text("Session issues", active_language()),
                translate_text("Choose the session to open", active_language()),
                labels,
                0,
                False,
            )
            if not accepted:
                return
            kind, identifier = keys[labels.index(selected)]
        # The modal can process a CLI change before the user's selection.
        # Keep the original tuple and client, never substitute a newer notice.
        if not _notification_scope_is_current(self, scope):
            self.show_window()
            QMessageBox.information(
                self, translate_text("Open session", active_language()),
                translate_text(
                    "Exact session ID is unavailable or ambiguous in the latest snapshot.",
                    active_language(),
                ),
            )
            return
        self.handle_launch_request({
            "command": "open_notification_session", "session_kind": kind,
            "session_id": identifier, "notification_scope": scope,
        })

    def tray_idle_seconds(self: Any) -> float:
        now = time.monotonic()
        elapsed = float(self._tray_idle_seconds_pending)
        if self._tray_idle_mode and self._tray_idle_started_at is not None:
            elapsed += max(0.0, now - float(self._tray_idle_started_at))
        return float(round(elapsed, 3))

    def commit_tray_idle_sample(self: Any) -> None:
        self._tray_idle_seconds_pending = 0.0
        self._tray_idle_started_at = time.monotonic() if self._tray_idle_mode else None

    def show_window(self: Any) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.update_polling_mode()

    def quit_app(self: Any) -> None:
        if self.pending_action:
            QMessageBox.information(
                self,
                translate_text("Mutagen Command in Progress", active_language()),
                translate_text("Wait for the current command to finish first.", active_language()),
            )
            self.show_window()
            return
        self.tail_timer.stop()
        self._allow_exit = True
        # The close event can defer exit for workers, recorder or project
        # watchers. Keep the tray accessible until terminal close accepts.
        self.close()

    def _show_tray_for_close(self: Any) -> bool:
        """Hide the window only when an accessible tray icon is requested."""
        if self.demo or self._allow_exit or not self.conf.get("tray", True):
            return False
        tray = getattr(self, "tray", None)
        if tray is None:
            return False
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return False
            # The desktop tray can appear after application startup, when
            # create_tray may not yet have requested a visible icon.
            if not tray.isVisible():
                tray.show()
            return bool(tray.isVisible())
        except RuntimeError:
            return False

    def closeEvent(self: Any, event: QCloseEvent) -> None:
        if self.pending_action and self._allow_exit:
            event.ignore()
            QMessageBox.information(
                self,
                translate_text("Mutagen Command in Progress", active_language()),
                translate_text("Wait for the current command to finish first.", active_language()),
            )
            return
        if TrayMixin._show_tray_for_close(self):
            self.hide()
            event.ignore()
        else:
            refresh_cancel_event = getattr(self, "_refresh_cancel_event", None)
            if refresh_cancel_event is not None:
                refresh_cancel_event.set()
            # This is a true close, not hide-to-tray. The dispatcher will
            # suppress callbacks while closing, so retire the read owner now;
            # worker IDs remain tracked until actual completion.
            self._snapshot_poll_owner = None
            self.pending_poll = False
            self._refresh_again = False
            pending_launches = getattr(self, "_pending_launch_requests", None)
            if isinstance(pending_launches, list):
                pending_launches.clear()
            self.tail_timer.stop()
            if hasattr(self, "metric_timer"):
                self.metric_timer.stop()
            if hasattr(self, "timer"):
                self.timer.stop()
            if self.workers:
                self._shutdown_pending = True
                self.statusBar().showMessage(
                    translate_text(
                        "Waiting for background tasks to finish before closing…",
                        active_language(),
                    )
                )
                event.ignore()
                return
            if self.recorder is not None:
                started = getattr(self, "_recorder_shutdown_started", None)
                if started is None:
                    started = self._recorder_shutdown_started = time.monotonic()
                    self.recorder.request_close()
                if not self.recorder.finished and time.monotonic() - started < 8:
                    self._shutdown_pending = True
                    event.ignore()
                    QTimer.singleShot(100, self.close)
                    return
                if not self.recorder.close(timeout=0):
                    print(self.recorder.last_error, file=sys.stderr)
            app_inst = QApplication.instance()
            if app_inst is not None:
                from mutaui.ui.project_watch_process import close_project_watchers

                pending_watchers = close_project_watchers(app_inst)
                if pending_watchers:
                    already_waiting = getattr(self, "_project_watch_shutdown_pending", False)
                    self._project_watch_shutdown_pending = True
                    self.statusBar().showMessage(
                        "Čekání na ukončení sledování souborů projektů…"
                        if active_language() == "cs"
                        else "Waiting for project file watchers to stop…"
                    )
                    if not already_waiting:
                        for watcher in pending_watchers:
                            watcher.finished.connect(lambda: QTimer.singleShot(0, self.close))
                    event.ignore()
                    return
            with suppress(Exception):
                self.history.close()
            if hasattr(self, "_cleanup_worker_dispatcher"):
                self._cleanup_worker_dispatcher()
            self._shutdown_pending = False
            tray = getattr(self, "tray", None)
            if tray is not None:
                with suppress(RuntimeError):
                    tray.hide()
            event.accept()
            if app_inst is not None:
                app_inst.quit()
