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
from mutaui.ui.localization import announce_accessible_message, set_localized_text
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
            kind = _text("Sync" if record.kind == "sync" else "Forward")
            self.selection.addItem(f"{kind}: {record.session_identifier}")
        layout.addWidget(self.selection)
        self.selection.setVisible(bool(records))
        self.record_note = QLabel()
        self.record_note.setWordWrap(True)
        layout.addWidget(self.record_note)
        self.record_note.setVisible(bool(records))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName(_text("Recovery record"))
        layout.addWidget(self.details, 1)
        self.details.setVisible(bool(records))
        if not records:
            layout.addWidget(QLabel(_text("No interrupted replacements to recover.")))
            layout.addStretch(1)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        self.feedback.hide()
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.recover = button("Recover selected replacement…", kind="primary")
        self.recover.setAutoDefault(False)
        self.recover.setEnabled(bool(records))
        self.recover.clicked.connect(self._recover)
        buttons.addWidget(self.recover)
        self.recover.setVisible(bool(records))
        close_button = button("Close", self.reject)
        close_button.setAutoDefault(False)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self.selection.currentIndexChanged.connect(self._show_record)
        self._show_record()

    def _show_record(self, *_args: object) -> None:
        self.feedback.hide()
        index = self.selection.currentIndex()
        if not 0 <= index < len(self.records):
            self.details.clear()
            return
        record = self.records[index]
        set_localized_text(
            self.record_note,
            "The recorded outcome is uncertain. Recovery checks the known IDs before proceeding."
            if record.outcome_uncertain
            else "A saved record is available. The current session state has not been checked yet.",
        )
        self.details.setPlainText(
            "\n".join(
                (
                    f"{_text('Session')}: {record.session_identifier}",
                    f"{_text('Phase')}: {record.phase} ({record.operation_phase})",
                    f"{_text('Replacement ID')}: {record.new_identifier or '—'}",
                    f"{_text('Restored ID')}: {record.restored_identifier or '—'}",
                    f"{_text('Original command')}:\n{json.dumps(record.old_create_arguments, ensure_ascii=False)}",
                    f"{_text('Proposed command')}:\n{json.dumps(record.new_create_arguments, ensure_ascii=False)}",
                    record.error,
                )
            )
        )

    def show_feedback(self, message: str) -> None:
        set_localized_text(self.feedback, message)
        self.feedback.show()
        announce_accessible_message(self.feedback, self.feedback.text())

    def _recover(self) -> None:
        self.feedback.hide()
        index = self.selection.currentIndex()
        if 0 <= index < len(self.records):
            self.recover_requested.emit(self.records[index])
