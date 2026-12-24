"""Operator-managed exact-path conflict advice; no file-resolution actions."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from html import escape

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from mutaui.services.conflict_recommendations import (
    ConflictChoiceRule,
    ConflictRecommendationPolicy,
    RecommendationPolicyError,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, label, titled_dialog_layout


def _text(source: str) -> str:
    return translate_text(source, active_language())


class ConflictRecommendationsDialog(QDialog):
    """Edit bounded advisory rules. Accepting never resolves a conflict."""

    def __init__(
        self,
        policy: ConflictRecommendationPolicy,
        parent: QWidget | None = None,
        *,
        save_policy: Callable[[ConflictRecommendationPolicy], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_text("Conflict advice rules"))
        available = self.screen().availableGeometry()
        self.resize(min(760, available.width() - 48), min(520, available.height() - 72))
        self._rules = list(policy.rules)
        self._accepted_policy = policy
        self._save_policy = save_policy

        layout = titled_dialog_layout(self, "Conflict advice rules")
        layout.setSpacing(10)
        warning = QLabel(
            _text(
                "Advice is informational. It never changes files or session settings. "
                "Review both copies and make any choice yourself."
            )
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)

        self.enabled_checkbox = QCheckBox(_text("Show exact-path advice"))
        self.enabled_checkbox.setAccessibleName(_text("Show exact-path advice"))
        self.enabled_checkbox.setToolTip(
            _text("Recommendations remain advisory and require your manual review.")
        )
        self.enabled_checkbox.setChecked(policy.enabled)
        layout.addWidget(self.enabled_checkbox)

        layout.addWidget(label("Advice rules", bold=True))
        self.empty_rules = label("No advice rules yet.", muted=True)
        layout.addWidget(self.empty_rules, 1, Qt.AlignmentFlag.AlignTop)
        self.rules_table = QTableWidget(0, 3)
        self.rules_table.setAccessibleName(_text("Conflict advice rules"))
        self.rules_table.setHorizontalHeaderLabels(
            tuple(_text(value) for value in ("Exact path", "Preferred side", "Reason"))
        )
        self.rules_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.rules_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.rules_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.setWordWrap(False)
        self.rules_table.verticalHeader().hide()
        self.rules_table.verticalHeader().setDefaultSectionSize(34)
        header = self.rules_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.rules_table, 1)

        layout.addWidget(label("Add an exact-path rule", bold=True))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.path_input = QLineEdit()
        self.path_input.setObjectName("recommendationExactPath")
        self.path_input.setPlaceholderText(_text("e.g. database/state.db"))
        self.path_input.setAccessibleName(_text("Exact conflict-relative path"))
        self.path_input.setClearButtonEnabled(True)
        form.addRow(_text("Exact conflict-relative path"), self.path_input)

        self.side_input = QComboBox()
        self.side_input.setObjectName("recommendationPreferredSide")
        self.side_input.addItem(_text("ALPHA"), "alpha")
        self.side_input.addItem(_text("BETA"), "beta")
        self.side_input.setAccessibleName(_text("Preferred side"))
        form.addRow(_text("Preferred side"), self.side_input)

        self.reason_input = QLineEdit()
        self.reason_input.setObjectName("recommendationReason")
        self.reason_input.setPlaceholderText(_text("Why should this side be preferred?"))
        self.reason_input.setAccessibleName(_text("Reason"))
        self.reason_input.setClearButtonEnabled(True)
        form.addRow(_text("Reason"), self.reason_input)
        layout.addLayout(form)

        rule_buttons = QHBoxLayout()
        self.add_button = button("Add rule", self._add_rule)
        self.remove_button = button("Remove selected rule", self._remove_rule, kind="quiet")
        rule_buttons.addWidget(self.add_button)
        rule_buttons.addWidget(self.remove_button)
        rule_buttons.addStretch()
        layout.addLayout(rule_buttons)

        self.draft_status = label("", muted=True)
        self.draft_status.setWordWrap(True)
        layout.addWidget(self.draft_status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.save_button = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setText(_text("Save"))
        self.save_button.setObjectName("primary")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_text("Cancel"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for action in self.findChildren(QPushButton):
            action.setAutoDefault(False)
        self.path_input.textChanged.connect(self._update_draft_status)
        self.reason_input.textChanged.connect(self._update_draft_status)
        self.rules_table.itemSelectionChanged.connect(self._update_remove_enabled)
        self._refresh_table()
        self._update_draft_status()

    @property
    def policy(self) -> ConflictRecommendationPolicy:
        return self._accepted_policy

    def _candidate_policy(self) -> ConflictRecommendationPolicy:
        return ConflictRecommendationPolicy(
            tuple(self._rules), enabled=self.enabled_checkbox.isChecked()
        )

    def _add_rule(self) -> None:
        rule = ConflictChoiceRule(
            f"rule-{uuid.uuid4().hex[:12]}",
            self.path_input.text().strip(),
            self.side_input.currentData(),
            self.reason_input.text().strip(),
        )
        try:
            candidate = ConflictRecommendationPolicy(
                (*self._rules, rule), enabled=self.enabled_checkbox.isChecked()
            )
        except RecommendationPolicyError as exc:
            QMessageBox.warning(self, _text("Invalid rule"), str(exc))
            return
        self._rules = list(candidate.rules)
        self._refresh_table(len(self._rules) - 1)
        self.path_input.clear()
        self.reason_input.clear()
        self.path_input.setFocus()

    def _remove_rule(self) -> None:
        row = self.rules_table.currentRow()
        if self.rules_table.selectionModel().hasSelection() and 0 <= row < len(self._rules):
            self._rules.pop(row)
            self._refresh_table(min(row, len(self._rules) - 1))

    def _refresh_table(self, selected_row: int = -1) -> None:
        with QSignalBlocker(self.rules_table):
            self.rules_table.setRowCount(len(self._rules))
            for row, rule in enumerate(self._rules):
                values = (
                    rule.exact_relative_path,
                    _text(rule.preferred_side.upper()),
                    rule.explanation,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(f"<qt>{escape(value)}</qt>")
                    self.rules_table.setItem(row, column, item)
            if selected_row >= 0:
                self.rules_table.selectRow(selected_row)
        self.rules_table.setVisible(bool(self._rules))
        self.empty_rules.setVisible(not self._rules)
        self._update_remove_enabled()

    def _update_remove_enabled(self) -> None:
        self.remove_button.setEnabled(self.rules_table.selectionModel().hasSelection())

    def _has_draft(self) -> bool:
        return bool(self.path_input.text().strip() or self.reason_input.text().strip())

    def _update_draft_status(self) -> None:
        has_draft = self._has_draft()
        self.save_button.setEnabled(not has_draft)
        default_button = self.add_button if has_draft else self.save_button
        default_button.setDefault(True)
        self.draft_status.setText(
            _text("Add the draft rule or clear its fields to save.")
            if has_draft
            else _text("Use a path relative to the sync root, without wildcards.")
        )

    def accept(self) -> None:
        if self._has_draft():
            return
        try:
            candidate = self._candidate_policy()
        except RecommendationPolicyError as exc:
            QMessageBox.warning(self, _text("Invalid rule"), str(exc))
            return
        if self._save_policy is not None:
            try:
                self._save_policy(candidate)
            except (RecommendationPolicyError, OSError) as exc:
                QMessageBox.warning(self, _text("Advice rules not saved"), str(exc))
                return
        self._accepted_policy = candidate
        super().accept()
