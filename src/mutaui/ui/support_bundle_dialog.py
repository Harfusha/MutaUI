"""Choose a local support export and preview its sensitivity before saving."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from mutaui.ui.formatters import get_active_language as active_language
from mutaui.ui.widgets.basic import card, label


class SupportBundleDialog(QDialog):
    """Choose a local support export and preview its sensitivity before saving."""

    def __init__(
        self,
        *,
        snapshot_preview: str,
        event_count: int,
        monitored_line_count: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._czech = czech = active_language().casefold().startswith("cs")
        copy = {
            "title": "Balíček podpory" if czech else "Support Bundle",
            "type": "Typ exportu" if czech else "Export type",
            "safe": "Bezpečný diagnostický report" if czech else "Safe diagnostics report",
            "full": "Úplný snímek relací" if czech else "Full session snapshot",
            "logs": "Místní snímek protokolů" if czech else "Local session log snapshot",
            "self_check": "Místní kontrola aplikace" if czech else "Local application self-check",
            "event_details": "Zahrnout text událostí" if czech else "Include event text",
            "line_details": "Zahrnout sledované řádky protokolu"
            if czech
            else "Include monitored log lines",
            "save": "Uložit…" if czech else "Save…",
            "cancel": "Zrušit" if czech else "Cancel",
        }
        self.setWindowTitle(copy["title"])
        self.setModal(True)
        self.resize(580, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(label(copy["title"], size=17, bold=True))

        selection, selection_layout = card()
        mode_label = label(copy["type"], bold=True)
        selection_layout.addWidget(mode_label)
        self.mode = QComboBox(self)
        mode_label.setBuddy(self.mode)
        self.mode.addItem(copy["safe"], "safe")
        self.mode.addItem(copy["full"], "full")
        self.mode.addItem(copy["logs"], "logs")
        self.mode.addItem(copy["self_check"], "self_check")
        self.mode.currentIndexChanged.connect(self.update_preview)
        selection_layout.addWidget(self.mode)
        self.include_event_messages = QCheckBox(copy["event_details"], self)
        self.include_monitored_log_lines = QCheckBox(copy["line_details"], self)
        details_warning = (
            "Text může obsahovat cesty, adresy a další citlivé údaje."
            if czech
            else "Text may contain paths, addresses, and other sensitive details."
        )
        for option in (self.include_event_messages, self.include_monitored_log_lines):
            option.setToolTip(details_warning)
            option.setAccessibleDescription(details_warning)
        self.include_event_messages.stateChanged.connect(self.update_preview)
        self.include_monitored_log_lines.stateChanged.connect(self.update_preview)
        selection_layout.addWidget(self.include_event_messages)
        selection_layout.addWidget(self.include_monitored_log_lines)
        layout.addWidget(selection)

        review, review_layout = card()
        review_title = "Náhled obsahu" if czech else "Content preview"
        review_layout.addWidget(label(review_title, bold=True))
        self.disclosure = QLabel()
        self.disclosure.setStyleSheet("font-weight: 700;")
        self.disclosure.setObjectName("supportExportDisclosure")
        self.disclosure.setWordWrap(True)
        review_layout.addWidget(self.disclosure)
        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName(review_title)
        self.preview.setTabChangesFocus(True)
        self.preview.setMinimumHeight(98)
        review_layout.addWidget(self.preview, 1)
        layout.addWidget(review, 1)

        self._snapshot_preview = snapshot_preview[:2400]
        self._snapshot_preview_truncated = len(snapshot_preview) > 2400
        self._event_count = max(0, int(event_count))
        self._monitored_line_count = max(0, int(monitored_line_count))
        self._copy = copy
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.button(QDialogButtonBox.StandardButton.Save).setText(copy["save"])
        self.button_box.button(QDialogButtonBox.StandardButton.Cancel).setText(copy["cancel"])
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.update_preview()

    def update_preview(self, *_args: object) -> None:
        czech = self._czech
        mode = self.mode.currentData()
        logs_selected = mode == "logs"
        for option in (self.include_event_messages, self.include_monitored_log_lines):
            option.setVisible(logs_selected)
            option.setEnabled(logs_selected)
        include_sensitive_logs = logs_selected and (
            self.include_event_messages.isChecked() or self.include_monitored_log_lines.isChecked()
        )

        if mode == "full":
            disclosure = (
                "Citlivý export. Úplný snímek může obsahovat cesty, adresy a názvy relací."
                if czech
                else "Sensitive export. The full snapshot may include paths, addresses, and session names."
            )
            if self._snapshot_preview_truncated:
                disclosure += (
                    " Náhled zobrazuje jen začátek." if czech else " Preview shows the beginning."
                )
        elif include_sensitive_logs:
            disclosure = (
                "Citlivý export. Uložení vybraného textu protokolu vyžaduje potvrzení."
                if czech
                else "Sensitive export. Saving the selected log text requires confirmation."
            )
        elif mode == "self_check":
            disclosure = "Místní kontrola" if czech else "Local check"
        else:
            disclosure = "Export bez citlivého textu" if czech else "Export without raw text"
        self.disclosure.setText(disclosure)

        self.button_box.button(QDialogButtonBox.StandardButton.Save).setText(
            ("Spustit kontrolu" if czech else "Run self-check")
            if mode == "self_check"
            else self._copy["save"]
        )
        if mode == "safe":
            preview = (
                "Bezpečný export použije povolený seznam polí; cesty, hostitelé, uživatelé, klíče a text protokolů vynechá."
                if czech
                else "Safe export uses an allowlist; paths, hosts, users, keys, and log text are omitted."
            )
        elif mode == "full":
            preview = self._snapshot_preview
            if self._snapshot_preview_truncated:
                preview += (
                    "\n… Zobrazen je jen začátek; export může obsahovat další položky."
                    if czech
                    else "\n… Preview truncated; the export may contain more records."
                )
        elif mode == "self_check":
            preview = (
                "Zkontroluje místní cesty, integritu databáze, Qt, Python a verzi Mutagenu. Bez vzdálených zápisů."
                if czech
                else "Checks local paths, database integrity, Qt, Python, and Mutagen version. No remote writes."
            )
        else:
            details = []
            if self.include_event_messages.isChecked():
                details.append("zahrne text událostí" if czech else "includes event text")
            if self.include_monitored_log_lines.isChecked():
                details.append(
                    "zahrne sledované řádky" if czech else "includes monitored log lines"
                )
            if not details:
                details.append("bez textových detailů" if czech else "omits raw text")
            preview = (
                f"Místní export: {self._event_count} událostí, {self._monitored_line_count} sledovaných řádků; "
                f"{', '.join(details)}."
                if czech
                else f"Local export: {self._event_count} events, {self._monitored_line_count} monitored lines; "
                f"{', '.join(details)}."
            )
        self.preview.setPlainText(preview)


__all__ = ["SupportBundleDialog"]
