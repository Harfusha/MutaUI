"""Interactive diagnostic troubleshooting assistant for Mutagen sessions."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Sequence
from html import escape as html_escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mutaui.domain.models import DiagnosticIssue, SessionSnapshot
from mutaui.services.session_doctor import (
    DiagnosticRemedy,
    SessionDoctorReport,
    get_diagnostic_remedy,
)
from mutaui.ui.formatters import get_active_language as active_language
from mutaui.ui.preferences import theme_color, translate_text
from mutaui.ui.theme_constants import BLUE
from mutaui.ui.widgets.basic import button, card, dialog_heading, label, scroll_page
from mutaui.ui.widgets.flow_layout import FlowLayout


class TroubleshooterDialog(QDialog):
    """Interactive troubleshooting assistant that guides users through resolving sync issues."""

    def __init__(
        self,
        sessions: Sequence[SessionSnapshot],
        report: SessionDoctorReport | None = None,
        *,
        selected_identifier: str | None = None,
        on_refresh: Callable[[], bool | None] | None = None,
        on_open_settings: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._sessions = list(sessions)
        self._report = report
        self._on_refresh = on_refresh
        self._on_open_settings = on_open_settings
        self._czech = active_language().casefold().startswith("cs")

        self.setWindowTitle("Řešení potíží s relacemi" if self._czech else "Session Troubleshooter")
        available = self.screen().availableGeometry()
        width = max(460, min(1100, int(available.width() * 0.8), available.width() - 32))
        height = max(420, min(900, int(available.height() * 0.84), available.height() - 48))
        self.resize(width, height)
        self.setMinimumSize(460, 420)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(14)

        title = "Diagnostický pomocník Mutagenu" if self._czech else "Mutagen Diagnostic Assistant"
        main_layout.addWidget(dialog_heading(title))

        selector_layout = QHBoxLayout()
        selector_label = label("Relace" if self._czech else "Session", bold=True)
        selector_layout.addWidget(selector_label)
        self.session_combo = QComboBox(self)
        selector_label.setBuddy(self.session_combo)
        self.session_combo.setAccessibleName(selector_label.text())
        self.session_combo.setPlaceholderText("Vyberte relaci" if self._czech else "Choose a session")
        self.session_combo.setMinimumContentsLength(16)
        self.session_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        selector_layout.addWidget(self.session_combo, 1)
        main_layout.addLayout(selector_layout)

        self.content_widget = QWidget()
        self.content_widget.setObjectName("scrollbody")
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(12)
        self.scroll_area = scroll_page(self.content_widget)
        main_layout.addWidget(self.scroll_area, 1)

        # Bottom action bar
        actions_layout = FlowLayout()
        actions_layout.setSpacing(10)

        self.copy_btn = QPushButton(
            "Zkopírovat diagnostiku" if self._czech else "Copy Diagnostics", self
        )
        self.copy_btn.clicked.connect(self._copy_diagnostic_summary)
        actions_layout.addWidget(self.copy_btn)

        self.export_btn = QPushButton("Uložit zprávu…" if self._czech else "Export Report…", self)
        self.export_btn.clicked.connect(self._export_diagnostic_report)
        export_description = (
            "Zpráva může obsahovat ID relací, cesty, hostitele a technické podrobnosti."
            if self._czech
            else "The report may contain session IDs, paths, hosts, and technical details."
        )
        copy_description = (
            "Souhrn může obsahovat názvy nebo ID relací, technické podrobnosti a příkazy."
            if self._czech
            else "The summary may contain session names or IDs, technical details, and commands."
        )
        self.export_btn.setToolTip(export_description)
        self.copy_btn.setToolTip(copy_description)
        actions_layout.addWidget(self.export_btn)

        if self._on_open_settings is not None:
            self.settings_btn = QPushButton(
                "Nastavení relace…" if self._czech else "Session Settings…", self
            )
            self.settings_btn.clicked.connect(self._open_selected_settings)
            actions_layout.addWidget(self.settings_btn)

        if self._on_refresh is not None:
            self.refresh_btn = button(
                "Zkontrolovat stav" if self._czech else "Refresh Status",
                self._refresh_status,
                kind="primary",
            )
            actions_layout.addWidget(self.refresh_btn)

        close_btn = QPushButton("Zavřít" if self._czech else "Close", self)
        close_btn.clicked.connect(self.accept)
        footer = QHBoxLayout()
        footer.addLayout(actions_layout, 1)
        footer.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        main_layout.addLayout(footer)

        # Populate sessions into combo
        self._populate_sessions(selected_identifier)
        self.session_combo.currentIndexChanged.connect(self._on_session_changed)
        self._render_current_diagnosis()

    def _issues_for_session(self, session_id: str) -> list[DiagnosticIssue]:
        if self._report is None:
            return []
        return [issue for issue in self._report.issues if issue.session_identifier == session_id]

    def _snapshot_is_current(self, session: SessionSnapshot) -> bool:
        return not session.stale_reason and bool(getattr(self._report, "authoritative", False))

    def _populate_sessions(self, preselect_id: str | None = None) -> None:
        self._requested_identifier = preselect_id
        self.session_combo.clear()
        self.session_combo.setEnabled(bool(self._sessions))
        names = {
            session.identity.identifier: session.identity.name or session.identity.identifier[:12]
            for session in self._sessions
        }
        name_counts = Counter(name.casefold() for name in names.values())
        self._colliding_names = {name for name, count in name_counts.items() if count > 1}
        suffix_counts = Counter(
            (name.casefold(), identifier[-12:].casefold()) for identifier, name in names.items()
        )
        if not self._sessions:
            if getattr(self._report, "authoritative", False):
                empty_text = "Žádné relace" if self._czech else "No sessions"
            else:
                empty_text = "Neověřený seznam relací" if self._czech else "Session list unverified"
            self.session_combo.addItem(empty_text, "")
            return

        first_problem_index = None
        preselect_index = -1

        for idx, session in enumerate(self._sessions):
            ident = session.identity.identifier
            name = names[ident]
            if name.casefold() in self._colliding_names:
                suffix = ident[-12:]
                if suffix_counts[(name.casefold(), suffix.casefold())] > 1:
                    suffix = ident
                name = f"[{suffix}] {name}"
            issues = self._issues_for_session(ident)

            has_error = any(
                issue.severity == "error" for issue in issues
            ) or session.state.casefold() in {"error", "halted"}
            has_warning = any(issue.severity == "warning" for issue in issues) or bool(
                session.conflicts
            )

            if has_error:
                marker = "🔴"
                health = "Chyba" if self._czech else "Error"
            elif has_warning:
                marker = "🟠"
                health = "Varování" if self._czech else "Warning"
            else:
                is_current = self._snapshot_is_current(session)
                marker = "🟢" if is_current else "⚪"
                health = (
                    ("Aktuální" if is_current else "Neověřeno")
                    if self._czech
                    else ("Current" if is_current else "Unverified")
                )
            state = translate_text(session.state, "cs" if self._czech else "en")
            self.session_combo.addItem(f"{marker} {health}: {name} ({state})", ident)
            self.session_combo.setItemData(idx, ident, Qt.ItemDataRole.ToolTipRole)

            if (has_error or has_warning) and first_problem_index is None:
                first_problem_index = idx

            if preselect_id and ident == preselect_id:
                preselect_index = idx

        target_index = preselect_index if preselect_id else first_problem_index or 0
        self.session_combo.setCurrentIndex(target_index)
        if target_index >= 0:
            self._requested_identifier = str(self.session_combo.currentData())

    def _on_session_changed(self) -> None:
        identifier = self.session_combo.currentData()
        self._requested_identifier = str(identifier) if identifier else None
        self._render_current_diagnosis()

    def _render_current_diagnosis(self) -> None:
        while self.content_layout.count():
            child = self.content_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        selected_id = self.session_combo.currentData()
        session = next((s for s in self._sessions if s.identity.identifier == selected_id), None)
        self.copy_btn.setEnabled(session is not None)
        self.export_btn.setEnabled(session is not None)
        if self._on_open_settings is not None:
            self.settings_btn.setEnabled(session is not None)

        if session is None:
            frame, box = card()
            if self._sessions:
                if self._requested_identifier:
                    message = (
                        "Vybraná relace není v aktuálním seznamu."
                        if self._czech
                        else "The selected session is not in the current list."
                    )
                else:
                    message = "Není vybraná relace." if self._czech else "No session selected."
                box.addWidget(label(message, bold=True))
                box.addWidget(
                    label(
                        "Vyberte relaci ze seznamu."
                        if self._czech
                        else "Choose a session from the list.",
                        muted=True,
                    )
                )
            else:
                authoritative = bool(getattr(self._report, "authoritative", False))
                box.addWidget(
                    label(
                        ("Nebyly nalezeny žádné relace" if self._czech else "No sessions found")
                        if authoritative
                        else (
                            "Seznam relací se nepodařilo ověřit"
                            if self._czech
                            else "Could not verify the session list"
                        ),
                        bold=True,
                    )
                )
                if not authoritative:
                    box.addWidget(
                        label(
                            "Obnovte stav a načtěte seznam relací."
                            if self._czech
                            else "Refresh status to check for sessions.",
                            muted=True,
                        )
                    )
            self.content_layout.addWidget(frame)
            if self._report:
                for issue in self._report.issues:
                    if not issue.session_identifier:
                        self._render_issue(issue)
            return

        if not self._snapshot_is_current(session):
            stale_message = label(
                "Stav relace zatím nelze potvrdit. Zkontrolujte aktuální stav."
                if self._czech
                else "Session health is unconfirmed. Refresh status for a current diagnosis.",
                size=13,
                bold=True,
            )
            stale_message.setWordWrap(True)
            self.content_layout.addWidget(stale_message)

        issues = self._issues_for_session(session.identity.identifier)

        if not issues and session.state.casefold() in {"error", "halted"}:
            detail = str(session.native_config.get("lastError", ""))
            remedy = get_diagnostic_remedy(
                "session_error", language="cs" if self._czech else "en", detail=detail
            )
            self._render_issue_card(
                severity="error",
                explanation=remedy.explanation,
                detail=detail,
                remedy=remedy,
                certainty="confirmed" if self._snapshot_is_current(session) else "suspected",
            )
            return

        if not issues:
            if self._snapshot_is_current(session):
                self._render_healthy_card(session)
            return

        for issue in issues:
            self._render_issue(issue)

    def _render_issue(self, issue: DiagnosticIssue) -> None:
        language = "cs" if self._czech else "en"
        remedy = get_diagnostic_remedy(
            issue.code or "session_error",
            language=language,
            detail=issue.technical_detail or issue.explanation,
        )
        self._render_issue_card(
            severity=issue.severity,
            explanation=translate_text(issue.explanation or remedy.explanation, language),
            detail=issue.technical_detail,
            remedy=remedy,
            certainty=issue.certainty,
        )

    def _render_healthy_card(self, session: SessionSnapshot) -> None:
        frame, layout = card()
        layout.addWidget(
            label(
                "U relace nebyly zjištěny potíže"
                if self._czech
                else "No findings for this session",
                size=15,
                bold=True,
            )
        )
        state = translate_text(session.state, "cs" if self._czech else "en")
        info = QLabel(f"{session.identity.name or session.identity.identifier} · {state}")
        info.setTextFormat(Qt.TextFormat.PlainText)
        info.setWordWrap(True)
        layout.addWidget(info)
        self.content_layout.addWidget(frame)

    def _render_issue_card(
        self,
        *,
        severity: str,
        explanation: str,
        detail: str,
        remedy: DiagnosticRemedy,
        certainty: str | None = None,
    ) -> None:
        frame, layout = card()
        layout.setSpacing(9)
        severity_text = (
            {"error": "Chyba", "warning": "Upozornění", "info": "Informace"}.get(severity, severity)
            if self._czech
            else severity.capitalize()
        )
        if certainty:
            certainty_text = (
                ("Potvrzeno" if certainty == "confirmed" else "Podezření")
                if self._czech
                else certainty.capitalize()
            )
            severity_text += f" · {certainty_text}"
        layout.addWidget(label(severity_text, muted=True, bold=True))
        title = label(remedy.title, size=15, bold=True)
        title.setWordWrap(True)
        layout.addWidget(title)

        explanation_label = QLabel(explanation)
        explanation_label.setTextFormat(Qt.TextFormat.PlainText)
        explanation_label.setWordWrap(True)
        layout.addWidget(explanation_label)

        layout.addWidget(
            label("Doporučený postup" if self._czech else "Suggested next steps", bold=True)
        )
        for idx, step in enumerate(remedy.remedy_steps, start=1):
            step_lbl = QLabel(f"{idx}. {step}")
            step_lbl.setTextFormat(Qt.TextFormat.PlainText)
            step_lbl.setWordWrap(True)
            layout.addWidget(step_lbl)

        if remedy.quick_command:
            cmd_box = QLabel(remedy.quick_command)
            cmd_box.setTextFormat(Qt.TextFormat.PlainText)
            cmd_box.setWordWrap(True)
            cmd_box.setStyleSheet("font-family: Consolas, monospace;")
            cmd_box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(cmd_box)
            copy_cmd_btn = button("Kopírovat příkaz" if self._czech else "Copy Command")
            copy_cmd_btn.clicked.connect(
                lambda _, c=remedy.quick_command, btn=copy_cmd_btn: self._copy_command(c, btn)
            )
            layout.addWidget(copy_cmd_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        if detail and detail.strip():
            detail_title = "Technické podrobnosti" if self._czech else "Technical details"
            layout.addWidget(label(detail_title, muted=True, bold=True))
            detail_box = QPlainTextEdit()
            detail_box.setReadOnly(True)
            detail_box.setPlainText(detail.strip())
            detail_box.setAccessibleName(detail_title)
            detail_box.setTabChangesFocus(True)
            detail_box.setMinimumHeight(140)
            detail_box.setMaximumHeight(220)
            detail_box.setStyleSheet("font-family: Consolas, monospace;")
            layout.addWidget(detail_box)

        if remedy.article_url:
            link_text = "Dokumentace k Mutagenu" if self._czech else "Mutagen Documentation"
            parent = self.parentWidget()
            theme = (
                parent.window().property("mutauiResolvedTheme") if parent is not None else "light"
            )
            color = theme_color(BLUE, theme or "dark")
            safe_url = html_escape(remedy.article_url, quote=True)
            doc_link = QLabel(
                f'<a href="{safe_url}" style="color:{color};">{link_text}</a>',
            )
            doc_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            doc_link.setOpenExternalLinks(True)
            layout.addWidget(doc_link)

        self.content_layout.addWidget(frame)

    def _copy_command(self, command: str, button: QPushButton) -> None:
        QApplication.clipboard().setText(command)
        orig_text = "Kopírovat příkaz" if self._czech else "Copy Command"
        button.setText("Zkopírováno!" if self._czech else "Copied!")
        QTimer.singleShot(1800, button, lambda: button.setText(orig_text))

    def _unreported_session_error(
        self,
        session: SessionSnapshot,
        *,
        has_reported_issues: bool,
        language: str,
    ) -> tuple[DiagnosticRemedy, str, str] | None:
        if has_reported_issues or session.state.casefold() not in {"error", "halted"}:
            return None
        detail = str(session.native_config.get("lastError", ""))
        remedy = get_diagnostic_remedy("session_error", language=language, detail=detail)
        certainty = "confirmed" if self._snapshot_is_current(session) else "suspected"
        return remedy, detail, certainty

    def _empty_diagnosis_message(self, session: SessionSnapshot) -> str:
        if self._snapshot_is_current(session):
            return (
                "Nebyly zjištěny žádné aktivní problémy."
                if self._czech
                else "No active issues detected."
            )
        return (
            "V dostupném snímku nejsou zjištěné problémy. Aktuální stav relace není ověřen."
            if self._czech
            else "No findings in the available snapshot. Current session health is unverified."
        )

    def _generate_diagnostic_summary(self) -> str:
        selected_id = self.session_combo.currentData()
        session = next((s for s in self._sessions if s.identity.identifier == selected_id), None)
        if not session:
            return ""

        issues = self._issues_for_session(session.identity.identifier)
        language = "cs" if self._czech else "en"
        unreported_error = self._unreported_session_error(
            session, has_reported_issues=bool(issues), language=language
        )
        header = "Diagnostika relace MutaUI" if self._czech else "MutaUI Session Diagnostics"
        state_label = "Stav" if self._czech else "State"
        snapshot_label = "Stav snímku" if self._czech else "Snapshot status"
        snapshot_state = (
            ("aktuální" if self._snapshot_is_current(session) else "neověřený")
            if self._czech
            else ("current" if self._snapshot_is_current(session) else "unverified")
        )
        issues_label = "Nalezené problémy" if self._czech else "Issues found"
        detail_label = "Podrobnosti" if self._czech else "Detail"
        step_label = "Krok" if self._czech else "Step"
        command_label = "Příkaz" if self._czech else "Command"
        severity_labels = (
            {"critical": "KRITICKÁ", "error": "CHYBA", "warning": "VAROVÁNÍ", "info": "INFORMACE"}
            if self._czech
            else {}
        )
        session_name = session.identity.name or session.identity.identifier
        if session.identity.name and session.identity.name.casefold() in self._colliding_names:
            session_name = f"{session_name} ({session.identity.identifier})"
        lines = [
            f"{header}: {session_name}",
            f"{state_label}: {translate_text(session.state, language)}",
            f"{snapshot_label}: {snapshot_state}",
            f"{issues_label}: {len(issues) + int(unreported_error is not None)}",
            "-" * 40,
        ]
        if not issues and unreported_error is None and not self._snapshot_is_current(session):
            lines.append(self._empty_diagnosis_message(session))
        for issue in issues:
            severity = severity_labels.get(issue.severity.casefold(), issue.severity.upper())
            certainty = (
                ("Potvrzeno" if issue.certainty == "confirmed" else "Podezření")
                if self._czech
                else issue.certainty.capitalize()
            )
            remedy = get_diagnostic_remedy(
                issue.code or "session_error",
                language=language,
                detail=issue.technical_detail or issue.explanation,
            )
            explanation = translate_text(issue.explanation or remedy.explanation, language)
            lines.append(f"[{severity} · {certainty}] {issue.code}: {explanation}")
            if issue.technical_detail:
                lines.append(f"{detail_label}: {issue.technical_detail.strip()}")
            for idx, step in enumerate(remedy.remedy_steps, start=1):
                lines.append(f"  {step_label} {idx}: {step}")
            if remedy.quick_command:
                lines.append(f"  {command_label}: {remedy.quick_command}")
            lines.append("")

        if unreported_error:
            remedy, detail, certainty_value = unreported_error
            certainty = (
                ("Potvrzeno" if certainty_value == "confirmed" else "Podezření")
                if self._czech
                else certainty_value.capitalize()
            )
            severity = "CHYBA" if self._czech else "ERROR"
            lines.append(f"[{severity} · {certainty}] session_error: {remedy.explanation}")
            if detail.strip():
                lines.append(f"{detail_label}: {detail.strip()}")
            for idx, step in enumerate(remedy.remedy_steps, start=1):
                lines.append(f"  {step_label} {idx}: {step}")
            if remedy.quick_command:
                lines.append(f"  {command_label}: {remedy.quick_command}")
            lines.append("")

        return "\n".join(lines)

    def _confirm_sensitive_report(self, *, copying: bool) -> bool:
        title = "Citlivá diagnostika relace" if self._czech else "Sensitive Session Diagnostics"
        if self._czech:
            details = (
                "Tento souhrn Session Doctor může obsahovat názvy nebo ID relací, cesty nebo hostitele koncových bodů, surové technické podrobnosti a příkazy. "
                if copying
                else "Tato zpráva Session Doctor může obsahovat názvy a ID relací, cesty nebo hostitele koncových bodů, surové technické podrobnosti a příkazy. "
            )
            action = (
                "Kopírování zpřístupní obsah dalším aplikacím a historii schránky."
                if copying
                else "Před sdílením zprávu zkontrolujte a uložte ji jen na místo, které ovládáte."
            )
            message = details + action + " Pokračovat?"
        else:
            details = (
                "This Session Doctor summary can contain session names or IDs, endpoint paths or hosts, raw technical details, and commands. "
                if copying
                else "This Session Doctor report can contain session names and IDs, endpoint paths or hosts, raw technical details, and commands. "
            )
            action = (
                "Copying makes it available to other apps and clipboard history."
                if copying
                else "Review it before sharing and save it only to a location you control."
            )
            message = f"{details}{action} Continue?"
        return bool(
            QMessageBox.question(
                self,
                title,
                message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )

    def _copy_diagnostic_summary(self) -> None:
        summary = self._generate_diagnostic_summary()
        if not summary or not self._confirm_sensitive_report(copying=True):
            return
        QApplication.clipboard().setText(summary)
        orig_text = "Zkopírovat diagnostiku" if self._czech else "Copy Diagnostics"
        self.copy_btn.setText("Zkopírováno!" if self._czech else "Copied!")
        QTimer.singleShot(1800, self.copy_btn, lambda: self.copy_btn.setText(orig_text))

    def _open_selected_settings(self) -> None:
        selected_id = self.session_combo.currentData()
        if selected_id and self._on_open_settings:
            self._on_open_settings(str(selected_id))

    def _refresh_status(self) -> None:
        if self._on_refresh and self.refresh_btn.isEnabled():
            self.refresh_btn.setEnabled(False)
            self.refresh_btn.setText("Probíhá…" if self._czech else "Refreshing…")
            try:
                if self._on_refresh() is False:
                    self.refresh_failed(not_started=True)
            except Exception:
                self.refresh_failed()

    def refresh_failed(self, *, unverified: bool = False, not_started: bool = False) -> None:
        """End a requested refresh without claiming that current state was verified."""
        if self._on_refresh is None or self.refresh_btn.isEnabled():
            return
        self.refresh_btn.setEnabled(True)
        if unverified:
            text = "Stav neověřen. Zkusit znovu" if self._czech else "Status unverified. Retry"
        elif not_started:
            text = "Kontrola nespuštěna. Zkusit znovu" if self._czech else "Refresh not started. Retry"
        else:
            text = "Kontrola selhala. Zkusit znovu" if self._czech else "Refresh failed. Retry"
        self.refresh_btn.setText(text)

    def update_diagnosis(
        self, sessions: Sequence[SessionSnapshot], report: SessionDoctorReport
    ) -> None:
        self._sessions = list(sessions)
        self._report = report
        current_id = self.session_combo.currentData() or self._requested_identifier
        self.session_combo.blockSignals(True)
        self._populate_sessions(str(current_id) if current_id else None)
        self.session_combo.blockSignals(False)
        self._render_current_diagnosis()
        if self._on_refresh is not None and not self.refresh_btn.isEnabled():
            if not report.authoritative:
                self.refresh_failed(unverified=True)
                return
            self.refresh_btn.setEnabled(True)
            refreshed = "Obnoveno!" if self._czech else "Refreshed!"
            self.refresh_btn.setText(refreshed)
            orig_text = "Zkontrolovat stav" if self._czech else "Refresh Status"

            def reset_refresh_label() -> None:
                if self.refresh_btn.text() == refreshed:
                    self.refresh_btn.setText(orig_text)

            QTimer.singleShot(2000, self.refresh_btn, reset_refresh_label)

    def _generate_diagnostic_report(self, fmt: str = "markdown") -> str:
        selected_id = self.session_combo.currentData()
        session = next((s for s in self._sessions if s.identity.identifier == selected_id), None)
        if not session:
            return "{}" if fmt == "json" else ""

        issues = self._issues_for_session(session.identity.identifier)
        lang = "cs" if self._czech else "en"
        unreported_error = self._unreported_session_error(
            session, has_reported_issues=bool(issues), language=lang
        )
        labels = (
            {
                "title": "Diagnostická zpráva MutaUI",
                "session": "Relace",
                "identifier": "Identifikátor",
                "kind": "Typ",
                "state": "Stav",
                "snapshot": "Ověření snímku",
                "issues": "Problémy",
                "section": "Problémy a doporučený postup",
                "explanation": "Vysvětlení",
                "detail": "Technické podrobnosti",
                "steps": "Kroky",
                "command": "Rychlý příkaz",
            }
            if self._czech
            else {
                "title": "MutaUI Diagnostic Report",
                "session": "Session",
                "identifier": "Identifier",
                "kind": "Kind",
                "state": "State",
                "snapshot": "Snapshot status",
                "issues": "Issues",
                "section": "Issues and Remediation",
                "explanation": "Explanation",
                "detail": "Technical Detail",
                "steps": "Steps",
                "command": "Quick Command",
            }
        )
        severity_labels = (
            {"critical": "KRITICKÁ", "error": "CHYBA", "warning": "VAROVÁNÍ", "info": "INFORMACE"}
            if self._czech
            else {}
        )

        if fmt == "json":
            data = {
                "session": {
                    "identifier": session.identity.identifier,
                    "name": session.identity.name,
                    "kind": session.identity.kind,
                    "state": session.state,
                    "snapshot_authoritative": self._snapshot_is_current(session),
                },
                "issues": [
                    {
                        "code": issue.code,
                        "severity": issue.severity,
                        "certainty": issue.certainty,
                        "explanation": issue.explanation,
                        "technical_detail": issue.technical_detail,
                        "remedy": {
                            "title": remedy.title,
                            "explanation": remedy.explanation,
                            "steps": list(remedy.remedy_steps),
                            "quick_command": remedy.quick_command,
                            "article_url": remedy.article_url,
                        },
                    }
                    for issue in issues
                    for remedy in [
                        get_diagnostic_remedy(
                            issue.code or "session_error",
                            language=lang,
                            detail=issue.technical_detail or issue.explanation,
                        )
                    ]
                ]
                + (
                    [
                        {
                            "code": "session_error",
                            "severity": "error",
                            "certainty": unreported_error[2],
                            "explanation": unreported_error[0].explanation,
                            "technical_detail": unreported_error[1],
                            "remedy": {
                                "title": unreported_error[0].title,
                                "explanation": unreported_error[0].explanation,
                                "steps": list(unreported_error[0].remedy_steps),
                                "quick_command": unreported_error[0].quick_command,
                                "article_url": unreported_error[0].article_url,
                            },
                        }
                    ]
                    if unreported_error
                    else []
                ),
            }
            return json.dumps(data, indent=2, ensure_ascii=False)

        lines = [
            f"# {labels['title']}",
            "",
            f"- **{labels['session']}**: `{session.identity.name or session.identity.identifier}`",
            f"- **{labels['identifier']}**: `{session.identity.identifier}`",
            f"- **{labels['kind']}**: `{session.identity.kind}`",
            f"- **{labels['state']}**: `{translate_text(session.state, lang)}`",
            f"- **{labels['snapshot']}**: "
            + (
                ("aktuální" if self._snapshot_is_current(session) else "neověřený")
                if self._czech
                else ("current" if self._snapshot_is_current(session) else "unverified")
            ),
            f"- **{labels['issues']}**: {len(issues) + int(unreported_error is not None)}",
            "",
            f"## {labels['section']}",
            "",
        ]
        if not issues and not unreported_error:
            lines.append(self._empty_diagnosis_message(session))
        for idx, issue in enumerate(issues, start=1):
            remedy = get_diagnostic_remedy(
                issue.code or "session_error",
                language=lang,
                detail=issue.technical_detail or issue.explanation,
            )
            severity = severity_labels.get(issue.severity.casefold(), issue.severity.upper())
            certainty = (
                ("Potvrzeno" if issue.certainty == "confirmed" else "Podezření")
                if self._czech
                else issue.certainty.capitalize()
            )
            explanation = translate_text(issue.explanation or remedy.explanation, lang)
            lines.append(f"### {idx}. [{severity} · {certainty}] {remedy.title or issue.code}")
            lines.append(f"**{labels['explanation']}**: {explanation}")
            if issue.technical_detail:
                lines.append(f"**{labels['detail']}**: `{issue.technical_detail.strip()}`")
            if remedy.remedy_steps:
                lines.append(f"**{labels['steps']}**:")
                for step_idx, step in enumerate(remedy.remedy_steps, start=1):
                    lines.append(f"{step_idx}. {step}")
            if remedy.quick_command:
                lines.append(f"**{labels['command']}**:\n```bash\n{remedy.quick_command}\n```")
            lines.append("")
        if unreported_error:
            remedy, detail, certainty_value = unreported_error
            severity = "CHYBA" if self._czech else "ERROR"
            certainty = (
                ("Potvrzeno" if certainty_value == "confirmed" else "Podezření")
                if self._czech
                else certainty_value.capitalize()
            )
            lines.append(f"### {len(issues) + 1}. [{severity} · {certainty}] {remedy.title or 'session_error'}")
            lines.append(f"**{labels['explanation']}**: {remedy.explanation}")
            if detail.strip():
                lines.append(f"**{labels['detail']}**: `{detail.strip()}`")
            if remedy.remedy_steps:
                lines.append(f"**{labels['steps']}**:")
                for step_idx, step in enumerate(remedy.remedy_steps, start=1):
                    lines.append(f"{step_idx}. {step}")
            if remedy.quick_command:
                lines.append(f"**{labels['command']}**:\n```bash\n{remedy.quick_command}\n```")
            lines.append("")
        return "\n".join(lines)

    def _export_diagnostic_report(self) -> None:
        selected_id = self.session_combo.currentData()
        session = next((s for s in self._sessions if s.identity.identifier == selected_id), None)
        if not session:
            return

        def selection_changed() -> bool:
            if self.session_combo.currentData() == selected_id:
                return False
            QMessageBox.warning(
                self,
                "Export zrušen" if self._czech else "Export cancelled",
                (
                    "Vybraná relace se při exportu změnila. Vyberte relaci a zkuste to znovu."
                    if self._czech
                    else "The selected session changed during export. Choose a session and try again."
                ),
            )
            if self.session_combo.isEnabled():
                self.session_combo.setFocus(Qt.FocusReason.OtherFocusReason)
            return True

        if not self._confirm_sensitive_report(copying=False) or selection_changed():
            return
        default_name = f"mutaui-diagnostics-{session.identity.name or session.identity.identifier}"
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Uložit diagnostickou zprávu" if self._czech else "Export Diagnostic Report",
            default_name,
            "Markdown (*.md);;JSON (*.json)",
        )
        if not path or selection_changed():
            return
        is_json = path.endswith(".json") or "JSON" in selected_filter
        report_content = self._generate_diagnostic_report("json" if is_json else "markdown")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(report_content)
        except OSError as exc:
            QMessageBox.critical(self, "Chyba zápisu" if self._czech else "Write Error", str(exc))
