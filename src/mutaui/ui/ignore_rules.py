"""Small dialogs for managing local ignore presets and staged imports."""

from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mutaui.services.ignore_presets import (
    IgnoreConversionPreview,
    IgnorePresetError,
    IgnorePresetStore,
    apply_converted_rules,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import add_localized_row, button, dialog_heading, label
from mutaui.ui.widgets.flow_layout import FlowLayout


class IgnorePresetManagerDialog(QDialog):
    def __init__(self, path: str | Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = IgnorePresetStore(path)
        self._active_preset_id: str | None = None
        self._drafts: dict[str | None, tuple[str, str, str]] = {}
        self._selection_initialized = False
        set_localized_title(self, "Ignore Presets")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(dialog_heading("Ignore Presets"), 1)
        self.new_button = button("New", self._new)
        header.addWidget(self.new_button)
        layout.addLayout(header)
        note = label("Presets are local to this computer. Rule order is preserved.", muted=True)
        note.setWordWrap(True)
        layout.addWidget(note)

        content = QHBoxLayout()
        content.setSpacing(16)
        self.presets = QListWidget()
        set_localized_accessible_name(self.presets, "Saved ignore presets")
        self.presets.itemSelectionChanged.connect(lambda: self._select(self._selected_row()))
        self.preset_list = QStackedWidget()
        self.empty_state = label("No presets yet.", muted=True)
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state.setWordWrap(True)
        self.preset_list.addWidget(self.empty_state)
        self.preset_list.addWidget(self.presets)
        content.addWidget(self.preset_list, 1)

        form = QFormLayout()
        form.setSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.name = QLineEdit()
        self.description = QLineEdit()
        self.patterns = QPlainTextEdit()
        set_localized_placeholder(self.patterns, "One Mutagen ignore pattern per line")
        add_localized_row(form, "Name", self.name)
        add_localized_row(form, "Description", self.description)
        add_localized_row(form, "Ordered rules", self.patterns)
        content.addLayout(form, 2)
        layout.addLayout(content, 1)

        footer = QHBoxLayout()
        controls = FlowLayout()
        self.save_button = button("Save as new", self._create, kind="primary")
        self.update_button = button("Update selected", self._update)
        self.delete_button = button("Delete selected", self._delete, kind="danger")
        set_localized_tooltip(self.delete_button, "Delete this local ignore preset.")
        for action in (self.save_button, self.update_button, self.delete_button):
            controls.addWidget(action)
        footer.addLayout(controls, 1)
        footer.addWidget(button("Close", self.reject), alignment=Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(footer)
        self._refresh(0 if self.store.presets else -1)

    def _selected_row(self) -> int:
        rows = self.presets.selectedIndexes()
        return rows[0].row() if rows else -1

    def _select(self, row: int, *, remember: bool = True) -> None:
        selected = 0 <= row < len(self.store.presets)
        preset = self.store.presets[row] if selected else None
        key = preset.id if preset is not None else None
        if remember and self._selection_initialized:
            if key == self._active_preset_id:
                return
            self._drafts[self._active_preset_id] = (
                self.name.text(), self.description.text(), self.patterns.toPlainText()
            )
        self._active_preset_id = key
        self._selection_initialized = True
        self.update_button.setEnabled(selected)
        self.delete_button.setEnabled(selected)
        default = (preset.name, preset.description, "\n".join(preset.patterns)) if preset else ("", "", "")
        name, description, rules = self._drafts.get(key, default)
        self.name.setText(name)
        self.description.setText(description)
        self.patterns.setPlainText(rules)

    def _new(self) -> None:
        self.presets.setCurrentRow(-1)
        self._select(-1)
        self.name.setFocus()

    def _values(self) -> tuple[str, str, tuple[str, ...]]:
        return (
            self.name.text(),
            self.description.text(),
            tuple(line for line in self.patterns.toPlainText().splitlines() if line),
        )

    def _report_error(self, error: Exception) -> None:
        message = str(error)
        if "reload before editing" in message:
            message = translate_text(
                "Ignore preset data changed on disk. The save was not applied. Copy any "
                "unsaved edits, then close and reopen Ignore Presets to load the latest data.",
                active_language(),
            )
        QMessageBox.warning(self, translate_text("Ignore Presets", active_language()), message)

    def _create(self) -> None:
        try:
            name, description, patterns = self._values()
            self.store.create(name, patterns, description)
            self._drafts.pop(self._active_preset_id, None)
            self._refresh(len(self.store.presets) - 1)
        except (IgnorePresetError, OSError) as exc:
            self._report_error(exc)

    def _update(self) -> None:
        row = self._selected_row()
        if not 0 <= row < len(self.store.presets):
            return
        try:
            name, description, patterns = self._values()
            self.store.update(
                self.store.presets[row].id, name=name, patterns=patterns, description=description
            )
            self._drafts.pop(self._active_preset_id, None)
            self._refresh(row)
        except (IgnorePresetError, OSError) as exc:
            self._report_error(exc)

    def _delete(self) -> None:
        row = self._selected_row()
        if not 0 <= row < len(self.store.presets):
            return
        preset = self.store.presets[row]
        czech = active_language().startswith("cs")
        message = "Smazat předvolbu ignorování {name}?" if czech else "Delete ignore preset {name}?"
        answer = QMessageBox.question(
            self,
            "Potvrdit odstranění" if czech else "Confirm deletion",
            message.format(name=preset.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(preset.id)
            self._drafts.pop(preset.id, None)
            self._refresh(min(row, len(self.store.presets) - 1))
        except (IgnorePresetError, OSError) as exc:
            self._report_error(exc)

    def _refresh(self, selected: int = -1) -> None:
        with QSignalBlocker(self.presets):
            self.presets.clear()
            for preset in self.store.presets:
                self.presets.addItem(preset.name)
                self.presets.item(self.presets.count() - 1).setToolTip(f"<p>{escape(preset.name)}</p>")
            self.preset_list.setCurrentWidget(self.presets if self.store.presets else self.empty_state)
            self.presets.setCurrentRow(selected)
        self._select(selected, remember=False)


class IgnoreConversionDialog(QDialog):
    def __init__(self, preview: IgnoreConversionPreview, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preview = preview
        language = active_language()
        self.setWindowTitle(
            translate_text("Convert .{format} rules", language).format(format=preview.source_format)
        )
        self.resize(900, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = dialog_heading("Review imported ignore rules")
        title.setWordWrap(True)
        layout.addWidget(title)
        note = label(
            "Review each source line. Unsupported rows stay unchecked and cannot be applied. "
            "Conversion only changes the new session draft; it never edits source files or deletes files.",
            muted=True,
        )
        layout.addWidget(note)
        self.table = QTableWidget(len(preview.rules), 4)
        set_localized_accessible_name(self.table, "Ignore rules preview")
        self.table.setHorizontalHeaderLabels(
            [
                translate_text(text, language)
                for text in ("Use", "Line", "Source rule", "Conversion note")
            ]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        for row, rule in enumerate(preview.rules):
            check = QTableWidgetItem()
            if rule.supported:
                check.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                check.setCheckState(Qt.CheckState.Checked)
            else:
                check.setFlags(Qt.ItemFlag.ItemIsEnabled)
                check.setText("—")
            self.table.setItem(row, 0, check)
            message, _, lines = rule.reason.partition(": ")
            if message == "May override earlier ignore rule(s)" and lines:
                reason = translate_text(
                    "May override earlier ignore rule(s): {lines}", language
                ).format(lines=lines)
            else:
                reason = translate_text(rule.reason, language)
            for column, value in enumerate((str(rule.line), rule.raw, reason), start=1):
                item = QTableWidgetItem(value)
                item.setToolTip(f"<p>{escape(value)}</p>" if value else "")
                self.table.setItem(row, column, item)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        if not preview.rules:
            self.table.hide()
            empty = label("The input contains no rules.", muted=True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(empty, 1)
        self.warnings = preview.warnings
        if preview.warnings:
            for warning in preview.warnings:
                notice = label(warning, muted=True)
                notice.setWordWrap(True)
                layout.addWidget(notice)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel
        )
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        set_localized_text(self.apply_button, "Apply")
        self.table.itemChanged.connect(self._sync_apply_button)
        self._sync_apply_button()
        self.apply_button.clicked.connect(self.accept)
        set_localized_text(buttons.button(QDialogButtonBox.StandardButton.Cancel), "Cancel")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _has_checked_supported_rule(self) -> bool:
        return any(
            rule.supported
            and (item := self.table.item(row, 0)) is not None
            and item.checkState() == Qt.CheckState.Checked
            for row, rule in enumerate(self.preview.rules)
        )

    def _sync_apply_button(self, *_args: object) -> None:
        self.apply_button.setEnabled(self._has_checked_supported_rule())

    def accept(self) -> None:
        if self._has_checked_supported_rule():
            super().accept()

    def selected_patterns(self) -> tuple[str, ...]:
        selected: set[int] = set()
        for row, rule in enumerate(self.preview.rules):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                selected.add(rule.line)
        return apply_converted_rules(self.preview, selected)


__all__ = ["IgnoreConversionDialog", "IgnorePresetManagerDialog"]
