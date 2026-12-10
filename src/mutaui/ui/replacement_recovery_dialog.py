"""Review a durable replacement record before requesting exact-ID recovery."""

from __future__ import annotations

import json

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QWidget,
)

from mutaui.services.replacement_journal import ReplacementRecoveryRecord
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, titled_dialog_layout


def _text(value: str) -> str:
    return translate_text(value, active_language())


class ReplacementRecoveryDialog(QDialog):
    recover_requested = Signal(object)

    def __init__(
        self,
        records: tuple[ReplacementRecoveryRecord, ...],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.records = records
        self.setWindowTitle(_text("Interrupted replacements"))
        self.resize(760, 520)
        layout = titled_dialog_layout(self, "Interrupted replacements")
        explanation = QLabel(
            _text(
                "Review the recorded IDs and commands. Recovery checks current native state before "
                "resuming a verified replacement or restoring the original configuration. "
                "An unknown create result needs manual review to avoid creating a duplicate."
            )
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        explanation.setVisible(bool(records))
        self.selection = QComboBox()
        self.selection.setAccessibleName(_text("Session"))
        for record in records:
            self.selection.addItem(f"{record.kind}: {record.session_identifier}")
        layout.addWidget(self.selection)
        self.selection.setVisible(bool(records))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName(_text("Recovery record"))
        layout.addWidget(self.details, 1)
        self.details.setVisible(bool(records))
        if not records:
            layout.addWidget(QLabel(_text("No interrupted replacements to recover.")))
            layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.recover = button("Recover selected replacement…", kind="primary")
        self.recover.setAutoDefault(False)
        self.recover.setEnabled(bool(records))
        self.recover.clicked.connect(self._recover)
        buttons.addWidget(self.recover)
        self.recover.setVisible(bool(records))
        buttons.addWidget(button("Close", self.reject))
        layout.addLayout(buttons)
        self.selection.currentIndexChanged.connect(self._show_record)
        self._show_record()

    def _show_record(self, *_args: object) -> None:
        index = self.selection.currentIndex()
        if not 0 <= index < len(self.records):
            self.details.clear()
            return
        record = self.records[index]
        self.details.setPlainText(
            "\n".join(
                (
                    f"{_text('Session')}: {record.session_identifier}",
                    f"{_text('Phase')}: {record.phase} ({record.operation_phase})",
                    f"{_text('Replacement ID')}: {record.new_identifier or '—'}",
                    f"{_text('Restored ID')}: {record.restored_identifier or '—'}",
                    f"{_text('Original command')}:\n{json.dumps(record.old_create_arguments, ensure_ascii=False, indent=2)}",
                    f"{_text('Proposed command')}:\n{json.dumps(record.new_create_arguments, ensure_ascii=False, indent=2)}",
                    record.error,
                )
            )
        )

    def _recover(self) -> None:
        index = self.selection.currentIndex()
        if 0 <= index < len(self.records):
            self.recover_requested.emit(self.records[index])
            self.accept()
