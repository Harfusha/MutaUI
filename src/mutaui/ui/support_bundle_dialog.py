"""Choose a local support export and preview its sensitivity before saving."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QWidget,
)

from mutaui.services.insights import SESSION_LOG_EVENT_LIMIT, SESSION_LOG_LINE_LIMIT
from mutaui.ui.formatters import get_active_language as active_language
from mutaui.ui.localization import announce_accessible_message
from mutaui.ui.widgets.basic import SaveActionBox, card, label, titled_dialog_layout


class SupportBundleDialog(QDialog):
    """Choose a local support export and preview its sensitivity before saving."""

    def __init__(
        self,
        *,
        snapshot_preview: str,
        event_count: int | None,
        monitored_line_count: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._czech = czech = active_language().casefold().startswith("cs")
        copy = {
            "title": "Nástroje podpory" if czech else "Support tools",
            "type": "Akce" if czech else "Action",
            "safe": "Bezpečný diagnostický report" if czech else "Safe diagnostics report",
            "full": "Úplný snímek relací" if czech else "Full session snapshot",
            "logs": "Místní snímek protokolů" if czech else "Local session log snapshot",
            "self_check": "Místní kontrola aplikace" if czech else "Local application self-check",
            "event_details": "Zahrnout text událostí" if czech else "Include event text",
            "line_details": "Zahrnout sledované řádky protokolu"
            if czech
            else "Include monitored log lines",
            "export_notice": (
                "Export se uloží do zvoleného souboru; MutaUI jej nikam neodesílá."
                if czech
                else "The export is saved to the selected file; MutaUI does not upload it."
            ),
            "check_notice": (
                "Kontrola probíhá pouze místně a nic neodesílá."
                if czech
                else "The check runs locally and sends nothing."
            ),
            "save": "Uložit…" if czech else "Save…",
            "cancel": "Zrušit" if czech else "Cancel",
        }
        self.setWindowTitle(copy["title"])
        self.setModal(True)
        self.resize(580, 440)
        layout = titled_dialog_layout(self, copy["title"])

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
            "Může obsahovat místní cesty, adresy endpointů, uživatelská jména, "
            "ID a názvy relací i texty chyb. Náhled uvádí jen počty; před sdílením zkontrolujte uložený soubor."
            if czech
            else "May include local paths, endpoint addresses, usernames, session IDs and names, "
            "and error text. The preview shows counts only; review the saved file before sharing."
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
        self.delivery_notice = label("", muted=True, size=11)
        self.delivery_notice.setWordWrap(True)
        review_layout.addWidget(self.delivery_notice)
        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName(review_title)
        self.preview.setTabChangesFocus(True)
        self.preview.setMinimumHeight(180)
        review_layout.addWidget(self.preview, 1)
        layout.addWidget(review, 1)

        self._snapshot_preview = snapshot_preview[:2400]
        self._snapshot_preview_truncated = len(snapshot_preview) > 2400
        self._event_count = None if event_count is None else max(0, int(event_count))
        self._monitored_line_count = max(0, int(monitored_line_count))
        self._copy = copy
        self.button_box = SaveActionBox()
        save = self.button_box.button(QDialogButtonBox.StandardButton.Save)
        save.setText(copy["save"])
        save.setObjectName("primary")
        save.setAutoDefault(False)
        self.button_box.button(QDialogButtonBox.StandardButton.Cancel).setText(copy["cancel"])
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.update_preview()

    def update_preview(self, *_args: object) -> None:
        czech = self._czech
        previous_disclosure = self.disclosure.text()
        mode = self.mode.currentData()
        logs_selected = mode == "logs"
        log_history_unavailable = logs_selected and self._event_count is None
        for option in (self.include_event_messages, self.include_monitored_log_lines):
            option.setVisible(logs_selected)
            option.setEnabled(logs_selected and not log_history_unavailable)
        include_sensitive_logs = logs_selected and not log_history_unavailable and (
            self.include_event_messages.isChecked() or self.include_monitored_log_lines.isChecked()
        )

        if mode == "full":
            disclosure = (
                "Citlivý export. Může obsahovat místní cesty, adresy endpointů, "
                "uživatelská jména, ID a názvy relací i původní chybová hlášení."
                if czech
                else "Sensitive export. May include local paths, endpoint addresses, "
                "usernames, session IDs, session names, and raw error messages."
            )
            if self._snapshot_preview_truncated:
                disclosure += (
                    " Náhled zobrazuje jen začátek." if czech else " Preview shows the beginning."
                )
        elif log_history_unavailable:
            disclosure = (
                "Místní historie není dostupná; export protokolu nelze připravit."
                if czech
                else "Local history is unavailable; the log export cannot be prepared."
            )
        elif include_sensitive_logs:
            disclosure = (
                "Citlivý export. Vybraný text může obsahovat cesty, adresy a další citlivé údaje."
                if czech
                else "Sensitive export. Selected text may include paths, addresses, and other sensitive details."
            )
        elif mode == "self_check":
            disclosure = "Místní kontrola" if czech else "Local check"
        else:
            disclosure = "Export bez citlivého textu" if czech else "Export without raw text"
        self.disclosure.setText(disclosure)
        delivery_notice = (
            self._copy["check_notice"] if mode == "self_check" else self._copy["export_notice"]
        )
        self.delivery_notice.setText(delivery_notice)

        save_button = self.button_box.button(QDialogButtonBox.StandardButton.Save)
        save_button.setText(
            ("Spustit kontrolu" if czech else "Run self-check")
            if mode == "self_check"
            else self._copy["save"]
        )
        save_button.setEnabled(not log_history_unavailable)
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
        elif log_history_unavailable:
            preview = (
                "Počet událostí není známý. Chcete-li to zkusit znovu, zavřete a znovu otevřete nástroje podpory."
                if czech
                else "The event count is unknown. Close and reopen Support tools to retry."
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
            assert self._event_count is not None
            event_count = min(self._event_count, SESSION_LOG_EVENT_LIMIT)
            events = f"{event_count} událostí" if czech else f"{event_count} events"
            if self._event_count > SESSION_LOG_EVENT_LIMIT:
                events = (
                    f"posledních {event_count} událostí (další existují)"
                    if czech
                    else f"latest {event_count} events (more available)"
                )
            if self.include_monitored_log_lines.isChecked():
                line_count = min(self._monitored_line_count, SESSION_LOG_LINE_LIMIT)
                lines = (
                    f"{line_count} sledovaných řádků"
                    if czech
                    else f"{line_count} monitored lines"
                )
                if self._monitored_line_count > SESSION_LOG_LINE_LIMIT:
                    lines = (
                        f"posledních {line_count} z {self._monitored_line_count} sledovaných řádků"
                        if czech
                        else f"latest {line_count} of {self._monitored_line_count} monitored lines"
                    )
            else:
                lines = (
                    f"{self._monitored_line_count} sledovaných řádků (text vynechán)"
                    if czech
                    else f"{self._monitored_line_count} monitored lines (text omitted)"
                )
            preview = (
                f"Místní export: {events}; {lines}; {', '.join(details)}. "
                "Náhled uvádí jen počty. Před sdílením zkontrolujte uložený soubor."
                if czech
                else f"Local export: {events}; {lines}; {', '.join(details)}. "
                "Preview shows counts only. Review the saved file before sharing."
            )
        self.preview.setPlainText(preview)
        if disclosure != previous_disclosure and self.disclosure.isVisible():
            announce_accessible_message(self.disclosure, disclosure)


__all__ = ["SupportBundleDialog"]
