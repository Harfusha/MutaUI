"""Consent-gated native project YAML editor with an explicit diff preview."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import cast

from PySide6.QtCore import QMetaObject, QObject, QThreadPool, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QWidget,
)

from mutaui.projects.native_project import NativeProjectSnapshot
from mutaui.projects.project_editor import (
    ProjectEditPreview,
    ProjectEditReceipt,
    apply_project_yaml_edit,
    preview_project_yaml_edit,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_title,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import (
    add_localized_row,
    add_localized_tab,
    button,
    label,
    localized_checkbox,
    titled_dialog_layout,
)
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.worker import Worker


class ProjectYamlEditorDialog(QDialog):
    def __init__(
        self,
        snapshot: NativeProjectSnapshot,
        audit_path: str | Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.snapshot = snapshot
        self.audit_path = Path(audit_path)
        self.preview: ProjectEditPreview | None = None
        self.receipt: ProjectEditReceipt | None = None
        self._active_worker: Worker | None = None
        self._worker_connections: list[QMetaObject.Connection] = []
        self._on_result: Callable[[object], None] | None = None
        self._on_error: Callable[[str], None] | None = None
        self._closed = False
        self._applying = False
        set_localized_title(self, "Edit Native Mutagen Project")
        available = self.screen().availableGeometry()
        self.resize(min(920, available.width() - 48), min(700, available.height() - 72))
        layout = titled_dialog_layout(self, "Edit Native Mutagen Project")
        layout.addWidget(
            label(
                "Saving updates this project file and keeps a backup. "
                "Project actions and hooks require separate consent.",
                muted=True,
            )
        )
        file_form = QFormLayout()
        project_file = QLineEdit(str(snapshot.path))
        project_file.setReadOnly(True)
        project_file.setCursorPosition(0)
        project_file.setToolTip(str(snapshot.path))
        add_localized_row(file_form, "Native file", project_file)
        set_localized_accessible_name(project_file, "Native file")
        layout.addLayout(file_form)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.editor = QPlainTextEdit(snapshot.raw_text or "")
        self.editor.setTabStopDistance(28)
        set_localized_placeholder(self.editor, "Native Mutagen project YAML")
        self.diff = QPlainTextEdit()
        self.diff.setReadOnly(True)
        set_localized_placeholder(self.diff, "Validate the edit to review the exact YAML diff.")
        for page, title in ((self.editor, "Project YAML"), (self.diff, "Diff preview")):
            set_localized_accessible_name(page, title)
            add_localized_tab(self.tabs, page, title)
        layout.addWidget(self.tabs, 1)
        self.consent = localized_checkbox("Approve shown diff")
        set_localized_accessible_name(self.consent, "I approve this diff for the shown file")
        layout.addWidget(self.consent)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        layout.addWidget(self.status)
        controls = FlowLayout()
        self.stage_button = button("Validate and preview diff", self.stage_edit)
        self.apply_button = button("Apply with backup", self.apply_edit, kind="primary")
        self.apply_button.setAutoDefault(False)
        controls.addWidget(self.stage_button)
        controls.addWidget(self.apply_button)
        controls.addWidget(button("Close", self.reject))
        layout.addLayout(controls)
        self.consent.toggled.connect(self._update_apply_enabled)
        self.editor.textChanged.connect(self.invalidate_preview)
        self.invalidate_preview()
        self.editor.setFocus()

    def invalidate_preview(self) -> None:
        self.preview = None
        self.diff.clear()
        self.consent.setChecked(False)
        self.consent.setEnabled(False)
        self._update_apply_enabled(False)

    def _update_apply_enabled(self, checked: bool) -> None:
        self.apply_button.setEnabled(checked and self.preview is not None)

    def stage_edit(self) -> None:
        if self._active_worker is not None:
            return
        self.invalidate_preview()
        text = self.editor.toPlainText()
        self._set_busy(True, "Validating project YAML…")
        try:
            self._start_worker(
                lambda: preview_project_yaml_edit(self.snapshot, text),
                self._preview_ready,
                self._operation_failed,
            )
        except Exception as exc:
            self._operation_failed(str(exc))

    def _preview_ready(self, result: object) -> None:
        self._set_busy(False)
        self.preview = cast(ProjectEditPreview, result)
        self.diff.setPlainText(self.preview.yaml_preview.diff or "No changes.")
        self.tabs.setCurrentWidget(self.diff)
        self.diff.setFocus()
        self.consent.setEnabled(True)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.editor.setEnabled(not busy)
        self.stage_button.setEnabled(not busy)
        self.consent.setEnabled(not busy and self.preview is not None)
        if not self._applying:
            self.apply_button.setEnabled(
                not busy and self.consent.isChecked() and self.preview is not None
            )
        set_localized_text(self.status, message)
        self.status.setVisible(bool(message))

    def _start_worker(
        self,
        work: Callable[[], object],
        on_result: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker = Worker(work)
        self._active_worker = worker
        self._on_result = on_result
        self._on_error = on_error
        assert worker.signals is not None
        self._worker_connections = [
            worker.signals.result.connect(self._worker_succeeded),
            worker.signals.error.connect(self._worker_failed),
        ]
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._worker_failed(str(exc))

    @Slot(object)
    def _worker_succeeded(self, value: object) -> None:
        callback = self._on_result
        self._disconnect_worker()
        if callback is not None and not self._closed:
            callback(value)

    @Slot(str)
    def _worker_failed(self, error: str) -> None:
        callback = self._on_error
        self._disconnect_worker()
        if callback is not None and not self._closed:
            callback(error)

    def _disconnect_worker(self) -> None:
        for connection in self._worker_connections:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(connection)
        self._worker_connections.clear()
        self._active_worker = None
        self._on_result = None
        self._on_error = None

    def _operation_failed(self, error: str) -> None:
        self._applying = False
        self._set_busy(False)
        QMessageBox.warning(
            self,
            translate_text("Native Mutagen Project", active_language()),
            error,
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._applying:
            QMessageBox.information(
                self,
                translate_text("Project save in progress", active_language()),
                translate_text(
                    "Please wait for the project file save to finish before closing.",
                    active_language(),
                ),
            )
            event.ignore()
            return
        self._closed = True
        self._disconnect_worker()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        if self._applying:
            QMessageBox.information(
                self,
                translate_text("Project save in progress", active_language()),
                translate_text(
                    "Please wait for the project file save to finish before closing.",
                    active_language(),
                ),
            )
            return
        self._closed = True
        self._disconnect_worker()
        super().done(result)

    def reject(self) -> None:
        self.done(QDialog.DialogCode.Rejected)

    def _apply_ready(self, result: object) -> None:
        self._applying = False
        self.receipt = cast(ProjectEditReceipt, result)
        self._set_busy(False)
        self._show_success()

    def _show_success(self) -> None:
        receipt = self.receipt
        assert receipt is not None
        language = active_language()
        suffix = (
            f" {translate_text('Audit completion could not be recorded.', language)}"
            if not receipt.audit_complete
            else ""
        )
        QMessageBox.information(
            self,
            translate_text("Native Mutagen Project", language),
            translate_text(
                "Project YAML saved. Backup: {backup_path}.{audit_suffix}\n"
                "Use the separate project action preview to apply project-owned changes.",
                language,
            ).format(backup_path=receipt.write.backup_path, audit_suffix=suffix),
        )
        self.accept()

    def apply_edit(self) -> None:
        if self.preview is None or not self.consent.isChecked():
            return
        answer = QMessageBox.question(
            self,
            translate_text("Apply project configuration", active_language()),
            translate_text(
                "Write this reviewed diff to the exact project file and keep a backup?",
                active_language(),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        preview = self.preview
        self._applying = True
        self.consent.setChecked(False)
        self.apply_button.setEnabled(False)
        self._set_busy(True, "Saving project YAML and backup…")
        self._start_worker(
            lambda: apply_project_yaml_edit(preview, consent=True, audit_path=self.audit_path),
            self._apply_ready,
            self._operation_failed,
        )
