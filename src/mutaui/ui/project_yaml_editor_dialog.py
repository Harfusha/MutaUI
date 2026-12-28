"""Native project YAML editor with validation and an explicit diff preview."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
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
    titled_dialog_layout,
)
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.worker import Worker


class ProjectYamlEditorDialog(QDialog):
    def __init__(
        self,
        snapshot: NativeProjectSnapshot,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.snapshot = snapshot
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
                "Saving updates this project file. It does not run project actions or hooks. Preview is optional.",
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
        set_localized_placeholder(self.diff, "Preview changes to see the YAML diff.")
        for page, title in ((self.editor, "Project YAML"), (self.diff, "Diff preview")):
            set_localized_accessible_name(page, title)
            add_localized_tab(self.tabs, page, title)
        layout.addWidget(self.tabs, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        layout.addWidget(self.status)
        controls = FlowLayout()
        self.stage_button = button("Preview diff (optional)", self.stage_edit)
        self.apply_button = button("Save project YAML", self.apply_edit, kind="primary")
        self.apply_button.setAutoDefault(False)
        controls.addWidget(self.stage_button)
        controls.addWidget(self.apply_button)
        controls.addWidget(button("Close", self.reject))
        layout.addLayout(controls)
        self.editor.textChanged.connect(self.invalidate_preview)
        self.invalidate_preview()
        self.editor.setFocus()

    def invalidate_preview(self) -> None:
        self.preview = None
        self.diff.clear()
        self._update_apply_enabled()

    def _update_apply_enabled(self) -> None:
        self.apply_button.setEnabled(self._has_changes())

    def _has_changes(self) -> bool:
        # QPlainTextEdit normalizes Windows paragraph delimiters on load.
        original = (self.snapshot.raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
        return self.editor.toPlainText() != original

    def stage_edit(self) -> None:
        if self._active_worker is not None:
            return
        self.invalidate_preview()
        text = self.editor.toPlainText()
        self._set_busy(True, "Validating project YAML…")
        self._start_worker(
            lambda: preview_project_yaml_edit(self.snapshot, text),
            self._preview_ready,
            self._operation_failed,
        )

    def _preview_ready(self, result: object) -> None:
        self._set_busy(False)
        self.preview = cast(ProjectEditPreview, result)
        self.diff.setPlainText(self.preview.yaml_preview.diff or "No changes.")
        self.tabs.setCurrentWidget(self.diff)
        self.diff.setFocus()
        self.apply_button.setEnabled(self._has_changes())

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.editor.setEnabled(not busy)
        self.stage_button.setEnabled(not busy)
        if not self._applying:
            self.apply_button.setEnabled(not busy and self._has_changes())
        set_localized_text(self.status, message)
        self.status.setVisible(bool(message))

    def _start_worker(
        self,
        work: Callable[[], object],
        on_result: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker: Worker | None = None
        try:
            worker = Worker(work)
            self._active_worker = worker
            self._on_result = on_result
            self._on_error = on_error
            if worker.signals is None:
                raise RuntimeError("Project worker signals are unavailable.")
            # Retain each connection as soon as it succeeds, so a failed
            # second connection cannot leave a hidden worker callback attached.
            self._worker_connections.append(worker.signals.result.connect(self._worker_succeeded))
            self._worker_connections.append(worker.signals.error.connect(self._worker_failed))
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            # Construction, partial signal setup and dispatch failure all use
            # the same recovery path. Never remove a successor's connections.
            if self._active_worker is not worker:
                return
            self._disconnect_worker()
            if not self._closed:
                on_error(str(exc))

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
        # QDialog.closeEvent calls reject(); done() owns the discard decision
        # and worker cleanup so a canceled window close leaves the editor intact.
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
        if result == QDialog.DialogCode.Rejected and self._has_changes() and not self._closed:
            language = active_language()
            discard = QMessageBox.question(
                self,
                translate_text("Discard unsaved project YAML?", language),
                translate_text(
                    "The project file has not been saved. Discard these edits and close the editor?",
                    language,
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if discard != QMessageBox.StandardButton.Yes:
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
        self.accept()

    def apply_edit(self) -> None:
        if self._active_worker is not None or not self._has_changes():
            return
        preview = self.preview
        text = self.editor.toPlainText()
        self._applying = True
        self.apply_button.setEnabled(False)
        self._set_busy(True, "Saving project YAML…")

        def save() -> ProjectEditReceipt:
            current_preview = preview or preview_project_yaml_edit(self.snapshot, text)
            return apply_project_yaml_edit(current_preview)

        self._start_worker(
            save,
            self._apply_ready,
            self._operation_failed,
        )
