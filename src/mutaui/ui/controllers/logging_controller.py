"""Event logging and export mixin for MainWindow."""

from __future__ import annotations

import sqlite3
from contextlib import suppress
from datetime import datetime
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from mutaui.services.event_log_view import (
    EVENT_VIEW_BLOCK_LIMIT,
    EventViewBudget,
    project_event_entry,
    project_event_suffix,
)
from mutaui.ui.formatters import _czech_plural
from mutaui.ui.localization import set_localized_text
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.text_export import write_text_export
from mutaui.ui.widgets.basic import append_plain_text_preserving_view


class LoggingMixin:
    """Mixin managing application event logs, persistent history recording, and exports."""

    def add_log(self: Any, message: object) -> None:
        safe_message = str(message).replace("\r", "").strip()
        retained_before = len(self.logs)
        self.logs.append(f"[{datetime.now():%d.%m. %H:%M:%S}] {safe_message}")
        severity = "warning" if "ERROR" in safe_message or "WARNING" in safe_message else "info"
        if self.recorder is not None:
            self.recorder.add_event(safe_message, severity)
        else:
            with suppress(sqlite3.Error):
                self.history.add_event(safe_message, severity)
        view = getattr(self, "log_view", None)
        if view is None or not view.isVisible() or self.isMinimized():
            self._event_view_dirty = True
            return
        budget = getattr(self, "_event_view_budget", None)
        if (budget is None or getattr(self, "_event_view_dirty", False)
                or view.document().blockCount() != max(1, budget.total_blocks)):
            LoggingMixin.render_log_view(self)
            return
        entry = project_event_entry(self._localized_log_entry(self.logs[-1]), LoggingMixin._oversized_event_notice())
        removed = budget.append(entry, retained_before=retained_before, retained_after=len(self.logs))
        if removed:
            LoggingMixin._append_trimmed_event(self, entry.text, removed, budget.total_blocks - entry.blocks)
        else:
            append_plain_text_preserving_view(view, entry.text, follow_end=True)
        LoggingMixin._update_log_count(self)

    @staticmethod
    def _oversized_event_notice() -> str:
        if active_language().startswith("cs"):
            return "Událost přesahuje limit zobrazení; úplný text obsahuje export .txt."
        return "Event exceeds the display limit; use the .txt export for the full text."

    def _append_trimmed_event(self: Any, text: str, removed_blocks: int, remaining_blocks: int) -> None:
        # Qt removes leading blocks when its maximum is lowered. Use the
        # complete-entry budget rather than letting an append split a record.
        view = self.log_view
        scrollbar = view.verticalScrollBar()
        previous_position = scrollbar.value()
        follow_end = previous_position >= scrollbar.maximum()
        cursor = view.textCursor()
        selected = cursor.hasSelection()
        if remaining_blocks:
            view.setMaximumBlockCount(remaining_blocks)
            view.setMaximumBlockCount(EVENT_VIEW_BLOCK_LIMIT)
        else:
            view.clear()
        view.appendPlainText(text)
        if selected and remaining_blocks:
            view.setTextCursor(cursor)
        if follow_end and not selected:
            scrollbar.setValue(scrollbar.maximum())
        else:
            scrollbar.setValue(min(max(0, previous_position - removed_blocks), scrollbar.maximum()))

    def refresh_log_view_if_needed(self: Any, *_args: object) -> None:
        view = getattr(self, "log_view", None)
        if (not getattr(self, "_shutdown_pending", False)
                and view is not None and view.isVisible() and not self.isMinimized()
                and getattr(self, "_event_view_dirty", False)):
            LoggingMixin.render_log_view(self)

    def _update_log_count(self: Any) -> None:
        if hasattr(self, "log_count_label"):
            n = len(self.logs)
            budget = getattr(self, "_event_view_budget", None)
            shown = len(budget.entries) if budget is not None else n
            if shown < n and not getattr(self, "_event_view_dirty", False):
                set_localized_text(
                    self.log_count_label, f"Showing {shown} of {n} retained entries",
                    czech=f"Zobrazeno {shown} z {n} uchovaných položek",
                )
            else:
                set_localized_text(
                    self.log_count_label,
                    f"{n} {'entry' if n == 1 else 'entries'}",
                    czech=f"{n} {_czech_plural(n, ('položka', 'položky', 'položek'))}",
                )

    @staticmethod
    def _localized_log_entry(entry: str) -> str:
        timestamp, separator, message = entry.partition("] ")
        if not separator:
            return translate_text(entry, active_language())
        return f"{timestamp}{separator}{translate_text(message, active_language())}"

    def render_log_view(self: Any) -> None:
        view = getattr(self, "log_view", None)
        if view is None or not hasattr(view, "verticalScrollBar"):
            self._event_view_budget = None
            self._event_view_dirty = True
            return
        scrollbar = view.verticalScrollBar()
        old_position = scrollbar.value()
        follow_end = old_position >= scrollbar.maximum()
        suffix = project_event_suffix(self.logs, self._localized_log_entry, LoggingMixin._oversized_event_notice())
        view.setPlainText("\n".join(entry.text for entry in suffix))
        self._event_view_budget = EventViewBudget(suffix)
        self._event_view_dirty = False
        scrollbar.setValue(
            scrollbar.maximum() if follow_end else min(old_position, scrollbar.maximum())
        )
        LoggingMixin._update_log_count(self)

    def clear_logs(self: Any) -> None:
        """Clear entries from this view without modifying persistent database history."""
        self.logs.clear()
        if getattr(self, "log_view", None) is not None:
            self.log_view.clear()
        self._event_view_budget = EventViewBudget()
        self._event_view_dirty = False
        LoggingMixin._update_log_count(self)

    def confirm_delete_history(self: Any) -> None:
        if self.demo or getattr(self, "_history_purge_pending", False):
            return
        czech = active_language().startswith("cs")
        answer = QMessageBox.question(
            self,
            "Smazat historii?" if czech else "Delete history?",
            "Trvale smazat uložené události? Relace Mutagenu zůstanou beze změny."
            if czech
            else "Permanently delete saved events? Mutagen sessions will stay unchanged.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.purge_database_history()

    def purge_database_history(self: Any) -> None:
        """Delete stored event history; this does not change native Mutagen sessions."""
        if getattr(self, "demo", False) or getattr(self, "_history_purge_pending", False):
            return
        if self.recorder is not None:
            result = self.recorder.clear_events()
            if result is None:
                self._history_purge_pending = True
                self._history_purge_log_entries = tuple(self.logs)
                QMessageBox.information(
                    self,
                    translate_text("Delete Pending", active_language()),
                    translate_text(
                        "The database has not confirmed deletion yet. The history view will update when it finishes.",
                        active_language(),
                    ),
                )
                QTimer.singleShot(100, self._finish_pending_history_purge)
                return
            if not result:
                QMessageBox.critical(
                    self,
                    translate_text("Delete Failed", active_language()),
                    translate_text("Database locked or error: {err}", active_language()).format(
                        err=self.recorder.last_error or "Timed out while waiting for the database."
                    ),
                )
                return
        else:
            try:
                self.history.clear_events()
            except sqlite3.Error as exc:
                QMessageBox.critical(
                    self,
                    translate_text("Delete Failed", active_language()),
                    translate_text("Database error: {err}", active_language()).format(err=str(exc)),
                )
                return
        LoggingMixin.clear_logs(self)

    def _finish_pending_history_purge(self: Any) -> None:
        result = self.recorder.take_completed_clear_result()
        if result is None:
            QTimer.singleShot(100, self._finish_pending_history_purge)
            return
        self._history_purge_pending = False
        purge_entries: tuple[str, ...] = getattr(self, "_history_purge_log_entries", ())
        self._history_purge_log_entries = ()
        if not result:
            QMessageBox.critical(
                self,
                translate_text("Delete Failed", active_language()),
                translate_text("Database locked or error: {err}", active_language()).format(
                    err=self.recorder.last_error or "The database did not confirm deletion."
                ),
            )
            return
        purge_log_ids = {id(entry) for entry in purge_entries}
        remaining_logs = [entry for entry in self.logs if id(entry) not in purge_log_ids]
        self.logs.clear()
        self.logs.extend(remaining_logs)
        self.render_log_view()
        LoggingMixin._update_log_count(self)

    def export_logs(self: Any) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Save History", active_language()),
            "mutagen-control-log.txt",
            translate_text("Text (*.txt)", active_language()),
        )
        if not path:
            return
        try:
            write_text_export(path, "\n".join(self.logs) + "\n", history_path=self.history.path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, translate_text("Write Error", active_language()), str(exc))
