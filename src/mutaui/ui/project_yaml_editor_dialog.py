"""Consent-gated native project YAML editor with an explicit diff preview."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mutaui.projects.native_project import NativeProjectSnapshot
from mutaui.projects.project_editor import (
    ProjectEditError,
    ProjectEditPreview,
    ProjectEditReceipt,
    apply_project_yaml_edit,
    preview_project_yaml_edit,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_title,
)
from mutaui.ui.widgets.basic import (
    add_localized_row,
    add_localized_tab,
    button,
    label,
    localized_checkbox,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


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
        set_localized_title(self, "Edit Native Mutagen Project")
        available = self.screen().availableGeometry()
        self.resize(min(920, available.width() - 48), min(700, available.height() - 72))
        layout = QVBoxLayout(self)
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
        self.invalidate_preview()
        try:
            self.preview = preview_project_yaml_edit(self.snapshot, self.editor.toPlainText())
        except ProjectEditError as exc:
            QMessageBox.warning(self, "Native Mutagen Project", str(exc))
            return
        self.diff.setPlainText(self.preview.yaml_preview.diff or "No changes.")
        self.tabs.setCurrentWidget(self.diff)
        self.diff.setFocus()
        self.consent.setEnabled(True)

    def apply_edit(self) -> None:
        if self.preview is None or not self.consent.isChecked():
            return
        answer = QMessageBox.question(
            self,
            "Apply project configuration",
            "Write this reviewed diff to the exact project file and keep a backup?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.receipt = apply_project_yaml_edit(
                self.preview, consent=True, audit_path=self.audit_path
            )
        except (ProjectEditError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Native Mutagen Project", str(exc))
            return
        suffix = (
            " Audit completion could not be recorded." if not self.receipt.audit_complete else ""
        )
        QMessageBox.information(
            self,
            "Native Mutagen Project",
            f"Project YAML saved. Backup: {self.receipt.write.backup_path}.{suffix}\n"
            "Use the separate project action preview to apply project-owned changes.",
        )
        self.accept()
